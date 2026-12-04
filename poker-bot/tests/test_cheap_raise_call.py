"""One pair calls a raise of our bet at a price up to 10% (agreed with the user 2026-12-04).

Two real folds 22.11 (archive history 18-24.11, decision events and their frames). K♥T♥ on 6♦7♥K♣
folded 325 into 18 850 as "raised by station": a station shoved a few chips over our bet while another
player who had called it stayed live, so the 26.11 all-in proof (call_bounds.raise_allin_proof) cannot
apply. A♦J♣ on A♣T♦3♦3♣ folded 1 115 into 12 250 as "weak kicker raised on turn"; since 27.11 its
frames prove the heads-up all-in and allin_raise_pair_call calls it, so here it stands for the same raise
without that proof. The frames prove the debt: owed_high 334 and 1 124.
"""

import unittest

from pokerbot.poker import facing_bet, rule_report, session_report, strategy

AJ = dict(
    hole=["Ad", "Jc"],
    board=["Ac", "Td", "3d", "3c"],
    call=1115,
    pot=12250,
    opponents=1,
    ctx={
        "eff": None,
        "eff_low": None,
        "villain": None,
        "owed_high": 1124,
        "owed_low": 1096,
        "raise_allin_kinds": {"BR": None},
        "hero_stack_low": 28700,
        "hero_covers": True,
        "villain_allin": True,
        "allin_badge_max": True,
        "amount_conflict": False,
        "raise_allin_proof": None,
        "bet_delivered_this_street": True,
        "equity": {"known": False},
    },
)
KT = dict(
    hole=["Kh", "Th"],
    board=["6d", "7h", "Kc"],
    call=325,
    pot=18850,
    opponents=2,
    ctx={
        "eff": None,
        "eff_low": 52365,
        "villain": "station",
        "owed_high": 334,
        "owed_low": 306,
        "raise_allin_kinds": {"TL": "station", "BL": None},
        "hero_stack_low": 58900,
        "hero_covers": True,
        "villain_allin": True,
        "allin_badge_max": True,
        "amount_conflict": False,
        "raise_allin_proof": None,
        "bet_delivered_this_street": True,
        "equity": {"known": False},
    },
)
BB = 200


def decide(spot, **changes):
    ctx = {**spot["ctx"], **changes}
    return strategy.decide(
        spot["hole"],
        spot["board"],
        spot["call"],
        spot["pot"],
        BB,
        opponents=spot["opponents"],
        ctx=ctx,
    )


class TestCheapRaiseCall(unittest.TestCase):
    def test_the_two_real_folds_call(self):
        for name, spot, price in (("AJ", AJ, "price8.4%"), ("KT", KT, "price1.7%")):
            with self.subTest(name):
                action, why, _ = decide(spot)
                self.assertEqual(action, "call", why)
                self.assertIn(facing_bet.CHEAP_RAISE_CALL + " " + price, why)

    def test_the_reason_names_the_overridden_fold(self):
        self.assertTrue(decide(AJ)[1].endswith(" over weak kicker raised on turn"))
        self.assertTrue(decide(KT)[1].endswith(" over raised by station"))

    def test_the_session_report_names_the_rule(self):
        event = {"street": "flop", "why": decide(KT)[1]}
        self.assertEqual(
            session_report._decision_reason(event),
            "колл пары на дешёвый рейз нашей ставки",
        )

    def test_a_label_below_the_proven_debt_keeps_the_fold(self):
        spot = dict(KT, call=90, pot=200000)
        action, why, _ = decide(spot, owed_low=8990, owed_high=9000, eff_low=None)
        self.assertEqual(action, "fold")
        self.assertIn("raised by station", why)

    def test_a_label_above_the_proven_debt_keeps_the_fold(self):
        self.assertEqual(decide(KT, owed_low=200, owed_high=300)[0], "fold")

    def test_a_regular_or_nit_anywhere_in_the_hand_keeps_the_fold(self):
        for name, spot, kinds in (
            ("AJ reg", AJ, {"BR": "reg"}),
            ("KT nit", KT, {"TL": "station", "BL": "nit"}),
            ("KT reg", KT, {"TL": "station", "BL": "reg"}),
        ):
            with self.subTest(name):
                self.assertEqual(decide(spot, raise_allin_kinds=kinds)[0], "fold")

    def test_unconfirmed_seats_still_call(self):
        kinds = {"TL": "station", "BL": "unconfirmed"}
        self.assertEqual(decide(KT, raise_allin_kinds=kinds)[0], "call")

    def test_missing_seat_kinds_keep_the_fold(self):
        self.assertEqual(decide(KT, raise_allin_kinds=None)[0], "fold")

    def test_range_model_below_the_price_keeps_the_fold(self):
        model = {
            "known": True,
            "hole": KT["hole"],
            "board": KT["board"],
            "equity": 0.05,
            "stderr_equity": 0.01,
            "assumptions": {
                "TL": {"actions": [{"street": "flop"}]},
                "BL": {"actions": [{"street": "flop"}]},
            },
        }
        self.assertEqual(decide(KT, equity=model)[0], "fold")

    def test_a_price_above_ten_percent_keeps_the_fold(self):
        spot = dict(KT, call=2200)
        action, why, _ = decide(spot, owed_low=2190, owed_high=2209)
        self.assertEqual(action, "fold")
        self.assertIn("raised by station", why)

    def test_the_proven_debt_counts_over_a_smaller_label(self):
        action, why, _ = decide(KT, owed_high=3000)
        self.assertEqual(action, "fold")
        self.assertIn("raised by station", why)

    def test_unread_bets_keep_the_fold(self):
        for name, spot in (("AJ", AJ), ("KT", KT)):
            with self.subTest(name):
                self.assertEqual(decide(spot, owed_high=None)[0], "fold")

    def test_disputed_amounts_keep_the_fold(self):
        self.assertEqual(decide(KT, amount_conflict=True)[0], "fold")

    def test_a_regulars_raise_keeps_the_fold(self):
        action, why, _ = decide(KT, villain="reg")
        self.assertEqual(action, "fold")
        self.assertIn("raised by reg", why)

    def test_the_one_pair_cap_keeps_the_fold(self):
        spot = dict(KT, call=9000, pot=200000)
        action, _, _ = decide(spot, owed_low=8990, owed_high=9000, eff_low=None)
        self.assertEqual(action, "fold")

    def test_the_rule_is_listed_in_the_report(self):
        row = next(r for r in rule_report.RULES if r[0] == "cheap_raise_call")
        self.assertEqual(row[2], facing_bet.CHEAP_RAISE_CALL)
        self.assertEqual(row[3], ("call",))


if __name__ == "__main__":
    unittest.main()
