"""Replay fingerprints identify the actual selected model without serializing vectors."""

import unittest
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import patch

from pokerbot.cli import ranges as range_cli
from pokerbot.engine import range_diagnostics
from pokerbot.engine.state import HandState, SessionState
from pokerbot.poker import (
    analysis,
    opponent_ranges,
    range_lines,
    range_predictions,
    range_replay,
)
from tests import test_range_replay as scenes
from tests.test_range_policy import complete_hand
from tests.test_sequential_analysis import analyze


class TestSequentialReplay(unittest.TestCase):
    def fixture(self):
        source = scenes.TestRangeReplay()
        rows = source.prefix()
        for seat, action, total, amount in (
            ("ME", "raise", 36000, 36000),
            ("TR", "raise", 90000, 78000),
            ("ME", "raise", 270000, 234000),
            ("TR", "raise", 600000, 510000),
            ("ME", "raise", 1200000, 930000),
            ("TR", "call", 1200000, 600000),
        ):
            rows.append(
                dict(
                    type="action",
                    street="flop",
                    hand_id="s:1",
                    seat=seat,
                    action=action,
                    certainty="inferred",
                    to=total,
                    amount=amount,
                    seq=len(rows) + 1,
                    frame=len(rows) + 1,
                )
            )
        context = source.context(rows)
        context["baseline_source"] = "equity_analysis"
        model = range_lines.build(
            context["hole"],
            context["board"],
            context["opponents"],
            rows,
            context["profiles"],
            context["positions"],
            table_size=context["table_size"],
        )
        return source, rows, context, model

    def test_actual_v2_baseline_roundtrips_more_than_four_actions(self):
        source, rows, context, model = self.fixture()
        event = source.event(context, model)
        self.assertEqual(event["request_schema"], 2)
        self.assertEqual(event["baseline_version"], range_lines.VERSION)
        self.assertEqual(event["baseline_summary"]["TR"]["actions"], 5)
        self.assertNotIn("baseline_model", event)
        replay = range_replay.replay(event, rows)
        self.assertEqual(replay["baseline_version"], range_lines.VERSION)
        self.assertEqual(range_predictions.restore(replay, range_lines.VERSION), model)
        self.assertIn(
            "Рабочая при записи: sequential-actions-v2", range_cli.describe(replay)
        )

    def test_actual_v2_fingerprint_must_match_its_reconstruction(self):
        source, rows, context, model = self.fixture()
        event = source.event(context, model)
        event["baseline_fingerprint"] = "0" * 24
        scenes.signed(event)
        with self.assertRaisesRegex(ValueError, "fingerprint"):
            range_replay.replay(event, rows)

    def test_v3_cannot_be_labeled_as_the_working_baseline(self):
        source, rows, context, model = self.fixture()
        model = deepcopy(model)
        model["assumptions"]["TR"]["model"] = range_lines.SIZED_VERSION
        with self.assertRaisesRegex(ValueError, "baseline.*version"):
            source.event(context, model)

    def test_repeated_raises_do_not_repeat_card_evaluation_for_identical_groups(self):
        _, rows, context, original = self.fixture()
        with patch.object(
            opponent_ranges, "_supports", wraps=opponent_ranges._supports
        ) as supports:
            result = range_lines.build(
                context["hole"],
                context["board"],
                context["opponents"],
                rows,
                context["profiles"],
                context["positions"],
                table_size=context["table_size"],
            )
        self.assertEqual(result, original)
        self.assertLessEqual(supports.call_count, 3 * len(original["ranges"]["TR"]))


class TestSelectedRangeDiagnostics(unittest.TestCase):
    def test_actual_selected_model_is_saved_after_input_without_rebuilding(self):
        hand = complete_hand()
        with patch.object(analysis.equity, "estimate", return_value={"known": False}):
            analyze(hand)
        journal = SimpleNamespace(hand=hand, key=1, disabled=False, event=hand.record)
        session = SessionState(hand=HandState(history_id=1), history=journal)
        with (
            patch.object(
                opponent_ranges,
                "build",
                side_effect=AssertionError("diagnostic rebuild"),
            ),
            patch.object(
                range_lines, "build", side_effect=AssertionError("diagnostic rebuild")
            ),
        ):
            prepared = range_diagnostics.prepare(
                session, hand.hole, hand.previous["board"], {}, ["ME", "TR"]
            )
            hand.record("input_sent", "now", action="call")
            self.assertTrue(range_diagnostics.record(session, prepared))
        request = hand.events[-1]
        self.assertEqual(request["baseline_version"], range_lines.VERSION)
        replay = range_replay.replay(request, hand.events)
        self.assertEqual(
            range_predictions.restore(replay, range_lines.VERSION),
            hand.decision_ranges["model"],
        )
        with patch.object(analysis.equity, "estimate", return_value={"known": False}):
            analyze(hand, observed_at="later")
        self.assertEqual(hand.decision_ranges["version"], opponent_ranges.VERSION)
        self.assertIsNotNone(
            range_diagnostics.prepare(
                session, hand.hole, hand.previous["board"], {}, ["ME", "TR"]
            )
        )
