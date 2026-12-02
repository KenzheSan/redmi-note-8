"""K♠J♥ 02.12 16:33 through the real loop: the depth proof reaches the strategy, the journal and the
executor, which gets an All-in to the proven bound."""

import unittest
from contextlib import ExitStack
from types import SimpleNamespace
from unittest.mock import patch

from pokerbot.engine import loop
from pokerbot.engine.state import HandState, SessionState
from pokerbot.poker import facing_bet
from tests.test_allin_raise_call import recorded
from tests.test_flop_raise_commit import KJ, rows


class TestCommittedRaiseAllinRuntime(unittest.TestCase):
    def run_scene(self, *, delivered=True, flop_action="raise", depth_low=33526):
        hand, _ = recorded(KJ, rows(KJ))
        board = hand.previous["board"]
        journal_rows = []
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
            event=lambda kind, now, **fields: journal_rows.append(
                dict(type=kind, **fields)
            ),
        )
        session = SessionState(
            history=journal,
            hand=HandState(
                hole=tuple(hand.hole),
                history_id=1,
                observed=True,
                aggressor=True,
                dealer="TR",
                dealer_confirmed=True,
                depth_low=depth_low,
                street_actions={3: flop_action},
                bet_delivered_board=tuple(board) if delivered else None,
                raised_board=tuple(board),
            ),
        )
        raw = {
            "items": [],
            "bb": 500,
            "pot": 25500,
            "pot_step": 100,
            "call": 13300,
            "call_step": 100,
            "call_known": True,
            "buttons": [
                ("Fold", 140, 2150),
                ("Call 13.3K", 500, 2140),
                ("Raise", 835, 2150),
            ],
        }
        info = dict(raw, pot=25450)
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
            mocked(loop.tracking, "hand_position", return_value=("BB", 5, 5))
            mocked(
                loop.tracking,
                "table_context",
                return_value=(
                    [(n, 0, 0) for n in hand.previous["seats"]],
                    hand.previous["seats"],
                    ["TR"],
                    None,
                ),
            )
            mocked(loop.hand_analysis, "context", return_value=None)
            mocked(loop.range_diagnostics, "prepare", return_value=None)
            mocked(loop.range_diagnostics, "record")
            mocked(loop.logger, "log")
            mocked(loop.logger, "safe_log")
            tap = mocked(loop.actions, "tap")
            shove = mocked(loop.actions, "do_raise", return_value="raised via preset")
            loop.turn_step(session, args, [])
        decision = next(e for e in journal_rows if e["type"] == "decision")
        return decision, tap, shove

    def test_real_kj_shoves_the_proven_depth(self):
        decision, tap, shove = self.run_scene()
        self.assertEqual(decision["action"], "allin")
        self.assertIn(facing_bet.COMMITTED_RAISE_ALLIN, decision["why"])
        self.assertEqual(decision["requested_to"], 33999)
        self.assertEqual(decision["depth_upper"]["upper"], 33999)
        self.assertEqual(decision["depth_upper"]["opponents"], ["TR"])
        tap.assert_not_called()
        shove.assert_called_once()
        self.assertEqual(shove.call_args.args[1], 33999)
        self.assertIs(shove.call_args.kwargs["allin"], True)
        self.assertIs(shove.call_args.kwargs["lower_bound_push"], False)
        self.assertNotIn("max_amount", shove.call_args.kwargs)

    def test_a_second_attempt_on_the_street_calls(self):
        decision, _, shove = self.run_scene(flop_action="allin")
        self.assertNotIn(facing_bet.COMMITTED_RAISE_ALLIN, decision["why"])
        self.assertIn(facing_bet.COMMITTED_RAISE_CALL, decision["why"])
        self.assertEqual(decision["action"], "call")
        shove.assert_not_called()

    def test_a_lower_bound_equal_to_the_target_does_not_enable_max_above_it(self):
        decision, _, shove = self.run_scene(depth_low=33999)
        self.assertIn(facing_bet.COMMITTED_RAISE_ALLIN, decision["why"])
        self.assertIs(shove.call_args.kwargs["lower_bound_push"], False)

    def test_without_our_delivered_bet_there_is_no_shove(self):
        decision, _, shove = self.run_scene(delivered=False)
        self.assertNotIn(facing_bet.COMMITTED_RAISE_ALLIN, decision["why"])
        shove.assert_not_called()


if __name__ == "__main__":
    unittest.main()
