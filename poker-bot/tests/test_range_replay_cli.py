"""Offline replay is explicit, labelled, and never changes the source journal."""

import contextlib
import io
import json
import os
import tempfile
import unittest
from copy import deepcopy
from unittest import mock

from pokerbot.cli import history as history_cli
from pokerbot.cli import ranges as range_cli
from pokerbot.poker import range_lines, range_replay
from pokerbot.poker.history import HandHistory
from tests.test_history import frame


def recorded_request():
    hole = ["Qd", "Td"]
    hand = HandHistory("s:1", hole)
    hand.observe(frame())
    changed = frame()
    changed["seats"]["ME"].update(stack=88000, bet=12000)
    hand.observe(changed)
    changed["seats"]["TR"].update(stack=126500, bet=57500)
    hand.observe(changed)
    context = {
        "hand_id": hand.hand_id,
        "through_seq": hand.events[-1]["seq"],
        "hole": hole,
        "board": [],
        "opponents": ["TR"],
        "profiles": {"TR": "unknown"},
        "positions": {},
        "table_size": 5,
        "baseline_source": "reference",
        "analysis_known": False,
        "analysis_required": False,
    }
    hand.record("decision", "now", action="fold")
    hand.record("input_sent", "now", action="fold")
    hand.record("range_request", "now", **range_replay.make_request(context))
    hand.finish("stop", "now")
    return hand.events


class TestRangeReplayCli(unittest.TestCase):
    def command(self, rows, *options):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "history.jsonl")
            original = "\n".join(json.dumps(e) for e in rows) + "\n"
            with open(path, "w") as f:
                f.write(original)
            output = io.StringIO()
            with (
                mock.patch("sys.argv", ["history.py", "--file", path, *options]),
                contextlib.redirect_stdout(output),
            ):
                history_cli.main()
            with open(path) as f:
                self.assertEqual(f.read(), original)
            return output.getvalue()

    def test_default_history_shows_input_bookmark_without_computing_ranges(self):
        rows = recorded_request()
        with mock.patch.object(
            range_lines, "build", side_effect=AssertionError("implicit replay")
        ):
            text = self.command(rows)
        self.assertIn("Срез диапазонов", text)
        self.assertIn("--replay-ranges", text)
        self.assertNotIn("Прогноз диапазонов", text)

    def test_explicit_offline_replay_and_manual_reveal_are_read_only(self):
        text = self.command(
            recorded_request(), "--replay-ranges", "--reveal", "TR", "Ah", "Ad"
        )
        self.assertIn("Офлайн-воспроизведение", text)
        self.assertIn(range_lines.VERSION, text)
        self.assertIn("сравнительная", text)
        self.assertIn("log loss", text)
        self.assertIn("TR: Ah Ad", text)

    def test_replay_rows_retains_provenance_without_changing_input_rows(self):
        rows = recorded_request()
        original = deepcopy(rows)
        replayed = range_cli.replay_rows(rows)
        prediction = next(e for e in replayed if e["type"] == "range_replay")
        request = next(e for e in rows if e["type"] == "range_request")
        self.assertEqual(rows, original)
        self.assertEqual(prediction["source_request_id"], request["request_id"])
        self.assertEqual(prediction["through_seq"], request["through_seq"])
        self.assertNotIn("range_prediction", [e["type"] for e in replayed])

    def test_reveal_without_replay_flag_does_not_silently_rebuild(self):
        errors = io.StringIO()
        with (
            mock.patch.object(
                range_lines, "build", side_effect=AssertionError("implicit replay")
            ),
            contextlib.redirect_stderr(errors),
            self.assertRaises(SystemExit),
        ):
            self.command(recorded_request(), "--reveal", "TR", "Ah", "Ad")
        self.assertIn("--replay-ranges", errors.getvalue())

    def test_corrupt_replay_request_reports_cli_error_without_traceback(self):
        rows = recorded_request()
        request = next(e for e in rows if e["type"] == "range_request")
        request["opponents"] = ["ME"]
        errors = io.StringIO()
        with contextlib.redirect_stderr(errors), self.assertRaises(SystemExit):
            self.command(rows, "--replay-ranges")
        self.assertIn("error:", errors.getvalue())
        self.assertIn("checksum", errors.getvalue())
        self.assertNotIn("Traceback", errors.getvalue())


if __name__ == "__main__":
    unittest.main()
