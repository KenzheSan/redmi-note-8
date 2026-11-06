"""Financial features require balanced exact snapshots, not repeated OCR approximations."""

import unittest
from copy import deepcopy

from pokerbot.poker import action_sizing, opponent_responses, range_sizing
from pokerbot.poker.history import HandHistory
from tests.test_history import actions, frame, seat


class TestActionSizing(unittest.TestCase):
    def observe_after_animation(self, before, after):
        hand = HandHistory("s:1", ["Qd", "Td"])
        hand.observe(before)
        intermediate = deepcopy(before)
        intermediate["pot"] = 14000
        intermediate["seats"]["ME"].update(stack=88000, bet=2620)
        hand.observe(intermediate)
        self.assertIsNone(hand.pot_ledger.resolved)
        self.assertFalse(hand.pot_ledger.context(1000)["known"])
        return actions(hand.observe(after))[0]

    def test_skipped_animation_preserves_exact_settled_sizing(self):
        before, after = self.snapshots()
        expected = self.observe(before, after)["sizing"]
        event = self.observe_after_animation(before, after)
        self.assertEqual((event["action"], event["to"]), ("raise", 12000))
        self.assertTrue(event["sizing"]["known"])
        self.assertEqual(event["sizing"], expected)
        self.assertTrue(range_sizing.describe(event, "open")["known"])
        self.assertEqual(opponent_responses.size_band(event), ">2/3")

    def test_animation_does_not_clear_a_real_prior_conflict(self):
        before, after = self.snapshots()
        before["pot"] = 3500
        after["pot"] = 14500
        hand = HandHistory("s:1", ["Qd", "Td"])
        hand.observe(before)
        self.assertIn("pot_mismatch", hand.pot_ledger.errors)
        intermediate = deepcopy(after)
        intermediate["seats"]["ME"]["bet"] = 2620
        hand.observe(intermediate)
        self.assertFalse(hand.pot_ledger.sizing_anchor_known)
        event = actions(hand.observe(after))[0]
        self.assertFalse(event["sizing"]["known"])

    def test_skipped_animation_never_upgrades_inexact_or_conflicting_sources(self):
        for variant in (
            "rounded_before",
            "rounded_after",
            "recovered_stack",
            "unbalanced_after",
        ):
            with self.subTest(variant=variant):
                before, after = self.snapshots()
                if variant == "rounded_before":
                    before["pot_step"] = 100
                elif variant == "rounded_after":
                    after["pot_step"] = 100
                elif variant == "recovered_stack":
                    after["seats"]["ME"].update(stack_step=1000, stack_exact=False)
                else:
                    after["pot"] = 13000
                event = self.observe_after_animation(before, after)
                self.assertFalse(event["sizing"]["known"])
                self.assertFalse(range_sizing.describe(event, "open")["known"])
                self.assertIsNone(opponent_responses.size_band(event))

    def snapshots(self):
        before = frame(
            {"ME": seat(99000, 1000), "TR": seat(98000, 2000)},
            pot=3000,
            at_start=True,
        )
        after = deepcopy(before)
        after["pot"] = 14000
        after["seats"]["ME"].update(stack=88000, bet=12000)
        return before, after

    def observe(self, before, after):
        hand = HandHistory("s:1", ["Qd", "Td"])
        hand.observe(before)
        return actions(hand.observe(after))[0]

    def test_exact_raise_preserves_pot_before_and_price(self):
        before, after = self.snapshots()
        event = self.observe(before, after)
        self.assertEqual(event["action"], "raise")
        self.assertEqual(
            event["sizing"],
            {
                "known": True,
                "reasons": [],
                "pot_before": 3000,
                "previous_to": 2000,
                "prior_bet": 1000,
                "bb": 2000,
                "effective_stack": 99000,
            },
        )

    def test_rounded_bet_stack_or_pot_does_not_supply_exact_sizing(self):
        for place, key in (
            ("before", "bet_exact"),
            ("after", "bet_exact"),
            ("before", "stack_exact"),
            ("after", "stack_exact"),
            ("before", "pot_step"),
            ("after", "pot_step"),
        ):
            with self.subTest(place=place, key=key):
                before, after = self.snapshots()
                target = before if place == "before" else after
                if key == "pot_step":
                    target[key] = 100
                else:
                    target["seats"]["ME"][key] = False
                sizing = self.observe(before, after)["sizing"]
                self.assertFalse(sizing["known"])
                self.assertTrue(sizing["reasons"])
                self.assertIsNone(sizing["pot_before"])

    def test_animation_or_unbalanced_stack_and_pot_reject_size(self):
        for change in ("pot", "stack", "other_stack"):
            with self.subTest(change=change):
                before, after = self.snapshots()
                if change == "pot":
                    after["pot"] = before["pot"]
                elif change == "stack":
                    after["seats"]["ME"]["stack"] = before["seats"]["ME"]["stack"]
                else:
                    after["seats"]["TR"]["stack"] -= 1000
                self.assertFalse(self.observe(before, after)["sizing"]["known"])

    def test_real_partial_qts_record_keeps_action_but_has_unknown_size(self):
        before, after = frame(), frame()
        after["seats"]["ME"].update(stack=88000, bet=12000)
        event = self.observe(before, after)
        self.assertEqual((event["action"], event["to"]), ("raise", 12000))
        self.assertFalse(event["sizing"]["known"])

    def test_unknown_prior_bet_does_not_enter_size_arithmetic(self):
        before, after = self.snapshots()
        result = action_sizing.describe(before, after, "ME", None, 2000, False, False)
        self.assertFalse(result["known"])
        self.assertIsNone(result["effective_stack"])


if __name__ == "__main__":
    unittest.main()
