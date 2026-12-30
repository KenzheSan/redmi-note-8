"""Top pair pays a half-pot second barrel and one pair pays the opponent's last chips heads-up
(agreed 2026-12-29, backlog 83 and 81). Every spot marked real comes from the journal."""

import unittest

from pokerbot.poker import facing_bet, hand_story, rule_report, strategy

BARREL, LAST = facing_bet.SECOND_BARREL_CALL, facing_bet.LAST_CHIPS_CALL


def spot(hole, board, call, pot, bb, villain=None, aggressor=False, **ctx):
    base = dict(
        eff=None,
        eff_low=None,
        villain=villain,
        shown_call=call,
        owed_low=call - 50,
        owed_high=call + 99,
        hero_stack_low=150 * bb,
        hero_covers=True,
        hero_bet_low=0,
        amount_conflict=False,
        hero_stack_conflict=False,
        villain_allin=False,
        all_in_signal=False,
        allin_badge_max=False,
        raise_allin_kinds={"TR": villain},
    )
    return dict(
        hole=hole.split(),
        board=board.split(),
        call=call,
        pot=pot,
        bb=bb,
        aggressor=aggressor,
        ctx=dict(base, **ctx),
    )


def decide(hand, opponents=1, **changes):
    hand = dict(hand, ctx=dict(hand["ctx"], **changes))
    return strategy.decide(size=5, opponents=opponents, **hand)


BADGE = dict(villain_allin=True, all_in_signal=True, allin_badge_max=True)
PAID = dict(prev_street_action="call")

AQ = spot("Ad Qs", "Th 8d Ah 2d", 12700, 38150, 1000, **PAID)
QJ = spot("Qs Js", "7h Jd 5h 3d", 11600, 34850, 1000, "station", eff_low=45101, **PAID)
K8 = spot("Kc 8h", "6d Ks 2h 9h", 3120, 9365, 500, eff_low=29201, **PAID)
Q2 = spot("Qc 2s", "9h 7h Qd 9s", 6000, 17950, 2000, "station", eff_low=40351, **PAID)

KK = spot(
    "Ks Kc",
    "Js 9h 4d",
    18300,
    34150,
    1000,
    "station",
    True,
    eff=18250,
    eff_low=18250,
    **BADGE,
)
JJ = spot("Jd Jc", "Kd Kh 2c", 9010, 22350, 1000, **BADGE)
KT = spot("Kc Ts", "Ks 9h 4d", 18300, 34150, 1000, "station", True, **BADGE)
QQ = spot("Qd Qc", "7c Kd Jc", 18600, 40750, 2000, None, True, **BADGE)
AJ = spot(
    "Ad Jd",
    "3d Qh 5s Js 7c",
    10400,
    33550,
    2000,
    None,
    True,
    prev_street_action="check",
    **BADGE,
)
USER = spot("Ah Js", "Kd Jc 2s", 6000, 12000, 1000, None, True, **BADGE)


def proof(hole, board, top, **changes):
    return dict(
        dict(
            known=True,
            hole=hole.split(),
            board=board.split(),
            opponents=["TR"],
            behind={"TR": 149},
            bystanders=[],
            needs_bystanders=False,
            hero_bet=[0, 0],
            top_bet=[top - 50, top + 99],
        ),
        **changes,
    )


AK_FLOP = spot("Ad Kh", "Ah Js 7c", 21200, 34250, 500, None, True, **BADGE)
KK_FLOP = spot("Kd Kc", "5s 6h 4d", 86000, 117500, 2000, "station", True, **BADGE)
JJ_PROOF = proof("Jd Jc", "8s 2d 4s", 62000)
JJ_FLOP = spot(
    "Jd Jc",
    "8s 2d 4s",
    62000,
    112500,
    2000,
    "station",
    True,
    eff_low=59946,
    raise_allin_proof=JJ_PROOF,
)


class TestSecondBarrelCall(unittest.TestCase):
    def test_real_half_pot_second_barrels_are_paid(self):
        for name, hand in dict(AQ=AQ, QJ=QJ, K8=K8, Q2=Q2).items():
            with self.subTest(hand=name):
                action, why, _ = decide(hand)
                self.assertEqual(action, "call")
                self.assertIn(BARREL, why)

    def test_a_dearer_barrel_still_folds(self):
        hand = spot("Ad Qs", "Th 8d Ah 2d", 8000, 20000, 1000, **PAID)
        action, why, _ = decide(hand)
        self.assertEqual(action, "fold")
        self.assertIn("second barrel after flop call", why)

    def test_price_uses_the_upper_bound_of_the_debt(self):
        self.assertEqual(decide(AQ, owed_high=13900)[0], "fold")

    def test_the_barrel_is_capped_at_fifteen_big_blinds(self):
        self.assertEqual(decide(dict(AQ, bb=800))[0], "fold")

    def test_a_cheap_barrel_keeps_its_old_reason(self):
        hand = spot("Ad Qs", "Th 8d Ah 2d", 6000, 38150, 1000, **PAID)
        action, why, _ = decide(hand)
        self.assertIn(action, ("call", "raise"))
        self.assertNotIn(BARREL, why)

    def test_refusals_keep_the_fold(self):
        cases = {
            "nit": dict(villain="nit"),
            "regular": dict(villain="reg"),
            "regular seat": dict(raise_allin_kinds={"TR": "reg"}),
            "unconfirmed seat": dict(raise_allin_kinds={"TR": "unconfirmed"}),
            "kinds unread": dict(raise_allin_kinds=None),
            "debt unread": dict(owed_high=None),
            "amount conflict": dict(amount_conflict=True),
            "stack conflict": dict(hero_stack_conflict=True),
            "pot conflict": dict(pot_conflict=True),
            "our chips raised": dict(hero_bet_low=2000),
        }
        for name, changes in cases.items():
            with self.subTest(case=name):
                self.assertEqual(decide(AQ, **changes)[0], "fold")

    def test_multiway_keeps_the_fold(self):
        kinds = {"TR": None, "BL": None}
        self.assertEqual(decide(AQ, 2, raise_allin_kinds=kinds)[0], "fold")

    def test_a_scary_board_keeps_the_fold(self):
        real = spot("As 9c", "8h 9d 5d 7d", 4500, 13495, 1000, "station", **PAID)
        self.assertEqual(decide(real)[0], "fold")

    def test_a_middle_pair_keeps_the_fold(self):
        hand = spot("Ks Th", "4s Jc Ts 8c", 10000, 40000, 5000, **PAID)
        self.assertEqual(decide(hand)[0], "fold")


class TestLastChipsCall(unittest.TestCase):
    def test_real_last_chips_are_called(self):
        for name, hand in dict(KK=KK, JJ=JJ, QQ=QQ, AJ=AJ, user=USER).items():
            with self.subTest(hand=name):
                action, why, _ = decide(hand)
                self.assertEqual(action, "call")
                self.assertIn(LAST, why)

    def test_a_middle_pair_pays_a_last_second_barrel(self):
        real = spot("Js Jd", "3d 5c Ts Kd", 4780, 16250, 500, None, True, **PAID)
        self.assertEqual(decide(real)[0], "fold")
        self.assertEqual(decide(real, **BADGE)[0], "call")

    def test_size_limits(self):
        cases = {
            "ten kicker above 1.25 pot": spot(
                "Kc Ts", "Ks 9h 4d", 18300, 32300, 1000, "station", True, **BADGE
            ),
            "ten kicker above 20 big blinds": dict(KT, bb=900),
            "middle pair above 10 big blinds": dict(QQ, bb=1800),
            "middle pair above a third": spot(
                "Ah Js", "Kd Jc 2s", 6000, 11000, 1000, None, True, **BADGE
            ),
            "river middle pair above a quarter": spot(
                "Ad Jd",
                "3d Qh 5s Js 7c",
                10400,
                28000,
                2000,
                None,
                True,
                **BADGE,
            ),
        }
        for name, hand in cases.items():
            with self.subTest(case=name):
                self.assertEqual(decide(hand)[0], "fold")

    def test_unproven_last_chips_keep_the_fold(self):
        cases = {
            "badge not on the top bet": dict(allin_badge_max=False),
            "no all-in": dict(villain_allin=False),
            "we do not cover": dict(hero_covers=False),
            "our stack is below the debt": dict(hero_stack_low=9000),
            "our stack unread": dict(hero_stack_low=None),
            "debt unread": dict(owed_high=None),
            "amount conflict": dict(amount_conflict=True),
            "stack conflict": dict(hero_stack_conflict=True),
            "pot conflict": dict(pot_conflict=True),
            "nit": dict(villain="nit"),
            "regular seat": dict(raise_allin_kinds={"TR": "reg"}),
            "unconfirmed seat": dict(raise_allin_kinds={"TR": "unconfirmed"}),
            "a raise of our bet": dict(hero_bet_low=2000),
        }
        for hand in (KK, QQ):
            for name, changes in cases.items():
                with self.subTest(case=name, hole=hand["hole"]):
                    self.assertEqual(decide(hand, **changes)[0], "fold")

    def test_multiway_keeps_the_fold(self):
        self.assertEqual(
            decide(QQ, 2, raise_allin_kinds={"TR": None, "BL": None})[0], "fold"
        )

    def test_a_scary_board_keeps_the_fold(self):
        kj = spot("Kh Jh", "2c 8s Qc Jc", 6540, 22350, 1000, "station", True, **BADGE)
        a8 = spot("Ah 8c", "6s 8h 6d 7h 2h", 16100, 41350, 1000, "station", **BADGE)
        for hand in (kj, a8):
            with self.subTest(hole=hand["hole"]):
                self.assertEqual(decide(hand)[0], "fold")

    def test_the_range_model_below_the_price_keeps_the_fold(self):
        model = dict(
            known=True,
            hole=QQ["hole"],
            board=QQ["board"],
            equity=0.2,
            stderr_equity=0.005,
            assumptions={"TR": {"actions": [{"street": "flop", "action": "bet"}]}},
        )
        self.assertIsNotNone(
            facing_bet.range_equity(model, QQ["hole"], QQ["board"]),
        )
        self.assertEqual(decide(QQ, equity=model)[0], "fold")
        self.assertEqual(decide(QQ, equity=dict(model, equity=0.7))[0], "call")


class TestFlopLastChipsCall(unittest.TestCase):
    """An overpair and top pair with a jack kicker or better pay a flop shove up to 50 big blinds at a
    price up to 43% (agreed 2026-12-30)."""

    def model(self, hand, equity):
        return dict(
            known=True,
            hole=hand["hole"],
            board=hand["board"],
            equity=equity,
            stderr_equity=0.007,
            assumptions={"TR": {"actions": [{"street": "flop", "action": "bet"}]}},
        )

    def assert_folds(self, hand, opponents=1, **changes):
        self.assertEqual(decide(hand, opponents, **changes)[0], "fold")

    def test_real_flop_shoves_are_called(self):
        for hand in (AK_FLOP, KK_FLOP, JJ_FLOP):
            with self.subTest(hole=hand["hole"]):
                action, why, _ = decide(hand)
                self.assertEqual(action, "call")
                self.assertIn(LAST, why)

    def test_limits(self):
        self.assert_folds(dict(AK_FLOP, bb=420))
        self.assert_folds(dict(KK_FLOP, pot=112000))
        self.assert_folds(KK_FLOP, owed_high=101000)

    def test_the_kicker_is_a_jack_or_better(self):
        for kicker, action in (("Js", "call"), ("Ts", "fold")):
            hand = spot(
                "Kc " + kicker, "Ks 8h 4d", 40000, 64000, 1000, None, True, **BADGE
            )
            with self.subTest(kicker=kicker):
                self.assertEqual(decide(hand)[0], action)

    def test_an_overpair_on_a_paired_board_is_called(self):
        hand = spot("As Ah", "3h 3s Jd", 35000, 60000, 1000, None, True, **BADGE)
        self.assertEqual(decide(hand)[0], "call")

    def test_the_turn_and_the_river_keep_the_fold(self):
        for board in ("5s 6h 4d Jc", "5s 6h 4d Jc 2h"):
            with self.subTest(board=board):
                hand = spot(
                    "Kd Kc", board, 86000, 117500, 2000, "station", True, **BADGE
                )
                self.assert_folds(hand)

    def test_without_a_badge_only_a_proof_of_this_frame_counts(self):
        cases = {
            "no proof": None,
            "other cards": dict(JJ_PROOF, hole=["Jd", "Js"]),
            "other board": dict(JJ_PROOF, board=["8s", "2d", "5s"]),
            "another opponent": dict(JJ_PROOF, opponents=["TR", "BL"]),
            "all-in before the street": dict(JJ_PROOF, needs_bystanders=True),
        }
        for name, changed in cases.items():
            with self.subTest(case=name):
                self.assert_folds(JJ_FLOP, raise_allin_proof=changed)

    def test_refusals_keep_the_fold(self):
        cases = {
            "nit": dict(villain="nit"),
            "regular seat": dict(raise_allin_kinds={"TR": "reg"}),
            "unconfirmed seat": dict(raise_allin_kinds={"TR": "unconfirmed"}),
            "we do not cover": dict(hero_covers=False),
            "our stack is below the debt": dict(hero_stack_low=9000),
            "debt unread": dict(owed_high=None),
            "amount conflict": dict(amount_conflict=True),
            "stack conflict": dict(hero_stack_conflict=True),
            "pot conflict": dict(pot_conflict=True),
            "a raise of our bet": dict(hero_bet_low=2000),
        }
        for hand in (AK_FLOP, KK_FLOP, JJ_FLOP):
            for name, changes in cases.items():
                with self.subTest(case=name, hole=hand["hole"]):
                    self.assert_folds(hand, **changes)

    def test_multiway_keeps_the_fold(self):
        kinds = {"TR": None, "BL": None}
        self.assert_folds(AK_FLOP, 2, raise_allin_kinds=kinds)

    def test_the_range_model_below_the_price_keeps_the_fold(self):
        for hand in (AK_FLOP, KK_FLOP, JJ_FLOP):
            with self.subTest(hole=hand["hole"]):
                self.assert_folds(hand, equity=self.model(hand, 0.44))
                self.assertEqual(decide(hand, equity=self.model(hand, 0.7))[0], "call")


JT_DRAW = spot("Jd Td", "Tc Qd 5d", 26700, 57150, 2000, "station", True, **BADGE)


class TestFlopPairDrawLastChips(unittest.TestCase):
    """A pair with a flush draw pays a flop shove up to 20 big blinds at a price up to 36% (agreed
    2026-12-30): 9e6bbd7cbb75:117 folded it while a bare pair called."""

    def assert_folds(self, hand, opponents=1, **changes):
        self.assertEqual(decide(hand, opponents, **changes)[0], "fold")

    def test_the_real_shove_is_called(self):
        action, why, _ = decide(JT_DRAW)
        self.assertEqual(action, "call")
        self.assertIn(LAST, why)

    def test_the_draw_does_not_play_worse_than_the_bare_pair(self):
        for hole in ("Ah Jh", "Ah Js"):
            with self.subTest(hole=hole):
                hand = spot(hole, "Kh Jc 2h", 6000, 12000, 1000, None, True, **BADGE)
                self.assertEqual(decide(hand)[0], "call")

    def test_limits(self):
        self.assert_folds(dict(JT_DRAW, bb=1300))
        self.assert_folds(dict(JT_DRAW, pot=47000))
        self.assert_folds(dict(JT_DRAW, hole=["8d", "3d"]))
        self.assert_folds(dict(JT_DRAW, hole=["Jh", "Td"], pot=50000))

    def test_the_turn_keeps_the_fold(self):
        self.assert_folds(dict(JT_DRAW, board=["Tc", "Qd", "5d", "2s"]))

    def test_refusals_keep_the_fold(self):
        cases = {
            "nit": dict(raise_allin_kinds={"TR": "nit"}),
            "regular": dict(raise_allin_kinds={"TR": "reg"}),
            "unconfirmed": dict(raise_allin_kinds={"TR": "unconfirmed"}),
            "no all-in": dict(villain_allin=False, allin_badge_max=False),
            "we do not cover": dict(hero_covers=False),
            "debt unread": dict(owed_high=None),
            "amount conflict": dict(amount_conflict=True),
            "a raise of our bet": dict(hero_bet_low=2000),
        }
        for name, changes in cases.items():
            with self.subTest(case=name):
                self.assert_folds(JT_DRAW, **changes)
        self.assert_folds(JT_DRAW, 2, raise_allin_kinds={"TR": None, "BL": None})

    def test_the_range_model_below_the_price_keeps_the_fold(self):
        model = dict(
            known=True,
            hole=JT_DRAW["hole"],
            board=JT_DRAW["board"],
            stderr_equity=0.007,
            assumptions={"TR": {"actions": [{"street": "flop", "action": "bet"}]}},
        )
        self.assert_folds(JT_DRAW, equity=dict(model, equity=0.36))
        self.assertEqual(decide(JT_DRAW, equity=dict(model, equity=0.6))[0], "call")


class TestReports(unittest.TestCase):
    def test_both_reasons_are_reported(self):
        markers = {row[2] for row in rule_report.RULES}
        self.assertLessEqual({BARREL, LAST}, markers)

    def test_the_story_is_in_russian(self):
        for hand in (AQ, KK):
            story = hand_story.reason(decide(hand)[1])
            self.assertNotRegex(story, r"last|chips|second|barrel")


if __name__ == "__main__":
    unittest.main()
