"""Optional lines require current, continuous evidence and an actual flop check."""

import unittest
from copy import deepcopy

from pokerbot.poker import cbet_context, varied_context
from tests.test_cbet_context import current_hand


def turn_hand():
    hand = current_hand()
    hand.hand_id = "session:1"
    hand.partial = False
    hand.hole = ["Ad", "Qc"]
    hand.previous["board"] = ["Ah", "7d", "2c", "6s"]
    hand.events[1:] = [
        {"type": "street", "street": "flop", "board": ["Ah", "7d", "2c"]},
        {
            "type": "action",
            "street": "flop",
            "seat": "TR",
            "action": "check",
            "certainty": "observed",
            "to": 0,
        },
        {
            "type": "decision",
            "street": "flop",
            "board": ["Ah", "7d", "2c"],
            "action": "check",
        },
        {"type": "input_sent", "street": "flop", "action": "check"},
        {"type": "street", "street": "turn", "board": hand.previous["board"]},
        {
            "type": "action",
            "street": "turn",
            "seat": "TR",
            "action": "check",
            "certainty": "observed",
            "to": 0,
        },
    ]
    return hand


def build(hand, **changes):
    base = cbet_context.build(
        hand,
        hand.hole,
        hand.previous["board"],
        0,
        observed_at="now",
        dealer=changes.pop("dealer", "ME"),
        aggressor=True,
    )
    base.update(changes)
    return varied_context.extend(base, hand, identity_confirmed=True)


class TestVariedContext(unittest.TestCase):
    def test_sent_flop_check_and_current_check_are_proven(self):
        result = build(turn_hand())
        self.assertTrue(result["flop_checked"])
        self.assertTrue(result["opponent_checked"])
        self.assertTrue(result["history_complete"])
        self.assertTrue(result["last_to_act"])
        self.assertFalse(result["hero_first"])
        self.assertEqual(result["hand_id"], "session:1")

    def test_unknown_dealer_is_neither_first_nor_last(self):
        result = build(turn_hand(), dealer=None)
        self.assertFalse(result["hero_first"])
        self.assertFalse(result["last_to_act"])
        self.assertTrue(build(turn_hand(), dealer="TR")["hero_first"])

    def test_planned_or_wrong_street_check_does_not_prove_actual_check(self):
        for street in (None, "turn"):
            hand = turn_hand()
            hand.events[4]["street"] = street
            self.assertFalse(build(hand)["flop_checked"])
        hand = turn_hand()
        del hand.events[4]
        self.assertFalse(build(hand)["flop_checked"])

    def test_gap_partial_or_paid_flop_prevents_delayed_bet(self):
        for event in (
            {"type": "gap", "reason": "unread_board"},
            {
                "type": "action",
                "street": "flop",
                "seat": "TR",
                "action": "bet",
                "to": 100,
            },
            {
                "type": "action",
                "street": "flop",
                "seat": "ME",
                "action": "call",
                "to": 100,
            },
            {"type": "input_sent", "street": "flop", "action": "raise"},
        ):
            hand = turn_hand()
            hand.events.insert(5, event)
            self.assertFalse(build(hand)["flop_checked"])
        hand = turn_hand()
        hand.partial = True
        self.assertFalse(build(hand)["history_complete"])
        self.assertFalse(build(hand)["flop_checked"])

    def test_wrong_flop_and_stale_snapshot_do_not_reuse_check(self):
        hand = turn_hand()
        hand.events[1]["board"] = ["Ah", "8d", "2c"]
        self.assertFalse(build(hand)["flop_checked"])
        hand = turn_hand()
        hand.previous["time"] = "old"
        result = build(hand)
        self.assertFalse(result["history_complete"])
        self.assertFalse(result["hero_first"])

    def test_neutral_legacy_gap_is_ignored_and_inputs_are_not_mutated(self):
        hand = turn_hand()
        hand.events.insert(5, {"type": "gap", "reason": "decision_stale_after_ranges"})
        before = deepcopy(hand.events)
        result = build(hand)
        self.assertTrue(result["history_complete"])
        self.assertTrue(result["flop_checked"])
        self.assertEqual(hand.events, before)

    def test_observed_own_check_is_usable_but_inferred_is_not(self):
        hand = turn_hand()
        hand.events[4] = {
            "type": "action",
            "street": "flop",
            "seat": "ME",
            "action": "check",
            "certainty": "observed",
            "to": 0,
        }
        self.assertTrue(build(hand)["flop_checked"])
        hand.events[4]["certainty"] = "inferred"
        self.assertFalse(build(hand)["flop_checked"])
