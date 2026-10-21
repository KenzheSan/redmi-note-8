"""Offline manual reveals compare only genuine forecasts from a completed hand."""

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
from pokerbot.poker import opponent_ranges, range_predictions


def recorded_forecast():
    hole, board = ["Qd", "Td"], ["Ac", "7d", "2s"]
    model = opponent_ranges.build(hole, board, ["TR"], [])
    prediction = range_predictions.freeze("s:1", 3, hole, board, {"baseline": model})
    common = {"schema": 1, "hand_id": "s:1", "street": "flop"}
    return [
        dict(common, type="hand_start", seq=1, hole=hole),
        dict(common, type="street", seq=2, board=board),
        dict(common, type="snapshot", seq=3, board=board),
        dict(common, **prediction, type="range_prediction", seq=4),
        dict(common, type="hand_end", seq=5, reason="stop"),
    ]


class TestRangeHistoryCli(unittest.TestCase):
    def test_default_history_shows_forecast_without_encoded_vectors(self):
        text = history_cli.render(recorded_forecast())
        self.assertIn("Прогноз диапазонов", text)
        self.assertIn("baseline", text)
        self.assertNotIn("indices", text)
        self.assertNotIn("values", text)

    def test_manual_reveal_prints_score_from_frozen_weights(self):
        rows = recorded_forecast()
        with mock.patch.object(
            opponent_ranges, "build", side_effect=AssertionError("future leak")
        ):
            text = range_cli.reveal_report(rows, [("TR", "Ah", "Ad")])
        self.assertIn("Ручное вскрытие", text)
        self.assertIn("TR: Ah Ad", text)
        self.assertIn("log loss", text)
        self.assertIn("baseline", text)

    def test_reveal_requires_one_completed_hand_and_valid_time_order(self):
        for damage in ("active", "two_hands", "after_reveal", "bad_cutoff"):
            rows = recorded_forecast()
            if damage == "active":
                rows.pop()
            elif damage == "two_hands":
                rows.append(dict(rows[0], hand_id="s:2"))
            elif damage == "after_reveal":
                rows.insert(
                    3,
                    dict(
                        rows[0], type="showdown", seq=3, seat="TR", cards=["Ah", "Ad"]
                    ),
                )
            else:
                rows[3]["through_seq"] = rows[3]["seq"]
            with self.subTest(damage=damage), self.assertRaises(ValueError):
                range_cli.reveal_report(rows, [("TR", "Ah", "Ad")])

    def test_identity_change_does_not_score_old_players_forecast(self):
        rows = recorded_forecast()
        rows.insert(
            4, dict(rows[0], type="gap", seq=5, reason="player_changed", seat="TR")
        )
        rows[-1]["seq"] = 6
        with self.assertRaises(ValueError):
            range_cli.reveal_report(rows, [("TR", "Ah", "Ad")])

    def test_corrupt_forecasts_are_reported_without_cli_traceback(self):
        for damage in ("models", "model", "assumption", "action"):
            rows = recorded_forecast()
            prediction = rows[3]
            if damage == "models":
                prediction["models"] = []
            elif damage == "model":
                prediction["models"]["baseline"] = None
            elif damage == "assumption":
                prediction["models"]["baseline"]["assumptions"]["TR"] = None
            else:
                prediction["models"]["baseline"]["assumptions"]["TR"]["actions"] = [{}]
            with self.subTest(damage=damage):
                self.assertIn("повреждён", history_cli.render(rows))
                with self.assertRaises(ValueError):
                    range_cli.reveal_report(rows, [("TR", "Ah", "Ad")])

    def test_cli_accepts_manual_reveal_without_writing_history(self):
        rows = recorded_forecast()
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "history.jsonl")
            original = "\n".join(json.dumps(e) for e in rows) + "\n"
            with open(path, "w") as f:
                f.write(original)
            output = io.StringIO()
            with (
                mock.patch(
                    "sys.argv",
                    [
                        "history.py",
                        "--file",
                        path,
                        "--hand",
                        "s:1",
                        "--reveal",
                        "TR",
                        "Ah",
                        "Ad",
                    ],
                ),
                contextlib.redirect_stdout(output),
            ):
                history_cli.main()
            with open(path) as f:
                self.assertEqual(f.read(), original)
        self.assertIn("log loss", output.getvalue())

    def test_future_board_only_conditions_same_frozen_predictions(self):
        rows = deepcopy(recorded_forecast())
        rows.insert(
            -1,
            dict(rows[0], type="street", seq=5, board=["Ac", "7d", "2s", "3h", "4c"]),
        )
        rows[-1]["seq"] = 6
        text = range_cli.reveal_report(rows, [("TR", "Ah", "Ad")])
        self.assertIn("990", text)

    def test_duplicate_seat_or_overlapping_manual_hands_are_rejected(self):
        rows = recorded_forecast()
        for reveals in (
            [("TR", "Ah", "Ad"), ("TR", "Kh", "Kd")],
            [("TR", "Ah", "Ad"), ("TL", "Ah", "Kd")],
        ):
            with self.subTest(reveals=reveals), self.assertRaises(ValueError):
                range_cli.reveal_report(rows, reveals)


if __name__ == "__main__":
    unittest.main()
