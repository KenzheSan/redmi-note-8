"""Compact offline requests verify reconstructed actual baselines against their capture."""

import hashlib
import json
import unittest
from copy import deepcopy
from unittest.mock import patch

from pokerbot.poker import (
    analysis,
    equity,
    history,
    opponent_ranges,
    range_lines,
    range_predictions,
    range_replay,
)
from tests.test_history import frame as real_frame


def signed(request):
    """Resign damaged fixtures so shape validation is exercised beyond the checksum."""
    fields = {
        key: value
        for key, value in request.items()
        if key
        not in (
            "request_id",
            "type",
            "seq",
            "frame",
            "street",
            "time",
            "schema",
            "session_id",
            "dry_run",
        )
    }
    request["request_id"] = hashlib.sha256(
        json.dumps(
            fields, sort_keys=True, separators=(",", ":"), allow_nan=False
        ).encode()
    ).hexdigest()[:24]
    return request


class TestRangeReplay(unittest.TestCase):
    hole = ["Qd", "Td"]
    board = ["3c", "3h", "Kd"]

    def prefix(self, board=None):
        board = self.board if board is None else board
        rows = [
            {"type": "hand_start", "hole": self.hole[:], "partial": False},
            {"type": "street", "street": "preflop", "board": []},
            {
                "type": "action",
                "street": "preflop",
                "seat": "TR",
                "action": "raise",
                "certainty": "inferred",
                "to": 12000,
                "amount": 10000,
            },
        ]
        if board:
            rows.append({"type": "street", "street": "flop", "board": board[:3]})
            rows.append(
                {
                    "type": "action",
                    "street": "flop",
                    "seat": "TR",
                    "action": "bet",
                    "certainty": "inferred",
                    "to": 12000,
                    "amount": 12000,
                }
            )
        if len(board) == 4:
            rows.append({"type": "street", "street": "turn", "board": board[:]})
        for seq, row in enumerate(rows, 1):
            row.update(hand_id="s:1", seq=seq, frame=seq)
            row.setdefault("street", "preflop")
        return rows

    def context(self, rows=None, board=None):
        board = self.board if board is None else board
        rows = self.prefix(board) if rows is None else rows
        return {
            "hand_id": "s:1",
            "through_seq": len(rows),
            "hole": self.hole[:],
            "board": board[:],
            "opponents": ["TR"],
            "profiles": {"TR": "nit"},
            "positions": {"ME": "SB", "TR": "BB"},
            "table_size": 5,
            "baseline_source": "reference",
            "analysis_known": False,
            "analysis_required": True,
        }

    def event(self, context=None, baseline=None):
        context = self.context() if context is None else context
        return {
            **range_replay.make_request(context, baseline),
            "schema": 1,
            "type": "range_request",
            "seq": context["through_seq"] + 3,
            "frame": 14,
            "street": opponent_ranges.STREETS[len(context["board"])],
            "time": "2026-10-21T09:02:30.000",
            "session_id": "s",
            "dry_run": True,
        }

    def baseline(self, context=None, rows=None):
        context = self.context() if context is None else context
        rows = self.prefix() if rows is None else rows
        return opponent_ranges.build(
            context["hole"],
            context["board"],
            context["opponents"],
            analysis.decision_events(rows),
            context["profiles"],
            context["positions"],
            table_size=context["table_size"],
        )

    def legacy_event(self, context=None, baseline=None):
        context = self.context() if context is None else context
        event = self.event(context, baseline)
        event.pop("baseline_fingerprint", None)
        event.pop("baseline_summary", None)
        event["request_schema"] = 1
        event["baseline_model"] = (
            range_predictions.freeze(
                context["hand_id"],
                context["through_seq"],
                context["hole"],
                context["board"],
                {opponent_ranges.VERSION: baseline},
            )
            if baseline is not None
            else None
        )
        return signed(event)

    def test_request_json_roundtrip_copies_context_and_has_stable_checksum(self):
        context = self.context()
        original = deepcopy(context)
        request = range_replay.make_request(context)
        self.assertEqual(json.loads(json.dumps(request)), request)
        self.assertEqual(request, range_replay.make_request(original))
        self.assertEqual(len(request["request_id"]), 24)
        self.assertEqual(request["request_schema"], 2)
        self.assertEqual(request["baseline_version"], opponent_ranges.VERSION)
        self.assertEqual(request["candidate_version"], range_lines.VERSION)
        self.assertNotIn("baseline_model", request)
        self.assertIsNone(request["baseline_fingerprint"])
        self.assertIsNone(request["baseline_summary"])
        for key, value in original.items():
            self.assertEqual(request[key], value)
        context["hole"].reverse()
        context["profiles"]["TR"] = "station"
        self.assertEqual(request["hole"], original["hole"])
        self.assertEqual(request["profiles"], original["profiles"])
        original["analysis_known"] = True
        self.assertNotEqual(
            request["request_id"], range_replay.make_request(original)["request_id"]
        )

    def test_request_captures_fingerprint_and_compact_summary_without_mutating_baseline(
        self,
    ):
        context = self.context()
        context["baseline_source"] = "equity_analysis"
        baseline = self.baseline(context)
        original = deepcopy(baseline)
        request = range_replay.make_request(context, baseline)
        self.assertEqual(
            request["baseline_fingerprint"],
            range_predictions.freeze(
                "s:1",
                len(self.prefix()),
                self.hole,
                self.board,
                {opponent_ranges.VERSION: baseline},
            )["prediction_id"],
        )
        self.assertEqual(baseline, original)
        self.assertEqual(
            request["baseline_summary"],
            {
                "TR": {
                    "combos": 1081,
                    "profile": "nit",
                    "position": "BB",
                    "actions": 2,
                    "skipped": 0,
                    "tail": 0.05,
                }
            },
        )
        self.assertLess(len(json.dumps(request)), 1000)
        for forbidden in ('"baseline_model"', '"ranges"', '"values"', '"indices"'):
            self.assertNotIn(forbidden, json.dumps(request))
        expected = deepcopy(request)
        baseline["ranges"]["TR"].clear()
        baseline["assumptions"]["TR"]["profile"] = "station"
        self.assertEqual(request, expected)

    def test_preflop_nine_seats_request_stays_small_without_combo_vectors(self):
        rows = self.prefix(board=[])
        context = self.context(rows, board=[])
        context.update(
            baseline_source="equity_analysis",
            opponents=["B", "BL", "BR", "L", "R", "TL", "TR", "T"],
            table_size=9,
        )
        context["opponents"].sort()
        baseline = self.baseline(context, rows)
        request = range_replay.make_request(context, baseline)
        encoded = json.dumps(request)
        self.assertLess(len(encoded), 2200)
        self.assertEqual(set(request["baseline_summary"]), set(context["opponents"]))
        for forbidden in ('"baseline_model"', '"ranges"', '"values"', '"indices"'):
            self.assertNotIn(forbidden, encoded)

    def test_actual_unknown_assumptions_are_fingerprinted_without_summary_copy(self):
        context = self.context()
        context["baseline_source"] = "equity_analysis"
        baseline = self.baseline(context)
        expected = range_replay.make_request(context, baseline)
        baseline["assumptions"]["TR"]["unknown_metadata"] = ["detail"] * 3000
        actual = range_replay.make_request(context, baseline)
        self.assertEqual(actual["baseline_summary"], expected["baseline_summary"])
        self.assertNotEqual(
            actual["baseline_fingerprint"], expected["baseline_fingerprint"]
        )
        self.assertNotIn("unknown_metadata", json.dumps(actual))
        self.assertLess(len(json.dumps(actual)), 1000)

    def test_invalid_context_shapes_and_source_correspondence_raise_value_error(self):
        damages = {
            "hand_id": None,
            "through_seq": True,
            "hole": ["Qd", "Qd"],
            "board": ["Qd", "3h", "Kd"],
            "opponents": ["ME"],
            "profiles": {"TR": []},
            "positions": {1: "BB"},
            "table_size": True,
            "baseline_source": "equity_analysis",
            "analysis_known": 1,
            "analysis_required": None,
        }
        for key, value in damages.items():
            context = self.context()
            context[key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                range_replay.make_request(context)
        for seats in ([], ["TR", "TR"], ["TR", "TL"], [None], [[]]):
            context = self.context()
            context["opponents"] = seats
            with self.subTest(seats=seats), self.assertRaises(ValueError):
                range_replay.make_request(context)
        for context in (None, [], {}, {**self.context(), "extra": True}):
            with self.subTest(context=context), self.assertRaises(ValueError):
                range_replay.make_request(context)
        baseline = opponent_ranges.build(self.hole, self.board, ["TR"], [])
        with self.assertRaises(ValueError):
            range_replay.make_request(self.context(), baseline)
        context = self.context()
        context["baseline_source"] = "equity_analysis"
        for baseline in ([], {}, {"ranges": {"TL": []}, "assumptions": {}}):
            with self.subTest(baseline=baseline), self.assertRaises(ValueError):
                range_replay.make_request(context, baseline)

    def test_legacy_actual_baseline_is_restored_without_rebuild_or_second_equity(self):
        context = self.context()
        context.update(baseline_source="equity_analysis", analysis_known=True)
        baseline = opponent_ranges.build(self.hole, self.board, ["TR"], [])
        baseline["ranges"]["TR"][0] = (baseline["ranges"]["TR"][0][0], 0.123)
        baseline["assumptions"]["TR"]["actual_analysis"] = True
        event = self.legacy_event(context, baseline)
        with (
            patch.object(opponent_ranges, "build") as build,
            patch.object(equity, "estimate") as estimate,
        ):
            replay = range_replay.replay(event, self.prefix())
        build.assert_not_called()
        estimate.assert_not_called()
        self.assertEqual(
            range_predictions.restore(replay, opponent_ranges.VERSION), baseline
        )
        self.assertEqual(replay["type"], "range_replay")
        self.assertEqual(replay["schema"], 1)
        self.assertEqual(replay["source_request_id"], event["request_id"])
        for field in (
            "seq",
            "hand_id",
            "time",
            "street",
            "frame",
            "dry_run",
            "session_id",
        ):
            self.assertEqual(replay[field], event[field])
        self.assertTrue(replay["analysis_known"])
        self.assertTrue(replay["analysis_required"])
        self.assertEqual(replay["baseline_source"], "equity_analysis")

    def test_actual_baseline_rebuild_matches_every_weight_assumption_and_fingerprint(
        self,
    ):
        rows, context = self.prefix(), self.context()
        context.update(baseline_source="equity_analysis", analysis_known=True)
        baseline = self.baseline(context, rows)
        event = json.loads(json.dumps(self.event(context, baseline)))
        with (
            patch.object(
                opponent_ranges, "build", wraps=opponent_ranges.build
            ) as build,
            patch.object(equity, "estimate") as estimate,
        ):
            replay = range_replay.replay(event, rows)
        build.assert_called_once_with(
            self.hole,
            self.board,
            ["TR"],
            analysis.decision_events(rows),
            profiles=context["profiles"],
            positions=context["positions"],
            table_size=5,
        )
        estimate.assert_not_called()
        self.assertEqual(
            range_predictions.restore(replay, opponent_ranges.VERSION), baseline
        )
        self.assertEqual(replay["baseline_source"], "equity_analysis")
        frozen = range_predictions.freeze(
            context["hand_id"],
            context["through_seq"],
            self.hole,
            self.board,
            {
                opponent_ranges.VERSION: range_predictions.restore(
                    replay, opponent_ranges.VERSION
                )
            },
        )
        self.assertEqual(frozen["prediction_id"], event["baseline_fingerprint"])

    def test_actual_rebuild_refuses_weight_or_assumption_drift_before_candidate(self):
        context = self.context()
        context["baseline_source"] = "equity_analysis"
        baseline = self.baseline(context)
        event = self.event(context, baseline)
        for damage in ("weight", "assumptions"):
            changed = deepcopy(baseline)
            if damage == "weight":
                cards, weight = changed["ranges"]["TR"][0]
                changed["ranges"]["TR"][0] = (cards, weight + 0.000001)
            else:
                changed["assumptions"]["TR"]["drift"] = "current model changed"
            with (
                self.subTest(damage=damage),
                patch.object(opponent_ranges, "build", return_value=changed),
                patch.object(range_lines, "build") as candidate,
            ):
                with self.assertRaisesRegex(
                    ValueError, "baseline fingerprint mismatch"
                ):
                    range_replay.replay(event, self.prefix())
                candidate.assert_not_called()

    def test_signed_summary_or_fingerprint_tampering_is_rejected(self):
        context = self.context()
        context["baseline_source"] = "equity_analysis"
        event = self.event(context, self.baseline(context))
        for damage in (
            "summary",
            "fingerprint",
            "malformed_summary",
            "vector",
            "source",
        ):
            changed = deepcopy(event)
            if damage == "summary":
                changed["baseline_summary"]["TR"]["actions"] = 0
            elif damage == "fingerprint":
                changed["baseline_fingerprint"] = "0" * 24
            elif damage == "malformed_summary":
                changed["baseline_summary"]["TR"]["combos"] = True
            elif damage == "vector":
                changed["baseline_model"] = {"indices": "hidden"}
            else:
                changed["baseline_source"] = "reference"
            with self.subTest(damage=damage), self.assertRaises(ValueError):
                range_replay.replay(signed(changed), self.prefix())

    def test_checksum_detects_unsigned_compact_summary_and_fingerprint_tampering(self):
        context = self.context()
        context["baseline_source"] = "equity_analysis"
        event = self.event(context, self.baseline(context))
        for field, value in (
            ("baseline_summary", {}),
            ("baseline_fingerprint", "0" * 24),
        ):
            changed = deepcopy(event)
            changed[field] = value
            with (
                self.subTest(field=field),
                self.assertRaisesRegex(ValueError, "checksum"),
            ):
                range_replay.replay(changed, self.prefix())

    def test_legacy_reference_request_remains_replayable(self):
        replay = range_replay.replay(self.legacy_event(), self.prefix())
        self.assertEqual(replay["baseline_source"], "reference")
        self.assertEqual(
            range_predictions.restore(replay, opponent_ranges.VERSION), self.baseline()
        )

    def test_legacy_frozen_baseline_identity_source_and_schema_fields_are_validated(
        self,
    ):
        context = self.context()
        context["baseline_source"] = "equity_analysis"
        baseline = self.baseline(context)
        event = self.legacy_event(context, baseline)
        for damage in ("source", "identity", "checksum", "schema_fields"):
            changed = deepcopy(event)
            if damage == "source":
                changed["baseline_source"] = "reference"
            elif damage == "identity":
                changed["baseline_model"] = range_predictions.freeze(
                    "other:1",
                    context["through_seq"],
                    self.hole,
                    self.board,
                    {opponent_ranges.VERSION: baseline},
                )
            elif damage == "checksum":
                changed["baseline_model"]["models"][opponent_ranges.VERSION][
                    "assumptions"
                ]["TR"]["tail"] = 0.5
            else:
                changed["baseline_fingerprint"] = "0" * 24
            with self.subTest(damage=damage), self.assertRaises(ValueError):
                range_replay.replay(signed(changed), self.prefix())

    def test_reference_baseline_uses_decision_events_and_frozen_context(self):
        event, rows = self.event(), self.prefix()
        baseline = opponent_ranges.build(
            self.hole,
            self.board,
            ["TR"],
            analysis.decision_events(rows),
            event["profiles"],
            event["positions"],
            table_size=5,
        )
        replay = range_replay.replay(event, rows)
        self.assertEqual(
            range_predictions.restore(replay, opponent_ranges.VERSION), baseline
        )
        self.assertEqual(replay["baseline_source"], "reference")

    def test_future_actions_boards_reveals_other_hands_and_input_mutations_are_irrelevant(
        self,
    ):
        rows, event = self.prefix(), self.event()
        original_rows, original_event = deepcopy(rows), deepcopy(event)
        expected = range_replay.replay(event, rows)
        future = [
            {"type": "action", "street": "turn", "seat": "TR", "action": "raise"},
            {"type": "street", "street": "river", "board": self.board + ["2h", "As"]},
            {"type": "showdown", "seat": "TR", "cards": ["Ah", "Ad"]},
            {"type": "hand_end"},
        ]
        for seq, row in enumerate(future, len(rows) + 1):
            row.update(hand_id="s:1", seq=seq)
        other_hand = {"type": "showdown", "hand_id": "s:2", "seq": 1}
        self.assertEqual(
            range_replay.replay(event, rows + future + [other_hand]), expected
        )
        self.assertEqual(rows, original_rows)
        self.assertEqual(event, original_event)
        expected_copy = deepcopy(expected)
        expected["models"][range_lines.VERSION]["assumptions"]["TR"]["actions"].clear()
        self.assertEqual(range_replay.replay(event, rows), expected_copy)

    def test_malformed_appended_future_records_do_not_invalidate_closed_prefix(self):
        event, rows = self.event(), self.prefix()
        expected = range_replay.replay(event, rows)
        future = [
            {"hand_id": "s:1", "type": "action", "seq": None},
            deepcopy(rows[-1]),
            None,
        ]
        self.assertEqual(range_replay.replay(event, rows + future), expected)

    def test_missing_reversed_duplicate_or_revealed_prefix_is_rejected(self):
        original = self.prefix()
        variants = [
            original[1:],
            original[:-1],
            original[::-1],
            original[:2] + [original[1]] + original[2:],
        ]
        for kind in ("showdown", "hand_end", "hand_start"):
            rows = deepcopy(original)
            rows[-1]["type"] = kind
            variants.append(rows)
        rows = deepcopy(original)
        rows[0]["hole"] = ["Ah", "Ad"]
        variants.append(rows)
        rows = deepcopy(original)
        rows[-1]["seq"] = True
        variants.append(rows)
        rows = deepcopy(original)
        rows[-1]["frame"] = 0
        variants.append(rows)
        for rows in variants:
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                range_replay.replay(self.event(), rows)

    def test_wrong_missing_regressing_or_future_board_in_prefix_is_rejected(self):
        variants = []
        for board in (["2h", "3h", "Kd"], self.board + ["2h"], ["3c", "3h", "3h"]):
            rows = self.prefix()
            rows[3]["board"] = board
            variants.append(rows)
        rows = self.prefix()
        rows[-1].update(type="snapshot", board=[], street="preflop")
        variants.append(rows)
        rows = self.prefix()
        rows[-1]["street"] = "turn"
        variants.append(rows)
        for rows in variants:
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                range_replay.replay(self.event(), rows)

    def test_future_board_on_gap_cannot_silently_shorten_the_captured_prefix(self):
        rows = self.prefix()
        rows[-1].update(type="gap", reason="unread_board", board=self.board + ["2h"])
        with self.assertRaisesRegex(ValueError, "future"):
            range_replay.replay(self.event(), rows)

    def test_request_checksum_schema_versions_and_event_identity_are_validated(self):
        for field, value, error in (
            ("request_id", "broken", "checksum"),
            ("request_schema", 3, "unsupported"),
            ("request_schema", True, "unsupported"),
            ("schema", 2, "unsupported"),
            ("baseline_version", "future-baseline", "version mismatch"),
            ("candidate_version", "future-candidate", "version mismatch"),
            ("type", "range_prediction", "unsupported"),
            ("seq", 1, "must follow"),
        ):
            event = self.event()
            event[field] = value
            if field not in ("request_id", "type", "seq"):
                signed(event)
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, error):
                range_replay.replay(event, self.prefix())

    def test_malformed_local_requests_and_rows_raise_only_value_error(self):
        variants = [None, [], {}, {"type": "range_request"}]
        for field, value in (
            ("hole", None),
            ("opponents", [[]]),
            ("profiles", []),
            ("positions", {"TR": []}),
            ("baseline_fingerprint", []),
            ("baseline_summary", []),
        ):
            request = self.event()
            request[field] = value
            variants.append(signed(request))
        request = self.event()
        del request["hole"]
        variants.append(request)
        for event in variants:
            with self.subTest(event=event), self.assertRaises(ValueError):
                range_replay.replay(event, self.prefix())
        for rows in (None, {}, [None], [{"hand_id": "s:1"}] + self.prefix()):
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                range_replay.replay(self.event(), rows)

    def test_recorded_partial_qdtd_prefix_retains_raise_with_unknown_order(self):
        hand = history.HandHistory("s:1", self.hole)
        hand.observe(real_frame())
        snapshot = real_frame()
        snapshot["seats"]["ME"].update(stack=88000, bet=12000)
        hand.observe(snapshot)
        snapshot["seats"]["TR"].update(stack=126500, bet=57500)
        hand.observe(snapshot)
        context = self.context(hand.events, board=[])
        replay = range_replay.replay(self.event(context), hand.events)
        model = range_predictions.restore(replay, range_lines.VERSION)
        observed = next(
            row
            for row in hand.events
            if row.get("seat") == "TR" and row["type"] == "action"
        )
        actions = model["assumptions"]["TR"]["actions"]
        self.assertTrue(hand.events[0]["partial"])
        self.assertEqual(actions[0]["seq"], observed["seq"])
        self.assertEqual(actions[0]["to"], 57500)
        self.assertEqual(actions[0]["group"], "raise_order_unknown")

    def test_real_unread_first_board_keeps_leading_gap_and_partial_raise_evidence(self):
        for board in ([], self.board):
            with self.subTest(board=board):
                hand = history.HandHistory("s:1", self.hole)
                hand.observe(real_frame(board=["3c"]))
                hand.observe(real_frame(board=board, at_start=True))
                snapshot = real_frame(board=board, at_start=True)
                snapshot["seats"]["TR"].update(stack=126500, bet=57500)
                hand.observe(snapshot)
                original = deepcopy(hand.events)
                self.assertEqual(hand.events[0]["type"], "gap")
                self.assertEqual(hand.events[0]["reason"], "unread_board")
                self.assertEqual(hand.events[0]["certainty"], "unknown")
                self.assertEqual(hand.events[1]["type"], "hand_start")
                self.assertTrue(hand.events[1]["partial"])
                context = self.context(hand.events, board=board)
                with patch.object(
                    range_lines, "build", wraps=range_lines.build
                ) as build:
                    replay = range_replay.replay(self.event(context), hand.events)
                self.assertEqual(build.call_args.args[3], original)
                self.assertEqual(hand.events, original)
                candidate = range_predictions.restore(replay, range_lines.VERSION)
                actions = candidate["assumptions"]["TR"]["actions"]
                self.assertTrue(actions)
                self.assertFalse(
                    any(
                        action["group"] in ("open", "3bet", "4bet")
                        for action in actions
                    )
                )
                if not board:
                    self.assertEqual(actions[0]["group"], "raise_order_unknown")

    def test_leading_gap_does_not_admit_actions_wrong_hole_or_duplicate_hand_start(
        self,
    ):
        hand = history.HandHistory("s:1", self.hole)
        hand.observe(real_frame(board=["3c"]))
        hand.observe(real_frame(board=self.board))
        context = self.context(hand.events)
        variants = []
        for fields in (
            {"type": "action", "action": "raise", "seat": "TR"},
            {"certainty": "observed"},
            {"reason": "arbitrary_prelude"},
        ):
            rows = deepcopy(hand.events)
            rows[0].update(fields)
            variants.append(rows)
        rows = deepcopy(hand.events)
        rows[1]["hole"] = ["Ah", "Ad"]
        variants.append(rows)
        rows = deepcopy(hand.events)
        rows[-1].update(type="hand_start", hole=self.hole[:])
        variants.append(rows)
        rows = deepcopy(hand.events)
        rows[0]["seq"] = 2
        variants.append(rows)
        for rows in variants:
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                range_replay.replay(self.event(context), rows)

    def test_initial_capture_error_between_unread_board_and_hand_start_is_replayable(
        self,
    ):
        hand = history.HandHistory("s:1", self.hole)
        hand.observe(real_frame(board=["3c"]))
        hand.record(
            "gap",
            "2026-10-21T09:02:31.000",
            reason="capture_error",
            certainty="unknown",
        )
        hand.observe(real_frame(board=self.board))
        original = deepcopy(hand.events)
        context = self.context(hand.events)
        with patch.object(range_lines, "build", wraps=range_lines.build) as build:
            replay = range_replay.replay(self.event(context), hand.events)
        self.assertEqual(build.call_args.args[3], original)
        self.assertEqual(hand.events, original)
        self.assertEqual(hand.events[2]["type"], "hand_start")
        self.assertTrue(hand.events[2]["partial"])
        candidate = range_predictions.restore(replay, range_lines.VERSION)
        self.assertEqual(candidate["assumptions"]["TR"]["actions"], [])

    def test_two_opponents_on_turn_replay_without_runtime_deadline(self):
        board = self.board + ["2h"]
        rows = self.prefix(board)
        context = self.context(rows, board)
        context["opponents"] = ["TL", "TR"]
        context["profiles"]["TL"] = "station"
        build = range_lines.build
        with patch.object(range_lines, "build", wraps=build) as candidate:
            result = range_replay.replay(self.event(context), rows)
        self.assertNotIn("time_budget", candidate.call_args.kwargs)
        self.assertEqual(
            set(result["models"][range_lines.VERSION]["ranges"]), {"TL", "TR"}
        )


if __name__ == "__main__":
    unittest.main()
