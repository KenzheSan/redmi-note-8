"""Observation semantics do not depend on journal sequence or diagnostic metadata."""

import unittest

from pokerbot.poker import history_events


class TestHistoryEvents(unittest.TestCase):
    def test_only_the_known_legacy_diagnostic_is_not_an_observation_gap(self):
        self.assertFalse(history_events.is_observation_gap({"type": "action"}))
        self.assertFalse(
            history_events.is_observation_gap(
                {"type": "gap", "reason": "decision_stale_after_ranges"}
            )
        )
        for reason in (None, "capture_error", "decision_stale_after_equity", "new_gap"):
            self.assertTrue(
                history_events.is_observation_gap(
                    {"type": "gap", "reason": reason, "diagnostic_only": True}
                )
            )

    def test_projection_keeps_order_evidence_and_excludes_envelope(self):
        events = [
            dict(type="street", street="flop", board=["3c", "3h", "Kd"], seq=9),
            dict(type="new_service", payload="irrelevant"),
            dict(
                type="action",
                street="flop",
                seat="TR",
                action="bet",
                to=4000,
                amount=4000,
                certainty="inferred",
                seq=11,
                source="balanced",
                sizing={"known": True},
                future_note="ignored",
            ),
            dict(
                type="gap", street="flop", reason="capture_error", seats=["TR"], seq=12
            ),
        ]
        result = history_events.decision_observations(events)
        self.assertEqual(
            result,
            [
                dict(type="street", street="flop", board=["3c", "3h", "Kd"]),
                dict(
                    type="action",
                    street="flop",
                    seat="TR",
                    action="bet",
                    to=4000,
                    amount=4000,
                    certainty="inferred",
                ),
                dict(type="gap", street="flop", reason="capture_error", seats=["TR"]),
            ],
        )
        result[0]["board"].append("5s")
        result[2]["seats"].append("TL")
        self.assertEqual(len(events[0]["board"]), 3)
        self.assertEqual(events[3]["seats"], ["TR"])


if __name__ == "__main__":
    unittest.main()
