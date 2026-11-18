"""A cheap re-raise of our raise that the journal cannot prove is still called (agreed 2026-11-18)."""

import unittest

from pokerbot.poker import strategy

KJ = dict(aggressor=True, villain="station", shown_call=7250)


class UnprovenCheapReraiseTest(unittest.TestCase):
    def test_ksjs_calls_a_station_reraise_at_twenty_percent(self):
        # 18.11 15:03: our 4000 from the SB was re-raised to 7250; we folded 3245 into 12650.
        action, why, _ = strategy.preflop(["Ks", "Js"], 3245, 500, "SB", 5, 12650, KJ)
        self.assertEqual(action, "call", why)
        self.assertIn("cheap unproven reraise price20%", why)

    def test_tt_calls_at_nine_percent(self):
        # 14.11 13:09 TT in the SB folded 2.5 BB at 9% with gaps in the journal.
        ctx = dict(aggressor=True, shown_call=4000)
        action, _, _ = strategy.preflop(["Ts", "Tc"], 1250, 500, "SB", 5, 12650, ctx)
        self.assertEqual(action, "call")

    def test_a_dearer_or_bigger_reraise_still_folds(self):
        dear = strategy.preflop(["Ks", "Js"], 4000, 500, "SB", 5, 12000, KJ)
        self.assertEqual(dear[0], "fold")  # 25%
        big = strategy.preflop(["Ks", "Js"], 5500, 500, "SB", 5, 30000, KJ)
        self.assertEqual(big[0], "fold")  # 15%, but 11 BB

    def test_read_shallow_depth_and_all_in_keep_their_rules(self):
        shallow = strategy.preflop(
            ["Ks", "Js"], 3245, 500, "SB", 5, 12650, dict(KJ, eff=30000)
        )
        self.assertEqual(shallow[0], "fold")
        self.assertIsNone(
            strategy.unproven_cheap_reraise_call(
                3245, 12650, 500, dict(KJ, villain_allin=True)
            )
        )

    def test_an_unread_all_in_badge_folds(self):
        # Review 2026-11-18: a badge with an unread bet leaves villain_allin False.
        action, _, _ = strategy.preflop(
            ["Ks", "Js"], 3245, 500, "SB", 5, 12650, dict(KJ, all_in_signal=True)
        )
        self.assertEqual(action, "fold")

    def test_the_engine_passes_a_badge_with_an_unread_bet(self):
        from pokerbot.engine import loop, tracking

        raw = {
            "ME": {"stack": 100000, "stack_step": 1, "bet": 4000, "cards": True},
            "BL": {"stack": None, "bet": None, "cards": True, "badge": "allin"},
        }
        self.assertFalse(tracking.allin_call_values(raw, 3245, 500)["villain_allin"])
        self.assertEqual(tracking.allin_call_values(raw, 3245, 500)["live_behind"], 0)
        self.assertTrue(loop._all_in_signal(None, raw, ["BL"]))

    def test_a_nit_still_folds(self):
        action, _, _ = strategy.preflop(
            ["Ks", "Js"], 3245, 500, "SB", 5, 12650, dict(KJ, villain="nit")
        )
        self.assertEqual(action, "fold")


if __name__ == "__main__":
    unittest.main()
