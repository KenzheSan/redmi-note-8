"""A river full house that at least 7% of unseen hands beat calls a bet instead of raising it
(agreed with the user 2026-12-02, backlog 30). Real journal decisions: 5c3s raised the bettor's
12 500 on 9d5s5dAc9s and lost to A9; QhQd and 3s2c tried to raise stations on trips/two-pair boards;
33 on 3d2h2s5sJh (beaten 0.7%) raised for value. A maniac, a higher full house, quads, the turn, a
repeat decision and a free river keep their old paths. Two spots are built on real boards (review
2026-12-02): the bettor's own A9 in our seat, and KdKc on 9c5d5h5c7h (a real free river) facing a bet,
the closest real full house below the threshold (5.7%)."""

import unittest
from unittest import mock

from pokerbot.poker import facing_bet, strategy

BOARD_53 = ["9d", "5s", "5d", "Ac", "9s"]
CTX_53 = {
    "eff": None,
    "eff_low": None,
    "stack_bound": {
        "known": True,
        "upper": 22899,
        "hole": ["5c", "3s"],
        "board": BOARD_53,
        "opponents": ["BR"],
        "profiles": {"BR": "label:bot1944"},
        "source_seq": 80,
        "through_seq": 82,
        "frame": 25,
    },
    "raise_allin_proof": None,
    "raise_allin_kinds": {"BR": None},
    "hero_stack_low": 238500,
    "owed_high": 12599,
    "hero_covers": True,
    "amount_conflict": False,
    "villain": None,
    "shown_call": 12500,
    "live_behind": 0,
    "villain_allin": False,
    "all_in_signal": False,
}
BOARD_QQ = ["Tc", "Td", "As", "5d", "Th"]
CTX_QQ = {
    "eff": None,
    "eff_low": 1066,
    "stack_bound": {
        "known": True,
        "upper": 2149,
        "hole": ["Qh", "Qd"],
        "board": BOARD_QQ,
        "opponents": ["BR"],
        "profiles": {"BR": "label:bot564"},
        "source_seq": 75,
        "through_seq": 77,
        "frame": 18,
    },
    "villain": "station",
}
BOARD_32 = ["3h", "7h", "7c", "3c", "4d"]
CTX_32 = {
    "eff": None,
    "eff_low": None,
    "villain": "station",
    "shown_call": 18300,
    "live_behind": 0,
    "villain_allin": True,
    "all_in_signal": True,
}


def decide_53(hole=("5c", "3s"), **changes):
    return strategy.decide(
        list(hole),
        BOARD_53,
        12500,
        37450,
        500,
        opponents=1,
        ctx=dict(CTX_53, **changes),
    )


class TestRiverLowFullHouse(unittest.TestCase):
    def test_real_53_calls_the_bet_instead_of_raising(self):
        self.assertEqual(
            decide_53(),
            (
                "call",
                "strong river dry vs1 short stack upper22899 river low full house beaten9.4%",
                0,
            ),
        )

    def test_real_53_calls_on_the_direct_postflop_path(self):
        self.assertEqual(
            strategy.postflop(
                ["5c", "3s"],
                BOARD_53,
                12500,
                37450,
                opponents=1,
                ctx=dict(CTX_53, bb=500),
            )[:2],
            (
                "call",
                "strong river dry vs1 short stack upper22899 river low full house beaten9.4%",
            ),
        )

    def test_real_station_hands_call(self):
        cases = (
            (
                ["Qh", "Qd"],
                BOARD_QQ,
                2140,
                11650,
                CTX_QQ,
                "strong river dry vs1 station short stack upper2149"
                " river low full house beaten17.8%",
            ),
            (
                ["3s", "2c"],
                BOARD_32,
                18300,
                29650,
                CTX_32,
                "strong river dry vs1 station river low full house beaten9.1%",
            ),
        )
        for hole, board, call, pot, ctx, why in cases:
            with self.subTest(hole=hole):
                self.assertEqual(
                    strategy.decide(
                        hole, board, call, pot, 500, opponents=1, ctx=dict(ctx)
                    ),
                    ("call", why, 0),
                )

    def test_maniac_keeps_the_raise(self):
        action, why, size = decide_53(villain="maniac")
        self.assertEqual((action, size), ("raise", 31250))
        self.assertIn("river raise for value", why)
        self.assertNotIn("low full house", why)

    def test_the_bettors_higher_full_house_still_raises(self):
        self.assertEqual(
            decide_53(hole=("Ah", "9h"), stack_bound=None),
            ("raise", "strong river dry vs1 river raise for value", 31250),
        )

    def test_full_house_beaten_by_less_than_seven_percent_still_raises(self):
        action, why, _ = strategy.decide(
            ["Kd", "Kc"],
            ["9c", "5d", "5h", "5c", "7h"],
            4000,
            20000,
            500,
            opponents=1,
            ctx={"eff": 100000},
        )
        self.assertEqual(action, "raise")
        self.assertIn("river raise for value", why)

    def test_real_33_beaten_by_less_than_seven_percent_still_raises(self):
        self.assertEqual(
            strategy.decide(
                ["3h", "3c"],
                ["3d", "2h", "2s", "5s", "Jh"],
                400,
                13250,
                200,
                opponents=2,
                ctx={"eff": 100000},
            ),
            ("raise", "strong river dry vs2 river raise for value pot-sized", 7950),
        )

    def test_a_full_house_that_only_plays_the_board_is_not_low(self):
        self.assertIsNone(
            facing_bet.river_low_full_house(
                ["Kd", "5s"], ["Ac", "Ad", "5c", "Ah", "5h"], None
            )
        )

    def test_threshold_is_its_own_not_the_flop_turn_gate(self):
        with mock.patch.object(facing_bet, "STRONG_RAISE_BEATEN_SHARE", 0.10):
            self.assertEqual(decide_53()[0], "call")
        with mock.patch.object(facing_bet, "RIVER_LOW_FULL_HOUSE_BEATEN_SHARE", 0.10):
            self.assertEqual(decide_53()[0], "raise")

    def test_real_quads_against_a_maniac_keep_the_raise(self):
        self.assertEqual(
            strategy.decide(
                ["Jc", "6d"],
                ["6c", "9s", "6s", "6h", "Ts"],
                12400,
                24850,
                500,
                opponents=1,
                ctx={"eff": None, "eff_low": 50482, "villain": "maniac"},
            ),
            ("raise", "strong river wet vs1 maniac river raise for value", 31000),
        )

    def test_real_turn_low_full_house_keeps_the_raise(self):
        self.assertEqual(
            strategy.decide(
                ["7s", "7d"],
                ["Qd", "Qh", "Qc", "5h"],
                13700,
                50950,
                200,
                opponents=2,
                ctx={"eff": None, "eff_low": 0, "villain": "station"},
            ),
            ("raise", "strong turn dry vs2 station raise for value pot floor", 62187),
        )

    def test_repeat_decision_and_nit_keep_the_plain_call(self):
        for changes in ({"raised_this_street": True}, {"villain": "nit"}):
            with self.subTest(changes=changes):
                action, why, _ = decide_53(**changes)
                self.assertEqual(action, "call")
                self.assertNotIn("low full house", why)

    def test_real_free_river_bet_is_unchanged(self):
        self.assertEqual(
            strategy.decide(
                ["8d", "8c"],
                ["Jh", "7c", "2c", "7h", "7s"],
                0,
                3835,
                200,
                opponents=1,
                ctx={},
            ),
            ("raise", "strong river dry vs1 value", 1917),
        )


if __name__ == "__main__":
    unittest.main()
