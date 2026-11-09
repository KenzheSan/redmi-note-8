"""Explain an unknown profile using the current label and existing proven samples only."""

import unittest
from types import SimpleNamespace

from pokerbot.engine import tracking
from pokerbot.engine.state import SessionState


class TestVillainDiagnostics(unittest.TestCase):
    def setUp(self):
        self.session = SessionState(
            players={
                "label:comor": {
                    "vpip": 14,
                    "vpip_hands": 14,
                    "vpip_unknown": 25,
                    "pfr": 1,
                }
            }
        )
        self.info = {
            "ME": {"bet": 0},
            "TL": {"label": "comor", "bet": 0},
            "TR": {"label": "kevkb", "bet": 0},
        }
        self.board = ["Ks", "2h", "Jd", "8c"]

    def explain(self, opponents=None, kind=None):
        return tracking.villain_diagnostics(
            self.session, self.board, self.info, opponents or ["TL"], kind
        )

    def test_visible_conor_note_exposes_partial_statistics(self):
        self.assertIsNone(
            tracking.villain_kind(self.session, self.board, self.info, ["TL"])
        )
        detail = self.explain()
        self.assertEqual(detail["profile_id"], "label:comor")
        self.assertEqual(detail["known_hands"], 14)
        self.assertEqual(detail["unknown_hands"], 25)
        self.assertEqual(detail["reason"], "unclassified_statistics")

    def test_missing_note_is_distinct_from_multiple_opponents(self):
        self.assertEqual(self.explain(["TL", "TR"])["reason"], "ambiguous_opponent")
        del self.info["TL"]["label"]
        self.assertEqual(self.explain()["reason"], "label_unread")

    def test_duplicate_or_unconfirmed_identity_stays_unknown(self):
        self.info["TR"]["label"] = "comor"
        self.assertEqual(self.explain()["reason"], "identity_unconfirmed")
        self.info["TR"]["label"] = "kevkb"
        self.session.history = SimpleNamespace(
            key=0, hand=SimpleNamespace(profile_ids={"TL": "label:another"})
        )
        self.assertEqual(self.explain()["reason"], "identity_unconfirmed")

    def test_missing_statistics_and_a_classified_profile_have_distinct_reasons(self):
        self.session.players.clear()
        self.assertEqual(self.explain()["reason"], "too_few_known_hands")
        self.assertEqual(self.explain(kind="station")["reason"], "classified")

    def test_postflop_observations_are_separate_from_entry_statistics(self):
        self.session.players["label:comor"]["observed_actions"] = {
            "hands": 2,
            "streets": {"turn": {"bet": 2, "call": 1, "unknown": 3}},
        }
        detail = self.explain()
        self.assertEqual(detail["known_hands"], 14)
        self.assertEqual(detail["postflop_observed"]["bet"], 2)
        self.assertEqual(detail["postflop_observed"]["unknown"], 3)


if __name__ == "__main__":
    unittest.main()
