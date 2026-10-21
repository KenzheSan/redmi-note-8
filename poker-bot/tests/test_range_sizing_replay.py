"""Explicit size-aware replay of controlled QdTd records never changes live ranges."""

import contextlib
import io
import unittest
from copy import deepcopy
from unittest import mock

from pokerbot.cli import ranges as range_cli
from pokerbot.poker import opponent_ranges, range_lines, range_predictions, range_replay
from tests import test_range_replay_cli as replay_cli_tests
from tests.test_range_replay import signed
from tests.test_range_sizing_lines import SIZED_VERSION, opening_events


def records():
    rows = opening_events(16000)
    context = {
        "hand_id": rows[0]["hand_id"],
        "through_seq": rows[-1]["seq"],
        "hole": ["Qd", "Td"],
        "board": [],
        "opponents": ["TR"],
        "profiles": {"TR": "unknown"},
        "positions": {"TR": "BTN"},
        "table_size": 5,
        "baseline_source": "reference",
        "analysis_known": False,
        "analysis_required": False,
    }
    request = {
        **range_replay.make_request(context),
        "schema": 1,
        "type": "range_request",
        "seq": context["through_seq"] + 1,
        "frame": rows[-1]["frame"],
        "street": "preflop",
    }
    rows.append(request)
    rows.append(
        {
            "type": "hand_end",
            "hand_id": context["hand_id"],
            "seq": request["seq"] + 1,
            "reason": "stop",
        }
    )
    return rows


class TestRangeSizingReplay(unittest.TestCase):
    def command(self, rows, *options):
        return replay_cli_tests.TestRangeReplayCli.command(self, rows, *options)

    def test_explicit_sizing_adds_a_third_model_preserving_both_previous_models(self):
        rows = records()
        request = rows[-2]
        original = deepcopy(rows)
        previous = range_replay.replay(request, rows)
        current = range_replay.replay(request, rows, include_sizing=True)
        self.assertEqual(rows, original)
        self.assertEqual(
            set(current["models"]),
            {opponent_ranges.VERSION, range_lines.VERSION, SIZED_VERSION},
        )
        for version in previous["models"]:
            self.assertEqual(current["models"][version], previous["models"][version])
        self.assertEqual(current["source_request_id"], request["request_id"])
        self.assertEqual(current["through_seq"], request["through_seq"])
        self.assertNotEqual(current["prediction_id"], previous["prediction_id"])
        sequential = range_predictions.restore(current, range_lines.VERSION)
        sized = range_predictions.restore(current, SIZED_VERSION)
        self.assertNotEqual(sequential["ranges"], sized["ranges"])
        self.assertEqual(
            sized["assumptions"]["TR"]["actions"][0]["size_effect"]["ratio"], 8
        )

    def test_future_reveals_and_large_bets_do_not_change_the_replayed_model(self):
        rows = records()
        before = range_replay.replay(rows[-2], rows, include_sizing=True)
        rows.extend(
            [
                {
                    "type": "showdown",
                    "hand_id": rows[0]["hand_id"],
                    "seq": 100,
                    "street": "river",
                    "board": ["Ah", "Ad", "Ks", "Kc", "7h"],
                    "cards": ["2s", "2c"],
                },
                {
                    "type": "action",
                    "hand_id": rows[0]["hand_id"],
                    "seq": 101,
                    "street": "river",
                    "seat": "TR",
                    "to": 999999,
                },
            ]
        )
        after = range_replay.replay(rows[-4], rows, include_sizing=True)
        self.assertEqual(after, before)

    def test_sizing_does_not_bypass_prefix_or_requested_version_checks(self):
        for damage in ("prefix", "version"):
            with self.subTest(damage=damage):
                rows = records()
                request = rows[-2]
                if damage == "prefix":
                    del rows[1]
                else:
                    request["candidate_version"] = "unrecognized-version"
                    signed(request)
                with self.assertRaises(ValueError):
                    range_replay.replay(request, rows, include_sizing=True)

    def test_replay_rows_and_manual_reveal_compare_all_three_models_without_writes(
        self,
    ):
        rows = records()
        original = deepcopy(rows)
        replayed = range_cli.replay_rows(rows, include_sizing=True)
        self.assertEqual(rows, original)
        prediction = next(e for e in replayed if e["type"] == "range_replay")
        evaluated = range_predictions.evaluate(prediction, "TR", ["Ah", "Ad"])
        self.assertEqual(set(evaluated["models"]), set(prediction["models"]))
        text = range_cli.reveal_report(replayed, [("TR", "Ah", "Ad")])
        self.assertIn(SIZED_VERSION, text)
        self.assertIn("log loss", text)

    def test_cli_requires_an_explicit_replay_and_explains_the_weight_factor(self):
        text = self.command(records(), "--replay-ranges", "--range-sizing")
        for version in (opponent_ranges.VERSION, range_lines.VERSION, SIZED_VERSION):
            self.assertIn(version, text)
        self.assertIn("open_bb=8", text)
        self.assertIn("штраф", text)
        errors = io.StringIO()
        with contextlib.redirect_stderr(errors), self.assertRaises(SystemExit):
            self.command(records(), "--range-sizing")
        self.assertIn("--replay-ranges", errors.getvalue())

    def test_normal_replay_does_not_build_the_sizing_model(self):
        with mock.patch.object(range_lines, "build", wraps=range_lines.build) as build:
            text = self.command(records(), "--replay-ranges")
        self.assertNotIn(SIZED_VERSION, text)
        self.assertEqual(build.call_count, 1)
        self.assertNotIn("version", build.call_args.kwargs)

    def test_damaged_optional_size_metadata_is_reported_without_a_traceback(self):
        for effect in (
            None,
            [],
            {},
            {"known": False},
            {
                "known": True,
                "basis": "open_bb",
                "ratio": "8",
                "exponent": 1.25,
                "penalty": 0.1,
            },
        ):
            with self.subTest(effect=effect):
                model = range_lines.build(
                    ["Qd", "Td"], [], ["TR"], opening_events(), version=SIZED_VERSION
                )
                model["assumptions"]["TR"]["actions"][0]["size_effect"] = effect
                prediction = range_predictions.freeze(
                    "sizing:qdtd", 5, ["Qd", "Td"], [], {SIZED_VERSION: model}
                )
                self.assertIn(
                    "повреждённые признаки размера", range_cli.describe(prediction)
                )


if __name__ == "__main__":
    unittest.main()
