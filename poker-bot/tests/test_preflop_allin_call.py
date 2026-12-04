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

from pokerbot.engine import tracking
from pokerbot.poker import preflop, strategy


def decide(hole, call, pot, bb, opponents, behind, pos="BB", **changes):
    ctx = dict(villain_allin=True, hero_covers=True, live_behind=behind)
    ctx.update(changes)
    return strategy.decide(list(hole), [], call, pot, bb, pos, 5, False, opponents, ctx)


def proofs(call, bb, **changes):
    """The frame proofs the players-behind call needs (review 2026-12-04): every player behind
    provably below the shove, the Call label inside the debt by the frame's bets, the seat kinds
    and a known depth above push/fold."""
    ctx = dict(
        behind_unpaid=True,
        owed_low=call,
        owed_high=call,
        owed_from_label=False,
        raise_allin_kinds={},
        eff_low=100 * bb,
        hero_stack_low=1000 * bb,
    )
    ctx.update(changes)
    return ctx


def decide_behind(hole, call, pot, bb, opponents, behind, pos="BB", **changes):
    changes.setdefault("pot_floor", pot)
    return decide(
        hole, call, pot, bb, opponents, behind, pos, **proofs(call, bb, **changes)
    )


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
NINES_13_11_PROOF = dict(owed_low=176401, owed_high=178049, eff_low=291450)
BEHIND_CALLS = (
    NINES_13_11 + (NINES_13_11_PROOF,),
    (
        ("9h", "9d"),
        7830,
        8825,
        500,
        2,
        1,
        "SB",
        dict(owed_low=7825, owed_high=7839, eff_low=6435),
    ),
    (
        ("9h", "9d"),
        9505,
        13950,
        500,
        2,
        1,
        "MP",
        dict(owed_low=9441, owed_high=9604, eff_low=53345),
    ),
    (
        ("Jd", "Jc"),
        5430,
        5925,
        200,
        4,
        3,
        "BTN",
        dict(owed_low=5425, owed_high=5439, eff_low=5185),
    ),
    (
        ("Js", "Jc"),
        10895,
        20950,
        500,
        3,
        2,
        "MP",
        dict(villain="station", owed_low=10831, owed_high=10994, eff_low=48555),
    ),
    (
        ("8s", "8c"),
        58505,
        72950,
        500,
        3,
        2,
        "SB",
        dict(villain="station", owed_low=58441, owed_high=58604, eff_low=60545),
    ),
    (
        ("Ah", "Qh"),
        7670,
        8415,
        500,
        3,
        2,
        "BTN",
        dict(owed_low=7665, owed_high=7679, eff_low=69100),
    ),
)
FRAME_13_11 = {
    "TL": dict(bet=0, bet_step=1, cards=False, badge="fold", stack=None, stack_step=0),
    "TR": dict(
        bet=192000, bet_step=1000, cards=True, badge="allin", stack=None, stack_step=0
    ),
    "BR": dict(
        bet=5000, bet_step=10, cards=False, badge="fold", stack=246000, stack_step=0
    ),
    "ME": dict(
        bet=15000, bet_step=100, cards=True, badge=None, stack=302000, stack_step=1000
    ),
    "BL": dict(
        bet=15000, bet_step=100, cards=True, badge=None, stack=277000, stack_step=1000
    ),
}
FRAME_04_12 = {
    "TL": dict(
        bet=8470, bet_step=10, cards=True, badge="allin", stack=None, stack_step=0
    ),
    "TR": dict(
        bet=8470,
        bet_step=10,
        cards=True,
        badge="check_call",
        stack=117000,
        stack_step=0,
    ),
    "BR": dict(bet=0, bet_step=1, cards=False, badge=None, stack=None, stack_step=0),
    "ME": dict(
        bet=250, bet_step=1, cards=True, badge=None, stack=102000, stack_step=1000
    ),
    "BL": dict(
        bet=500, bet_step=1, cards=True, badge=None, stack=20300, stack_step=100
    ),
}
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
        self.assertEqual(decide_behind(hole, call, pot, bb, 3, 2, pos)[0], "call")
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
        for hole, call, pot, bb, opponents, behind, pos, changes in BEHIND_CALLS:
            with self.subTest(hole=hole, call=call):
                action, why, _ = decide_behind(
                    hole, call, pot, bb, opponents, behind, pos, **changes
                )
                self.assertEqual(action, "call")
                self.assertIn(preflop.ALLIN_BEHIND_CALL, why)

    def test_real_folds_with_players_behind_that_stay_folds(self):
        for hole, call, pot, bb, opponents, behind, pos, *extra in BEHIND_FOLDS:
            changes = extra[0] if extra else {}
            with self.subTest(hole=hole, call=call):
                self.assertEqual(
                    decide_behind(
                        hole, call, pot, bb, opponents, behind, pos, **changes
                    )[0],
                    "fold",
                )

    def test_wide_set_with_players_behind_stops_at_45_percent(self):
        for hole in (("8s", "8c"), ("As", "Qc"), ("Ad", "Jd")):
            with self.subTest(hole=hole):
                self.assertEqual(
                    decide_behind(hole, 45000, 55000, 500, 3, 2)[0], "call"
                )
                self.assertEqual(
                    decide_behind(hole, 45100, 55000, 500, 3, 2)[0], "fold"
                )
        self.assertEqual(
            decide_behind(("9h", "9d"), 50000, 50000, 500, 3, 2)[0], "call"
        )

    def test_players_behind_keep_the_old_charts_off_the_five_seat_table(self):
        hole, call, pot, bb, opponents, behind, pos = NINES_13_11
        ctx = dict(villain_allin=True, hero_covers=True, live_behind=behind)
        ctx.update(proofs(call, bb, **NINES_13_11_PROOF))
        action, why, _ = strategy.decide(
            list(hole), [], call, pot, bb, pos, 9, False, opponents, ctx
        )
        self.assertNotIn("vs allin", why)

    def test_players_behind_with_a_short_stack_keep_push_fold(self):
        _, why, _ = decide_behind(("Jd", "Jc"), 5430, 5925, 200, 4, 3, "BTN", eff=2000)
        self.assertNotIn("vs allin", why)

    def test_players_behind_need_every_frame_proof(self):
        hole, call, pot, bb, opponents, behind, pos = NINES_13_11
        for changes in (
            {"behind_unpaid": False},
            {"behind_unpaid": None},
            {"owed_low": None, "owed_high": None},
            {"owed_low": call + 1},
            {"owed_high": call - 1},
            {"owed_from_label": True},
            {"raise_allin_kinds": None},
            {"raise_allin_kinds": {"TR": None, "BL": "reg"}},
            {"raise_allin_kinds": {"TR": None, "BL": "nit"}},
            {"eff": None, "eff_low": None},
            {"eff": None, "eff_low": 11 * bb},
        ):
            with self.subTest(changes=changes):
                merged = dict(NINES_13_11_PROOF)
                merged.update(changes)
                self.assertNotIn(
                    preflop.ALLIN_BEHIND_CALL,
                    decide_behind(
                        hole, call, pot, bb, opponents, behind, pos, **merged
                    )[1],
                )

    def test_the_pot_must_agree_with_the_bets_on_the_frame(self):
        hole = ("8s", "8c")
        self.assertEqual(
            decide_behind(hole, 8200, 10200, 500, 2, 1, "BTN", pot_floor=10200)[0],
            "call",
        )
        for floor in (8950, None):
            with self.subTest(pot_floor=floor):
                self.assertEqual(
                    decide_behind(hole, 8200, 10200, 500, 2, 1, "BTN", pot_floor=floor)[
                        0
                    ],
                    "fold",
                )

    def test_our_stack_must_cover_the_highest_possible_debt(self):
        hole = ("8s", "8c")
        bounds = dict(owed_low=19950, owed_high=20099)
        self.assertEqual(
            decide_behind(
                hole, 20000, 26000, 500, 2, 1, "BTN", hero_stack_low=20100, **bounds
            )[0],
            "call",
        )
        for stack in (20025, 20099, None):
            with self.subTest(hero_stack_low=stack):
                self.assertEqual(
                    decide_behind(
                        hole,
                        20000,
                        26000,
                        500,
                        2,
                        1,
                        "BTN",
                        hero_stack_low=stack,
                        **bounds,
                    )[0],
                    "fold",
                )

    def test_the_real_frame_proves_the_pot_floor(self):
        values = tracking.allin_call_values(
            FRAME_13_11, 177050, 5000, pot=(227000, 1000), preflop=True
        )
        self.assertEqual(values["pot_floor"], 226500)
        for pot in ((240000, 1000), (227000, 0), None):
            with self.subTest(pot=pot):
                self.assertIsNone(
                    tracking.allin_call_values(
                        FRAME_13_11, 177050, 5000, pot=pot, preflop=True
                    )["pot_floor"]
                )
        unread = dict(FRAME_13_11, BR=dict(FRAME_13_11["BR"], bet=None, bet_step=0))
        self.assertIsNone(
            tracking.allin_call_values(
                unread, 177050, 5000, pot=(227000, 1000), preflop=True
            )["pot_floor"]
        )
        self.assertIsNone(
            tracking.allin_call_values(FRAME_13_11, 177050, 5000, pot=(227000, 1000))[
                "pot_floor"
            ]
        )

    def test_an_unconfirmed_seat_behind_is_not_a_regular(self):
        hole, call, pot, bb, opponents, behind, pos = NINES_13_11
        merged = dict(
            NINES_13_11_PROOF, raise_allin_kinds={"TR": None, "BL": "unconfirmed"}
        )
        action, why, _ = decide_behind(
            hole, call, pot, bb, opponents, behind, pos, **merged
        )
        self.assertEqual(action, "call")
        self.assertIn(preflop.ALLIN_BEHIND_CALL, why)

    def test_a_misread_call_label_below_the_debt_keeps_the_fold(self):
        action, why, _ = decide_behind(
            ("8s", "8c"),
            30000,
            80750,
            500,
            2,
            1,
            "BTN",
            owed_low=79750,
            owed_high=79750,
        )
        self.assertEqual(action, "fold", why)

    def test_the_real_frames_prove_who_has_not_paid_the_shove(self):
        nines = tracking.allin_call_values(
            FRAME_13_11, 177050, 5000, pot=(227000, 1000), preflop=True
        )
        self.assertEqual(nines["live_behind"], 1)
        self.assertIs(nines["behind_unpaid"], True)
        paid = tracking.allin_call_values(
            FRAME_04_12, 8220, 500, pot=(17600, 100), preflop=True
        )
        self.assertTrue(paid["villain_allin"])
        self.assertEqual(paid["live_behind"], 2)
        self.assertIs(paid["behind_unpaid"], False)

    def test_a_caller_already_in_on_the_real_04_12_frame_keeps_88_folding(self):
        values = tracking.allin_call_values(
            FRAME_04_12, 8220, 500, pot=(17600, 100), preflop=True
        )
        ctx = dict(
            values,
            raise_allin_kinds={},
            eff_low=101750,
            hero_stack_low=101500,
            pot_floor=17550,
        )
        action, why, _ = strategy.decide(
            ["8s", "8c"], [], 8220, 17550, 500, "SB", 5, False, 3, ctx
        )
        self.assertEqual(action, "fold", why)

    def test_players_behind_guards_keep_the_fold(self):
        hole, call, pot, bb, opponents, behind, pos = NINES_13_11
        for changes in (
            {"villain": "nit"},
            {"villain": "reg"},
            {"villain_allin": False},
            {"hero_covers": False},
            {"amount_conflict": True},
        ):
            with self.subTest(changes=changes):
                merged = dict(NINES_13_11_PROOF)
                merged.update(changes)
                self.assertNotIn(
                    "vs allin",
                    decide_behind(
                        hole, call, pot, bb, opponents, behind, pos, **merged
                    )[1],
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


class TestPlayersBehindReachTheJournal(unittest.TestCase):
    def test_preflop_decision_carries_seat_kinds_and_unpaid_proof(self):
        from tests.test_cheap_reraise_gates import DecisionJournalTest

        runner = DecisionJournalTest("test_other_decisions_carry_no_gate")
        rows, _, _, _ = runner.run_turn(
            ["Kc", "Qd"],
            board_cards=[],
            facing_bet=True,
            baseline_decision=("fold", "KQo CO", 0),
        )
        decision = next(r for r in rows if r["type"] == "decision")
        self.assertIsInstance(decision["raise_allin_kinds"], dict)
        self.assertIn("behind_unpaid", decision)
        self.assertIn("pot_floor", decision)


if __name__ == "__main__":
    unittest.main()
