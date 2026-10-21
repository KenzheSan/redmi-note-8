"""Runtime saves bounded replay inputs after input; range calculations are offline."""

import os
import tempfile
import unittest
from unittest import mock

from pokerbot.adapters.journal import Journal, load
from pokerbot.engine import range_diagnostics
from pokerbot.engine.state import HandState, SessionState
from pokerbot.poker import (
    analysis,
    opponent_ranges,
    range_lines,
    range_predictions,
    range_replay,
)
from tests.test_history import frame, seat
from tests.test_pots import snapshot


class TestRangeDiagnostics(unittest.TestCase):
    hole = ["Qd", "Td"]

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.journal = Journal(
            os.path.join(temporary.name, "history.jsonl"), session_id="s"
        )
        self.session = SessionState(
            hand=HandState(hole=tuple(self.hole), history_id=1), history=self.journal
        )
        self.journal.observe(
            1,
            self.hole,
            frame(
                {"ME": seat(99000, 1000), "TR": seat(98000, 2000)},
                pot=3000,
                at_start=True,
            ),
        )

    def prepare(self, board=None):
        return range_diagnostics.prepare(
            self.session, self.hole, board or [], {}, ["TR", "ME"]
        )

    def requests(self):
        return [e for e in load(self.journal.path) if e["type"] == "range_request"]

    def test_preparation_does_not_build_encode_or_write_before_input(self):
        with (
            mock.patch.object(
                opponent_ranges,
                "build",
                side_effect=AssertionError("baseline before input"),
            ),
            mock.patch.object(
                range_lines,
                "build",
                side_effect=AssertionError("candidate before input"),
            ),
            mock.patch.object(
                range_predictions,
                "freeze",
                side_effect=AssertionError("encoding before input"),
            ),
        ):
            prepared = self.prepare()
        self.assertIsNotNone(prepared)
        self.assertEqual(self.requests(), [])
        self.journal.event("decision", "now", action="call")
        self.journal.event("input_sent", "now", action="call")
        self.assertTrue(range_diagnostics.record(self.session, prepared))
        request = self.requests()[0]
        sent = next(e for e in load(self.journal.path) if e["type"] == "input_sent")
        self.assertLess(request["through_seq"], sent["seq"])
        self.assertGreater(request["seq"], sent["seq"])
        self.assertEqual(request["baseline_source"], "reference")
        self.assertEqual(request["request_schema"], 2)
        self.assertIsNone(request["baseline_fingerprint"])
        self.assertIsNone(request["baseline_summary"])
        self.assertNotIn("baseline_model", request)
        self.assertTrue(request["diagnostic_only"])

    def test_repeated_context_is_recorded_once_and_new_action_gets_new_request(self):
        self.assertTrue(range_diagnostics.record(self.session, self.prepare()))
        self.journal.event("decision", "now", action="call")
        self.assertIsNone(self.prepare())
        self.journal.event("input_sent", "now", action="call")
        self.assertIsNone(self.prepare())
        self.journal.event(
            "action",
            "now",
            seat="TR",
            action="raise",
            to=12000,
            amount=10000,
            certainty="inferred",
        )
        self.assertTrue(range_diagnostics.record(self.session, self.prepare()))
        self.assertEqual(len(self.requests()), 2)

    def test_unknown_money_records_an_explicit_reference_context(self):
        self.journal.hand.pot_ledger.invalidate("test_unknown")
        self.assertTrue(range_diagnostics.record(self.session, self.prepare()))
        request = self.requests()[0]
        self.assertEqual(request["baseline_source"], "reference")
        self.assertEqual(request["profiles"], {"TR": "unknown"})
        self.assertNotIn("equity", request)
        self.assertFalse(request["analysis_known"])

    def test_reveals_disabled_or_mismatched_hand_block_requests(self):
        self.journal.disabled = True
        self.assertIsNone(self.prepare())
        self.journal.disabled = False
        self.session.hand.history_id = 2
        self.assertIsNone(self.prepare())
        self.session.hand.history_id = 1
        self.journal.hand.record("showdown", "now", seat="TR", cards=["Ah", "Ad"])
        self.assertIsNone(self.prepare())

    def test_prepared_request_cannot_be_attached_to_the_next_hand(self):
        prepared = self.prepare()
        self.journal.observe(2, self.hole, frame())
        self.session.hand.history_id = 2
        self.assertFalse(range_diagnostics.record(self.session, prepared))
        self.assertEqual(self.requests(), [])

    def test_actual_model_and_its_opponents_are_saved_without_rebuilding(self):
        board = ["Ac", "7d", "2s"]
        self.journal.close("stop", "now")
        self.journal.observe(
            1, self.hole, snapshot({"ME": 100, "A": 100}, {"ME": 1000, "A": 100})
        )
        self.journal.observe(
            1,
            self.hole,
            snapshot({"ME": 0, "A": 100}, {"ME": 1000, "A": 0}, board=board, pot=300),
        )
        hand = self.journal.hand
        with mock.patch.object(
            analysis.equity, "estimate", return_value={"known": False}
        ):
            analysis.context(
                hand,
                self.hole,
                board,
                100,
                profiles={"A": "nit"},
                seat_order=["A", "ME"],
            )
        actual = hand.decision_ranges["model"]
        # A second selection from raw observations would drop A and invent TR.
        hand.previous["seats"]["A"]["cards"] = False
        hand.previous["seats"]["TR"] = seat(900, 0)
        with (
            mock.patch.object(
                opponent_ranges, "build", side_effect=AssertionError("baseline rebuilt")
            ),
            mock.patch.object(
                range_lines, "build", side_effect=AssertionError("candidate in runtime")
            ),
        ):
            prepared = self.prepare(board)
            self.assertTrue(range_diagnostics.record(self.session, prepared))
        request = self.requests()[-1]
        self.assertEqual(request["opponents"], ["A"])
        self.assertEqual(request["profiles"], {"A": "nit"})
        self.assertEqual(request["baseline_source"], "equity_analysis")
        fingerprint = range_predictions.fingerprint(
            request["hand_id"],
            request["through_seq"],
            request["hole"],
            request["board"],
            {opponent_ranges.VERSION: actual},
        )
        self.assertEqual(request["baseline_fingerprint"], fingerprint)
        self.assertEqual(request["baseline_summary"]["A"]["profile"], "nit")
        self.assertEqual(
            request["baseline_summary"]["A"]["combos"], len(actual["ranges"]["A"])
        )
        self.assertNotIn("baseline_model", request)
        replayed = range_replay.replay(request, hand.events)
        self.assertEqual(
            range_predictions.restore(replayed, opponent_ranges.VERSION), actual
        )

    def test_later_events_do_not_move_a_prepared_cutoff(self):
        prepared = self.prepare()
        cutoff = prepared["context"]["through_seq"]
        self.journal.event(
            "action", "later", seat="TR", action="raise", to=6000, certainty="inferred"
        )
        self.assertTrue(range_diagnostics.record(self.session, prepared))
        self.assertEqual(self.requests()[0]["through_seq"], cutoff)


if __name__ == "__main__":
    unittest.main()
