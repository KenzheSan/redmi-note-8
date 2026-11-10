"""Replay locally extracted native OCR without invoking Vision or a device."""

import json
import unittest
from pathlib import Path
from unittest import mock

from pokerbot.adapters import android
from pokerbot.adapters.vision import layout, table

FIXTURE = Path(__file__).parent / "fixtures" / "right-button-ocr-20261110.json"
FRAMES = json.loads(FIXTURE.read_text())


class TestRightButtonRealFrames(unittest.TestCase):
    def test_all_saved_button_rows_replay_through_table_reader(self):
        self.assertEqual(len(FRAMES), 53)
        self.assertEqual(len({frame["file"] for frame in FRAMES}), 53)
        for frame in FRAMES:
            with self.subTest(file=frame["file"]):
                items = [{"t": text, "x": x, "y": y} for text, x, y in frame["buttons"]]
                with mock.patch.object(android, "ocr", return_value=items) as ocr:
                    info = table.read_table(frame["file"])
                ocr.assert_called_once_with(frame["file"])
                self.assertEqual(table.button_state(info), frame["state"])
                self.assertEqual(
                    table.right_button_label(info), frame["expected_label"]
                )
                self.assertEqual(
                    [
                        text
                        for text, x, _ in info["buttons"]
                        if x > layout.MID_BUTTON_X[1]
                    ],
                    frame["right_tokens"],
                )

    def test_active_frames_recognize_raise_and_bet(self):
        active = {
            frame["file"]: table.right_button_label(frame)
            for frame in FRAMES
            if table.button_state(frame) == "active"
        }
        self.assertEqual(
            active,
            {
                "001108-panel-not-opened.png": "raise",
                "085114-raise-changed.png": "bet",
                "212737-unsure.png": "raise",
                "225617-panel-not-opened.png": "bet",
            },
        )

    def test_pre_action_call_any_never_authorizes_right_tap(self):
        pre = [frame for frame in FRAMES if frame["state"] == "pre"]
        self.assertEqual(len(pre), 8)
        for frame in pre:
            with self.subTest(file=frame["file"]):
                self.assertEqual(frame["right_tokens"], ["Call Any"])
                self.assertIsNone(table.right_button_label(frame))

    def test_keyboard_and_lobby_words_remain_unknown(self):
        unrelated = {
            frame["file"]: frame
            for frame in FRAMES
            if frame["right_tokens"] in (["n", "m"], ["Создать игру"])
        }
        self.assertEqual(
            set(unrelated),
            {
                "084603-panel-unconfirmed.png",
                "160430-panel-unconfirmed.png",
                "last.png",
            },
        )
        for name, frame in unrelated.items():
            with self.subTest(file=name):
                self.assertIsNone(table.button_state(frame))
                self.assertIsNone(table.right_button_label(frame))


if __name__ == "__main__":
    unittest.main()
