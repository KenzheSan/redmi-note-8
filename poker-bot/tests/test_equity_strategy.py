"""Approved equity changes affect only closing calls, retaining all other strategy paths."""

import unittest

from pokerbot.poker import strategy


def estimate(ev, stderr=0, **extra):
    return dict(
        known=True,
        required=True,
        call_ev=ev,
        stderr_return=stderr,
        call_cost=100,
        **extra,
    )


class TestEquityStrategy(unittest.TestCase):
    hole = ["Ah", "Kd"]
    river = ["Qh", "Jh", "2c", "7s", "3d"]

    def decide(self, e, hole=None, board=None, call=100, money=None):
        return strategy.decide(
            hole or self.hole,
            board or self.river,
            call,
            500,
            10,
            ctx={"equity": e, "pots": money},
        )

    def test_positive_ev_can_call_a_hand_old_rule_folds(self):
        self.assertEqual(
            strategy.decide(self.hole, self.river, 100, 500, 10)[0], "fold"
        )
        r = self.decide(estimate(90))
        self.assertEqual(r[0], "call")
        self.assertIn("equity", r[1])

    def test_negative_ev_can_fold_a_strong_hand_old_rule_calls(self):
        hole = ["As", "Ad"]
        board = ["Ac", "Kh", "Qh", "Jh", "Th"]
        self.assertEqual(strategy.decide(hole, board, 100, 500, 10)[0], "call")
        self.assertEqual(self.decide(estimate(-20), hole=hole, board=board)[0], "fold")

    def test_ev_must_exceed_two_standard_errors(self):
        for ev, expected in ((19, "fold"), (20, "fold"), (21, "call")):
            self.assertEqual(self.decide(estimate(ev, 10))[0], expected)

    def test_exact_break_even_is_fold(self):
        self.assertEqual(self.decide(estimate(0))[0], "fold")

    def test_diagnostic_only_does_not_change_old_decision(self):
        args = (self.hole, self.river, 100, 500, 10)
        r = estimate(90)
        r["required"] = False
        self.assertEqual(strategy.decide(*args), self.decide(r))

    def test_unknown_required_equity_never_calls_or_raises(self):
        r = self.decide({"required": True, "known": False, "reasons": ["timeout"]})
        self.assertEqual(r[0], "fold")
        self.assertIn("equity_unknown", r[1])

    def test_unknown_equity_keeps_a_free_check(self):
        r = self.decide({"required": True, "known": False}, call=0)
        self.assertEqual(r[0], "check")

    def test_known_equity_does_not_change_free_value_bet(self):
        args = (["As", "Ad"], ["Ac", "7d", "2s"], 0, 500, 10)
        self.assertEqual(
            strategy.decide(*args),
            strategy.decide(*args, ctx={"equity": estimate(-200)}),
        )

    def test_preflop_is_unchanged_even_if_equity_claims_to_be_required(self):
        args = (["Ah", "2h"], [], 30, 100, 10, "BB")
        self.assertEqual(
            strategy.decide(*args),
            strategy.decide(*args, ctx={"equity": estimate(200)}),
        )

    def test_unknown_side_pots_take_priority_over_positive_equity(self):
        r = self.decide(
            estimate(200),
            money={"required": True, "known": False, "reasons": ["late_start"]},
        )
        self.assertEqual(r[0], "fold")
        self.assertIn("side_pot_unknown", r[1])

    def test_invalid_numeric_or_mismatched_context_is_safe(self):
        for changes in (
            {"call_ev": float("nan")},
            {"stderr_return": -1},
            {"stderr_return": float("inf")},
            {"call_ev": True},
            {"call_cost": 200},
            {"hole": ["2h", "3h"]},
            {"board": self.river[:-1]},
        ):
            e = estimate(90)
            e.update(changes)
            with self.subTest(changes=changes):
                self.assertEqual(self.decide(e)[0], "fold")

    def test_closed_flop_call_never_adds_a_new_raise(self):
        r = self.decide(estimate(200), hole=["As", "Ad"], board=["Ac", "7d", "2s"])
        self.assertEqual(r[0], "call")
        self.assertEqual(r[2], 0)
