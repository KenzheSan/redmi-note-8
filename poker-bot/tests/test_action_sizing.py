"""Financial features require balanced exact snapshots, not repeated OCR approximations."""

import unittest
from copy import deepcopy

from pokerbot.poker import action_sizing
from pokerbot.poker.history import HandHistory
from tests.test_history import actions, frame, seat


class TestActionSizing(unittest.TestCase):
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
