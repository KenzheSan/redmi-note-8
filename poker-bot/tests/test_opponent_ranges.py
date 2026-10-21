"""Opponent ranges are explicit soft assumptions, never fabricated action sequences."""

import unittest

from pokerbot.poker import opponent_ranges as model


def action(seat, kind, street="preflop", to=30, certainty="inferred"):
    return {
        "type": "action",
        "seat": seat,
        "action": kind,
        "street": street,
        "to": to,
        "certainty": certainty,
    }


def weight(result, seat, cards):
    target = frozenset(cards)
    return next(w for combo, w in result["ranges"][seat] if frozenset(combo) == target)


class TestOpponentRanges(unittest.TestCase):
    hole = ["As", "Kd"]

    def test_no_actions_is_uniform_and_blockers_are_removed(self):
        r = model.build(self.hole, ["Qc", "8d", "2h"], ["A", "B"], [])
        self.assertEqual(len(r["ranges"]["A"]), 1081)
        self.assertTrue(all(w == 1 for _, w in r["ranges"]["A"]))
        self.assertFalse(
            any(
                set(combo) & set(self.hole + ["Qc", "8d", "2h"])
                for combo, _ in r["ranges"]["B"]
            )
        )
        self.assertEqual(r["assumptions"]["A"]["profile"], "unknown")

    def test_raise_uses_position_with_soft_profile_tail(self):
        for profile, tail in ((None, 0.25), ("station", 0.5), ("nit", 0.05)):
            r = model.build(
                self.hole,
                [],
                ["A"],
                [action("A", "raise")],
                profiles={"A": profile},
                positions={"A": "BTN"},
            )
            self.assertEqual(weight(r, "A", ["Ah", "Qh"]), 1)
            self.assertEqual(weight(r, "A", ["7h", "2d"]), tail)
            self.assertEqual(r["assumptions"]["A"]["position"], "BTN")

    def test_nine_seat_open_uses_existing_early_position_chart(self):
        r = model.build(
            self.hole,
            [],
            ["A"],
            [action("A", "raise")],
            positions={"A": "EP"},
            table_size=9,
        )
        self.assertEqual(weight(r, "A", ["2h", "2d"]), 0.25)
        self.assertEqual(weight(r, "A", ["Ah", "8h"]), 1)

    def test_second_confirmed_raise_uses_premium_group(self):
        r = model.build(
            self.hole,
            [],
            ["A"],
            [action("B", "raise", to=30), action("A", "raise", to=90)],
        )
        self.assertEqual(weight(r, "A", ["Qh", "Qs"]), 1)
        self.assertEqual(weight(r, "A", ["Jh", "Th"]), 0.25)

    def test_latest_raise_of_same_player_can_be_a_reraise(self):
        events = [
            action("A", "raise", to=30),
            action("B", "raise", to=90),
            action("A", "raise", to=270),
        ]
        r = model.build(self.hole, [], ["A"], events, positions={"A": "BTN"})
        self.assertEqual(weight(r, "A", ["Jh", "Th"]), 0.25)

    def test_board_only_royal_does_not_promote_irrelevant_hole_pairs(self):
        board = ["Ah", "Kh", "Qh", "Jh", "Th"]
        r = model.build(self.hole, board, ["A"], [action("A", "bet", "river")])
        self.assertEqual(len({w for _, w in r["ranges"]["A"]}), 1)

    def test_gap_or_ambiguous_contribution_does_not_invent_a_three_bet(self):
        events = [
            action("B", "raise"),
            {"type": "gap", "street": "preflop", "reason": "ambiguous_actions"},
            action("A", "raise", to=90),
        ]
        r = model.build(self.hole, [], ["A"], events, positions={"A": "BTN"})
        self.assertEqual(weight(r, "A", ["Jh", "Th"]), 1)
        ambiguous = model.build(
            self.hole, [], ["A"], [action("A", "contribution", certainty="unknown")]
        )
        self.assertTrue(all(w == 1 for _, w in ambiguous["ranges"]["A"]))

    def test_duplicate_actions_do_not_multiply_weights(self):
        e = action("A", "raise")
        one = model.build(self.hole, [], ["A"], [e])
        repeated = model.build(self.hole, [], ["A"], [e, e, e])
        self.assertEqual(one, repeated)

    def test_postflop_bet_keeps_value_draws_and_nonzero_bluffs(self):
        board = ["Qh", "8h", "2c"]
        events = [
            {"type": "street", "street": "flop", "board": board},
            action("A", "bet", "flop"),
        ]
        r = model.build(self.hole, board, ["A"], events)
        self.assertEqual(weight(r, "A", ["Qs", "Jd"]), 1)
        self.assertEqual(weight(r, "A", ["Jh", "Th"]), 1)
        self.assertEqual(weight(r, "A", ["7s", "3d"]), 0.25)

    def test_shared_board_straight_draw_does_not_promote_a_hole_pair(self):
        board = ["5c", "6s", "7h", "8d"]
        r = model.build(["As", "Qd"], board, ["A"], [action("A", "bet", "turn")])
        self.assertEqual(weight(r, "A", ["6h", "Kd"]), 0.25)
        self.assertEqual(weight(r, "A", ["9h", "Kd"]), 1)

    def test_genuine_hole_straight_draw_and_calling_pair_keep_their_weights(self):
        flop = ["5c", "6s", "7h"]
        draw = model.build(["As", "Qd"], flop, ["A"], [action("A", "bet", "flop")])
        self.assertEqual(weight(draw, "A", ["8h", "Kd"]), 1)
        turn = flop + ["8d"]
        call = model.build(["As", "Qd"], turn, ["A"], [action("A", "call", "turn")])
        self.assertEqual(weight(call, "A", ["6h", "Kd"]), 1)

    def test_historical_board_is_used_instead_of_future_river(self):
        flop = ["Qh", "8h", "2c"]
        river = flop + ["7s", "3d"]
        events = [
            {"type": "street", "street": "flop", "board": flop},
            action("A", "bet", "flop"),
        ]
        r = model.build(self.hole, river, ["A"], events)
        self.assertEqual(weight(r, "A", ["7h", "7d"]), 0.25)

    def test_missing_historical_board_does_not_guess_it(self):
        r = model.build(
            self.hole,
            ["Qh", "8h", "2c", "7s", "3d"],
            ["A"],
            [action("A", "bet", "flop")],
        )
        self.assertTrue(all(w == 1 for _, w in r["ranges"]["A"]))
        self.assertIn("board_unknown", str(r["assumptions"]["A"]))

    def test_call_keeps_underpair_but_bet_requires_more(self):
        board = ["Qh", "8h", "2c"]
        call = model.build(self.hole, board, ["A"], [action("A", "call", "flop")])
        bet = model.build(self.hole, board, ["A"], [action("A", "bet", "flop")])
        self.assertEqual(weight(call, "A", ["5s", "5h"]), 1)
        self.assertEqual(weight(bet, "A", ["5s", "5h"]), 0.25)

    def test_invalid_cards_or_hero_in_opponents_are_rejected(self):
        for hole, board, seats in (
            (["As", "As"], [], ["A"]),
            (self.hole, ["?h", "8d", "2h"], ["A"]),
            (self.hole, [], ["ME"]),
        ):
            with (
                self.subTest(hole=hole, board=board, seats=seats),
                self.assertRaises(ValueError),
            ):
                model.build(hole, board, seats, [])
