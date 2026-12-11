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
        from pokerbot.poker import history_events

        self.assertTrue(
            history_events.is_observation_gap(
                {"type": "gap", "reason": "decision_stale_after_pause"}
            )
        )

    def test_a_changed_button_after_the_pause_sends_no_input(self):
        old = {"buttons": [("Fold", 140, 2150), ("Check", 500, 2140)]}
        new = {"buttons": [("Fold", 140, 2150), ("Call 3000", 500, 2140)]}
        session = SimpleNamespace(
            pause_rng=random.Random(5), timings=None, table_size=5
        )
        with (
            mock.patch.object(loop.time, "sleep"),
            mock.patch.object(
                turn_execution, "_fresh_decision_frame", return_value=object()
            ),
            mock.patch.object(
                loop.observations, "read_frame_buttons", side_effect=[new, old]
            ),
        ):
            self.assertFalse(turn_execution.think_pause(session, [], [], [], old))
            self.assertTrue(turn_execution.think_pause(session, [], [], [], old))

    def run_preflop(
        self,
        hole,
        decision,
        *,
        facing_bet,
        pot,
        captures,
        shown=None,
        bb=1000,
    ):
        with (
            mock.patch.object(loop.time, "sleep") as sleep,
            mock.patch.object(loop.table, "our_turn", return_value=True),
            mock.patch.object(loop.table, "dealer_seat", return_value="ME"),
            mock.patch.object(
                turn_execution,
                "_fresh_decision_frame",
                wraps=turn_execution._fresh_decision_frame,
            ) as current,
        ):
            _, _, tap, _ = scenes.TestCbetRuntime().run_turn(
                hole,
                board_cards=[],
                facing_bet=facing_bet,
                aggressor=False,
                bb=bb,
                pot=pot,
                displayed_amounts=None if shown is None else {"call": shown},
                baseline_decision=decision,
                pause_rng=random.Random(8),
                expected_captures=captures,
                analysis_result=None,
            )
        return sleep, tap, current

    def test_limped_preflop_check_and_limp_calls_skip_only_the_random_wait(self):
        for hole, decision, facing, pot, shown, bb in (
            (["6c", "4d"], ("check", "64o BB", 0), False, 2995, None, 1000),
            (["4d", "4c"], ("call", "44 SB limp complete", 0), True, 4495, 1000, 1000),
            (["Ah", "7h"], ("call", "A7s SB limp complete", 0), True, 4995, 2000, 2000),
            (
                ["8h", "6h"],
                ("call", "86s CO overlimp suited", 0),
                True,
                2495,
                1000,
                1000,
            ),
        ):
            with self.subTest(why=decision[1]):
                sleep, tap, current = self.run_preflop(
                    hole,
                    decision,
                    facing_bet=facing,
                    pot=pot,
                    shown=shown,
                    bb=bb,
                    captures=2,
                )
                sleep.assert_not_called()
                current.assert_called_once()
                tap.assert_called_once()
                self.assertEqual(tap.call_args.kwargs["action"], decision[0])

    def test_a_preflop_call_of_a_raise_keeps_the_pause(self):
        sleep, tap, _ = self.run_preflop(
            ["Qh", "Qd"],
            ("call", "QQ BB vs big raise", 0),
            facing_bet=True,
            pot=48450,
            captures=2,
        )
        sleep.assert_called_once()
        self.assertEqual(tap.call_args.kwargs["action"], "call")

    def test_a_sb_call_of_a_short_all_in_keeps_the_pause(self):
        sleep, tap, _ = self.run_preflop(
            ["4d", "4c"],
            ("call", "44 SB limp complete", 0),
            facing_bet=True,
            pot=3000,
            shown=1500,
            captures=2,
        )
        sleep.assert_called_once()
        self.assertEqual(tap.call_args.kwargs["action"], "call")

    def test_without_the_wait_a_pre_action_panel_still_blocks_the_tap(self):
        active = {"buttons": [("Fold", 140, 2150), ("Check", 500, 2140)]}
        pre = {
            "buttons": [
                ("Check", 100, 2150),
                ("Fold", 230, 2150),
                ("Check", 500, 2140),
                ("Call Any", 835, 2150),
            ]
        }
        session = SimpleNamespace(
            pause_rng=random.Random(9), timings=None, table_size=5
        )
        for ring, frame, expected in (
            (False, pre, False),
            (True, pre, False),
            (True, active, True),
        ):
            with (
                self.subTest(turn=ring, panel=frame is pre),
                mock.patch.object(loop.time, "sleep") as sleep,
                mock.patch.object(loop.android, "grab", return_value=SimpleNamespace()),
                mock.patch.object(loop.table, "our_turn", return_value=ring),
                mock.patch.object(loop.table, "screen_kind", return_value="table"),
                mock.patch.object(
                    loop.observations, "felt_covered", return_value=False
                ),
                mock.patch.object(
                    loop.observations, "read_frame_buttons", return_value=frame
                ),
                mock.patch.object(
                    loop.cards, "read_cards", return_value=(["6c", "4d"], [], [])
                ),
            ):
                self.assertIs(
                    turn_execution.think_pause(
                        session, [], ["6c", "4d"], [], active, wait=False
                    ),
                    expected,
                )
                sleep.assert_not_called()

    def test_unsure_safe_check_is_not_paused(self):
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
                expected_captures=2,
                analysis_result=dict(known=False, required=False, reasons=["unknown"]),
            )
        sleep.assert_not_called()
        tap.assert_called_once()
        self.assertEqual(tap.call_args.kwargs["action"], "check")


if __name__ == "__main__":
    unittest.main()
