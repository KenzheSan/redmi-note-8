"""Relative hand value is measured against who continues, not the absolute category."""

import unittest
from itertools import combinations

from pokerbot.poker import hand_value, strategy


def flat(hole, board):
    known = set(hole + board)
    deck = [c for c in strategy.DECK if c not in known]
    return [(pair, 1.0) for pair in combinations(deck, 2)]


class TestSeatMetrics(unittest.TestCase):
    hole = ["Ah", "Kd"]
    board = ["As", "7c", "2d", "9h", "4s"]

    def test_river_shares_are_weighted_among_continuing_hands_only(self):
        # AA and the wheel beat us; AK ties; QQ (weight 2) is worse; JT missed and does not continue.
        entries = [
            (("Ac", "Ad"), 1.0),
            (("3c", "5c"), 1.0),
            (("Ac", "Kc"), 1.0),
            (("Qc", "Qd"), 2.0),
            (("Jc", "Tc"), 1.0),
        ]
        result = hand_value.evaluate(self.hole, self.board, {"TL": entries})
        seat = result["seats"]["TL"]
        self.assertAlmostEqual(seat["continue"], 5 / 6)
        self.assertAlmostEqual(seat["better"], 2 / 5)
        self.assertAlmostEqual(seat["worse"], 2 / 5)
        self.assertAlmostEqual(seat["tie"], 1 / 5)
        self.assertAlmostEqual(seat["hs"], 0.5)
        self.assertAlmostEqual(seat["ehs"], 0.5)
        self.assertIsNone(seat["npot"])
        self.assertIsNone(seat["ppot"])

    def test_zero_weight_hands_are_ignored(self):
        entries = [(("Qc", "Qd"), 1.0), (("Ac", "Ad"), 0.0)]
        seat = hand_value.evaluate(self.hole, self.board, {"TL": entries})["seats"]
        self.assertEqual(seat["TL"]["better"], 0)

    def test_negative_potential_counts_the_cards_that_put_us_behind(self):
        # AA over KQ on K-7-2: the two kings left and three queens of 45 unseen cards overtake us.
        result = hand_value.evaluate(
            ["As", "Ad"], ["Kh", "7c", "2d"], {"TL": [(("Kc", "Qc"), 1.0)]}
        )
        seat = result["seats"]["TL"]
        self.assertEqual(seat["hs"], 1)
        self.assertAlmostEqual(seat["npot"], 5 / 45)
        self.assertEqual(seat["ppot"], 0)
        self.assertAlmostEqual(seat["ehs"], 40 / 45)

    def test_positive_potential_is_the_mirror_for_a_hand_behind(self):
        result = hand_value.evaluate(
            ["Kc", "Qc"], ["Kh", "7c", "2d"], {"TL": [(("As", "Ad"), 1.0)]}
        )
        seat = result["seats"]["TL"]
        self.assertEqual(seat["hs"], 0)
        self.assertAlmostEqual(seat["ppot"], 5 / 45)
        self.assertEqual(seat["npot"], 0)
        self.assertAlmostEqual(seat["ehs"], 5 / 45)

    def test_tied_hand_counts_half_in_negative_potential(self):
        # AK ties AK on A-7-2-9 until one of 9 clubs of 44 unseen cards gives the opponent a flush.
        result = hand_value.evaluate(
            ["Ah", "Kd"], ["As", "7c", "2c", "9h"], {"TL": [(("Ac", "Kc"), 1.0)]}
        )
        seat = result["seats"]["TL"]
        self.assertEqual(seat["tie"], 1)
        self.assertEqual(seat["ppot"], 0)
        self.assertAlmostEqual(seat["npot"], 9 / 44)
        self.assertAlmostEqual(seat["ehs"], 0.5 - 0.5 * 9 / 44)

    def test_next_card_held_by_the_opponent_is_not_counted(self):
        # KcKd over Q-7-2 falls to AA until Kh or Ks lands: 2 of 45 cards, since Kc and Kd
        # cannot be dealt (counting them would give 4 of 47).
        result = hand_value.evaluate(
            ["As", "Ad"], ["Qh", "7c", "2d"], {"TL": [(("Kc", "Kd"), 1.0)]}
        )
        seat = result["seats"]["TL"]
        self.assertAlmostEqual(seat["npot"], 2 / 45)


class TestMultiway(unittest.TestCase):
    def test_every_opponent_lowers_the_combined_strength(self):
        entries = [(("Kc", "Qc"), 1.0)]
        result = hand_value.evaluate(
            ["As", "Ad"], ["Kh", "7c", "2d"], {"TL": entries, "TR": entries}
        )
        self.assertAlmostEqual(result["ehs"], (40 / 45) ** 2)
        self.assertEqual(result["hs"], 1)
        self.assertEqual(result["opponents"], 2)

    def test_highest_better_share_and_negative_potential_are_reported(self):
        board = ["As", "7c", "2d", "9h", "4s"]
        result = hand_value.evaluate(
            ["Ah", "Kd"],
            board,
            {"TL": [(("Ac", "Ad"), 1.0)], "TR": [(("Qc", "Qd"), 1.0)]},
        )
        self.assertEqual(result["better"], 1)
        self.assertEqual(result["hs"], 0)


class TestBuckets(unittest.TestCase):
    """Real shapes from the discussion and the journal, against flat diagnostic ranges."""

    def bucket(self, hole, board, seats=("TL",)):
        ranges = {seat: flat(hole, board) for seat in seats}
        return hand_value.evaluate(hole, board, ranges)["bucket"]

    def test_set_on_a_dry_flop_is_near_nuts(self):
        self.assertEqual(self.bucket(["7h", "7d"], ["Kc", "7s", "2d"]), "near_nuts")

    def test_trips_with_a_weak_kicker_are_only_robust(self):
        self.assertEqual(self.bucket(["6c", "5s"], ["6h", "Qh", "6s"]), "robust")

    def test_two_pair_where_any_three_makes_a_straight_is_vulnerable(self):
        # cfbb375f8d8d:23: 5s4h on 4d 6s 2s 5h bet 3/4 pot as "strong".
        self.assertEqual(
            self.bucket(["5s", "4h"], ["4d", "6s", "2s", "5h"]), "vulnerable"
        )

    def test_same_two_pair_into_two_opponents_is_only_a_bluff_catcher(self):
        self.assertEqual(
            self.bucket(["5s", "4h"], ["4d", "6s", "2s", "5h"], ("TL", "TR")),
            "bluff_catcher",
        )

    def test_river_boat_behind_most_continuing_hands_is_a_bluff_catcher(self):
        # c5b701cc5d44:126: 6h6c on Qc 5d Ac Ah Ad bet 3/4 pot and met QsJd.
        self.assertEqual(
            self.bucket(["6h", "6c"], ["Qc", "5d", "Ac", "Ah", "Ad"]), "bluff_catcher"
        )


class TestBoardPlayingHands(unittest.TestCase):
    def test_equal_flushes_split_our_strength_in_half(self):
        # A-high beats our Q-high flush, J-high loses to it.
        result = hand_value.evaluate(
            ["Qh", "2c"],
            ["3h", "5h", "7h", "8h", "9h"],
            {"TL": [(("Ah", "Tc"), 1.0), (("Jh", "3c"), 1.0)]},
        )
        self.assertAlmostEqual(result["hs"], 0.5)
        self.assertEqual(result["bucket"], "vulnerable")

    def test_kicker_hands_do_not_flatter_a_full_house(self):
        # Only KKK88 continues among these three, and it beats our 888KK.
        result = hand_value.evaluate(
            ["8h", "Qc"],
            ["Kh", "Kd", "8c", "8d", "2s"],
            {"TL": [(("3c", "3d"), 1.0), (("2h", "Js"), 1.0), (("Kc", "4h"), 1.0)]},
        )
        self.assertAlmostEqual(result["seats"]["TL"]["continue"], 1 / 3)
        self.assertEqual(result["hs"], 0)
        self.assertEqual(result["bucket"], "bluff_catcher")


class TestWhoContinues(unittest.TestCase):
    def shares(self, cards, board):
        seat = hand_value.evaluate(["4s", "3s"], board, {"TL": [(cards, 1.0)]})
        return seat["seats"]["TL"]["continue"]

    def test_gutshot_does_not_pay(self):
        # T-9 on Q-8 needs a jack and nothing else.
        self.assertEqual(self.shares(("Tc", "9c"), ["2d", "Qh", "8s", "5h"]), 0)

    def test_open_ended_draw_pays(self):
        # T-9 on J-8 completes with a seven or a queen.
        self.assertEqual(self.shares(("Tc", "9c"), ["2d", "Js", "8h", "3c"]), 1)

    def test_better_kicker_to_board_trips_does_not_pay(self):
        board = ["Qc", "5d", "Ac", "Ah", "Ad"]
        self.assertEqual(self.shares(("Ks", "Js"), board), 0)

    def test_hand_played_from_the_board_does_not_pay(self):
        board = ["Th", "Jh", "Qh", "Kh", "9h"]
        self.assertEqual(self.shares(("2c", "3d"), board), 0)

    def test_river_flush_above_a_board_flush_pays(self):
        board = ["3h", "5h", "7h", "8h", "9h"]
        self.assertEqual(self.shares(("Ah", "Tc"), board), 1)

    def test_flush_below_the_board_flush_does_not_pay(self):
        board = ["3h", "5h", "7h", "8h", "9h"]
        self.assertEqual(self.shares(("2h", "4c"), board), 0)

    def test_river_straight_above_a_board_straight_pays(self):
        board = ["5c", "6d", "7h", "8s", "9c"]
        self.assertEqual(self.shares(("Td", "2h"), board), 1)

    def test_river_boat_above_a_board_boat_pays(self):
        board = ["Kh", "Kd", "Ks", "8c", "8d"]
        self.assertEqual(self.shares(("Ac", "Ad"), board), 1)

    def test_better_kicker_to_board_quads_does_not_pay(self):
        board = ["Qc", "Qd", "Qh", "Qs", "5d"]
        self.assertEqual(self.shares(("Ac", "4d"), board), 0)

    def test_pocket_pair_below_board_two_pair_does_not_pay(self):
        board = ["Kh", "Kd", "8c", "8d", "2s"]
        self.assertEqual(self.shares(("3c", "3d"), board), 0)

    def test_pair_with_the_board_outside_the_best_five_does_not_pay(self):
        board = ["Kh", "Kd", "8c", "8d", "2s"]
        self.assertEqual(self.shares(("2h", "Js"), board), 0)

    def test_pair_below_two_pair_on_the_turn_does_not_pay(self):
        self.assertEqual(self.shares(("3c", "3d"), ["Kh", "Kd", "8c", "8d"]), 0)

    def test_pocket_pair_replacing_a_board_pair_pays(self):
        board = ["Kh", "Kd", "8c", "8d", "2s"]
        self.assertEqual(self.shares(("Qc", "Qd"), board), 1)

    def test_low_pocket_pair_on_an_unpaired_board_pays(self):
        self.assertEqual(self.shares(("3c", "3d"), ["Kh", "9d", "8c", "6d", "2c"]), 1)

    def test_board_pair_does_not_make_an_unpaired_hand_pay(self):
        self.assertEqual(self.shares(("Ac", "4d"), ["Kh", "Kd", "8c"]), 0)

    def test_flush_draw_needs_a_hole_card(self):
        self.assertEqual(self.shares(("Tc", "9c"), ["2c", "Qc", "6h"]), 1)
        self.assertEqual(self.shares(("Td", "9s"), ["2c", "Qc", "6c", "7c"]), 0)


class TestFlushCompletingCard(unittest.TestCase):
    board = ["7c", "8c", "2d", "3c"]

    def seat(self, cards, board=None):
        result = hand_value.evaluate(
            ["Ts", "Td"], board or self.board, {"TL": [(cards, 1.0)]}
        )
        return result["seats"]["TL"]["continue"]

    def test_low_lone_card_of_the_suit_does_not_pay_on_three_suited_board(self):
        self.assertEqual(self.seat(("4c", "Ah")), 0)

    def test_ace_or_king_of_the_suit_keeps_the_draw_on_three_suited_board(self):
        self.assertEqual(self.seat(("Ac", "4h")), 1)
        self.assertEqual(self.seat(("Kc", "4h")), 1)

    def test_two_cards_of_the_suit_keep_the_draw_on_two_suited_board(self):
        self.assertEqual(self.seat(("4c", "5c"), ["7c", "8c", "2d"]), 1)

    def test_completing_card_is_worse_for_an_overpair_than_a_blank(self):
        hole = ["Ts", "Td"]
        club = ["7c", "8c", "2d", "3c"]
        heart = ["7c", "8c", "2d", "3h"]
        low = hand_value.evaluate(hole, club, {"TL": flat(hole, club)})["hs"]
        high = hand_value.evaluate(hole, heart, {"TL": flat(hole, heart)})["hs"]
        self.assertLess(low, high - 0.05)


class TestNextCards(unittest.TestCase):
    def test_every_unseen_card_is_rated_and_removed_from_the_range(self):
        hole, board = ["As", "Ad"], ["Kh", "7c", "2d"]
        # KcQc over A-A: the Kc on the turn would collide, so the combo cannot remain.
        rated = hand_value.next_cards(hole, board, {"TL": [(("Kc", "Qc"), 1.0)]})
        self.assertEqual(len(rated), 47)
        self.assertEqual(rated["Kc"]["bucket"], "unknown")
        self.assertEqual(rated["Ks"]["bucket"], "bluff_catcher")
        # Next cards are rated by HS alone: the 11% river NPot does not lower this blank.
        self.assertEqual(rated["3h"]["bucket"], "near_nuts")
        self.assertIsNone(rated["3h"]["npot"])

    def test_river_board_has_no_next_card(self):
        with self.assertRaises(ValueError):
            hand_value.next_cards(
                ["As", "Ad"],
                ["Kh", "7c", "2d", "3h", "9s"],
                {"TL": [(("Kc", "Qc"), 1.0)]},
            )


class TestUnknownInputs(unittest.TestCase):
    def test_range_without_continuing_hands_stays_unknown(self):
        result = hand_value.evaluate(
            ["Ah", "Kd"],
            ["As", "7c", "2d", "9h", "4s"],
            {"TL": [(("Jc", "Tc"), 1.0)]},
        )
        self.assertEqual(result["bucket"], "unknown")
        self.assertIsNone(result["hs"])
        self.assertEqual(result["seats"]["TL"]["continue"], 0)

    def test_invalid_inputs_are_rejected(self):
        board = ["Kh", "7c", "2d"]
        ranges = {"TL": [(("Qc", "Qd"), 1.0)]}
        for hole, cards, seats in (
            (["As", "As"], board, ranges),
            (["As", "Kh"], board, ranges),
            (["As", "Ad"], [], ranges),
            (["As", "Ad"], board, {}),
        ):
            with self.subTest(hole=hole, board=cards, seats=seats):
                with self.assertRaises(ValueError):
                    hand_value.evaluate(hole, cards, seats)


if __name__ == "__main__":
    unittest.main()
