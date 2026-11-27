"""Exercise the float rule through the real loop without Android or OCR."""

import unittest
from contextlib import ExitStack
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import patch

from pokerbot.engine import loop, tracking, turn_execution
from pokerbot.engine.state import HandState, SessionState
from tests.test_flop_float import attempted, recorded_hand


class TestFlopFloatRuntime(unittest.TestCase):
    def run_scene(
        self,
        *,
        dry_run=False,
        repeat=False,
        stale=False,
        prior=None,
        board=None,
        call=10000,
        known=True,
        disabled=False,
        equity=None,
    ):
        hand = recorded_hand()
        hand.profile_ids = {}
        if board is not None:
            hand.previous["board"] = board
        else:
            board = hand.previous["board"]
        hand.pot_ledger.context = lambda _: dict(
            reasons=["pot_mismatch"], required=False, known=False, obligations={}
        )
        rows = []
        journal = SimpleNamespace(
            hand=hand,
            key=1,
            disabled=disabled,
            event=lambda kind, now, **fields: rows.append(dict(type=kind, **fields)),
        )
        session = SessionState(
            history=journal,
            hand=HandState(
                hole=tuple(hand.hole),
                history_id=1,
                aggressor=True,
                observed=True,
                dealer="TL",
                dealer_confirmed=True,
            ),
        )
        if prior is not None:
            session.hand.flop_float = deepcopy(prior)
        raw = dict(
            items=[],
            bb=5000,
            pot=42500,
            pot_step=100,
            call=call,
            call_step=100 if call else 1,
            call_known=known,
            buttons=[
                ("Fold", 140, 2150),
                (f"Call {call}" if call else "Check", 500, 2140),
                ("Raise", 835, 2150),
            ],
        )
        info = dict(raw, pot=42450)
        screen = SimpleNamespace()
        results = []
        with ExitStack() as stack:

            def mocked(obj, name, **kwargs):
                return stack.enter_context(patch.object(obj, name, **kwargs))

            grab = mocked(loop.android, "grab", return_value=screen)
            cards = mocked(
                loop.cards, "read_cards", return_value=(hand.hole, board, [])
            )
            read = mocked(loop.observations, "read_frame_table", return_value=raw)
            mocked(loop.observations, "decision_table", return_value=info)
            mocked(
                loop.observations,
                "observe_history",
                side_effect=lambda *a, **kw: hand.previous.update(
                    time=screen._history_time
                ),
            )
            mocked(loop.observations, "observe_shown")
            mocked(loop.actions, "handle_open_panel", return_value=False)
            mocked(loop.table, "screen_kind", return_value="table")
            mocked(loop.tracking, "track_hand")
            mocked(loop, "pre_step")
            mocked(loop.tracking, "hand_position", return_value=("MP", 5, 5))
            mocked(
                loop.tracking,
                "table_context",
                return_value=(
                    [(n, 0, 0) for n in hand.previous["seats"]],
                    hand.previous["seats"],
                    ["BR"],
                    None,
                ),
            )
            mocked(loop.tracking, "villain_kind", return_value=None)
            mocked(loop.tracking, "villain_pusher", return_value=False)
            mocked(
                loop.tracking,
                "villain_diagnostics",
                return_value=dict(reason="too_few_known_hands"),
            )
            analysis = mocked(loop.hand_analysis, "context", return_value=equity)
            fresh = mocked(
                turn_execution, "decision_still_current", return_value=not stale
            )
            mocked(loop.range_diagnostics, "prepare", return_value=None)
            mocked(loop.range_diagnostics, "record")
            mocked(loop.logger, "log")
            mocked(loop.logger, "safe_log")

            def verify_attempt(active_session, button, *, action):
                selected = next(e for e in reversed(rows) if e["type"] == "decision")
                if action == "call" and selected["why"].startswith(
                    "bounded-flop-float-v1"
                ):
                    self.assertIsNotNone(active_session.hand.flop_float)

            tap = mocked(loop.actions, "tap", side_effect=verify_attempt)
            bet = mocked(loop.actions, "do_raise")
            args = SimpleNamespace(dry_run=dry_run, bb=5000, varied_lines=True)
            for _ in range(2 if repeat else 1):
                session.action_ready_at = 0
                results.append(loop.turn_step(session, args, []))
            self.assertEqual(grab.call_count, len(results))
            self.assertEqual(cards.call_count, len(results))
            self.assertEqual(analysis.call_count, len(results))
            # The float may reuse the cached table, but must not read another frame.
            self.assertLessEqual(read.call_count, 3 * len(results))
        return session, rows, tap, bet, results, fresh

    def test_recorded_aq_calls_once_and_marks_attempt_before_input(self):
        session, rows, tap, bet, _, _ = self.run_scene(repeat=True)
        decisions = [e["action"] for e in rows if e["type"] == "decision"]
        self.assertEqual(decisions, ["call", "fold"])
        self.assertEqual(
            [c.kwargs["action"] for c in tap.call_args_list], ["call", "fold"]
        )
        self.assertEqual(session.hand.flop_float["hole"], ["Ac", "Qc"])
        self.assertEqual(session.hand.flop_float["board"], ["3h", "6h", "Kc"])
        self.assertTrue(
            next(e for e in rows if e["type"] == "flop_float_policy")["applied"]
        )
        bet.assert_not_called()

    def test_dry_run_marks_simulated_attempt_without_tap(self):
        session, rows, tap, bet, _, _ = self.run_scene(dry_run=True, repeat=True)
        self.assertEqual(
            [e["action"] for e in rows if e["type"] == "decision"], ["call", "fold"]
        )
        self.assertIsNotNone(session.hand.flop_float)
        tap.assert_not_called()
        bet.assert_not_called()

    def test_unknown_call_or_disabled_journal_cannot_grant_paid_call(self):
        for kwargs in (dict(known=False), dict(disabled=True)):
            session, rows, tap, bet, _, _ = self.run_scene(**kwargs)
            self.assertEqual(tap.call_args.kwargs["action"], "fold")
            self.assertIsNone(getattr(session.hand, "flop_float", None))
            bet.assert_not_called()

    def test_stale_after_equity_has_no_input_and_does_not_consume_float(self):
        session, rows, tap, bet, results, fresh = self.run_scene(
            stale=True, equity=dict(known=False, reasons=["unknown"])
        )
        self.assertEqual(results, [False])
        fresh.assert_called_once()
        self.assertIsNone(getattr(session.hand, "flop_float", None))
        tap.assert_not_called()
        bet.assert_not_called()

    def test_unimproved_free_turn_cannot_be_overridden_by_bet_policies(self):
        session, rows, tap, bet, _, _ = self.run_scene(
            prior=attempted(), board=["3h", "6h", "Kc", "8s"], call=0
        )
        self.assertEqual(tap.call_args.kwargs["action"], "check")
        bet.assert_not_called()
        self.assertTrue(
            next(e for e in rows if e["type"] == "decision")["why"].startswith(
                "bounded-flop-float-v1"
            )
        )

    def test_new_hand_resets_attempt_and_other_sessions_do_not_share_it(self):
        session = SessionState()
        session.hand.flop_float = attempted()
        tracking.track_hand(session, ["Kh", "Ks"], [])
        self.assertIsNone(session.hand.flop_float)
        self.assertIsNone(SessionState().hand.flop_float)


if __name__ == "__main__":
    unittest.main()
