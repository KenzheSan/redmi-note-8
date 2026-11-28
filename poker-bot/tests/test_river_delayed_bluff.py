"""River bluff after a checked turn heads-up (agreed with the user 29.11, backlog item 14 variant 1).

13-28.11 the pool folded 72% to heads-up river bets of 30-70% pot after a turn both players checked
(159 bets, a showdown counts as a call); half pot needs 33%. The bot checked air without an ace there
23 times outside stations and maniacs. Like the 16.11 river bluff: no own pair, no ace, one attempt,
bluff_limit at the executor; not against a station, a maniac or a regular. The hands are real."""

import unittest

from pokerbot.poker import strategy as st

CHECKED_TURN = {"prev_street_action": "check"}

# hole, board, pot, aggressor, ctx — river checks with air after a checked turn.
BLUFFS = {
    # 25.11 09:05: J8 on 4-5-3-2-9.
    "Js8s 25.11": (
        ["Js", "8s"],
        ["4h", "5d", "3c", "2d", "9c"],
        2995,
        True,
        {"eff": 18050, "eff_low": 18050, "bb": 500},
    ),
    # 26.11 12:50: QJ on 5-K-T-2-3, without preflop initiative.
    "QcJd 26.11": (
        ["Qc", "Jd"],
        ["5h", "Kc", "Ts", "2d", "3s"],
        7995,
        False,
        {"eff": 51150, "eff_low": 51150, "bb": 1000},
    ),
    # 26.11 18:52: KJ on 2-3-A-9-5.
    "KhJd 26.11": (
        ["Kh", "Jd"],
        ["2s", "3s", "Ad", "9h", "5d"],
        7495,
        True,
        {"eff": 59650, "eff_low": 59650, "bb": 1000},
    ),
}


def decide(hole, board, pot, aggressor, ctx, opponents=1):
    return st.postflop(
        hole, board, 0, pot, aggressor, opponents, {**CHECKED_TURN, **ctx}
    )


class TestRiverDelayedBluff(unittest.TestCase):
    def test_real_air_after_a_checked_turn_bets_half_the_pot(self):
        for name, (hole, board, pot, aggressor, ctx) in BLUFFS.items():
            with self.subTest(name):
                action, why, size = decide(hole, board, pot, aggressor, ctx)
                self.assertEqual((action, size), ("raise", pot // 2), why)
                # The executor caps it by bluff_limit like the 16.11 river bluff.
                self.assertIn(st.RIVER_BLUFF, why)
                self.assertIn("checked turn", why)

    def test_a_station_keeps_the_check(self):
        # 25.11 14:10: 98 on 2-A-3-T-6 against a station checked; stations call.
        action, _, _ = decide(
            ["9d", "8d"],
            ["2c", "Ad", "3c", "Ts", "6h"],
            7985,
            True,
            {"eff": 11550, "eff_low": 11550, "bb": 500, "villain": "station"},
        )
        self.assertEqual(action, "check")

    def test_other_spots_keep_the_check(self):
        hole, board, pot, aggressor, ctx = BLUFFS["Js8s 25.11"]
        cases = {
            "maniac": dict(ctx, villain="maniac"),
            "regular": dict(ctx, villain="reg"),
            "turn not checked": dict(ctx, prev_street_action="call"),
            "already tried": dict(ctx, raised_this_street=True),
        }
        for name, case in cases.items():
            with self.subTest(name):
                self.assertEqual(
                    st.postflop(hole, board, 0, pot, aggressor, 1, case)[0], "check"
                )
        with self.subTest("multiway"):
            self.assertEqual(
                decide(hole, board, pot, aggressor, ctx, opponents=2)[0], "check"
            )
        with self.subTest("ace-high keeps its showdown check"):
            # Not on 4-5-3-2-9, where any ace makes a straight.
            hole2, board2, pot2, aggressor2, ctx2 = BLUFFS["QcJd 26.11"]
            self.assertEqual(
                decide(["As", "7h"], board2, pot2, aggressor2, ctx2)[0], "check"
            )
        with self.subTest("an own pair is no bluff"):
            self.assertEqual(
                decide(["9s", "8s"], board, pot, aggressor, ctx)[0], "check"
            )

    def test_unknown_depth_does_not_shrink_the_bluff(self):
        # bounded_bluff: no eff and no eff_low — the bet must fit the unknown-depth cap or check.
        hole, board, pot, aggressor, _ = BLUFFS["QcJd 26.11"]
        action, _, size = decide(
            hole, board, pot, aggressor, {"bb": 1000, "hero_stack_low": 200000}
        )
        self.assertIn((action, size), (("raise", pot // 2), ("check", 0)))


if __name__ == "__main__":
    unittest.main()
