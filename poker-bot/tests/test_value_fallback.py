"""Refused money proofs size real value bets instead of checking them (agreed 2026-11-10)."""

import unittest

from pokerbot.poker import strategy, value_fallback

BB = 5000


def evaluate(hole, board, pot, **kwargs):
    rule = strategy.postflop(hole, board, 0, pot, True, 1, {"bb": BB})
    options = dict(
        board=board,
        call=0,
        opponents=1,
        pot_low=pot,
        depths=(None, None),
        bb=BB,
        attempted=False,
        checked=False,
        all_in=False,
    )
    options.update(kwargs)
    return value_fallback.evaluate(rule, **options)


class TestValueFallback(unittest.TestCase):
    def test_real_checked_value_hands_bet_half_the_pot(self):
        for hole, board, pot in (
            (["Ah", "Ac"], ["3c", "8c", "Qd"], 32450),
            (["Ah", "Ac"], ["3c", "8c", "Qd", "Td"], 32450),
            (["Kh", "Th"], ["Kc", "5s", "Jd"], 32450),
            (["Ah", "7d"], ["Qc", "Ad", "3h"], 34950),
            (["Qs", "Tc"], ["9d", "7c", "3h", "Ts"], 57650),
            (["Ad", "Qh"], ["6h", "4s", "Qc", "4d"], 55450),
        ):
            with self.subTest(hole=hole, board=board):
                result = evaluate(hole, board, pot)
                self.assertEqual(result["action"], "raise")
                self.assertEqual(result["amount"], pot // 2)
                self.assertIsNone(result["max_amount"])

    def test_read_stack_caps_the_bet_below_a_third(self):
        result = evaluate(["Ah", "Ac"], ["3c", "8c", "Qd"], 32450, depths=(None, 30000))
        self.assertEqual((result["amount"], result["max_amount"]), (9500, 10000))

    def test_air_draws_and_middle_pairs_keep_checking(self):
        for hole, board, pot in (
            (["Ks", "Qc"], ["6s", "Tc", "Ac"], 60250),
            (["Qd", "Td"], ["Th", "6h", "Kc"], 72650),
            (["5c", "2c"], ["Ah", "5h", "Qc", "Tc"], 9950),
            (["7d", "7c"], ["Kh", "Tc", "2h"], 57950),
        ):
            with self.subTest(hole=hole, board=board):
                result = evaluate(hole, board, pot)
                self.assertEqual(result["action"], "check")
                self.assertIn("not_value", result["reasons"])

    def test_unsafe_contexts_keep_checking(self):
        hole, board, pot = ["Ah", "Ac"], ["3c", "8c", "Qd"], 32450
        for kwargs, reason in (
            ({"opponents": 2}, "not_heads_up"),
            ({"call": 5000}, "facing_bet"),
            ({"attempted": True}, "already_attempted"),
            ({"checked": True}, "already_checked"),
            ({"all_in": True}, "opponent_all_in"),
            ({"pot_low": None}, "pot_lower_unknown"),
            ({"depths": (12000, None)}, "below_minimum_bet"),
        ):
            with self.subTest(reason=reason):
                result = evaluate(hole, board, pot, **kwargs)
                self.assertEqual(result["action"], "check")
                self.assertIn(reason, result["reasons"])
                self.assertIsNone(result["max_amount"])
        river = ["3c", "8c", "Qd", "Td", "2s"]
        rule = ("raise", "pair_top flop dry vs1 value", 24337)
        result = value_fallback.evaluate(
            rule,
            board=river,
            call=0,
            opponents=1,
            pot_low=pot,
            depths=(None, None),
            bb=BB,
            attempted=False,
            checked=False,
            all_in=False,
        )
        self.assertIn("street_outside", result["reasons"])

    def test_existing_answers_to_a_raise_are_unchanged(self):
        ctx = {"bb": BB, "bet_delivered_this_street": True}
        hole, board = ["Ah", "Ac"], ["3c", "8c", "Qd"]
        self.assertEqual(
            strategy.postflop(hole, board, 43775, 108675, True, 1, ctx)[0], "call"
        )
        self.assertEqual(
            strategy.postflop(hole, board, 200000, 248675, True, 1, ctx)[0], "fold"
        )


if __name__ == "__main__":
    unittest.main()
