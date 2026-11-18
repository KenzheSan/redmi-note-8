"""Selective betting policy without screen, timing or equity dependencies."""

import copy
import importlib.util
import unittest


def context(**updates):
    value = {
        "hole": ["Ah", "Qh"],
        "board": ["Kd", "7h", "2c"],
        "aggressor": True,
        "opponents": ["right"],
        "last_to_act": True,
        "opponent_checked": True,
        "call": 0,
        "call_known": True,
        "participation_known": True,
        "possible_all_in": False,
        "villain": None,
        "attempted": False,
        "pot_bounds": [300, 309],
        "effective_bounds": [1000, 1009],
        "money_conflicts": [],
    }
    value.update(updates)
    return value


class TestCbetPolicy(unittest.TestCase):
    def evaluate(self, value):
        self.assertIsNotNone(
            importlib.util.find_spec("pokerbot.poker.cbet_policy"),
            "The pure selective betting policy must exist",
        )
        from pokerbot.poker.cbet_policy import evaluate

        return evaluate(value)

    def test_value_bets_small_and_backdoor_bluff_bets_big(self):
        # This pool calls small bets and folds to big ones (agreed 2026-11-07). The bluff bets
        # the board's one size since 2026-11-18: 2/3 on this dry flop (was 3/4).
        for hole, line, amount in (
            (["Ad", "Kh"], "cbet_value", 100),
            (["Kc", "Ks"], "cbet_value", 100),
            (["7c", "As"], "cbet_value", 100),
            (["Ah", "Qh"], "cbet_bluff", 200),
        ):
            with self.subTest(hole=hole):
                result = self.evaluate(context(hole=hole))
                self.assertEqual(result["version"], "selective-cbet-v1")
                self.assertTrue(result["handled"])
                self.assertEqual(result["action"], "raise")
                self.assertEqual(
                    (result["amount"], result["max_amount"]), (amount, 333)
                )
                self.assertEqual(result["line"], line)

    def test_air_without_both_private_backdoor_and_overcard_checks(self):
        for hole in (["Ah", "Qc"], ["Jh", "Th"], ["2h", "As"], ["3h", "3c"]):
            with self.subTest(hole=hole):
                result = self.evaluate(context(hole=hole))
                self.assertTrue(result["handled"])
                self.assertEqual(result["action"], "check")
                self.assertIn("hand_ineligible", result["reasons"])

    def test_one_private_card_can_supply_backdoor(self):
        result = self.evaluate(context(hole=["Ah", "Qc"], board=["Kd", "7h", "2h"]))
        self.assertEqual(result["action"], "raise")
        self.assertEqual(result["line"], "cbet_bluff")

    def test_draw_in_cbet_window_bets_big(self):
        result = self.evaluate(context(hole=["Ah", "Qh"], board=["Kd", "7h", "2h"]))
        self.assertEqual(result["action"], "raise")
        self.assertEqual(result["amount"], 225)
        self.assertEqual(result["outs"], 9)

    def test_outside_cbet_window_preserves_legacy_decision(self):
        for updates in (
            {"board": ["Jd", "7h", "2c"]},
            {"board": ["Kd", "7h", "7c"]},
            {"board": ["Kd", "Jh", "Tc"]},
            {"board": ["Kd", "7h", "2c", "4s"]},
            {"opponents": ["left", "right"]},
            {"last_to_act": False},
            {"villain": "station"},
            {"villain": "maniac"},
            {"villain": "nit"},
        ):
            with self.subTest(updates=updates):
                self.assertFalse(self.evaluate(context(**updates))["handled"])

    def test_missing_proofs_block_legacy_cbet_fallback_inside_window(self):
        for updates, reason in (
            ({"call_known": False}, "call_unknown"),
            ({"call": None}, "call_unknown"),
            ({"call": True}, "call_unknown"),
            ({"call": 20}, "facing_bet"),
            ({"opponent_checked": False}, "opponent_check_unproven"),
            ({"participation_known": False}, "participation_unknown"),
            ({"possible_all_in": None}, "all_in_unknown"),
            ({"possible_all_in": True}, "possible_all_in"),
            ({"attempted": True}, "already_attempted"),
            ({"attempted": None}, "attempt_unknown"),
            ({"money_conflicts": ["contradiction"]}, "money_conflict"),
            ({"money_conflicts": None}, "money_conflict"),
        ):
            with self.subTest(updates=updates):
                result = self.evaluate(context(**updates))
                self.assertTrue(result["handled"])
                self.assertEqual(result["action"], "check")
                self.assertIn(reason, result["reasons"])

    def test_bounds_must_be_positive_ordered_integers(self):
        for key, reason in (
            ("pot_bounds", "pot_bounds_unknown"),
            ("effective_bounds", "effective_bounds_unknown"),
        ):
            for bounds in (
                None,
                [],
                [300],
                [300, 299],
                [0, 300],
                [-1, 300],
                [True, 300],
                [1, 2.0],
                {"lo": 1, "hi": 2},
            ):
                with self.subTest(key=key, bounds=bounds):
                    result = self.evaluate(context(**{key: bounds}))
                    self.assertTrue(result["handled"])
                    self.assertEqual(result["action"], "check")
                    self.assertIn(reason, result["reasons"])

    def test_target_exceeding_cap_is_not_shrunk_or_shoved(self):
        result = self.evaluate(context(pot_bounds=[1200, 1299]))
        self.assertEqual(result["action"], "check")
        self.assertEqual((result["amount"], result["max_amount"]), (800, 333))
        self.assertIn("amount_exceeds_cap", result["reasons"])
        self.assertEqual(self.evaluate(context(pot_bounds=[1, 1]))["action"], "check")
        # 2/3 of 500 is 333, of 501 is 334 (the cap): the 2/3 dry-board bluff since 2026-11-18.
        self.assertEqual(
            self.evaluate(context(pot_bounds=[500, 500]))["action"], "raise"
        )
        self.assertEqual(
            self.evaluate(context(pot_bounds=[501, 501]))["action"], "check"
        )

    def test_non_aggressor_nut_flush_and_combo_draw_probe(self):
        for board, clean in ((["2s", "7s", "Jd"], 8), (["2s", "7s", "Qd", "Jc"], 10)):
            with self.subTest(board=board):
                result = self.evaluate(
                    context(aggressor=False, hole=["As", "Ks"], board=board)
                )
                self.assertTrue(result["handled"])
                self.assertEqual(result["action"], "raise")
                self.assertEqual(result["line"], "semi_bluff")
                self.assertEqual(result["clean_outs"], clean)
                self.assertEqual((result["amount"], result["max_amount"]), (225, 333))

    def test_probe_refuses_unclean_and_dangerous_draws(self):
        for hole, board in (
            (["Ks", "Qs"], ["2s", "7s", "Jd"]),
            (["As", "Qs"], ["2s", "7s", "Jd", "4c"]),
            (["As", "Qs"], ["2s", "7s", "7d"]),
        ):
            with self.subTest(hole=hole, board=board):
                result = self.evaluate(context(aggressor=False, hole=hole, board=board))
                self.assertTrue(result["handled"])
                self.assertEqual(result["action"], "check")
                self.assertIn("clean_outs_insufficient", result["reasons"])

    def test_probe_never_overrides_existing_value(self):
        for hole in (["Ad", "Kh"], ["Kc", "Ks"], ["7c", "As"]):
            self.assertFalse(
                self.evaluate(context(aggressor=False, hole=hole))["handled"]
            )
        self.assertFalse(
            self.evaluate(
                context(aggressor=False, hole=["As", "Qs"], board=["2s", "7s", "Js"])
            )["handled"]
        )

    def test_probe_does_not_restart_after_attempt_or_unknown_participation(self):
        for updates in (
            {"attempted": True},
            {"participation_known": False},
            {"possible_all_in": True},
        ):
            result = self.evaluate(
                context(
                    aggressor=False,
                    hole=["As", "Qs"],
                    board=["2s", "7s", "Jd"],
                    **updates,
                )
            )
            self.assertTrue(result["handled"])
            self.assertEqual(result["action"], "check")

    def test_missing_label_uses_unknown_profile_without_erasing_participation(self):
        for villain in (None, "reg", "unrecognized-label"):
            self.assertEqual(self.evaluate(context(villain=villain))["action"], "raise")
        self.assertEqual(
            self.evaluate(context(villain=None, participation_known=False))["action"],
            "check",
        )

    def test_json_like_malformed_inputs_fail_closed(self):
        for value in (
            None,
            [],
            "context",
            1,
            {},
            context(hole=[[], "Qs"]),
            context(board="Kd7h2c"),
            context(villain=[]),
            context(opponents=[{}]),
            context(aggressor=1),
        ):
            with self.subTest(value=value):
                result = self.evaluate(value)
                self.assertEqual(result["action"], "check")

    def test_input_is_not_mutated(self):
        value = context()
        original = copy.deepcopy(value)
        self.evaluate(value)
        self.assertEqual(value, original)
