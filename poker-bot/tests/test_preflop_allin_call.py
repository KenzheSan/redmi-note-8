"""Preflop calls of a proven all-in, heads-up against the shover (agreed 2026-11-14, narrowed by review).

The 10 Nov charts stopped at 40%, but a heads-up shove always costs at most 50% (our call cannot exceed
the pot holding the shove), usually 43-49%, so the rule almost never applied. Of 112 preflop shoves
shown on 7-14 Nov, 30% were junk and 14% weak aces. Against shoves up to 40 BB: JJ 66%, TT 63%, 99
61%, 88 58%, 77 55%, AK 61%, AQ/AJ 55%; against deeper ones 77 has 49% and AJ 52%. With only the
shover in the pot: 77+/AJ+ up to 40 BB, 99+/AQ+ above it; one player behind adds TT-JJ at 40-50%.
Callers already in or an unknown opponent count keep the 10 Nov charts.

Players behind (agreed 2026-12-04, 5-max only): of 592 single shows on 13.11-04.12, 99-JJ and AQs keep
60-69% and 88/AQo/AJs 56-60%; a player behind calls a shove 36-47% of the time with a wide range and
shoves over it 3.3%. With the shover alone in the pot and 1-3 behind, 99-JJ and AQs call up to 50%,
88, AQo and AJs up to 45%; 77, AJo and KQs keep the old charts."""

import unittest

from pokerbot.poker import preflop, strategy


def decide(hole, call, pot, bb, opponents, behind, pos="BB", **changes):
    ctx = dict(villain_allin=True, hero_covers=True, live_behind=behind)
    ctx.update(changes)
    return strategy.decide(list(hole), [], call, pot, bb, pos, 5, False, opponents, ctx)


JJ_12_11 = (("Js", "Jh"), 8385, 11150, 200, 1, 0, "SB")
JJ_14_11 = (
    ("Jd", "Jc"),
    121050,
    165500,
    5000,
    2,
    1,
    "BTN",
)
NOW_CALLS = (
    (("7h", "7d"), 80050, 126500, 5000, 2, 1, "MP"),
    (("8d", "8c"), 74750, 131500, 5000, 1, 0, "BTN"),
    (("8h", "8c"), 60250, 151500, 5000, 2, 1, "BB"),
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
    ),
)
NINES_13_11 = (("9h", "9d"), 177050, 226500, 5000, 2, 1, "MP")
BEHIND_CALLS = (
    NINES_13_11,
    (("9h", "9d"), 7830, 8825, 500, 2, 1, "SB"),
    (("9h", "9d"), 9505, 13950, 500, 2, 1, "MP"),
    (("Jd", "Jc"), 5430, 5925, 200, 4, 3, "BTN"),
    (("Js", "Jc"), 10895, 20950, 500, 3, 2, "MP", {"villain": "station"}),
    (("8s", "8c"), 58505, 72950, 500, 3, 2, "SB", {"villain": "station"}),
    (("Ah", "Qh"), 7670, 8415, 500, 3, 2, "BTN"),
)
BEHIND_FOLDS = (
    (("8s", "8c"), 36905, 42850, 200, 3, 2, "CO", {"villain": "station"}),
    (("8s", "8c"), 4780, 5525, 500, 4, 3, "CO"),
    (("Ad", "Jd"), 41605, 49550, 1000, 3, 2, "BB"),
    (("Ah", "Jh"), 12900, 13650, 500, 4, 3, "CO", {"eff": 64450}),
    (("As", "Qc"), 3370, 3765, 200, 2, 1, "SB", {"villain": "station"}),
    (("7h", "7c"), 6750, 8995, 500, 3, 2, "BB"),
    (("As", "Jd"), 9750, 12450, 500, 3, 2, "SB"),
    (("Ac", "Js"), 12000, 13150, 500, 4, 3, "BTN", {"eff": 33050}),
    (("Ac", "Qc"), 38495, 48350, 200, 3, 1, "CO"),
)


class TestPreflopAllinCallHeadsUp(unittest.TestCase):
    def test_real_folds_now_call(self):
        for hole, call, pot, bb, opponents, behind, pos in NOW_CALLS:
            with self.subTest(hole=hole):
                action, why, _ = decide(hole, call, pot, bb, opponents, behind, pos)
                self.assertEqual(action, "call")
                self.assertIn("vs allin price", why)

    def test_real_folds_that_stay_folds(self):
        for hole, call, pot, bb, opponents, behind, pos in STAY_FOLDS:
            with self.subTest(hole=hole):
                self.assertEqual(
                    decide(hole, call, pot, bb, opponents, behind, pos)[0], "fold"
                )

    def test_deep_shoves_keep_only_99_plus_and_aq_plus(self):
        for hole, action in (
            (("7h", "7c"), "fold"),
            (("Ah", "Jc"), "fold"),
            (("9h", "9c"), "call"),
            (("Ah", "Qc"), "call"),
        ):
            with self.subTest(hole=hole):
                self.assertEqual(decide(hole, 745000, 755000, 5000, 1, 0)[0], action)

    def test_callers_already_in_keep_the_old_charts(self):
        hole, call, pot, bb, _, behind, pos = JJ_12_11
        self.assertEqual(decide(hole, call, pot, bb, 2, behind, pos)[0], "fold")

    def test_two_or_more_behind_keep_the_old_charts_outside_the_new_sets(self):
        hole, call, pot, bb, _, _, pos = JJ_14_11
        self.assertEqual(decide(hole, call, pot, bb, 3, 2, pos)[0], "call")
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
        action, why, _ = decide(("Ts", "Th"), 50000, 61000, 5000, 2, 1, eff=60000)
        self.assertEqual(action, "allin")
        self.assertIn("reshove", why)

    def test_real_folds_with_players_behind_now_call(self):
        for hole, call, pot, bb, opponents, behind, pos, *extra in BEHIND_CALLS:
            changes = extra[0] if extra else {}
            with self.subTest(hole=hole, call=call):
                action, why, _ = decide(
                    hole, call, pot, bb, opponents, behind, pos, **changes
                )
                self.assertEqual(action, "call")
                self.assertIn(preflop.ALLIN_BEHIND_CALL, why)

    def test_real_folds_with_players_behind_that_stay_folds(self):
        for hole, call, pot, bb, opponents, behind, pos, *extra in BEHIND_FOLDS:
            changes = extra[0] if extra else {}
            with self.subTest(hole=hole, call=call):
                self.assertEqual(
                    decide(hole, call, pot, bb, opponents, behind, pos, **changes)[0],
                    "fold",
                )

    def test_wide_set_with_players_behind_stops_at_45_percent(self):
        for hole in (("8s", "8c"), ("As", "Qc"), ("Ad", "Jd")):
            with self.subTest(hole=hole):
                self.assertEqual(decide(hole, 45000, 55000, 500, 3, 2)[0], "call")
                self.assertEqual(decide(hole, 45100, 55000, 500, 3, 2)[0], "fold")
        self.assertEqual(decide(("9h", "9d"), 50000, 50000, 500, 3, 2)[0], "call")

    def test_players_behind_keep_the_old_charts_off_the_five_seat_table(self):
        hole, call, pot, bb, opponents, behind, pos = NINES_13_11
        ctx = dict(villain_allin=True, hero_covers=True, live_behind=behind)
        action, why, _ = strategy.decide(
            list(hole), [], call, pot, bb, pos, 9, False, opponents, ctx
        )
        self.assertNotIn("vs allin", why)

    def test_players_behind_with_a_short_stack_keep_push_fold(self):
        _, why, _ = decide(("Jd", "Jc"), 5430, 5925, 200, 4, 3, "BTN", eff=2000)
        self.assertNotIn("vs allin", why)

    def test_players_behind_guards_keep_the_fold(self):
        hole, call, pot, bb, opponents, behind, pos = NINES_13_11
        for changes in (
            {"villain": "nit"},
            {"villain": "reg"},
            {"villain_allin": False},
            {"hero_covers": False},
            {"table_read": {"nit": True}},
            {"table_read": {"reg": True}},
            {"amount_conflict": True},
        ):
            with self.subTest(changes=changes):
                self.assertNotIn(
                    "vs allin",
                    decide(hole, call, pot, bb, opponents, behind, pos, **changes)[1],
                )

    def test_old_charts_keep_their_reason_with_players_behind(self):
        action, why, _ = decide(("7h", "7d"), 80050, 126500, 5000, 2, 1, "MP")
        self.assertEqual(action, "call")
        self.assertIn("vs allin price", why)
        self.assertNotIn(preflop.ALLIN_BEHIND_CALL, why)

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
