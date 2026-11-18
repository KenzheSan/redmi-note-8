"""Unknown-depth pot control approved on 2026-11-12; real AA/KK boards."""

import unittest
from copy import deepcopy

from pokerbot.poker import ranges, strategy, varied_lines
from tests.test_varied_lines import baseline, context


class TestUnknownDepthPotControl(unittest.TestCase):
    def scene(self, **changes):
        value = context(
            hole=["As", "Ah"],
            board=["Kd", "Qc", "7h"],
            pot_low=4025,
            bb=200,
            eff=None,
            eff_low=None,
            # 12.11 10:49 AsAh: our own stack read 53.5K (step 100) on that frame.
            hero_stack_low=53450,
            opponents=["BL", "TL", "TR"],
            history_complete=False,
            # Since 2026-11-17 the old half-pot, third-of-depth sizing is kept for a nit or
            # regular; other opponents are covered in test_pot_control_sizing.
            villain="nit",
        )
        value.update(changes)
        return value

    def evaluate(self, original=None, **changes):
        return varied_lines.evaluate(
            self.scene(**changes),
            baseline("raise", 3018) if original is None else original,
        )

    def test_real_aa_multiway_flop_keeps_half_pot_value(self):
        result = self.evaluate()
        self.assertEqual(
            (result["action"], result["amount"], result["max_amount"]),
            ("raise", 2012, 2666),
        )
        self.assertEqual(
            result["reasons"], ["one_pair_bounded", "depth_unknown_absolute_cap"]
        )

    def test_real_kk_overpair_uses_same_absolute_cap(self):
        result = self.evaluate(
            hole=["Ks", "Kc"],
            board=["5c", "3s", "7d"],
            bb=5000,
            pot_low=44950,
            hero_stack_low=352500,  # 6d90334d94ec:58 seq33 read our stack as 353K
            original=baseline("raise", 33712),
        )
        self.assertEqual(result["action"], "raise")
        self.assertEqual(result["amount"], 22475)
        self.assertLessEqual(result["amount"], 44950 // 2)
        self.assertLessEqual(
            result["amount"], (ranges.ONE_PAIR_MAX_BB * 5000 // 3) * 95 // 100
        )

    def test_absolute_cap_and_existing_executor_cap_bind(self):
        result = self.evaluate(pot_low=100000, original=baseline("allin", 50000))
        self.assertEqual(
            (result["action"], result["amount"], result["max_amount"]),
            ("raise", 2532, 2666),
        )
        result = self.evaluate(original=baseline("raise", 3018, 1000))
        self.assertEqual((result["amount"], result["max_amount"]), (950, 1000))

    def test_read_lower_depth_preserves_previous_cap_and_reason(self):
        for changes in (
            {"eff": 1500},
            {"eff": 2000, "eff_low": 1500},
        ):
            with self.subTest(changes=changes):
                result = self.evaluate(**changes)
                self.assertEqual(
                    (result["action"], result["amount"], result["max_amount"]),
                    ("raise", 475, 500),
                )
                self.assertEqual(result["reasons"], ["one_pair_bounded"])

    def test_a_short_lower_bound_does_not_shrink_the_absolute_cap(self):
        # 2026-11-18: eff_low only says "at least"; 13 of 17 such top-pair bets on 13-18.11 went
        # below 30% of the pot (1385 into 112500). 1500 here gave 475 into 4025.
        result = self.evaluate(eff_low=1500)
        self.assertEqual(
            (result["action"], result["amount"], result["max_amount"]),
            ("raise", 2012, 2666),
        )
        self.assertEqual(
            result["reasons"], ["one_pair_bounded", "depth_unknown_absolute_cap"]
        )

    def test_a_deep_lower_bound_still_raises_the_absolute_limit(self):
        result = self.evaluate(eff_low=90000)
        self.assertEqual(result["max_amount"], 30000)
        self.assertEqual(result["reasons"], ["one_pair_bounded", "depth_lower_bound"])

    def test_limit_depth(self):
        # A read eff wins; a bound at or below min(40 BB, our stack) counts as unknown; with that
        # limit unread the bound alone still counts.
        self.assertEqual(strategy.limit_depth(5000, 90000, 200, 53450), 5000)
        self.assertIsNone(strategy.limit_depth(None, 1500, 200, 53450))
        self.assertIsNone(strategy.limit_depth(None, 8000, 200, 53450))
        self.assertEqual(strategy.limit_depth(None, 90000, 200, 53450), 90000)
        self.assertEqual(strategy.limit_depth(None, 1500, None, None), 1500)
        self.assertIsNone(strategy.limit_depth(None, None, 200, 53450))

    def test_invalid_depths_use_absolute_cap_when_bb_is_valid(self):
        for changes in (
            {"eff": True, "eff_low": 0},
            {"eff": -1, "eff_low": 200.0},
            {"eff": "200", "eff_low": None},
        ):
            with self.subTest(changes=changes):
                result = self.evaluate(**changes)
                self.assertEqual(
                    (result["action"], result["amount"], result["max_amount"]),
                    ("raise", 2012, 2666),
                )
                self.assertIn("depth_unknown_absolute_cap", result["reasons"])

    def test_invalid_bb_keeps_unknown_depth_check(self):
        for bb in (None, True, 0, -1, 200.0, "200"):
            with self.subTest(bb=bb):
                result = self.evaluate(bb=bb)
                self.assertEqual((result["action"], result["amount"]), ("check", 0))
                self.assertEqual(result["reasons"], ["effective_lower_unknown"])

    def test_unknown_pot_still_checks(self):
        for pot in (None, True, 0, -1):
            with self.subTest(pot=pot):
                result = self.evaluate(pot_low=pot)
                self.assertEqual(result["action"], "check")
                self.assertEqual(result["reasons"], ["pot_lower_unknown"])

    def test_other_refusals_still_win(self):
        for changes, original, reason in (
            ({"attempted": True}, baseline("raise", 3018), "already_attempted"),
            (
                {"hole": ["Ad", "Tc"], "board": ["Ah", "6h", "2d", "8c"]},
                baseline("raise", 3018),
                "weak_top_pair_multiway_turn",
            ),
            ({}, baseline("raise", None), "amount_unknown"),
            ({}, baseline("raise", 3018, 0), "amount_zero"),
            ({"pot_low": 100}, baseline("raise", 3018), "below_minimum_bet"),
        ):
            with self.subTest(reason=reason):
                result = self.evaluate(original, **changes)
                self.assertEqual(result["action"], "check")
                self.assertIn(reason, result["reasons"])
                self.assertNotIn("depth_unknown_absolute_cap", result["reasons"])

    def test_inputs_stay_unchanged(self):
        scene, original = self.scene(), baseline("raise", 3018)
        saved = deepcopy((scene, original))
        varied_lines.evaluate(scene, original)
        self.assertEqual((scene, original), saved)


if __name__ == "__main__":
    unittest.main()
