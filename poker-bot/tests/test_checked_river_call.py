"""A high pair pays a river bet after we checked the turn and the river heads-up (agreed 2026-12-29,
backlog 92). K8 and Q7 are folds from the journal."""

import unittest

from pokerbot.poker import facing_bet, hand_story, rule_report
from tests.test_pair_draw_call import decide, spot


def river(hole, board, call, pot, bb, villain=None, **ctx):
    ctx = dict(dict(checked_this_street=True, owed_high=call + 9), **ctx)
    return spot(hole, board, call, pot, bb, "check", villain, **ctx)


K8 = river("Kd 8c", "3c Ks 7c Jc 9d", 13000, 25950, 2000, "station", owed_high=13099)
Q7 = river("Qc 7s", "8h Kh Qd 5h Td", 4000, 11950, 2000, "station")
A5 = river("Ad 5s", "Ah Kd 9c 4c 2c", 12000, 24000, 2000)


class TestCheckedRiverCall(unittest.TestCase):
    def assert_calls(self, hand, *args, **changes):
        action, why, _ = decide(hand, *args, **changes)
        self.assertEqual(action, "call", why)
        self.assertIn(" checked river call", why)

    def assert_folds(self, hand, *args, **changes):
        self.assertEqual(decide(hand, *args, **changes)[0], "fold")

    def test_real_folds_become_calls(self):
        for hand in (K8, Q7):
            with self.subTest(hole=hand["hole"]):
                self.assert_calls(hand)

    def test_second_pair_pays_up_to_seven_tenths_of_the_pot(self):
        board = "8h Kh Qd 5h 3d"
        self.assert_calls(river("Qc 7s", board, 6800, 16800, 2000))
        self.assert_folds(river("Qc 7s", board, 7400, 17400, 2000))

    def test_top_pair_pays_up_to_the_pot(self):
        self.assert_calls(A5)
        self.assert_folds(dict(A5, pot=22000))

    def test_the_price_uses_the_upper_bound_of_the_debt(self):
        self.assert_folds(A5, owed_high=14000)

    def test_a_bet_above_twelve_blinds_folds(self):
        self.assert_calls(dict(K8, bb=1100))
        self.assert_folds(dict(K8, bb=1000))

    def test_a_third_pair_keeps_the_fold(self):
        self.assert_folds(river("Jd 8d", "3c Ks Qc Jc 9d", 6000, 18000, 2000))

    def test_four_to_a_flush_or_a_straight_keeps_the_fold(self):
        self.assert_folds(river("Kd 8d", "3c Ks 7c Jc 9c", 6500, 19450, 2000))
        self.assert_folds(river("Kd 2d", "Tc Ks Qc Js 4d", 11000, 23950, 2000))

    def test_both_our_checks_are_required(self):
        self.assert_folds(K8, checked_this_street=False)
        self.assert_folds(K8, prev_street_action="raise")
        self.assert_folds(K8, prev_street_action="call")
        self.assert_folds(K8, prev_street_action=None)

    def test_refusals_keep_the_fold(self):
        cases = {
            "nit": dict(villain="nit"),
            "regular": dict(villain="reg"),
            "regular seat": dict(raise_allin_kinds={"TR": "reg"}),
            "unconfirmed seat": dict(raise_allin_kinds={"TR": "unconfirmed"}),
            "debt unread": dict(owed_high=None),
            "amount conflict": dict(amount_conflict=True),
            "stack conflict": dict(hero_stack_conflict=True),
            "pot conflict": dict(pot_conflict=True),
            "our chips raised": dict(hero_bet_low=2000),
            "second opponent": dict(pots={"all_in": ["TR", "BL"]}),
        }
        for hand in (K8, Q7):
            for name, changes in cases.items():
                with self.subTest(case=name, hole=hand["hole"]):
                    self.assert_folds(hand, **changes)

    def test_multiway_keeps_the_fold(self):
        self.assert_folds(K8, 2, raise_allin_kinds={"TR": None, "BL": None})

    def test_the_range_model_below_the_price_keeps_the_fold(self):
        model = dict(
            known=True,
            hole=K8["hole"],
            board=K8["board"],
            equity=0.35,
            stderr_equity=0.005,
            assumptions={"TR": {"actions": [{"street": "river", "action": "bet"}]}},
        )
        self.assert_folds(K8, equity=model)
        self.assert_calls(K8, equity=dict(model, equity=0.65))

    def test_the_call_is_reported_in_russian(self):
        self.assertIn(facing_bet.CHECKED_RIVER_CALL, {r[2] for r in rule_report.RULES})
        self.assertIn("после наших чеков", hand_story.reason(decide(K8)[1]))


if __name__ == "__main__":
    unittest.main()
