"""A set or two pair bets half the pot on a river with three cards to a straight against loose players."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from pokerbot.poker import hand_eval
from pokerbot.poker import strategy as st

STATION = {
    "eff": None,
    "eff_low": 145501,
    "bb": 1000,
    "hero_stack_low": 173500,
    "villain": "station",
}


def decide(hole, board, pot, opponents=1, ctx=STATION):
    return st.decide(hole, board, 0, pot, 1000, "CO", 5, True, opponents, dict(ctx))


class TestStraightBoardBelowStraight(unittest.TestCase):
    def test_set_or_two_pair_on_three_to_a_straight(self):
        for hole, board in (
            (["Js", "Jh"], ["Jd", "Ts", "2c", "7h", "Ac"]),
            (["8h", "6h"], ["6d", "3h", "8c", "Th", "Qc"]),
            (["9h", "5c"], ["9s", "5d", "Jh", "2c", "6d"]),
        ):
            with self.subTest(hole=hole, board=board):
                self.assertTrue(hand_eval.straight_board_below_straight(hole, board))

    def test_own_straight_or_no_straight_window(self):
        for hole, board in (
            (["9d", "7s"], ["As", "5d", "6s", "8d", "Kh"]),
            (["Kd", "Qd"], ["Jd", "Ts", "2c", "7h", "Ac"]),
            (["Jd", "Jc"], ["Kd", "8s", "2c", "Jh", "3h"]),
        ):
            with self.subTest(hole=hole, board=board):
                self.assertFalse(hand_eval.straight_board_below_straight(hole, board))


class TestLiveHands20261212(unittest.TestCase):
    """Journal rivers where the bot bet 1.25 pot into a station with a set or two pair."""

    def test_jj_set_bets_half_pot_on_ace_ten_jack_river(self):
        self.assertEqual(
            decide(["Js", "Jh"], ["Jd", "Ts", "2c", "7h", "Ac"], 168500),
            ("raise", "strong river wet vs1 station value", 84250),
        )

    def test_two_pair_bets_half_pot_on_queen_ten_eight_river(self):
        self.assertEqual(
            decide(["8h", "6h"], ["6d", "3h", "8c", "Th", "Qc"], 40550),
            ("raise", "strong river wet vs1 station value", 20275),
        )


class TestStraightBoardSizingLimits(unittest.TestCase):
    """Review 12.12: the half-pot size keeps the minimum bet and the eff <= pot value All-in."""

    def test_tiny_pot_bets_at_least_one_big_blind(self):
        self.assertEqual(
            decide(["Js", "Jh"], ["Jd", "Ts", "2c", "7h", "Ac"], 1995),
            ("raise", "strong river wet vs1 station value", 1000),
        )

    def test_read_stack_equal_to_the_pot_keeps_the_value_allin(self):
        ctx = dict(STATION, eff=168500, eff_low=168500)
        self.assertEqual(
            decide(["Js", "Jh"], ["Jd", "Ts", "2c", "7h", "Ac"], 168500, ctx=ctx),
            ("allin", "strong river wet vs1 station value allin", 168500),
        )

    def test_read_stack_above_the_pot_bets_half(self):
        ctx = dict(STATION, eff=168501, eff_low=168501)
        self.assertEqual(
            decide(["Js", "Jh"], ["Jd", "Ts", "2c", "7h", "Ac"], 168500, ctx=ctx),
            ("raise", "strong river wet vs1 station value", 84250),
        )


class TestUnchangedRiverValue(unittest.TestCase):
    def test_set_without_a_straight_window_keeps_the_overbet(self):
        self.assertEqual(
            decide(["Jd", "Jc"], ["Kd", "8s", "2c", "Jh", "3h"], 40000),
            ("raise", "strong river wet vs1 station value", 50000),
        )

    def test_own_straight_keeps_the_overbet(self):
        self.assertEqual(
            decide(["9d", "7s"], ["As", "5d", "6s", "8d", "Kh"], 6255),
            ("raise", "strong river wet vs1 station value", 7818),
        )


if __name__ == "__main__":
    unittest.main()
