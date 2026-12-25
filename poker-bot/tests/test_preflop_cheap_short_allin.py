"""Preflop folds that became calls (agreed 2026-11-21), on the logged hands of 19-21 Nov."""

import unittest
from types import SimpleNamespace
from unittest import mock

from pokerbot.engine import tracking
from pokerbot.engine.state import SessionState
from pokerbot.poker import session_report, strategy


def decide(hole, call, pot, bb, pos, aggressor=False, opponents=2, size=5, **ctx):
    return strategy.decide(
        list(hole), [], call, pot, bb, pos, size, aggressor, opponents, ctx
    )


class CheapPriceTests(unittest.TestCase):
    def test_kq_btn_short_reshove_19_11(self):
        action, why, _ = decide(
            ("Ks", "Qc"),
            485,
            10450,
            500,
            "BTN",
            aggressor=True,
            eff_low=64766,
            shown_call=3500,
        )
        self.assertEqual(action, "call")
        self.assertIn("cheap price4%", why)

    def test_kq_mp_short_reshove_21_11(self):
        action, why, _ = decide(
            ("Kh", "Qd"), 295, 6195, 200, "MP", True, 4, shown_call=1290, eff_low=27445
        )
        self.assertEqual(action, "call")
        self.assertIn("cheap price", why)

    def test_j8_bb_tiny_raise_21_11(self):
        result = decide(
            ("Jd", "8h"), 47, 1185, 200, "BB", shown_call=247, eff_low=15601
        )
        self.assertEqual(result[0], "call")

    def test_price_above_eight_percent_keeps_the_fold(self):
        self.assertEqual(
            decide(("7h", "4c"), 250, 1745, 500, "SB", shown_call=500)[0], "fold"
        )
        result = decide(("Ks", "Qc"), 1000, 10450, 500, "BTN", True, shown_call=4015)
        self.assertEqual(result[0], "fold")

    def test_capped_call_below_a_blind_still_faces_a_raise(self):
        pots = dict(known=True, call_cost=5, eligible_pot_before_call=160)
        result = decide(
            ("7h", "2c"), 5, 160, 100, "SB", shown_call=55, street_call=550, pots=pots
        )
        self.assertEqual(result[0], "call")

    def test_all_in_call_is_priced_by_the_eligible_pot(self):
        pots = dict(known=True, call_cost=1000, eligible_pot_before_call=5250)
        result = decide(
            ("7h", "2c"), 1000, 30750, 500, "BB", shown_call=10000, pots=pots
        )
        self.assertEqual(result[0], "fold")
        result = decide(("7h", "2c"), 1000, 30750, 500, "BB", shown_call=10000)
        self.assertEqual(result[0], "fold")
        result = decide(
            ("7h", "2c"),
            1000,
            30750,
            500,
            "BB",
            shown_call=10000,
            hero_stack_low=50000,
        )
        self.assertEqual(result[0], "call")

    def test_chips_in_front_do_not_cover(self):
        result = decide(
            ("7h", "2c"), 13400, 175000, 500, "BB", shown_call=17000, eff_low=6500
        )
        self.assertEqual(result[0], "fold")

    def test_cover_must_exceed_the_payment_upper_bound(self):
        result = decide(
            ("7h", "2c"),
            95000,
            1205000,
            5000,
            "BB",
            shown_call=100000,
            hero_stack_low=95200,
        )
        self.assertEqual(result[0], "fold")
        result = decide(
            ("7h", "2c"),
            95000,
            1205000,
            5000,
            "BB",
            shown_call=100000,
            hero_stack_low=97000,
            owed_high=395000,
        )
        self.assertEqual(result[0], "fold")

    def test_rounded_total_before_chips_in_front(self):
        result = decide(
            ("7h", "2c"), 500, 11500, 500, "BB", shown_call=1000, eff_low=1007
        )
        self.assertEqual(result[0], "fold")

    def test_conflicting_stack_read_proves_no_cover(self):
        result = decide(
            ("7h", "2c"),
            1000,
            31500,
            500,
            "BB",
            shown_call=1500,
            hero_stack_low=15200,
            hero_stack_conflict=True,
        )
        self.assertEqual(result[0], "fold")

    def test_amount_conflict_keeps_the_fold(self):
        result = decide(
            ("7h", "2c"),
            100,
            9000,
            500,
            "BB",
            shown_call=6000,
            eff_low=60000,
            amount_conflict=True,
        )
        self.assertEqual(result[0], "fold")
        pots = dict(known=True, call_cost=100, eligible_pot_before_call=9000)
        result = decide(
            ("7h", "2c"),
            100,
            9000,
            500,
            "BB",
            shown_call=6000,
            amount_conflict=True,
            pots=pots,
        )
        self.assertEqual(result[0], "call")

    def test_call_mismatch_needs_the_frame_debt(self):
        pots = dict(known=False, reasons=["call_mismatch"])
        kwargs = dict(shown_call=350, eff_low=60000, pots=pots)
        result = decide(("7h", "2c"), 100, 1250, 500, "SB", **kwargs)
        self.assertEqual(result[0], "fold")
        result = decide(
            ("7h", "2c"), 100, 1250, 500, "SB", owed_low=440, owed_high=459, **kwargs
        )
        self.assertEqual(result[0], "fold")
        pots = dict(known=False, reasons=["call_mismatch", "pot_mismatch"])
        result = decide(
            ("Kh", "Qd"),
            295,
            6195,
            200,
            "MP",
            True,
            4,
            shown_call=1290,
            eff_low=27445,
            pots=pots,
            owed_low=281,
            owed_high=299,
        )
        self.assertEqual(result[0], "call")

    def test_ledger_owed_detects_the_raise(self):
        pots = dict(
            known=True, call_cost=5, eligible_pot_before_call=160, street_call=550
        )
        result = decide(("7h", "2c"), 5, 160, 100, "SB", shown_call=55, pots=pots)
        self.assertEqual(result[0], "call")

    def test_unraised_pot_keeps_its_chart(self):
        result = decide(
            ("7h", "2c"), 250, 3250, 500, "SB", opponents=6, size=9, shown_call=500
        )
        self.assertEqual(result[0], "fold")

    def test_small_pairs_stay_out(self):
        result = decide(
            ("2h", "2c"), 47, 1185, 200, "BB", shown_call=247, villain_allin=True
        )
        self.assertEqual(result[0], "fold")

    def test_unknown_pot_or_call_never_calls(self):
        for call, pot in ((485, 0), (485, None), (0, 10450)):
            with self.subTest(call=call, pot=pot):
                result = decide(
                    ("Ks", "Qc"), call, pot, 500, "BTN", True, shown_call=3500
                )
                self.assertNotEqual(result[0], "call")

    def test_raises_keep_priority(self):
        action = decide(
            ("Ah", "Ad"), 485, 10450, 500, "BTN", True, eff=60000, shown_call=3500
        )[0]
        self.assertIn(action, ("raise", "allin"))


class ShortAllinTests(unittest.TestCase):
    BASE = dict(call=2740, pot=3485, bb=500, pos="BTN", eff_low=35300, owed_high=2749)

    def act(self, hole=("8d", "8c"), **changes):
        args = dict(self.BASE, **changes)
        call, pot, bb, pos = (args.pop(k) for k in ("call", "pot", "bb", "pos"))
        return decide(hole, call, pot, bb, pos, opponents=3, **args)

    def test_88_btn_vs_short_shove_two_behind_19_11(self):
        action, why, _ = self.act(allin_badge_max=True)
        self.assertEqual(action, "call")
        self.assertIn("vs short allin price44%", why)

    def test_guards(self):
        self.assertEqual(self.act(allin_badge_max=True, villain="nit")[0], "fold")
        self.assertEqual(self.act()[0], "fold")
        result = self.act(allin_badge_max=True, call=5100, pot=6000, owed_high=5100)
        self.assertEqual(result[0], "fold")
        for hole in (("6d", "6c"), ("Ad", "Tc")):
            self.assertEqual(self.act(hole, allin_badge_max=True)[0], "fold")
        for hole in (("7d", "7c"), ("Ad", "Jc"), ("Kd", "Qd")):
            self.assertEqual(self.act(hole, allin_badge_max=True)[0], "call")

    def test_limit_uses_the_uncapped_amount_owed(self):
        result = self.act(("Ad", "Jc"), allin_badge_max=True, call=4000, owed_high=6000)
        self.assertEqual(result[0], "fold")
        self.assertEqual(self.act(allin_badge_max=True, owed_high=None)[0], "fold")

    def test_call_above_the_read_bets_is_rejected(self):
        result = self.act(allin_badge_max=True, call=6000, pot=7000, owed_high=2749)
        self.assertEqual(result[0], "fold")

    def test_rounded_tie_via_villain_allin_does_not_call(self):
        self.assertEqual(self.act(villain_allin=True)[0], "fold")

    def test_amount_conflict_blocks_the_short_allin_call(self):
        self.assertEqual(
            self.act(allin_badge_max=True, amount_conflict=True)[0], "fold"
        )

    def test_short_or_unknown_depth_keeps_push_fold(self):
        self.assertEqual(self.act(allin_badge_max=True, eff_low=5500)[0], "fold")
        self.assertEqual(self.act(allin_badge_max=True, eff_low=None)[0], "fold")


class AllinBadgeTests(unittest.TestCase):
    def raw(self):
        return {
            "ME": dict(stack=None, stack_step=1000, bet=0),
            "BR": dict(cards=True, badge="allin", stack=2740, bet=2740),
            "BL": dict(cards=True, badge=None, stack=35400, bet=250),
            "TL": dict(cards=True, badge=None, stack=9500, bet=500),
        }

    def test_badge_on_biggest_bet_despite_stack_read(self):
        raw = self.raw()
        result = tracking.allin_call_values(raw, 2740, 500)
        self.assertTrue(result["allin_badge_max"])
        self.assertEqual(result["owed_high"], 2740)
        self.assertFalse(result["villain_allin"])
        raw["BR"]["bet"] = 400
        self.assertFalse(tracking.allin_call_values(raw, 2740, 500)["allin_badge_max"])

    def test_rounded_tie_gives_no_signal(self):
        raw = self.raw()
        raw["BR"].update(bet=2750, bet_step=10)
        raw["TL"].update(bet=2750, bet_step=10)
        self.assertFalse(tracking.allin_call_values(raw, 2750, 500)["allin_badge_max"])
        raw["BR"].update(bet=2740, bet_step=1)
        raw["TL"].update(bet=2740, bet_step=1)
        self.assertTrue(tracking.allin_call_values(raw, 2740, 500)["allin_badge_max"])

    def test_unread_bet_gives_no_signal(self):
        raw = self.raw()
        raw["TL"]["bet"] = None
        self.assertFalse(tracking.allin_call_values(raw, 2740, 500)["allin_badge_max"])
        raw = self.raw()
        raw["BR"]["bet_step"] = 0
        self.assertFalse(tracking.allin_call_values(raw, 2740, 500)["allin_badge_max"])

    def test_no_bet_bounds_does_not_crash(self):
        frame = SimpleNamespace(
            _bot_call_seats={
                "ME": dict(stack=200000, bet=None, bet_step=0),
                "BR": dict(cards=True, badge="allin", stack=0, bet=2740, bet_step=0),
            }
        )
        ctx = tracking.allin_call_context(SessionState(), frame, 2740, 500)
        self.assertFalse(ctx["allin_badge_max"])

    def test_tied_nit_clears_the_signal(self):
        frame = SimpleNamespace(
            _bot_call_seats={
                "ME": dict(stack=200000, stack_step=1000, bet=0),
                "TL": dict(cards=True, badge=None, stack=40000, bet=4500),
                "BR": dict(cards=True, badge="allin", stack=0, bet=4500),
            }
        )

        def kind(session, board, raw, seats):
            return "nit" if seats == ["TL"] else None

        with mock.patch.object(tracking, "villain_kind", side_effect=kind):
            ctx = tracking.allin_call_context(SessionState(), frame, 4500, 500)
        self.assertFalse(ctx["allin_badge_max"])
        self.assertTrue(ctx["villain_allin"])

    def test_a_regular_all_in_stays_the_top_bet(self):
        """The caps on repeated raises need the fact, the wide charts stay closed (2026-12-25)."""
        seats = {
            "ME": dict(stack=200000, stack_step=1000, bet=0),
            "BR": dict(cards=True, badge="allin", stack=0, bet=4500),
        }
        with mock.patch.object(tracking, "villain_kind", return_value="reg"):
            ctx = tracking.allin_call_context(
                SessionState(), SimpleNamespace(_bot_call_seats=seats), 4500, 500
            )
            self.assertTrue(ctx["top_bet_allin"])
            self.assertFalse(ctx["allin_badge_max"] or ctx["villain_allin"])
            frame = SimpleNamespace(
                _bot_call_seats=seats, _bot_call_conflicts=["BR:bet:display_mismatch"]
            )
            ctx = tracking.allin_call_context(SessionState(), frame, 4500, 500)
            self.assertFalse(ctx["top_bet_allin"])

    def test_bet_conflict_voids_the_frame_proofs(self):
        frame = SimpleNamespace(
            _bot_call_seats={
                "ME": dict(stack=200000, stack_step=1000, bet=4500),
                "BR": dict(cards=True, badge="allin", stack=0, bet=7500),
            },
            _bot_call_conflicts=["ME:bet:display_mismatch"],
        )
        ctx = tracking.allin_call_context(SessionState(), frame, 3000, 500)
        for key in ("allin_badge_max", "single_raise"):
            self.assertFalse(ctx[key])
        for key in ("owed_high", "top_bet_high", "other_bets_low"):
            self.assertIsNone(ctx[key])
        frame._bot_call_conflicts = ["ME:stack_bet_total_mismatch"]
        ctx = tracking.allin_call_context(SessionState(), frame, 3000, 500)
        self.assertFalse(ctx["allin_badge_max"])
        self.assertTrue(ctx["hero_stack_conflict"])
        frame._bot_call_conflicts = ["BR:stack:display_mismatch"]
        ctx = tracking.allin_call_context(SessionState(), frame, 3000, 500)
        self.assertTrue(ctx["allin_badge_max"])

    def test_nit_badge_clears_the_signal(self):
        frame = SimpleNamespace(
            _bot_call_seats={
                "ME": dict(stack=200000, stack_step=1000, bet=0),
                "BR": dict(cards=True, badge="allin", stack=2740, bet=2740),
            }
        )
        with mock.patch.object(tracking, "villain_kind", return_value="nit"):
            ctx = tracking.allin_call_context(SessionState(), frame, 2740, 500)
        self.assertFalse(ctx["allin_badge_max"])


class BigRaisePairTests(unittest.TestCase):
    def test_jj_sb_vs_station_raise_19_11(self):
        action, why, _ = decide(
            ("Jh", "Jc"),
            2500,
            4495,
            500,
            "SB",
            opponents=4,
            villain="station",
            eff_low=25750,
            shown_call=2750,
            single_raise=True,
            top_bet_high=2759,
            other_bets_low=1500,
        )
        self.assertEqual(action, "call")
        self.assertIn("vs big raise pair", why)

    def test_limits(self):
        one = dict(single_raise=True)
        result = decide(
            ("Th", "Tc"),
            4500,
            6000,
            500,
            "CO",
            top_bet_high=4500,
            other_bets_low=750,
            **one,
        )
        self.assertEqual(result[0], "call")
        result = decide(("Th", "Tc"), 5500, 7000, 500, "CO", top_bet_high=5500, **one)
        self.assertEqual(result[0], "fold")
        for hole, villain in ((("Jh", "Jc"), "nit"), (("9h", "9c"), None)):
            result = decide(
                hole, 2500, 4495, 500, "SB", villain=villain, top_bet_high=2750, **one
            )
            self.assertEqual(result[0], "fold")

    def test_small_open_under_a_3bet_is_two_levels(self):
        bets = {
            "SB": (250, 250),
            "MP": (1000, 1000),
            "CO": (3000, 3000),
            "ME": (500, 500),
        }
        self.assertFalse(tracking.single_raise_level(bets, 500))
        self.assertFalse(
            tracking.single_raise_level(
                {"SB": (2005, 2019), "CO": (12000, 12000)}, 2000
            )
        )
        self.assertFalse(
            tracking.single_raise_level({"SB": (505, 505), "CO": (3000, 3000)}, 500)
        )
        self.assertTrue(
            tracking.single_raise_level({"BB": (2495, 2504), "CO": (9000, 9000)}, 2500)
        )
        result = decide(("Th", "Tc"), 2500, 4750, 500, "BB", opponents=3)
        self.assertEqual(result[0], "fold")
        bets = {
            "TL": (500, 500),
            "TR": (500, 500),
            "BR": (2750, 2759),
            "ME": (250, 250),
            "BL": (500, 500),
        }
        self.assertTrue(tracking.single_raise_level(bets, 500))
        raw = {
            seat: dict(cards=True, bet=low, bet_step=high - low + 1)
            for seat, (low, high) in bets.items()
        }
        self.assertTrue(tracking.allin_call_values(raw, 2500, 500)["single_raise"])
        raw["TL"]["bet"] = None
        self.assertFalse(tracking.allin_call_values(raw, 2500, 500)["single_raise"])

    def test_cold_3bet_is_not_one_raise(self):
        result = decide(("Th", "Tc"), 4500, 6750, 500, "BTN", opponents=3)
        self.assertEqual(result[0], "fold")

    def test_shown_total_after_our_call(self):
        result = decide(("Th", "Tc"), 4500, 9000, 500, "BTN", shown_call=6000)
        self.assertEqual(result[0], "fold")

    def test_full_raise_from_the_frame_not_the_capped_call(self):
        result = decide(
            ("Jh", "Jc"),
            4250,
            6000,
            500,
            "BB",
            shown_call=4750,
            top_bet_high=5500,
            single_raise=True,
        )
        self.assertEqual(result[0], "fold")

    def test_call_the_bets_cannot_explain_folds(self):
        result = decide(
            ("Jh", "Jc"),
            4500,
            5250,
            500,
            "BTN",
            shown_call=4500,
            top_bet_high=2759,
            single_raise=True,
        )
        self.assertEqual(result[0], "fold")
        result = decide(("Th", "Tc"), 4500, 6000, 500, "CO", single_raise=True)
        self.assertEqual(result[0], "fold")

    def test_pot_read_short_of_the_frame_bets(self):
        result = decide(
            ("Jh", "Jc"),
            600,
            750,
            100,
            "BTN",
            shown_call=600,
            top_bet_high=600,
            other_bets_low=750,
            single_raise=True,
        )
        self.assertEqual(result[0], "fold")
        result = decide(
            ("Th", "Tc"), 4500, 6000, 500, "CO", top_bet_high=4500, single_raise=True
        )
        self.assertEqual(result[0], "fold")

    def test_amount_conflict_blocks_tt_jj(self):
        result = decide(
            ("Th", "Tc"),
            4500,
            6000,
            500,
            "CO",
            top_bet_high=4500,
            other_bets_low=750,
            single_raise=True,
            amount_conflict=True,
        )
        self.assertEqual(result[0], "fold")

    def test_rounded_blind_may_hide_a_short_allin(self):
        raw = {
            "ME": dict(cards=True, bet=0),
            "SB": dict(cards=True, badge="allin", stack=0, bet=2500, bet_step=10),
            "CO": dict(cards=True, bet=15000),
        }
        self.assertFalse(tracking.allin_call_values(raw, 15000, 2500)["single_raise"])
        raw["SB"]["badge"] = None
        self.assertTrue(tracking.allin_call_values(raw, 15000, 2500)["single_raise"])

    def test_call_over_a_third_of_depth_folds(self):
        result = decide(("Jh", "Jc"), 5000, 6500, 500, "BTN", eff=7000)
        self.assertEqual(result[0], "fold")


class SessionReportTests(unittest.TestCase):
    def test_labels_stay_on_preflop(self):
        reason = session_report._decision_reason
        preflop = reason({"street": "preflop", "why": "KQo BTN cheap price4%"})
        flop = reason({"street": "flop", "why": "weak flop dry vs1 cheap price2%"})
        self.assertIn("8%", preflop)
        self.assertNotIn("префлоп", flop)
        short = reason({"street": "preflop", "why": "88 BTN vs short allin price44%"})
        self.assertNotEqual(short, "правило короткого стека")


if __name__ == "__main__":
    unittest.main()
