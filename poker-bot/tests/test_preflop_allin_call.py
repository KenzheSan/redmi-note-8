"""Preflop calls of a proven all-in, heads-up against the shover (agreed 2026-11-14, narrowed by review).

The 10 Nov charts stopped at 40%, but a heads-up shove always costs at most 50% (our call cannot exceed
the pot holding the shove), usually 43-49%, so the rule almost never applied. Of 112 preflop shoves
shown on 7-14 Nov, 30% were junk and 14% weak aces. Against shoves up to 40 BB: JJ 66%, TT 63%, 99
61%, 88 58%, 77 55%, AK 61%, AQ/AJ 55%; against deeper ones 77 has 49% and AJ 52%. With only the
shover in the pot: 77+/AJ+ up to 40 BB, 99+/AQ+ above it; one player behind adds TT-JJ at 40-50%.
Callers already in, two or more behind, or an unknown opponent count keep the 10 Nov charts."""

import unittest

from pokerbot.poker import strategy


def decide(hole, call, pot, bb, opponents, behind, pos="BB", **changes):
    ctx = dict(villain_allin=True, hero_covers=True, live_behind=behind)
    ctx.update(changes)
    return strategy.decide(list(hole), [], call, pot, bb, pos, 5, False, opponents, ctx)


# Logged decisions of 7-14 Nov: (hole, call, pot, bb, opponents with cards, live_behind, position).
JJ_12_11 = (("Js", "Jh"), 8385, 11150, 200, 1, 0, "SB")  # 41.9 BB at 43%
JJ_14_11 = (
    ("Jd", "Jc"),
    121050,
    165500,
    5000,
    2,
    1,
    "BTN",
)  # 24.2 BB at 42%, one behind
NOW_CALLS = (
    (("7h", "7d"), 80050, 126500, 5000, 2, 1, "MP"),  # 09.11 16:06, 16 BB at 39%
    (("8d", "8c"), 74750, 131500, 5000, 1, 0, "BTN"),  # 09.11 16:08, 15 BB at 36%
    (("8h", "8c"), 60250, 151500, 5000, 2, 1, "BB"),  # 10.11 10:58, 12 BB at 28%
    JJ_12_11,
    JJ_14_11,
)
STAY_FOLDS = (
    (
        ("Ac", "Js"),
        297050,
        351500,
        5000,
        1,
        0,
        "SB",
    ),  # 11.11 12:52, AJo vs a 59 BB shove
    (
        ("9h", "9d"),
        177050,
        226500,
        5000,
        2,
        1,
        "MP",
    ),  # 13.11 17:33, 35 BB at 44%, one behind
)


class TestPreflopAllinCallHeadsUp(unittest.TestCase):
    def test_real_folds_now_call(self):
        for hole, call, pot, bb, opponents, behind, pos in NOW_CALLS:
            with self.subTest(hole=hole):
                action, why, _ = decide(hole, call, pot, bb, opponents, behind, pos)
                self.assertEqual(action, "call")
                self.assertIn("vs allin price", why)

    def test_real_folds_that_stay_folds(self):
        # Review: AJ has 52% against deep shoves; 99 at 40-50% with one behind is outside TT-JJ.
        for hole, call, pot, bb, opponents, behind, pos in STAY_FOLDS:
            with self.subTest(hole=hole):
                self.assertEqual(
                    decide(hole, call, pot, bb, opponents, behind, pos)[0], "fold"
                )

    def test_deep_shoves_keep_only_99_plus_and_aq_plus(self):
        # Review: a 150 BB shove into our BB (price 49.7%) no longer calls with 77 or AJ.
        for hole, action in (
            (("7h", "7c"), "fold"),
            (("Ah", "Jc"), "fold"),
            (("9h", "9c"), "call"),
            (("Ah", "Qc"), "call"),
        ):
            with self.subTest(hole=hole):
                self.assertEqual(decide(hole, 745000, 755000, 5000, 1, 0)[0], action)

    def test_callers_already_in_keep_the_old_charts(self):
        # Review: one shove plus a cold-caller is not the heads-up range the equity came from.
        hole, call, pot, bb, _, behind, pos = JJ_12_11
        self.assertEqual(decide(hole, call, pot, bb, 2, behind, pos)[0], "fold")

    def test_two_or_more_behind_keep_the_old_charts_above_10bb(self):
        hole, call, pot, bb, _, _, pos = JJ_14_11
        self.assertEqual(decide(hole, call, pot, bb, 3, 2, pos)[0], "fold")
        # 77 at 30% with two behind: the old 40% chart (99+) still folds a shove above 10bb;
        # a 6bb shove is called by the short all-in chart (agreed 2026-11-21).
        self.assertEqual(decide(("7h", "7c"), 60000, 140000, 5000, 3, 2)[0], "fold")
        self.assertEqual(
            decide(
                ("7h", "7c"),
                30000,
                70000,
                5000,
                3,
                2,
                eff_low=500000,
                allin_badge_max=True,
                owed_high=30000,
            )[0],
            "call",
        )

    def test_short_stack_with_one_behind_keeps_the_reshove(self):
        # Review: TT at 12 BB with one behind re-shoves instead of flat-calling.
        action, why, _ = decide(("Ts", "Th"), 50000, 61000, 5000, 2, 1, eff=60000)
        self.assertEqual(action, "allin")
        self.assertIn("reshove", why)

    def test_guards_keep_the_fold(self):
        hole, call, pot, bb, opponents, behind, pos = JJ_12_11
        for changes in (
            {"villain": "nit"},
            {"villain_allin": False},
            {"hero_covers": False},
        ):
            with self.subTest(changes=changes):
                self.assertNotIn(
                    "vs allin",
                    decide(hole, call, pot, bb, opponents, behind, pos, **changes)[1],
                )


if __name__ == "__main__":
    unittest.main()
