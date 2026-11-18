"""One-pair low-SPR responses and the separate cheap call, checked on real history hands.

17 Nov: low SPR alone no longer turns a one-pair response into a shove. A later fold does not
prove that the earlier call was bad. Cheap wide call: any pair, or before the river a card above the
board, calls up to 8% of the final pot (5% stays unconditional) when the bet is not a raise of our bet,
no nit bet and no range model judges the hand instead."""

import unittest

from pokerbot.poker import strategy as st


def postflop(hole, board, pot, call, opponents, aggressor=True, **ctx):
    context = dict(eff=None, eff_low=None, villain=None, live_behind=0, bb=500)
    context.update(ctx)
    return st.postflop(hole, board, call, pot, aggressor, opponents, context)


def bound(hole, board, upper, seat="TL"):
    return dict(known=True, upper=upper, hole=hole, board=board, opponents=[seat])


RAISED = dict(bet_delivered_this_street=True, raised_this_street=True)

# 16.11 02:07 ThTc bet 2c-4s-3c, was raised and called 12550 into 62450 with 78298 at most behind,
# then folded 37500 on the Qc turn: -71.1 BB.
TT_HAND = (["Th", "Tc"], ["2c", "4s", "3c"])
TT = dict(pot=62450, call=12550, eff_low=78000, stack_bound=bound(*TT_HAND, 78298))


class TestCommittedReraise(unittest.TestCase):
    def test_tt_keeps_the_call_at_low_spr(self):
        action, why, size = postflop(*TT_HAND, opponents=1, **TT, **RAISED)
        self.assertEqual((action, size), ("call", 0))
        self.assertNotIn("committed spr", why)

    def test_aa_raised_on_a_king_keeps_the_existing_price_limit(self):
        # 15.11 15:01 AhAd bet 2d-4c-Kh, faced 15275 into 30150 with 19099 at most behind and folded.
        hand = (["Ah", "Ad"], ["2d", "4c", "Kh"])
        action, _, size = postflop(
            *hand,
            pot=30150,
            call=15275,
            opponents=1,
            eff_low=18726,
            stack_bound=bound(*hand, 19099),
            **RAISED,
        )
        self.assertEqual((action, size), ("fold", 0))

    def test_top_pair_good_kicker_keeps_the_call(self):
        # 15.11 06:40 AsKd on Ks-Jh-7c called 3135 into 15550 with 15199 at most behind (+40 BB).
        hand = (["As", "Kd"], ["Ks", "Jh", "7c"])
        action, _, _ = postflop(
            *hand,
            pot=15550,
            call=3135,
            opponents=1,
            stack_bound=bound(*hand, 15199),
            **RAISED,
        )
        self.assertEqual(action, "call")

    def test_a_read_effective_stack_alone_does_not_force_a_shove(self):
        action, _, size = postflop(
            *TT_HAND, pot=62450, call=12550, opponents=1, eff=70000, **RAISED
        )
        self.assertEqual((action, size), ("call", 0))

    def test_the_all_in_is_tried_once_per_street(self):
        # Review 2026-11-16: a cancelled All-in panel must not be retried until the turn timer folds.
        action, _, _ = postflop(
            *TT_HAND, opponents=1, **TT, **RAISED, allin_attempted_this_street=True
        )
        self.assertEqual(action, "call")

    def test_the_raisers_total_does_not_force_a_spr_shove(self):
        # Review 2026-11-16: eff counts our 10000 street bet; the raise to 22550 leaves 67450 (SPR 0.90),
        # the increment alone would leave 77450 (1.03) and miss the rule.
        action, why, _ = postflop(
            *TT_HAND,
            pot=62450,
            call=12550,
            opponents=1,
            eff=90000,
            shown_call=22550,
            **RAISED,
        )
        self.assertEqual(action, "call")
        self.assertNotIn("committed spr", why)

    def test_a_one_card_flush_is_not_one_pair(self):
        # classify() calls a one-card flush on a four-flush turn "pair_top"; the rule is for pairs.
        hand = (["6h", "2c"], ["Kh", "9h", "5h", "Th"])
        self.assertEqual(st.classify(*hand), "pair_top")
        action, why, _ = postflop(
            *hand, pot=62450, call=12550, opponents=1, eff=60000, **RAISED
        )
        self.assertNotIn("committed", why)

    def test_deeper_than_the_pot_keeps_the_old_call(self):
        hand = TT_HAND
        action, _, _ = postflop(
            *hand, pot=62450, call=12550, opponents=1, eff=150000, **RAISED
        )
        self.assertEqual(action, "call")

    def test_only_a_lower_bound_is_no_proof(self):
        action, _, _ = postflop(
            *TT_HAND, pot=62450, call=12550, opponents=1, eff_low=78000, **RAISED
        )
        self.assertEqual(action, "call")

    def test_bet_not_delivered_or_multiway_keeps_the_old_call(self):
        for extra in (
            dict(opponents=1, raised_this_street=True),
            dict(opponents=2, **RAISED),
        ):
            with self.subTest(**extra):
                action, _, _ = postflop(*TT_HAND, **TT, **extra)
                self.assertEqual(action, "call")

    def test_villain_types_and_all_in_keep_their_rules(self):
        for extra, expected in (
            (dict(villain="station"), "fold"),
            (dict(villain="reg"), "fold"),
            (dict(villain="nit"), "call"),
            (dict(villain_allin=True), "call"),
        ):
            with self.subTest(**extra):
                action, _, _ = postflop(*TT_HAND, opponents=1, **TT, **RAISED, **extra)
                self.assertEqual(action, expected)

    def test_weak_kicker_keeps_folding(self):
        # 15.11 12:50 Ac9s on Jd-Ah-Qs-6s: raised on the turn with 32899 at most behind.
        hand = (["Ac", "9s"], ["Jd", "Ah", "Qs", "6s"])
        action, _, _ = postflop(
            *hand,
            pot=34450,
            call=6305,
            opponents=1,
            aggressor=False,
            stack_bound=bound(*hand, 32899),
            **RAISED,
        )
        self.assertEqual(action, "fold")

    def test_river_is_left_to_the_river_rules(self):
        hand = (["Th", "Tc"], ["2c", "4s", "3c", "8d", "9h"])
        action, _, _ = postflop(
            *hand, pot=62450, call=12550, opponents=1, eff=60000, **RAISED
        )
        self.assertNotEqual(action, "allin")


class TestCheapCall(unittest.TestCase):
    def test_tt_calls_a_tiny_river_all_in(self):
        # 13.11 20:44 TsTc on 3d-7s-8c-3c-Qs folded 5730 into 95650 (5.7%): -55.9 BB.
        action, why, _ = postflop(
            ["Ts", "Tc"],
            ["3d", "7s", "8c", "3c", "Qs"],
            pot=95650,
            call=5730,
            opponents=2,
        )
        self.assertEqual(action, "call")
        self.assertIn("cheap wide price5.7%", why)

    def test_a_caller_shown_live_behind_us_is_allowed(self):
        # The real 20:44 frame: K/M bet labels kept the all-in and its caller live (live_behind=2).
        action, _, _ = postflop(
            ["Ts", "Tc"],
            ["3d", "7s", "8c", "3c", "Qs"],
            pot=95650,
            call=5730,
            opponents=2,
            live_behind=2,
        )
        self.assertEqual(action, "call")

    def test_the_wide_band_keeps_the_agreed_limits(self):
        hand = (["Ts", "Tc"], ["3d", "7s", "8c", "3c", "Qs"])
        for extra in (
            dict(villain="nit"),
            dict(bet_delivered_this_street=True),
        ):
            with self.subTest(**{k: str(v) for k, v in extra.items()}):
                action, _, _ = postflop(
                    *hand, pot=95650, call=5730, opponents=2, **extra
                )
                self.assertEqual(action, "fold")
        # A known range model no longer folds a pair of ours at 5.7% (2026-11-18).
        action, why, _ = postflop(
            *hand,
            pot=95650,
            call=5730,
            opponents=2,
            equity=dict(known=True, equity=0.05),
        )
        self.assertEqual(action, "call")
        self.assertIn("cheap pair", why)

    def test_five_percent_and_below_keeps_the_old_rule(self):
        # The 2026-11-07 rule is unchanged: 2.4% calls even against a nit.
        action, why, _ = postflop(
            ["Ac", "Kh"],
            ["2h", "4h", "Qd"],
            pot=504500,
            call=12600,
            opponents=2,
            villain="nit",
        )
        self.assertEqual(action, "call")
        self.assertIn("cheap price", why)

    def test_overcards_call_a_cheap_turn_bet(self):
        # 13.11 15:57 AcQs on 3d-6c-Ts-Td folded 743 into 10650 (6.5%).
        action, _, _ = postflop(
            ["Ac", "Qs"],
            ["3d", "6c", "Ts", "Td"],
            pot=10650,
            call=743,
            opponents=2,
            bb=200,
            eff_low=8735,
        )
        self.assertEqual(action, "call")

    def test_a_pair_calls_up_to_ten_percent(self):
        # 15.11 13:07 9s9d on Qc-4c-Ks-8h-6h folded 4480 into 48050 (8.5%); since 2026-11-18 a
        # pair of ours calls up to 10% (it lost to QsTh: the audit counts such losses too).
        action, why, _ = postflop(
            ["9s", "9d"],
            ["Qc", "4c", "Ks", "8h", "6h"],
            pot=48050,
            call=4480,
            opponents=2,
            eff_low=47150,
        )
        self.assertEqual(action, "call")
        self.assertIn("cheap pair", why)

    def test_above_ten_percent_still_folds(self):
        action, _, _ = postflop(
            ["9s", "9d"],
            ["Qc", "4c", "Ks", "8h", "6h"],
            pot=48050,
            call=5500,
            opponents=2,
            eff_low=47150,
        )
        self.assertEqual(action, "fold")  # 10.3%


if __name__ == "__main__":
    unittest.main()
