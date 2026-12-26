"""K♣J♦ 25.11 12:22 through the real loop: the all-in proof reaches the strategy and the journal."""

import unittest
from contextlib import ExitStack
from types import SimpleNamespace
from unittest.mock import patch

from pokerbot.engine import loop
from pokerbot.engine.state import HandState, SessionState
from pokerbot.poker import strategy
from tests.test_allin_raise_call import KJ, recorded


class TestAllinRaiseCallRuntime(unittest.TestCase):
    def run_scene(self, *, delivered=True):
        hand, _ = recorded(KJ)
        board = hand.previous["board"]
        rows = []
        hand.pot_ledger.context = lambda call: {
            "required": False,
            "known": False,
            "reasons": ["imprecise_contribution"],
            "obligations": {},
        }
        journal = SimpleNamespace(
            hand=hand,
            key=1,
            disabled=False,
            event=lambda kind, now, **fields: rows.append(dict(type=kind, **fields)),
        )
        session = SessionState(
            history=journal,
            hand=HandState(
                hole=tuple(hand.hole),
                history_id=1,
                observed=True,
                aggressor=True,
                dealer="BL",
                dealer_confirmed=True,
                depth_low=13636,
                street_actions={3: "raise"},
                bet_delivered_board=tuple(board) if delivered else None,
                raised_board=tuple(board),
            ),
        )
        raw = {
            "items": [],
            "bb": 500,
            "pot": 26500,
            "pot_step": 100,
            "call": 15500,
            "call_step": 100,
            "call_known": True,
            "buttons": [
                ("Fold", 140, 2150),
                ("Call 15.5K", 500, 2140),
                ("Raise", 835, 2150),
            ],
        }
        info = dict(raw, pot=26450)
        screen = SimpleNamespace(_bot_call_seats=hand.previous["seats"])
        args = SimpleNamespace(
            dry_run=False, bb=None, varied_lines=False, auto_notes=False
        )
        with ExitStack() as stack:

            def mocked(obj, name, **kwargs):
                return stack.enter_context(patch.object(obj, name, **kwargs))

            mocked(loop.android, "grab", return_value=screen)
            mocked(loop.events, "timestamp", return_value=hand.previous["time"])
            mocked(loop.cards, "read_cards", return_value=(hand.hole, board, []))
            mocked(loop.observations, "read_frame_table", return_value=raw)
            mocked(loop.observations, "decision_table", return_value=info)
            mocked(loop.observations, "observe_history")
            mocked(loop.observations, "observe_shown")
            mocked(loop.actions, "handle_open_panel", return_value=False)
            mocked(loop.table, "screen_kind", return_value="table")
            mocked(loop.tracking, "track_hand")
            mocked(loop, "pre_step")
            mocked(loop.player_notes, "maybe_start", return_value=False)
            mocked(loop.tracking, "hand_position", return_value=("CO", 5, 5))
            mocked(
                loop.tracking,
                "table_context",
                return_value=(
                    [(n, 0, 0) for n in hand.previous["seats"]],
                    hand.previous["seats"],
                    ["BL"],
                    None,
                ),
            )
            mocked(loop.hand_analysis, "context", return_value=None)
            mocked(loop.range_diagnostics, "prepare", return_value=None)
            mocked(loop.range_diagnostics, "record")
            mocked(loop.logger, "log")
            mocked(loop.logger, "safe_log")
            tap = mocked(loop.actions, "tap")
            bet = mocked(loop.actions, "do_raise")
            loop.turn_step(session, args, [])
        bet.assert_not_called()
        return next(e for e in rows if e["type"] == "decision"), tap, session

    def test_real_kj_calls_the_proven_all_in_raise(self):
        selected, tap, session = self.run_scene()
        self.assertEqual(selected["action"], "call")
        self.assertIn("allin raise call price29%", selected["why"])
        self.assertEqual(selected["raise_allin_proof"]["opponents"], ["BL"])
        for field in (
            "raise_allin_kinds",
            "hero_stack_low",
            "owed_high",
            "hero_covers",
            "amount_conflict",
        ):
            self.assertIn(field, selected)
        tap.assert_called_once_with(session, "mid", action="call")

    def test_without_our_delivered_bet_the_new_call_is_off(self):
        selected, _, _ = self.run_scene(delivered=False)
        self.assertNotIn("allin raise call", selected["why"])


class TestVillainReasonReachesStrategy(unittest.TestCase):
    def test_the_loop_passes_the_villain_diagnosis(self):
        seen = []

        def capture(*args, **kwargs):
            seen.append(kwargs.get("ctx") or args[-1])
            return "fold", "captured", 0

        with patch.object(strategy, "decide", side_effect=capture):
            TestAllinRaiseCallRuntime().run_scene()
        self.assertTrue(seen)
        selected, _, _ = TestAllinRaiseCallRuntime().run_scene()
        self.assertEqual(seen[0]["villain_reason"], selected["villain_info"]["reason"])
        self.assertIsNotNone(seen[0]["villain_reason"])
        self.assertIs(seen[0]["villain_aggressive_preflop"], False)


class TestSeatKinds(unittest.TestCase):
    """Review 3: every in-hand seat's kind; an unconfirmed identity is not an unknown player, and a
    regular's label still vetoes when the identity is blocked."""

    def test_unconfirmed_identity_and_regular_label(self):
        from pokerbot.engine import tracking

        hand, _ = recorded(KJ)
        session = SessionState(
            history=SimpleNamespace(hand=hand, key=1),
            hand=HandState(history_id=1),
        )
        info = {"BL": {"label": "bot1430"}, "TR": {"label": None}}
        hand.profile_ids = {"BL": "label:bot1430"}
        kinds = tracking.seat_kinds(session, info, ["BL", "TR"])
        self.assertEqual(kinds, {"BL": None, "TR": "unconfirmed"})
        hand.profile_ids = {}
        info["BL"]["label"] = "fatifs"
        self.assertEqual(
            tracking.seat_kinds(session, info, ["BL"]), {"BL": "unconfirmed"}
        )
        session.players["label:fatifs"] = dict(
            hands=891, vpip=178, vpip_hands=891, pfr=107, pfr_hands=860
        )
        self.assertEqual(tracking.seat_kinds(session, info, ["BL"]), {"BL": "reg"})

    def test_the_shortest_bettor_sets_the_depth(self):
        """2026-12-26 AsJs: 82 500 was read as 32 500 at step 0; the earlier agreeing read stays."""
        from pokerbot.engine import tracking

        def read(stack, step, bet=0):
            shown = dict(shown_stack=stack, shown_bet=bet, stack_step=step, bet_step=1)
            return dict(shown, stack=stack if step == 1 else None, bet=bet)

        reads = {}
        early = dict(ME=read(642000, 1), TL=read(86500, 1), BR=read(300000, 1))
        tracking.remember_reads(reads, early)
        now = dict(ME=read(642000, 1), TL=read(32500, 0, 4000), BR=read(300000, 1))
        self.assertEqual(tracking.bettor_depth(reads, now, ["TL"]), 86500)
        self.assertEqual(tracking.bettor_depth(reads, now, ["BR", "TL"]), 86500)
        self.assertIsNone(tracking.bettor_depth(reads, now, ["TL", "TR"]))
        self.assertIsNone(tracking.bettor_depth(reads, now, []))


if __name__ == "__main__":
    unittest.main()
