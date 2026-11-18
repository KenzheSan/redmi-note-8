"""Conservative optional postflop lines preserve paid-action safeguards."""

import unittest

from pokerbot.poker import strategy, varied_lines


def context(**changes):
    value = dict(
        hole=["Ac", "Kd"],
        board=["6h", "Ah", "2d"],
        call=0,
        call_known=True,
        pot_low=209500,
        eff=159500,
        eff_low=159500,
        opponents=["TR", "BR"],
        attempted=False,
        checked_this_street=False,
        blocked=False,
        hand_id="session:1",
        aggressor=False,
        prev_street_action=None,
        pot_bounds=[3000, 3000],
        effective_bounds=[10000, 10000],
        history_complete=True,
        participation_known=True,
        possible_all_in=False,
        money_conflicts=[],
        last_to_act=True,
        hero_first=False,
        opponent_checked=True,
        flop_checked=False,
        identity_confirmed=False,
        villain=None,
    )
    value.update(changes)
    return value


def baseline(action="allin", amount=159500, max_amount=None):
    return dict(action=action, amount=amount, max_amount=max_amount)


class TestPotControl(unittest.TestCase):
    def short_ak(self, **changes):
        return context(
            **dict(
                dict(
                    hole=["As", "Kc"],
                    board=["Ad", "5h", "3d", "6h"],
                    pot_low=329500,
                    eff=4775,
                    eff_low=4775,
                    bb=5000,
                    opponents=["TR"],
                    free_action_known=True,
                    call_known=False,
                ),
                **changes,
            )
        )

    def short_ak_baseline(self):
        scene = self.short_ak()
        action, reason, amount = strategy.postflop(
            scene["hole"], scene["board"], 0, scene["pot_low"], ctx=scene
        )
        return dict(baseline(action, amount), reason=reason)

    def test_night_ak_restores_only_original_value_allin_below_bb(self):
        original = self.short_ak_baseline()
        self.assertEqual((original["action"], original["amount"]), ("allin", 4775))
        self.assertIn("value", original["reason"].split())
        result = varied_lines.evaluate(self.short_ak(), original)
        self.assertEqual((result["action"], result["amount"]), ("allin", 4775))
        self.assertIsNone(result["max_amount"])
        self.assertIn("below_minimum_value_allin", result["reasons"])
        self.assertEqual(result["baseline"], original)

    def test_qt_4975_below_bb_checks_without_increasing_to_bb(self):
        result = varied_lines.evaluate(
            context(
                hole=["Qc", "Td"],
                board=["5c", "Qs", "4s"],
                pot_low=9950,
                eff=None,
                eff_low=164487,
                bb=5000,
                opponents=["TR"],
                villain="nit",  # half pot stays below the BB only for a nit/reg
            ),
            dict(baseline("raise", 7462), reason="pair_top flop wet vs1 value"),
        )
        self.assertEqual((result["action"], result["amount"]), ("check", 0))
        self.assertIsNone(result["max_amount"])
        self.assertIn("below_minimum_bet", result["reasons"])

    def test_lower_depth_or_nonvalue_baseline_never_creates_below_bb_allin(self):
        original = self.short_ak_baseline()
        for scene, decision in (
            (self.short_ak(eff=None), original),
            (self.short_ak(eff=True), original),
            (self.short_ak(), dict(original, action="raise")),
            (self.short_ak(), dict(original, reason="semi-bluff allin")),
            (self.short_ak(), dict(original, reason="valueish allin")),
            (self.short_ak(), dict(original, reason=None)),
            (self.short_ak(), dict(original, amount=5000)),
            (self.short_ak(), dict(original, max_amount=4000)),
            (self.short_ak(eff=5000), dict(original, amount=5000)),
        ):
            with self.subTest(scene=scene, decision=decision):
                result = varied_lines.evaluate(scene, decision)
                self.assertEqual((result["action"], result["amount"]), ("check", 0))
                self.assertIn("below_minimum_bet", result["reasons"])

    def test_original_value_allin_preserves_original_nonrestrictive_cap(self):
        original = dict(self.short_ak_baseline(), max_amount=4775)
        result = varied_lines.evaluate(self.short_ak(), original)
        self.assertEqual((result["action"], result["amount"]), ("allin", 4775))
        self.assertEqual(result["max_amount"], 4775)

    def test_minimum_and_already_acted_guards_do_not_expand_permissions(self):
        original = self.short_ak_baseline()
        for changes, expected in (
            (dict(bb=None), "raise"),
            (dict(bb=True), "raise"),
            (dict(bb=0), "raise"),
            # A read depth over the BB keeps a bounded bet; SPR alone no longer commits.
            (dict(bb=1511), "raise"),
            (dict(attempted=True), "check"),
            (dict(checked_this_street=True), "check"),
            (dict(blocked=True), "allin"),
        ):
            with self.subTest(changes=changes):
                result = varied_lines.evaluate(self.short_ak(**changes), original)
                self.assertEqual(result["action"], expected)
                self.assertNotIn("below_minimum_value_allin", result["reasons"])

    def test_ak_195601_is_a_bounded_bet_instead_of_a_shove(self):
        # The third-of-depth cap stays for a nit/reg (2026-11-17, test_pot_control_sizing).
        result = varied_lines.evaluate(context(villain="nit"), baseline())
        self.assertEqual(result["action"], "raise")
        self.assertEqual(result["max_amount"], 53166)
        self.assertLess(result["amount"], result["max_amount"])
        self.assertLessEqual(result["amount"], 209500 // 2)
        self.assertEqual(result["line"], "pot_control")
        self.assertEqual(result["baseline"], baseline())

    def test_half_pot_and_existing_executor_cap_are_preserved(self):
        result = varied_lines.evaluate(
            context(pot_low=3000, eff=20000, eff_low=18000),
            baseline("raise", 2250, 1200),
        )
        self.assertEqual(result["max_amount"], 1200)
        self.assertLess(result["amount"], 1200)

    def test_unknown_or_invalid_stack_or_pot_means_free_check(self):
        for changes in (
            dict(eff=None, eff_low=None),
            dict(eff=True, eff_low=0),
            dict(pot_low=None),
            dict(pot_low=1),
        ):
            with self.subTest(changes=changes):
                result = varied_lines.evaluate(context(**changes), baseline())
                self.assertEqual((result["action"], result["amount"]), ("check", 0))

    def test_lower_depth_alone_caps_but_never_shoves(self):
        result = varied_lines.evaluate(
            context(eff=None, eff_low=9000, villain="nit"), baseline()
        )
        self.assertEqual((result["action"], result["max_amount"]), ("raise", 3000))

    def test_weak_top_pair_multiway_turn_checks(self):
        result = varied_lines.evaluate(
            context(hole=["Ad", "Tc"], board=["Ah", "6h", "2d", "8c"]),
            baseline("raise", 50000),
        )
        self.assertEqual(result["action"], "check")
        self.assertIn("weak_top_pair_multiway_turn", result["reasons"])

    def test_attempt_is_not_retried(self):
        result = varied_lines.evaluate(context(attempted=True), baseline())
        self.assertEqual(result["action"], "check")

    def test_paid_actions_preflop_two_pair_and_prior_refusal_are_unchanged(self):
        for changes, original in (
            (dict(call=500), baseline("call", 0)),
            (dict(board=[]), baseline("raise", 1000)),
            (dict(hole=["Ac", "6d"]), baseline("raise", 10000)),
            (dict(blocked=True), baseline("check", 0)),
        ):
            with self.subTest(changes=changes):
                result = varied_lines.evaluate(context(**changes), original)
                self.assertFalse(result["handled"])
                self.assertEqual(result["action"], original["action"])
                self.assertEqual(result["amount"], original["amount"])


class TestDelayedValue(unittest.TestCase):
    def delayed(self, **changes):
        return context(
            **dict(
                dict(
                    board=["Ah", "7d", "2c", "6s"],
                    hole=["Ad", "Qc"],
                    aggressor=True,
                    opponents=["TR"],
                    prev_street_action="check",
                    flop_checked=True,
                ),
                **changes,
            )
        )

    def test_top_and_middle_pair_delayed_value_uses_third_pot(self):
        for hole in (["Ad", "Qc"], ["7c", "Kd"]):
            result = varied_lines.evaluate(
                self.delayed(hole=hole), baseline("check", 0)
            )
            self.assertTrue(result["handled"])
            self.assertEqual(result["line"], "delayed_value")
            self.assertEqual((result["action"], result["amount"]), ("raise", 1000))
            self.assertEqual(result["max_amount"], 3333)

    def test_missing_proof_never_grants_the_new_bet(self):
        for changes in (
            dict(flop_checked=False),
            dict(opponent_checked=False),
            dict(last_to_act=False),
            dict(participation_known=False),
            dict(history_complete=False),
            dict(possible_all_in=True),
            dict(possible_all_in=None),
            dict(money_conflicts=["pot_mismatch"]),
            dict(pot_bounds=None),
            dict(effective_bounds=None),
            dict(attempted=True),
            dict(call_known=False),
            dict(blocked=True),
            dict(opponents=["TR", "BR"]),
            dict(aggressor=False),
        ):
            with self.subTest(changes=changes):
                result = varied_lines.evaluate(
                    self.delayed(**changes), baseline("check", 0)
                )
                self.assertEqual(result["action"], "check")

    def test_air_draw_scary_board_and_target_over_cap_do_not_gain_permission(self):
        for changes in (
            dict(hole=["Kc", "Qd"]),
            dict(hole=["9d", "8d"]),
            dict(board=["Ah", "7h", "2h", "6s"]),
            dict(effective_bounds=[2000, 2000]),
        ):
            result = varied_lines.evaluate(
                self.delayed(**changes), baseline("check", 0)
            )
            self.assertEqual(result["action"], "check")


class TestMixedChecks(unittest.TestCase):
    def trap(self, **changes):
        return context(
            **dict(
                dict(
                    hole=["7c", "7s"],
                    board=["Kh", "7d", "2c"],
                    opponents=["TR"],
                    hero_first=True,
                    last_to_act=False,
                    villain="maniac",
                    identity_confirmed=True,
                ),
                **changes,
            )
        )

    def choices(self, scene, original=None):
        original = original or baseline("raise", 2000, 3333)
        return [
            varied_lines.evaluate(dict(scene, hand_id=f"session:{i}"), original)
            for i in range(100)
        ]

    def test_trap_has_both_stable_choices_with_twenty_percent_threshold(self):
        results = self.choices(self.trap())
        self.assertEqual({r["action"] for r in results}, {"check", "raise"})
        for i, result in enumerate(results):
            self.assertEqual(result["line"], "check_trap")
            self.assertEqual(result["mix"]["check_frequency"], 0.2)
            self.assertEqual(result["action"] == "check", result["mix"]["sample"] < 0.2)
            again = varied_lines.evaluate(
                self.trap(hand_id=f"session:{i}"), baseline("raise", 2000, 3333)
            )
            self.assertEqual(result, again)

    def test_ineligible_traps_keep_the_original_bet(self):
        for changes in (
            dict(villain=None),
            dict(villain="station"),
            dict(identity_confirmed=False),
            dict(hero_first=False),
            dict(opponents=["TR", "BR"]),
            dict(history_complete=False),
            dict(possible_all_in=True),
            dict(participation_known=False),
            dict(money_conflicts=["pot_mismatch"]),
            dict(board=["Kh", "7h", "2c"]),
            dict(board=["9h", "7d", "8c"]),
            dict(hole=["Ac", "Qd"], board=["7h", "7d", "7c"]),
            dict(hand_id=None),
        ):
            with self.subTest(changes=changes):
                result = varied_lines.evaluate(
                    self.trap(**changes), baseline("raise", 2000, 3333)
                )
                # The maniac window stays shut; since 2026-11-18 the separate dry-flop
                # check_raise_trap may still mix the same set (test_check_raise_trap).
                if result["mix"] is not None:
                    self.assertEqual(result["mix"]["window"], "check_raise_trap")
                else:
                    self.assertEqual(result["action"], "raise")

    def test_good_top_pair_mixes_only_after_pot_control(self):
        scene = context(
            board=["Ah", "7d", "2c"], opponents=["TR"], identity_confirmed=True
        )
        results = self.choices(scene, baseline("raise", 2250))
        self.assertEqual({r["action"] for r in results}, {"check", "raise"})
        for result in results:
            self.assertEqual(result["line"], "top_pair_mix")
            if result["action"] == "raise":
                self.assertLessEqual(result["amount"], scene["pot_low"] // 2)
                self.assertLessEqual(result["amount"], result["max_amount"])

    def test_mix_never_adds_paid_action_or_mixes_allin(self):
        for original in (baseline("check", 0), baseline("fold", 0), baseline()):
            result = varied_lines.evaluate(self.trap(), original)
            self.assertFalse(result["handled"])
            self.assertEqual(result["action"], original["action"])

    def test_trap_keeps_a_proven_executor_bound_in_bet_branch(self):
        results = self.choices(self.trap(), baseline("raise", 2000))
        self.assertTrue(any(r["action"] == "raise" for r in results))
        for result in results:
            if result["action"] == "raise":
                self.assertIsNotNone(result["max_amount"])
                self.assertLess(result["max_amount"], 10000)
                self.assertLessEqual(result["amount"], result["max_amount"])

    def test_trap_without_a_current_depth_bound_is_not_mixed(self):
        result = varied_lines.evaluate(
            self.trap(effective_bounds=None), baseline("raise", 2000)
        )
        self.assertNotEqual((result["mix"] or {}).get("window"), "check_trap")

    def test_strong_bet_attempt_cannot_be_repeated_after_evidence_is_lost(self):
        result = varied_lines.evaluate(
            self.trap(attempted=True, identity_confirmed=False, history_complete=False),
            baseline("raise", 2000),
        )
        self.assertEqual(result["action"], "check")
        self.assertTrue(result["handled"])

    def test_chosen_check_cannot_become_a_bet_after_proofs_disappear(self):
        result = varied_lines.evaluate(
            self.trap(
                checked_this_street=True,
                identity_confirmed=False,
                history_complete=False,
            ),
            baseline("raise", 2000),
        )
        self.assertEqual(result["action"], "check")
        self.assertTrue(result["handled"])

    def test_weak_kicker_or_wet_flop_only_gets_control(self):
        for changes in (
            dict(hole=["Ac", "Td"]),
            dict(board=["Ah", "7h", "2c"]),
            dict(history_complete=False),
            dict(hand_id=None),
        ):
            results = self.choices(
                context(opponents=["TR"], **changes), baseline("raise", 2000)
            )
            self.assertTrue(
                all(r["action"] == "raise" and r["mix"] is None for r in results)
            )
