"""Optional lines reach the real loop with their mandatory execution caps."""

import unittest
from unittest import mock

from pokerbot.poker import ranges
from tests import test_cbet_runtime as scenes
from tests.test_varied_context import turn_hand


class TestVariedRuntime(unittest.TestCase):
    run_turn = scenes.TestCbetRuntime.run_turn

    def ak(self, **changes):
        return self.run_turn(
            ["Ac", "Kd"],
            **dict(
                dict(
                    board_cards=["6h", "Ah", "2d"],
                    opponents=["TR", "BR"],
                    effective_stack=159500,
                    depth_low=159500,
                    pot=209500,
                ),
                **changes,
            ),
        )

    def test_ak_limit_reaches_executor_and_bounded_baseline_is_logged(self):
        rows, bet, tap, session = self.ak(varied_lines=True)
        self.assertIsNotNone(bet.call_args)
        # Two opponents at SPR <= 1: no SPR commit, the third of the depth stays (2026-11-17).
        self.assertEqual(bet.call_args.kwargs["max_amount"], 53166)
        self.assertFalse(bet.call_args.kwargs["allin"])
        self.assertLess(bet.call_args.args[1], 53166)
        tap.assert_not_called()
        policy = next(r for r in rows if r["type"] == "varied_policy")
        self.assertEqual(policy["baseline"]["action"], "raise")
        self.assertEqual(policy["baseline"]["amount"], 79750)
        self.assertEqual(policy["line"], "pot_control")
        # The villain read sizes the bet (2026-11-17); cbet_context.build carries it.
        self.assertIn("villain", policy["evidence"])

    def test_disabling_optional_lines_still_keeps_the_strategy_pair_cap(self):
        rows, bet, _, _ = self.ak()
        self.assertFalse(bet.call_args.kwargs["allin"])
        self.assertEqual(bet.call_args.args[1], 79750)
        self.assertFalse(any(r["type"] == "varied_policy" for r in rows))

    def test_prior_mixed_check_does_not_turn_into_bet_when_identity_is_unread(self):
        rows, bet, tap, _ = self.run_turn(
            ["7c", "7s"],
            board_cards=["Kh", "7d", "2c"],
            varied_lines=True,
            aggressor=False,
            button="TR",
            current_action="check",
            hand_complete=False,
            villain=None,
        )
        bet.assert_not_called()
        self.assertEqual(tap.call_args.kwargs["action"], "check")

    def test_unknown_depth_cap_reaches_executor_and_dry_run_does_not_tap(self):
        # Opponent depth unread while our own stack still reads (442 of 445 postflop turns).
        with mock.patch.object(
            scenes.loop.tracking, "hero_stack_low", return_value=159500
        ):
            rows, bet, tap, _ = self.ak(
                varied_lines=True, effective_stack=None, depth_low=None
            )
        policy = next(r for r in rows if r["type"] == "varied_policy")
        # Half of the absolute one-pair limit since 2026-11-17 (was a third).
        cap = ranges.ONE_PAIR_MAX_BB * policy["evidence"]["bb"] // 2
        self.assertEqual(bet.call_args.args[1], cap * 95 // 100)
        self.assertEqual(bet.call_args.kwargs["max_amount"], cap)
        self.assertFalse(bet.call_args.kwargs["allin"])
        tap.assert_not_called()
        self.assertIn("depth_unknown_absolute_cap", policy["reasons"])
        self.assertEqual(
            next(r for r in rows if r["type"] == "decision")["action"], "raise"
        )
        rows, bet, tap, _ = self.ak(varied_lines=True, dry_run=True)
        bet.assert_not_called()
        tap.assert_not_called()
        self.assertEqual(
            next(r for r in rows if r["type"] == "decision")["action"], "raise"
        )

    def test_existing_selective_cbet_refusal_keeps_priority(self):
        rows, bet, tap, _ = self.run_turn(
            ["Ad", "Kh"], varied_lines=True, conflict=True
        )
        policy = next(r for r in rows if r["type"] == "varied_policy")
        self.assertFalse(policy["handled"])
        # The refusal still falls back to value, bounded by the final one-pair cap.
        self.assertEqual(bet.call_args.args[1], 950)
        self.assertEqual(bet.call_args.kwargs["max_amount"], 1000)
        tap.assert_not_called()
        rows, bet, tap, _ = self.run_turn(
            ["Ah", "Qh"], varied_lines=True, conflict=True
        )
        bet.assert_not_called()
        self.assertEqual(tap.call_args.kwargs["action"], "check")

    def test_delayed_pair_requires_sent_flop_check(self):
        hand = turn_hand()
        for sent, expected in ((True, "raise"), (False, "check")):
            records = [e for e in hand.events if sent or e["type"] != "input_sent"]
            rows, bet, tap, _ = self.run_turn(
                hand.hole,
                varied_lines=True,
                board_cards=hand.previous["board"],
                hand_events=records,
                hand_complete=True,
                previous_action="check",
                baseline_decision=("check", "legacy", 0),
            )
            self.assertEqual(
                next(r for r in rows if r["type"] == "decision")["action"], expected
            )
            if sent:
                self.assertEqual(bet.call_args.args[1], 1000)
                self.assertEqual(bet.call_args.kwargs["max_amount"], 3333)
            else:
                bet.assert_not_called()

    def test_refused_delayed_value_keeps_the_strategy_value_bet(self):
        # 15:57 AhAc turn: the flop check was unproven and the strategy's value bet was checked.
        hand = turn_hand()
        records = [e for e in hand.events if e["type"] != "input_sent"]
        rows, bet, tap, _ = self.run_turn(
            hand.hole,
            varied_lines=True,
            board_cards=hand.previous["board"],
            hand_events=records,
            hand_complete=True,
            previous_action="check",
            baseline_decision=("raise", "pair_top turn wet vs1 value", 2250),
        )
        varied = next(r for r in rows if r["type"] == "varied_policy")
        self.assertIn("delayed_value_refused", varied["reasons"])
        self.assertEqual(bet.call_args.args[1], 1500)
        self.assertEqual(bet.call_args.kwargs["max_amount"], 3333)
        tap.assert_not_called()

    def test_repeat_cancel_does_not_try_again(self):
        rows, bet, _, _ = self.run_turn(
            ["Ad", "Kh"],
            varied_lines=True,
            repeat_cancel=True,
        )
        self.assertEqual(bet.call_count, 1)
        self.assertEqual(
            [r["action"] for r in rows if r["type"] == "decision"], ["raise", "check"]
        )

    def test_paid_call_is_not_changed_by_varied_lines(self):
        rows, bet, tap, _ = self.run_turn(
            varied_lines=True, facing_bet=True, current_action="check"
        )
        bet.assert_not_called()
        self.assertEqual(tap.call_args.kwargs["action"], "call")
        self.assertFalse(any(r["type"] == "varied_policy" for r in rows))

    def test_two_frame_trap_check_survives_rejected_duplicate_snapshot(self):
        rows, bet, tap, _ = self.run_turn(
            ["7c", "7s"],
            board_cards=["Kh", "7d", "2c"],
            button="TR",
            aggressor=False,
            villain="maniac",
            villain_detail=dict(profile_id="opponent", reason="classified"),
            varied_lines=True,
            hand_complete=True,
            hand_id="mix:1",
            dry_run=True,
            repeat_frame=True,
        )
        policies = [r for r in rows if r["type"] == "varied_policy"]
        self.assertEqual([p["line"] for p in policies], ["check_trap", "check_guard"])
        self.assertEqual([p["action"] for p in policies], ["check", "check"])
        self.assertTrue(policies[0]["evidence"]["history_complete"])
        self.assertFalse(policies[1]["evidence"]["history_complete"])
        bet.assert_not_called()
        tap.assert_not_called()

    def test_trap_and_top_pair_mix_are_reachable_and_reproducible_in_loop(self):
        for hole, board, kwargs, line in (
            (
                ["7c", "7s"],
                ["Kh", "7d", "2c"],
                dict(
                    button="TR",
                    aggressor=False,
                    villain="maniac",
                    villain_detail=dict(profile_id="opponent", reason="classified"),
                ),
                "check_trap",
            ),
            (["Ad", "Kh"], ["Kd", "7h", "2c"], {}, "top_pair_mix"),
        ):
            choices = set()
            for i in range(12):
                args = dict(
                    varied_lines=True,
                    board_cards=board,
                    hand_complete=True,
                    hand_id=f"mix:{i}",
                    **kwargs,
                )
                rows, bet, tap, _ = self.run_turn(hole, **args)
                policy = next(r for r in rows if r["type"] == "varied_policy")
                self.assertEqual(policy["line"], line)
                choices.add(policy["action"])
                if policy["action"] == "raise":
                    self.assertEqual(
                        bet.call_args.kwargs["max_amount"],
                        1000 if line == "top_pair_mix" else policy["max_amount"],
                    )
                    tap.assert_not_called()
                else:
                    bet.assert_not_called()
                    self.assertEqual(tap.call_args.kwargs["action"], "check")
                repeated, _, _, _ = self.run_turn(hole, **args)
                again = next(r for r in repeated if r["type"] == "varied_policy")
                self.assertEqual(policy["mix"], again["mix"])
            self.assertEqual(choices, {"check", "raise"})
