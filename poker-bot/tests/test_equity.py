"""Pure equity tests; no screen, files, or phone interaction."""

import math
import random
import time
import unittest
from itertools import combinations
from unittest.mock import patch

from pokerbot.poker import equity, strategy


def fixed(*cards):
    return [(tuple(cards), 1.0)]


class RankTests(unittest.TestCase):
    def assert_rank_matches(self, cards):
        expected = strategy.best(cards)
        self.assertEqual(equity.rank(cards), (expected[0], tuple(expected[1])))

    def test_all_categories_and_seven_card_edge_cases(self):
        cases = [
            "Ah Kd 9s 7c 3h",
            "Ah Ad Ks Qc 2d",
            "Ah Ad Ks Kc Qd",
            "Ah Ad As Kc Qd",
            "Ah 2d 3s 4c 5d",
            "Ah Jh 9h 7h 2h",
            "Ah Ad As Kc Kd",
            "Ah Ad As Ac Kd",
            "9h Th Jh Qh Kh",
            "Ah Ad As Kh Kd Ks 2h",  # Two trips make the highest full house.
            "Ah Ad Kh Kd Qh Qd Js",  # Third pair supplies the kicker.
            "Ah Qh Jh 9h 7h 3h 2h",  # The best five flush kickers.
            "Ah 2h 3h 4h 5h 6c Kd",
            "Ah Ad As Ac Kh Kd Ks",
            "Ah 2d 3s 4c 5d 6h 7h",
        ]
        for text in cases:
            with self.subTest(cards=text):
                self.assert_rank_matches(text.split())

    def test_deterministic_random_five_six_seven_card_parity(self):
        rng = random.Random(4171)
        for size in (5, 6, 7):
            for _ in range(350):
                cards = rng.sample(strategy.DECK, size)
                self.assert_rank_matches(cards)

    def test_rank_rejects_invalid_cards(self):
        for cards in (["Ah"] * 5, ["Ah", "Kd"], ["Ah", "Kd", "Qs", "Jc", None]):
            with self.subTest(cards=cards), self.assertRaises(ValueError):
                equity.rank(cards)


class EquityTests(unittest.TestCase):
    hole = ["As", "Ad"]
    board = ["Ac", "7d", "2s", "8h", "9c"]

    def estimate(self, ranges=None, pots=None, **kwargs):
        if ranges is None:
            ranges = {"A": fixed("Kh", "Kd")}
        if pots is None:
            pots = [{"amount": 200, "eligible": ["ME", "A"]}]
        return equity.estimate(
            self.hole, self.board, ranges, pots, time_budget=5, **kwargs
        )

    def test_river_known_sole_victory(self):
        result = self.estimate(call_cost=50)
        self.assertTrue(result["known"], result)
        self.assertEqual(result["method"], "exact")
        self.assertEqual(result["samples"], 1)
        self.assertEqual(result["reasons"], [])
        self.assertEqual(result["expected_return"], 200)
        self.assertEqual(result["eligible_pot_after_call"], 200)
        self.assertEqual(result["equity"], 1)
        self.assertEqual(result["call_cost"], 50)
        self.assertEqual(result["call_ev"], 150)
        self.assertEqual(result["stderr_return"], 0)
        self.assertEqual(result["per_pot"][0]["win"], 1)
        self.assertEqual(result["per_pot"][0]["tie"], 0)

    def test_river_known_loss(self):
        result = self.estimate({"A": fixed("Ts", "Jh")}, call_cost=50)
        self.assertTrue(result["known"])
        self.assertEqual(result["equity"], 0)
        self.assertEqual(result["call_ev"], -50)

    def test_two_three_five_way_board_ties(self):
        board = ["Ah", "Kd", "Qc", "Js", "Th"]
        holes = [("2h", "3h"), ("4h", "5h"), ("6h", "7h"), ("8h", "9h")]
        for players in (2, 3, 5):
            ranges = {
                str(i): fixed(*cards) for i, cards in enumerate(holes[: players - 1])
            }
            pot = {"amount": 300, "eligible": ["ME"] + list(ranges)}
            with self.subTest(players=players):
                result = equity.estimate(
                    ["2s", "3s"],
                    board,
                    ranges,
                    [pot],
                    min_samples=32,
                    max_samples=32,
                    time_budget=5,
                )
                self.assertTrue(result["known"], result)
                self.assertEqual(result["per_pot"][0]["win"], 0)
                self.assertEqual(result["per_pot"][0]["tie"], 1)
                self.assertAlmostEqual(result["equity"], 1 / players)
                self.assertAlmostEqual(result["expected_return"], 300 / players)
                self.assertEqual(result["stderr_return"], 0)

    def test_exact_river_weighting_and_duplicate_combo_merge(self):
        ranges = {"A": [(("Kh", "Kd"), 1), (("Kd", "Kh"), 2), (("Ts", "Jh"), 1)]}
        result = self.estimate(ranges)
        self.assertTrue(result["known"])
        self.assertEqual(result["samples"], 2)
        self.assertAlmostEqual(result["equity"], 0.75)
        self.assertAlmostEqual(result["expected_return"], 150)

    def test_blockers_and_zero_weights_are_removed(self):
        result = self.estimate(
            {
                "A": [
                    (("As", "Kh"), 1000),
                    (("Ac", "Kd"), 1000),
                    (("Ts", "Jh"), 0),
                    (("Kh", "Kd"), 1),
                ]
            }
        )
        self.assertTrue(result["known"])
        self.assertEqual(result["samples"], 1)
        self.assertEqual(result["equity"], 1)

    def test_extreme_finite_weights_remain_finite(self):
        result = self.estimate(
            {"A": [(("Kh", "Kd"), 1e308), (("Kd", "Kh"), 1e308), (("Ts", "Jh"), 1e308)]}
        )
        self.assertTrue(result["known"])
        self.assertAlmostEqual(result["equity"], 2 / 3)

    def test_side_pots_have_different_winners_and_ignore_foreign_pot(self):
        ranges = {"A": fixed("Ts", "Jh"), "B": fixed("Kh", "Kd")}
        pots = [
            {"amount": 300, "eligible": ["ME", "A", "B"]},
            {"amount": 200, "eligible": ["ME", "B"]},
            {"amount": 1000, "eligible": ["A", "B"]},
        ]
        result = self.estimate(
            ranges, pots, call_cost=50, min_samples=64, max_samples=64
        )
        self.assertTrue(result["known"], result)
        self.assertEqual(len(result["per_pot"]), 2)
        self.assertEqual([p["equity"] for p in result["per_pot"]], [0, 1])
        self.assertEqual(result["expected_return"], 200)
        self.assertEqual(result["eligible_pot_after_call"], 500)
        self.assertEqual(result["equity"], 0.4)
        self.assertEqual(result["call_ev"], 150)

    def test_hero_only_eligible_pot_awards_all_folded_contributions(self):
        for board in (self.board[:3], self.board[:4], self.board):
            with self.subTest(board=board):
                result = equity.estimate(
                    self.hole,
                    board,
                    {},
                    [{"amount": 300, "eligible": ["H"]}],
                    hero="H",
                    min_samples=32,
                    max_samples=32,
                    time_budget=5,
                )
                self.assertTrue(result["known"], result)
                self.assertEqual(result["expected_return"], 300)
                self.assertEqual(result["per_pot"][0]["win"], 1)
                self.assertEqual(result["per_pot"][0]["tie"], 0)
                self.assertEqual(result["stderr_return"], 0)

    def test_stderr_remains_finite_when_valid_chip_amounts_are_large(self):
        ranges = {"A": [(("Ts", "Jh"), 1), (("Kh", "Kd"), 1)], "B": fixed("3h", "4h")}
        small = self.estimate(ranges, seed=93, min_samples=256, max_samples=256)
        large = self.estimate(
            ranges,
            [{"amount": 10**200, "eligible": ["ME", "A"]}],
            seed=93,
            min_samples=256,
            max_samples=256,
        )
        self.assertTrue(large["known"], large)
        self.assertTrue(math.isfinite(large["stderr_return"]))
        self.assertGreater(large["stderr_return"], 0)
        self.assertAlmostEqual(
            large["stderr_return"] / small["stderr_return"] / 5e197, 1
        )

    def test_common_runout_and_correlated_total_payout_stderr(self):
        board = ["Ah", "Kd", "Qc", "Js"]
        pots = [
            {"amount": 100, "eligible": ["ME", "A", "B"]},
            {"amount": 100, "eligible": ["ME", "A", "B"]},
        ]
        ranges = {"A": fixed("Th", "3d"), "B": fixed("9s", "9d")}
        settings = dict(seed=721, min_samples=1024, max_samples=1024, time_budget=5)
        result = equity.estimate(["As", "Ad"], board, ranges, pots, **settings)
        single = equity.estimate(["As", "Ad"], board, ranges, pots[:1], **settings)
        self.assertTrue(result["known"], result)
        self.assertGreater(result["stderr_return"], 0)
        self.assertEqual(result["per_pot"][0]["equity"], result["per_pot"][1]["equity"])
        self.assertAlmostEqual(result["stderr_return"], 2 * single["stderr_return"])
        self.assertAlmostEqual(result["expected_return"], 2 * single["expected_return"])

    def test_uniform_turn_and_flop_runouts_match_exhaustive_oracle(self):
        hole, opponent = ["As", "Ad"], ["Th", "3d"]
        for board in (["Ah", "Kd", "Qc"], ["Ah", "Kd", "Qc", "Js"]):
            with self.subTest(board=board):
                blocked = set(hole + opponent + board)
                remaining = [card for card in strategy.DECK if card not in blocked]
                total, count = 0.0, 0
                for runout in combinations(remaining, 5 - len(board)):
                    ours = strategy.best(hole + board + list(runout))
                    theirs = strategy.best(opponent + board + list(runout))
                    total += 1 if ours > theirs else 0.5 if ours == theirs else 0
                    count += 1
                result = equity.estimate(
                    hole,
                    board,
                    {"A": fixed(*opponent)},
                    [{"amount": 200, "eligible": ["ME", "A"]}],
                    seed=274,
                    min_samples=8192,
                    max_samples=8192,
                    time_budget=5,
                )
                self.assertTrue(result["known"], result)
                self.assertAlmostEqual(result["equity"], total / count, delta=0.018)

    def test_joint_rejection_does_not_bias_opponent_distribution(self):
        # A's first combo conflicts with B 90% of the time. Valid tuples weight
        # (A1,B2):(A2,B1):(A2,B2) = 1:9:1, so hero wins 1/11, not 1/2.
        ranges = {
            "A": [(("Ts", "Jh"), 1), (("Kh", "Kd"), 1)],
            "B": [(("Ts", "6h"), 9), (("3h", "4h"), 1)],
        }
        result = self.estimate(
            ranges,
            [{"amount": 200, "eligible": ["ME", "A", "B"]}],
            seed=109,
            min_samples=16000,
            max_samples=16000,
        )
        self.assertTrue(result["known"], result)
        self.assertAlmostEqual(result["equity"], 1 / 11, delta=0.012)

    def test_reproducible_samples_with_fixed_seed(self):
        ranges = {"A": [(("Ts", "Jh"), 1), (("Kh", "Kd"), 1)], "B": fixed("3h", "4h")}
        first = self.estimate(ranges, seed=918, max_samples=128, min_samples=128)
        second = self.estimate(ranges, seed=918, max_samples=128, min_samples=128)
        self.assertEqual(first, second)
        self.assertEqual(first["method"], "monte_carlo")
        self.assertEqual(first["samples"], 128)

    def test_impossible_joint_ranges_are_unknown(self):
        result = self.estimate({"A": fixed("Kh", "Kd"), "B": fixed("Kh", "Qd")})
        self.assertFalse(result["known"])
        self.assertIn("impossible_ranges", result["reasons"])
        self.assertIsNone(result["call_ev"])

    def test_large_joint_impossibility_is_bounded_by_time_budget(self):
        # Nine seats cannot all receive two cards from this eight-card subset.
        cards = ["Kh", "Kd", "Ks", "Kc", "Qh", "Qd", "Qs", "Qc"]
        combos = [(pair, 1) for pair in combinations(cards, 2)]
        ranges = {str(i): combos for i in range(9)}
        pot = {"amount": 200, "eligible": ["ME"] + list(ranges)}
        start = time.monotonic()
        result = equity.estimate(self.hole, self.board, ranges, [pot], time_budget=0.01)
        self.assertFalse(result["known"])
        self.assertLess(time.monotonic() - start, 0.2)

    def test_missing_range_and_blocked_entire_range_are_unknown(self):
        for ranges in ({}, {"A": fixed("As", "Kh")}, {"A": []}):
            with self.subTest(ranges=ranges):
                result = self.estimate(ranges)
                self.assertFalse(result["known"])
                self.assertIsNone(result["equity"])

    def test_invalid_weights_are_unknown(self):
        for weight in (None, -1, math.nan, math.inf, -math.inf, "1", True):
            with self.subTest(weight=weight):
                result = self.estimate({"A": [(("Kh", "Kd"), weight)]})
                self.assertFalse(result["known"])
                self.assertIn("invalid_weight", result["reasons"])

    def test_invalid_data_is_unknown(self):
        cases = [
            (
                None,
                self.board,
                {"A": fixed("Kh", "Kd")},
                [{"amount": 200, "eligible": ["ME", "A"]}],
            ),
            (
                ["As", "As"],
                self.board,
                {"A": fixed("Kh", "Kd")},
                [{"amount": 200, "eligible": ["ME", "A"]}],
            ),
            (
                self.hole,
                self.board[:2],
                {"A": fixed("Kh", "Kd")},
                [{"amount": 200, "eligible": ["ME", "A"]}],
            ),
            (
                self.hole,
                self.board,
                {"A": fixed("Kh", "Kh")},
                [{"amount": 200, "eligible": ["ME", "A"]}],
            ),
            (
                self.hole,
                self.board,
                {"A": fixed("Kh", "XX")},
                [{"amount": 200, "eligible": ["ME", "A"]}],
            ),
            (self.hole, self.board, None, [{"amount": 200, "eligible": ["ME", "A"]}]),
            (
                self.hole,
                self.board,
                {"A": fixed("Kh", "Kd")},
                [{"amount": -1, "eligible": ["ME", "A"]}],
            ),
            (
                self.hole,
                self.board,
                {"A": fixed("Kh", "Kd")},
                [{"amount": 2.5, "eligible": ["ME", "A"]}],
            ),
            (
                self.hole,
                self.board,
                {"A": fixed("Kh", "Kd")},
                [{"amount": 200, "eligible": ["ME", "ME", "A"]}],
            ),
            (self.hole, self.board, {"A": fixed("Kh", "Kd")}, []),
        ]
        for args in cases:
            with self.subTest(args=args):
                result = equity.estimate(*args)
                self.assertFalse(result["known"], result)
                self.assertTrue(result["reasons"])

    def test_bad_sampling_or_cost_parameters_are_unknown(self):
        for params in (
            {"call_cost": -1},
            {"call_cost": None},
            {"call_cost": math.nan},
            {"max_samples": 0},
            {"min_samples": 0},
            {"max_samples": 10, "min_samples": 20},
        ):
            with self.subTest(params=params):
                self.assertFalse(self.estimate(**params)["known"])

    def test_zero_budget_and_timed_out_precomputation_are_unknown(self):
        args = (
            self.hole,
            self.board,
            {"A": fixed("Kh", "Kd")},
            [{"amount": 200, "eligible": ["ME", "A"]}],
        )
        result = equity.estimate(*args, time_budget=0)
        self.assertFalse(result["known"])
        self.assertIsNone(result["expected_return"])
        with patch("pokerbot.poker.equity.monotonic", side_effect=[0, 1, 1, 1]):
            result = equity.estimate(*args, time_budget=0.1)
        self.assertFalse(result["known"])
        self.assertIn("time_budget", result["reasons"])

    def test_incomplete_exact_is_never_reported_as_exact_or_known(self):
        ranges = {"A": [(("Kh", "Kd"), 1), (("Ts", "Jh"), 1)]}
        elapsed = [0]
        original = equity._outcome

        def outcome(*args):
            values = original(*args)
            elapsed[0] += 1
            return values

        with (
            patch("pokerbot.poker.equity.monotonic", side_effect=lambda: elapsed[0]),
            patch("pokerbot.poker.equity._outcome", side_effect=outcome),
        ):
            result = equity.estimate(
                self.hole,
                self.board,
                ranges,
                [{"amount": 200, "eligible": ["ME", "A"]}],
                time_budget=1.5,
            )
        self.assertFalse(result["known"])
        self.assertEqual(result["samples"], 1)
        self.assertNotEqual(result["method"], "exact")
        self.assertIsNone(result["equity"])

    def test_no_partial_numeric_result_below_minimum_samples(self):
        ranges = {"A": [(("Ts", "Jh"), 1), (("Kh", "Kd"), 1)], "B": fixed("3h", "4h")}
        result = equity.estimate(
            self.hole,
            self.board,
            ranges,
            [{"amount": 200, "eligible": ["ME", "A", "B"]}],
            max_samples=10000000,
            min_samples=10000000,
            time_budget=0.005,
        )
        self.assertFalse(result["known"])
        self.assertIsNone(result["call_ev"])
        self.assertIsNone(result["stderr_return"])


if __name__ == "__main__":
    unittest.main()
