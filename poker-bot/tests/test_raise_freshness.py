"""Reuse the executor's fresh guard after equity without duplicating captures."""

import unittest
from types import SimpleNamespace
from unittest import mock

from pokerbot.engine import actions, loop, timings
from pokerbot.poker import strategy, varied_lines
from tests import test_cbet_runtime as scenes
from tests.test_varied_lines import context


class TestRaiseFreshness(unittest.TestCase):
    hole = ["Ah", "8d"]
    board = ["Kh", "Qc", "Ks", "Ac", "3h"]

    def run_raise(
        self, *, changed=False, inactive=False, dry_run=False, action="raise"
    ):
        original_raise = actions.do_raise

        def execute(session, *args, **kwargs):
            # Keep the production fresh-frame guard; emulate only the already tested panel phase.
            def panel(active, *args, **kwargs):
                timings.capture(active)
                loop.cards.read_cards(SimpleNamespace(), [])
                return "raised via half=37500"

            with (
                mock.patch.object(actions, "_raise_from_open_panel", side_effect=panel),
                mock.patch.object(
                    actions.image, "png_from", return_value="offline.png"
                ),
                mock.patch.object(
                    actions.storage, "keep_debug", return_value="offline.png"
                ),
            ):
                if changed:
                    # Only the second (executor) frame changes cards.
                    with mock.patch.object(
                        loop.cards.read_cards,
                        "return_value",
                        (["As", "8d"], self.board, []),
                    ):
                        return original_raise(session, *args, **kwargs)
                if inactive:
                    with mock.patch.object(
                        actions.table, "button_state", return_value="pre"
                    ):
                        return original_raise(session, *args, **kwargs)
                return original_raise(session, *args, **kwargs)

        with (
            mock.patch.object(loop.table, "our_turn", return_value=True),
            mock.patch.object(
                loop, "decision_still_current", wraps=loop.decision_still_current
            ) as fresh,
        ):
            result = scenes.TestCbetRuntime().run_turn(
                self.hole,
                board_cards=self.board,
                effective_stack=143500,
                pot=74950,
                bb=5000,
                opponents=["TR"],
                aggressor=False,
                baseline_decision=(
                    action,
                    "pair_scary river dry vs1 thin value",
                    37475,
                ),
                analysis_result=dict(known=False, required=False, reasons=["unknown"]),
                raise_handler=execute,
                dry_run=dry_run,
                expected_captures=1 if dry_run else (2 if changed or inactive else 3),
                expected_acted=not (changed or inactive),
                timings_enabled=True,
            )
        return (*result, fresh)

    def test_real_a8_river_raise_uses_three_captures_not_four(self):
        # d98b9cccb340:6 at 12:55:35: total 8147.893 ms, duplicate fresh span 1212.348 ms.
        rows, bet, tap, _, fresh = self.run_raise()
        fresh.assert_not_called()
        bet.assert_called_once()
        self.assertEqual(bet.call_args.args[1], 37475)
        tap.assert_called_once()
        self.assertEqual(tap.call_args.kwargs["action"], "open_raise_panel")
        self.assertEqual(
            next(r for r in rows if r["type"] == "decision")["action"], "raise"
        )

    def test_changed_cards_after_equity_never_open_panel_or_consume_attempt(self):
        rows, _, tap, session, fresh = self.run_raise(changed=True)
        fresh.assert_not_called()
        tap.assert_not_called()
        self.assertIsNone(session.hand.raised_board)
        self.assertNotIn(5, session.hand.street_actions)
        self.assertEqual(session.action_ready_at, 0)
        self.assertTrue(
            any(r.get("reason") == "decision_stale_after_equity" for r in rows)
        )

    def test_inactive_bar_after_equity_has_same_no_input_guard(self):
        _, _, tap, session, _ = self.run_raise(inactive=True)
        tap.assert_not_called()
        self.assertIsNone(session.hand.raised_board)
        self.assertNotIn(5, session.hand.street_actions)

    def test_allin_uses_same_fresh_executor_guard(self):
        _, bet, _, _, fresh = self.run_raise(action="allin")
        fresh.assert_not_called()
        self.assertTrue(bet.call_args.kwargs["allin"])

    def test_dry_run_keeps_one_frame_and_no_input(self):
        _, bet, tap, _, fresh = self.run_raise(dry_run=True)
        fresh.assert_not_called()
        bet.assert_not_called()
        tap.assert_not_called()

    def test_capture_error_before_input_does_not_consume_street_attempt(self):
        sessions = []

        def unread(session, *args, **kwargs):
            sessions.append(session)
            raise OSError("capture failed before input")

        with (
            self.assertRaisesRegex(OSError, "capture failed before input"),
            mock.patch.object(loop.table, "our_turn", return_value=True),
        ):
            scenes.TestCbetRuntime().run_turn(
                self.hole,
                board_cards=self.board,
                opponents=["TR"],
                effective_stack=143500,
                baseline_decision=(
                    "raise",
                    "pair_scary river dry vs1 thin value",
                    37475,
                ),
                analysis_result=dict(known=False, reasons=["unknown"]),
                raise_handler=unread,
            )
        self.assertIsNone(sessions[0].hand.raised_board)
        self.assertNotIn(5, sessions[0].hand.street_actions)

    def test_simple_actions_keep_post_equity_check(self):
        for action in ("check", "call", "fold"):
            with (
                self.subTest(action=action),
                mock.patch.object(
                    loop, "decision_still_current", return_value=True
                ) as fresh,
            ):
                _, bet, _, _ = scenes.TestCbetRuntime().run_turn(
                    self.hole,
                    board_cards=self.board,
                    opponents=["TR"],
                    baseline_decision=(action, "existing simple action", 0),
                    analysis_result=dict(
                        known=False, required=False, reasons=["unknown"]
                    ),
                    facing_bet=action != "check",
                )
            fresh.assert_called_once()
            bet.assert_not_called()

    def test_uncertain_input_keeps_stop_and_attempt_marker(self):
        sessions = []

        def uncertain(session, *args, **kwargs):
            sessions.append(session)
            raise actions.InputUncertain("delivery unknown")

        with (
            self.assertRaisesRegex(actions.InputUncertain, "delivery unknown"),
            mock.patch.object(loop.table, "our_turn", return_value=True),
        ):
            scenes.TestCbetRuntime().run_turn(
                self.hole,
                board_cards=self.board,
                opponents=["TR"],
                baseline_decision=(
                    "raise",
                    "pair_scary river dry vs1 thin value",
                    37475,
                ),
                analysis_result=dict(known=False, reasons=["unknown"]),
                raise_handler=uncertain,
            )
        self.assertEqual(sessions[0].hand.raised_board, tuple(self.board))
        self.assertEqual(sessions[0].hand.street_actions[5], "raise")


class TestRecordedAACheck(unittest.TestCase):
    def test_real_aa_flop_unknown_depth_keeps_bounded_value_bet(self):
        # d98b9cccb340:13, seq38: the unknown-depth extension was approved 2026-11-12.
        hole, board = ["As", "Ah"], ["Jh", "2h", "8d"]
        rule = strategy.decide(hole, board, 0, 32450, 5000, aggressor=True)
        self.assertEqual(rule, ("raise", "pair_top flop dry vs1 value", 24337))
        evidence = context(
            hole=hole,
            board=board,
            pot_low=32450,
            bb=5000,
            eff=None,
            eff_low=None,
            # seq30 read our own stack as 545K (step 1000).
            hero_stack_low=544500,
            effective_bounds=None,
            opponents=["TR"],
            aggressor=True,
            history_complete=False,
            possible_all_in=None,
            money_conflicts=["pot_mismatch"],
        )
        result = varied_lines.evaluate(
            evidence,
            dict(action=rule[0], reason=rule[1], amount=rule[2], max_amount=None),
        )
        self.assertEqual((result["action"], result["line"]), ("raise", "pot_control"))
        # Two hearts on the flop: a draw board bets 3/4 pot since 2026-11-17 (was 16225, half pot).
        self.assertEqual(result["amount"], 24337)
        self.assertEqual(result["max_amount"], 40 * 5000 // 3)
        self.assertLessEqual(result["amount"], 32450 * 3 // 4)
        self.assertLessEqual(result["amount"], result["max_amount"] * 95 // 100)
        self.assertEqual(
            result["reasons"], ["one_pair_bounded", "depth_unknown_absolute_cap"]
        )
