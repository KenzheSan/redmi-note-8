"""A pair with a draw pays a half-pot turn bet heads-up (agreed 2026-12-29, backlog 84). The hands in
REAL are folds from the journal."""

import unittest

from pokerbot.poker import facing_bet, hand_story, rule_report, strategy


def spot(hole, board, call, pot, bb, previous, villain=None, aggressor=False, **ctx):
    base = dict(
        eff=None,
        eff_low=60 * bb,
        villain=villain,
        shown_call=call,
        owed_low=call - 50,
        owed_high=call + 99,
        hero_stack_low=150 * bb,
        hero_bet_low=0,
        live_behind=0,
        amount_conflict=False,
        hero_stack_conflict=False,
        villain_allin=False,
        all_in_signal=False,
        allin_badge_max=False,
        prev_street_action=previous,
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


KK = spot("Ks Kh", "8h Th 4d 7h", 27500, 82450, 2000, "raise", "station", True)
AJ = spot("Ac Js", "2c Ah 9c 4c", 23000, 68950, 2000, "raise")
JJ = spot("Jh Jd", "Ah 6h 2c 7h", 23000, 69150, 2000, "call", "station", True)
REAL = (
    KK,
    AJ,
    JJ,
    spot("Qd 3s", "9s Tc Qs Js", 3000, 8995, 1000, "call", "station", owed_high=3009),
    spot("6c 4c", "6s 3s 5h 9c", 3750, 11150, 500, "call", owed_high=3759),
)


def decide(hand, opponents=1, **changes):
    hand = dict(hand, ctx=dict(hand["ctx"], **changes))
    return strategy.decide(size=5, opponents=opponents, **hand)


class TestPairDrawCall(unittest.TestCase):
    def assert_folds(self, hand, *args, **changes):
        self.assertEqual(decide(hand, *args, **changes)[0], "fold")

    def test_real_folds_become_calls(self):
        for hand in REAL:
            with self.subTest(hole=hand["hole"]):
                action, why, _ = decide(hand)
                self.assertEqual(action, "call", why)
                self.assertIn(facing_bet.PAIR_DRAW_CALL, why)

    def test_a_pair_below_the_second_card_still_folds(self):
        self.assert_folds(
            spot("9h 9d", "Ah Th 2s 6h", 11700, 35100, 1000, "call", "station")
        )
        self.assert_folds(spot("5c 4s", "7d 6c 5s Ks", 3500, 10500, 500, "call"))

    def test_the_same_pair_without_a_draw_still_folds(self):
        self.assert_folds(dict(AJ, hole=["Ad", "Js"]))
        self.assert_folds(dict(JJ, hole=["Js", "Jd"]))

    def test_a_straight_draw_that_puts_a_fourth_suit_card_is_not_counted_in_full(self):
        hand = spot("9s 8d", "Kh 8h 7h 6c", 11000, 33000, 1000, "raise")
        self.assertEqual(facing_bet.hand_eval.outs(hand["hole"], hand["board"]), 8)
        self.assert_folds(hand)

    def test_price_and_size_limits(self):
        for hand in (KK, AJ, JJ):
            with self.subTest(hole=hand["hole"]):
                self.assert_folds(dict(hand, pot=hand["call"] * 27 // 10))
                self.assert_folds(hand, owed_high=hand["call"] * 11 // 10)
                self.assert_folds(dict(hand, bb=hand["call"] // 16))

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
        for hand in (KK, AJ, JJ):
            for name, changes in cases.items():
                with self.subTest(case=name, hole=hand["hole"]):
                    self.assert_folds(hand, **changes)

    def test_multiway_keeps_the_fold(self):
        for hand in (KK, AJ, JJ):
            with self.subTest(hole=hand["hole"]):
                self.assert_folds(hand, 2, raise_allin_kinds={"TR": None, "BL": None})

    def test_the_range_model_below_the_price_keeps_the_fold(self):
        model = dict(
            known=True,
            hole=AJ["hole"],
            board=AJ["board"],
            equity=0.3,
            stderr_equity=0.005,
            assumptions={"TR": {"actions": [{"street": "turn", "action": "bet"}]}},
        )
        self.assertIsNotNone(facing_bet.range_equity(model, AJ["hole"], AJ["board"]))
        self.assert_folds(AJ, equity=model)
        self.assertEqual(decide(AJ, equity=dict(model, equity=0.6))[0], "call")

    def test_the_call_is_reported_in_russian(self):
        self.assertIn(facing_bet.PAIR_DRAW_CALL, {r[2] for r in rule_report.RULES})
        self.assertIn("колл парой с дро", hand_story.reason(decide(KK)[1]))


if __name__ == "__main__":
    unittest.main()
