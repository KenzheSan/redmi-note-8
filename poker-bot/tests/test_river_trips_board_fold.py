"""Agreed 2026-12-19: a full house made off board trips folds to a big river bet."""

import unittest

from pokerbot.poker import facing_bet, strategy

LOST_HOLE, LOST_BOARD = "5d 5c", "Js Jh Jd Ac 5h"


def decide(hole, board, call, pot, opponents=1, **ctx):
    return strategy.decide(
        hole.split(),
        board.split(),
        call,
        pot,
        2000,
        "BB",
        5,
        False,
        opponents,
        dict({"eff_low": 295500}, **ctx),
    )


class RiverTripsBoardFoldTest(unittest.TestCase):
    def test_real_lost_river_call_now_folds(self):
        action, why, _ = decide(LOST_HOLE, LOST_BOARD, 146000, 318500)
        self.assertEqual(action, "fold")
        self.assertIn(facing_bet.RIVER_TRIPS_BOARD_FOLD, why)
        self.assertIn("beaten21.4%", why)

    def test_maniac_and_station_keep_their_lines(self):
        self.assertEqual(
            decide(LOST_HOLE, LOST_BOARD, 146000, 318500, villain="station")[0], "call"
        )
        self.assertEqual(
            decide(LOST_HOLE, LOST_BOARD, 146000, 318500, villain="maniac")[0], "raise"
        )

    def test_price_boundary_is_half_the_pot_before_the_bet(self):
        self.assertEqual(decide(LOST_HOLE, LOST_BOARD, 10000, 30000)[0], "fold")
        action, why, _ = decide(LOST_HOLE, LOST_BOARD, 9900, 29900)
        self.assertEqual(action, "call")
        self.assertIn("river low full house", why)

    def test_strong_full_houses_and_quads_unchanged(self):
        for hole, board in (
            ("Ah Kd", "7c 7s 7d Kh Ac"),
            ("Qd 9d", "2d Jc Js Jd Qs"),
            ("Jc 2c", LOST_BOARD),
        ):
            with self.subTest(hole=hole):
                self.assertNotIn(
                    facing_bet.RIVER_TRIPS_BOARD_FOLD,
                    decide(hole, board, 146000, 318500)[1],
                )

    def test_raise_of_our_bet_and_committed_stack_keep_call(self):
        delivered = decide(
            LOST_HOLE, LOST_BOARD, 146000, 318500, bet_delivered_this_street=True
        )
        self.assertNotIn(facing_bet.RIVER_TRIPS_BOARD_FOLD, delivered[1])
        committed = decide(LOST_HOLE, LOST_BOARD, 146000, 318500, eff=150000)
        self.assertEqual(committed[0], "call")

    def test_paired_board_without_trips_unchanged(self):
        action, why, _ = decide("5d 5c", "Js Jh 9d Ac 5h", 146000, 318500)
        self.assertNotIn(facing_bet.RIVER_TRIPS_BOARD_FOLD, why)

    def test_turn_unchanged(self):
        action, why, _ = decide(LOST_HOLE, "Js Jh Jd Ac", 54300, 117500)
        self.assertNotEqual(action, "fold")
        self.assertNotIn(facing_bet.RIVER_TRIPS_BOARD_FOLD, why)


if __name__ == "__main__":
    unittest.main()
