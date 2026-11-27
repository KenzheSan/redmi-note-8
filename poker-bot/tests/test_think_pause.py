"""A passive one-tap action waits like a bet, so its speed does not reveal a weak hand."""

import random
import unittest
from types import SimpleNamespace
from unittest import mock

from pokerbot.engine import loop, turn_execution
from tests import test_cbet_runtime as scenes


class TestThinkPause(unittest.TestCase):
    def run_turn(self, decision, *, facing_bet=False, fresh=None, **kwargs):
        with (
            mock.patch.object(loop.time, "sleep") as sleep,
            mock.patch.object(loop.table, "our_turn", return_value=True),
            mock.patch.object(
                turn_execution,
                "_fresh_decision_frame",
                **(
                    dict(side_effect=fresh)
                    if fresh is not None
                    else dict(wraps=turn_execution._fresh_decision_frame)
                ),
            ) as current,
        ):
            rows, bet, tap, session = scenes.TestCbetRuntime().run_turn(
                ["7h", "2d"],
                board_cards=["Kd", "9h", "4c"],
                facing_bet=facing_bet,
                aggressor=False,
                baseline_decision=decision,
                analysis_result=dict(known=False, required=False, reasons=["unknown"]),
                **kwargs,
            )
        return rows, bet, tap, session, sleep, current

    def test_seconds_stay_up_to_one(self):
        rng = random.Random(7)
        values = [turn_execution.think_pause_seconds(rng) for _ in range(500)]
        self.assertGreaterEqual(min(values), turn_execution.THINK_PAUSE_MIN)
        self.assertLessEqual(max(values), turn_execution.THINK_PAUSE_MAX)
        self.assertEqual(
            (turn_execution.THINK_PAUSE_MIN, turn_execution.THINK_PAUSE_MAX), (0.0, 1.0)
        )
        self.assertGreater(max(values) - min(values), 0.8)

    def test_check_waits_then_confirms_a_fresh_frame_before_the_tap(self):
        _, _, tap, session, sleep, current = self.run_turn(
            ("check", "weak flop dry vs1", 0),
            pause_rng=random.Random(1),
            expected_captures=2,
        )
        sleep.assert_called_once()
        seconds = sleep.call_args.args[0]
        self.assertEqual(seconds, turn_execution.think_pause_seconds(random.Random(1)))
        # The pause's fresh frame replaces the post-equity check: one extra capture, not two.
        current.assert_called_once()
        tap.assert_called_once()
        self.assertEqual(tap.call_args.kwargs["action"], "check")
        self.assertEqual(session.hand.street_actions[3], "check")

    def test_call_waits_too(self):
        _, _, tap, _, sleep, _ = self.run_turn(
            ("call", "draw flop dry vs1 price20%", 0),
            facing_bet=True,
            pause_rng=random.Random(2),
            expected_captures=2,
        )
        sleep.assert_called_once()
        self.assertEqual(tap.call_args.kwargs["action"], "call")

    def test_changed_turn_after_pause_sends_no_input_and_keeps_street_state(self):
        rows, _, tap, session, sleep, _ = self.run_turn(
            ("check", "weak flop dry vs1", 0),
            pause_rng=random.Random(1),
            fresh=[None],
            expected_acted=False,
        )
        sleep.assert_called_once()
        tap.assert_not_called()
        self.assertNotIn(3, session.hand.street_actions)
        self.assertEqual(session.action_ready_at, 0)
        self.assertTrue(
            any(r.get("reason") == "decision_stale_after_pause" for r in rows)
        )
        # The stale pause precedes every policy event: nothing is journaled twice.
        for kind in ("decision", "bet_policy", "varied_policy", "range_shadow"):
            self.assertFalse(any(r["type"] == kind for r in rows), kind)

    def test_fold_and_bets_keep_their_own_timing(self):
        for decision, facing in (
            (("fold", "weak flop dry vs1", 0), True),
            (("raise", "strong flop dry vs1 value", 200), False),
        ):
            with self.subTest(decision=decision[0]):
                _, _, _, _, sleep, _ = self.run_turn(
                    decision,
                    facing_bet=facing,
                    pause_rng=random.Random(3),
                    expected_captures=None if decision[0] == "raise" else 2,
                )
                sleep.assert_not_called()

    def test_dry_run_and_sessions_without_a_generator_never_wait(self):
        for kwargs in (
            dict(pause_rng=random.Random(4), dry_run=True),
            dict(pause_rng=None),
        ):
            with self.subTest(**{k: bool(v) for k, v in kwargs.items()}):
                _, _, _, _, sleep, _ = self.run_turn(
                    ("check", "weak flop dry vs1", 0),
                    expected_captures=1 if kwargs.get("dry_run") else 2,
                    **kwargs,
                )
                sleep.assert_not_called()

    def test_a_stale_pause_is_an_observation_gap(self):
        # Review 2026-11-18: no frame was observed while the pause slept.
        from pokerbot.poker import history_events

        self.assertTrue(
            history_events.is_observation_gap(
                {"type": "gap", "reason": "decision_stale_after_pause"}
            )
        )

    def test_a_changed_button_after_the_pause_sends_no_input(self):
        # A turn that timed out and came back after a bet keeps the cards but shows Call.
        old = {"buttons": [("Fold", 140, 2150), ("Check", 500, 2140)]}
        new = {"buttons": [("Fold", 140, 2150), ("Call 3000", 500, 2140)]}
        session = SimpleNamespace(pause_rng=random.Random(5), timings=None)
        with (
            mock.patch.object(loop.time, "sleep"),
            mock.patch.object(
                turn_execution, "_fresh_decision_frame", return_value=object()
            ),
            mock.patch.object(
                loop.observations, "read_frame_table", side_effect=[new, old]
            ),
        ):
            self.assertFalse(turn_execution.think_pause(session, [], [], [], old))
            self.assertTrue(turn_execution.think_pause(session, [], [], [], old))

    def test_unsure_safe_check_is_not_paused(self):
        # Review 2026-11-18: unread cards can never pass the pause's card check, so the safe check
        # of the real unsure branch taps at once (here the unread pot of 18.11 10:17's UNSURE).
        with (
            mock.patch.object(loop.time, "sleep") as sleep,
            mock.patch.object(loop.table, "our_turn", return_value=True),
            mock.patch.object(loop.storage, "keep_debug", return_value="offline.png"),
        ):
            _, _, tap, _ = scenes.TestCbetRuntime().run_turn(
                ["7h", "2d"],
                board_cards=["Kd", "9h", "4c"],
                pot=None,
                aggressor=False,
                pause_rng=random.Random(6),
                expected_captures=2,  # the old post-equity check, no pause
                analysis_result=dict(known=False, required=False, reasons=["unknown"]),
            )
        sleep.assert_not_called()
        tap.assert_called_once()
        self.assertEqual(tap.call_args.kwargs["action"], "check")


if __name__ == "__main__":
    unittest.main()
