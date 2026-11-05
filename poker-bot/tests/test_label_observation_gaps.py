"""2026-11-05: CI disappearing from OCR is not evidence of a new card holder."""

import gzip
import json
import unittest
from copy import deepcopy
from pathlib import Path

from pokerbot.poker import analysis, history, players
from pokerbot.poker.amounts import AmountTracker
from tests.test_amounts import qdtd, rounded
from tests.test_history import frame


class TestMissingLabels(unittest.TestCase):
    def test_recorded_ci_prefix_restores_equity_without_inventing_chip_ev(self):
        with gzip.open(
            Path(__file__).parent / "fixtures" / "ci-label-prefix.json.gz", "rt"
        ) as source:
            fixture = json.load(source)
        hand = history.HandHistory(fixture["hand_id"], fixture["hole"])
        missing = 0
        for snapshot in fixture["snapshots"]:
            hand.observe(snapshot)
            if not snapshot["seats"]["BR"].get("label"):
                missing += 1
                self.assertNotIn("BR", hand.profile_ids)
        self.assertGreater(missing, 0)
        self.assertFalse(any(e.get("reason") == "player_changed" for e in hand.events))
        last = fixture["snapshots"][-1]
        result = analysis.context(
            hand, fixture["hole"], last["board"], 0, seat_order=last["seat_order"]
        )
        self.assertTrue(result["known"], result["reasons"])
        self.assertEqual(result["scope"], "showdown")
        self.assertFalse(result["money_known"])
        self.assertIsNone(result["call_ev"])
        self.assertIsNone(result["pot_odds"])

    def opening(self):
        s = frame(pot=5000, at_start=True)
        s["seats"]["TR"].update(name=None, label="CI")
        return s

    def test_missing_and_returning_ci_keeps_money_but_not_a_stale_profile(self):
        hand = history.HandHistory("b02d2cf8fac9:8", ["8d", "6c"])
        s = self.opening()
        hand.observe(s)
        s["seats"]["TR"].pop("label")
        events = hand.observe(s)
        self.assertFalse(any(e.get("reason") == "player_changed" for e in events))
        self.assertNotIn("TR", hand.profile_ids)
        self.assertEqual(hand.labels["TR"], "CI")
        self.assertTrue(hand.pot_ledger.context(1000)["known"])
        s["seats"]["TR"]["label"] = "Ci"
        events = hand.observe(s)
        self.assertFalse(any(e.get("reason") == "player_changed" for e in events))
        self.assertEqual(hand.profile_ids["TR"], players.profile_id("CI"))

    def test_a_different_note_after_a_missing_frame_still_invalidates_money(self):
        hand = history.HandHistory("ci:1", ["8d", "6c"])
        s = self.opening()
        hand.observe(s)
        s["seats"]["TR"].pop("label")
        hand.observe(s)
        s["seats"]["TR"]["label"] = "OTHER"
        events = hand.observe(s)
        self.assertTrue(any(e.get("reason") == "player_changed" for e in events))
        self.assertFalse(hand.pot_ledger.context(1000)["known"])
        self.assertNotIn("TR", hand.profile_ids)

    def test_different_complete_note_invalidates_even_without_a_chip_jump(self):
        hand = history.HandHistory("ci:1", ["8d", "6c"])
        s = self.opening()
        hand.observe(s)
        s["seats"]["TR"]["label"] = "OTHER"
        events = hand.observe(s)
        self.assertTrue(any(e.get("reason") == "player_changed" for e in events))
        self.assertFalse(hand.pot_ledger.context(1000)["known"])
        self.assertNotIn("TR", hand.profile_ids)

    def test_duplicate_note_is_unknown_without_claiming_a_replacement(self):
        hand = history.HandHistory("ci:1", ["8d", "6c"])
        s = self.opening()
        hand.observe(s)
        s["seats"]["TL"]["label"] = "CI"
        events = hand.observe(s)
        self.assertFalse(any(e.get("reason") == "player_changed" for e in events))
        self.assertNotIn("TR", hand.profile_ids)
        self.assertNotIn("TL", hand.profile_ids)

    def test_contradictory_duplicate_cannot_relabel_earlier_actions_when_unique(self):
        hand = history.HandHistory("ci:1", ["8d", "6c"])
        s = self.opening()
        s["seats"]["TL"]["label"] = "ALFA"
        hand.observe(s)
        s["seats"]["TL"]["label"] = "CI"
        hand.observe(s)
        self.assertNotIn("TL", hand.profile_ids)
        s["seats"]["TL"]["label"] = "OTHER"
        hand.observe(s)
        self.assertNotIn("TL", hand.profile_ids)
        self.assertIn("TL", hand.identity_blocked)

    def test_missing_note_does_not_destroy_an_observed_showdown_roster(self):
        hand = history.HandHistory("ci:1", ["8d", "6c"])
        s = self.opening()
        s.update(board=["Ac", "Ah", "Qd"], at_start=False)
        hand.observe(s)
        s["seats"]["TR"].pop("label")
        hand.observe(s)
        self.assertEqual(analysis.showdown_opponents(hand), ["TL", "TR"])
        result = analysis.context(hand, ["8d", "6c"], s["board"], 0)
        self.assertTrue(result["known"], result["reasons"])
        self.assertFalse(result["money_known"])
        self.assertIsNone(result["call_ev"])


class TestUnknownIdentityAmounts(unittest.TestCase):
    def test_two_missing_names_cannot_prove_an_anchor_through_a_missing_note(self):
        tracker = AmountTracker()
        s = qdtd()
        s["seats"]["TL"].update(name=None, label="CI")
        tracker.accept(s)
        missing = deepcopy(s)
        missing["seats"]["TL"].pop("label")
        tracker.resolve(missing)
        after = deepcopy(missing)
        after["seats"]["TL"].update(stack=62627, label="CI")
        rounded(after["seats"]["TL"], "bet", 10000)
        result, report = tracker.resolve(after)
        self.assertEqual(result["seats"]["TL"]["bet"], 10000)
        self.assertFalse(report["recoveries"])


if __name__ == "__main__":
    unittest.main()
