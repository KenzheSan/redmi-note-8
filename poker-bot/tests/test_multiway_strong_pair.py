"""Overpair or top pair with an A/K kicker bets half the pot into four or more opponents."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from pokerbot.poker import hand_eval
from pokerbot.poker import strategy as st


def decide(hole, board, pot, bb, opponents, ctx, aggressor=True):
    return st.decide(hole, board, 0, pot, bb, "CO", 5, aggressor, opponents, dict(ctx))


class TestStrongPairHelper(unittest.TestCase):
    def test_overpair_and_top_pair_with_an_ace_or_king_kicker(self):
        for hole, board in (
            (["Ah", "Ad"], ["9c", "Ks", "2s"]),
            (["Ah", "Ad"], ["9c", "Ks", "2s", "2d"]),
            (["Ts", "Tc"], ["7h", "5d", "4c"]),
            (["Ah", "Kd"], ["Td", "Ks", "4c"]),
            (["Kh", "Ad"], ["Ac", "7s", "2d"]),
            (["Ah", "Kd"], ["Ks", "4d", "4c"]),
        ):
            with self.subTest(hole=hole, board=board):
                self.assertTrue(hand_eval.strong_one_pair(hole, board))

    def test_weaker_or_made_hands_are_not_a_strong_one_pair(self):
        for hole, board in (
            (["Kd", "Tc"], ["2s", "Qd", "Kh"]),
            (["Kh", "Jc"], ["Ks", "7d", "2c"]),
            (["Qh", "Qd"], ["Ks", "7d", "2c"]),
            (["Ah", "Kd"], ["As", "Ad", "4c"]),
            (["Ah", "Kd"], ["Ks", "Kc", "4c"]),
            (["Ah", "Kd"], ["As", "Kc", "4c"]),
        ):
            with self.subTest(hole=hole, board=board):
                self.assertFalse(hand_eval.strong_one_pair(hole, board))


class TestLiveHands20261212(unittest.TestCase):
    """Journal hands where the flop was checked four-way with an overpair or top pair A/K."""

    def test_aa_co_bets_the_four_way_dry_flop(self):
        ctx = {"eff": None, "eff_low": 55101, "bb": 1000}
        self.assertEqual(
            decide(["Ah", "Ad"], ["9c", "Ks", "2s"], 25050, 1000, 4, ctx),
            ("raise", "pair_top flop dry vs4 value", 12525),
        )

    def test_ak_top_pair_bets_the_four_way_turn_with_a_read_pot(self):
        ctx = {"eff": 44350, "eff_low": 44350, "bb": 500, "hero_stack_low": 130500}
        action, why, amount = decide(
            ["Ah", "Kd"], ["Td", "Ks", "4c", "8s"], 22450, 500, 4, ctx, False
        )
        self.assertEqual((action, amount), ("raise", 11225))
        self.assertTrue(why.startswith("pair_top turn wet vs4"), why)
        self.assertTrue(why.endswith(" value"), why)

    def test_tt_btn_overpair_bets_a_wet_four_way_flop(self):
        ctx = {"eff": None, "eff_low": 115956, "bb": 500}
        self.assertEqual(
            decide(["Ts", "Tc"], ["7h", "5d", "4c"], 11150, 500, 4, ctx, False),
            ("raise", "pair_top flop wet vs4 value", 5575),
        )

    def test_ak_top_pair_bets_a_dry_four_way_flop(self):
        ctx = {"eff": 45350, "eff_low": 45350, "bb": 500}
        self.assertEqual(
            decide(["Ah", "Kd"], ["Td", "Ks", "4c"], 17450, 500, 4, ctx),
            ("raise", "pair_top flop dry vs4 value", 8725),
        )


class TestMultiwayStrongPairLimits(unittest.TestCase):
    def test_five_opponents_bet_like_four(self):
        ctx = {"eff": None, "eff_low": 55101, "bb": 1000}
        self.assertEqual(
            decide(["Ah", "Ad"], ["9c", "Ks", "2s"], 25050, 1000, 5, ctx),
            ("raise", "pair_top flop dry vs5 value", 12525),
        )

    def test_size_matches_the_three_way_rule_at_every_depth(self):
        for hole, board in (
            (["Ah", "Ad"], ["9c", "Ks", "2s"]),
            (["Ah", "Kd"], ["Td", "Ks", "4c"]),
        ):
            for ctx in (
                {"eff": None, "eff_low": 55101, "bb": 1000},
                {"eff": 30000, "eff_low": 30000, "bb": 1000},
                {"eff": 9000, "eff_low": 9000, "bb": 1000},
                {"eff": None, "eff_low": 4000, "bb": 1000},
                {"eff": None, "eff_low": None, "bb": 1000},
                {
                    "eff": 6000,
                    "eff_low": 6000,
                    "bb": 1000,
                    "live_opponents": {"TR": None},
                },
            ):
                with self.subTest(hole=hole, ctx=ctx):
                    three = decide(hole, board, 25050, 1000, 3, ctx)
                    four = decide(hole, board, 25050, 1000, 4, ctx)
                    self.assertEqual(
                        (four[0], four[1].replace("vs4", "vs3"), four[2]), three
                    )

    def test_weaker_pairs_and_the_river_still_check_four_way(self):
        ctx = {"eff": None, "eff_low": 55101, "bb": 1000}
        for hole, board in (
            (["Kd", "Tc"], ["2s", "Qd", "Kh"]),
            (["Kh", "Jc"], ["Ks", "7d", "2c"]),
            (["Ah", "Kc"], ["Kh", "Qh", "Jd"]),
            (["Ah", "Kc"], ["Kh", "Th", "9h"]),
            (["Ah", "Ad"], ["9c", "Ks", "2s", "2d", "5h"]),
            (["Ah", "Kd"], ["Td", "Ks", "4c", "3h", "8s"]),
            (["Kh", "Jd"], ["9c", "Th", "Js", "9d"]),
            (["Ah", "Kd"], ["Kc", "Qs", "Jd", "Qh"]),
        ):
            with self.subTest(hole=hole, board=board):
                self.assertEqual(decide(hole, board, 25050, 1000, 4, ctx)[0], "check")

    def test_two_own_pairs_on_a_paired_board_keep_the_old_check(self):
        for hole, board, pot, bb, ctx in (
            (
                ["Ah", "Kd"],
                ["As", "Kc", "7d", "7h"],
                25000,
                1000,
                {"eff": 20000, "eff_low": 20000, "bb": 1000},
            ),
            (
                ["Td", "9s"],
                ["2d", "2s", "Tc", "9h"],
                2495,
                500,
                {"eff": None, "eff_low": 40000, "bb": 500},
            ),
        ):
            with self.subTest(hole=hole, board=board):
                self.assertEqual(decide(hole, board, pot, bb, 4, ctx)[0], "check")


if __name__ == "__main__":
    unittest.main()
