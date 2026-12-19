"""19.12 11:25 7c6d: a straight on a river that put trips on the board paid a station's all-in."""

import unittest

from pokerbot.poker import hand_eval, strategy

BOARD = ["8h", "5h", "5s", "9c", "5d"]
CTX = {
    "eff": None,
    "eff_low": 93001,
    "hero_stack_low": 146500,
    "bb": 1000,
    "villain": "station",
    "villain_allin": True,
    "shown_call": 95800,
    "hero_covers": True,
    "all_in_signal": True,
    "owed_low": 95750,
    "owed_high": 95899,
}


class TripsBoardTest(unittest.TestCase):
    def test_one_card_beats_a_straight_or_flush_on_a_trips_board(self):
        self.assertTrue(hand_eval.trips_board_beats_made(["7c", "6d"], BOARD))
        self.assertTrue(
            hand_eval.trips_board_beats_made(
                ["Ah", "2h"], ["8h", "5h", "5s", "Kh", "5d"]
            )
        )

    def test_full_house_and_quads_keep_their_strength(self):
        self.assertFalse(hand_eval.trips_board_beats_made(["9s", "9d"], BOARD))
        self.assertFalse(hand_eval.trips_board_beats_made(["5c", "2d"], BOARD))

    def test_two_pair_board_is_unchanged(self):
        self.assertFalse(
            hand_eval.trips_board_beats_made(
                ["As", "3s"], ["Ts", "Th", "8s", "4s", "8d"]
            )
        )

    def test_7c6d_folds_to_the_station_all_in(self):
        action, why, _ = strategy.decide(
            ["7c", "6d"], BOARD, 95800, 125500, 1000, "BB", 5, False, 1, CTX
        )
        self.assertEqual(action, "fold", why)
        self.assertIn("board beats strong", why)

    def test_station_gets_a_check_not_a_value_bet(self):
        ctx = {"eff": 200000, "bb": 1000, "villain": "station"}
        action, why, _ = strategy.decide(
            ["7c", "6d"], BOARD, 0, 40000, 1000, "BB", 5, False, 1, ctx
        )
        self.assertEqual(action, "check", why)

    def test_maniac_keeps_the_value_bet_and_pays_a_raise(self):
        ctx = {"eff": 200000, "bb": 1000, "villain": "maniac"}
        action, why, size = strategy.decide(
            ["7c", "6d"], BOARD, 0, 40000, 1000, "BB", 5, False, 1, ctx
        )
        self.assertEqual((action, size), ("raise", 30000), why)
        raised = dict(ctx, bet_delivered_this_street=True)
        action, why, _ = strategy.decide(
            ["7c", "6d"], BOARD, 10000, 70000, 1000, "BB", 5, False, 1, raised
        )
        self.assertEqual(action, "call", why)


if __name__ == "__main__":
    unittest.main()
