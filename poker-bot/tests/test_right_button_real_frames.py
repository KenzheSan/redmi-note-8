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


ARROW_FIXTURE = Path(__file__).parent / "fixtures" / "right-button-arrow-20261204.json"
ARROW_FRAMES = json.loads(ARROW_FIXTURE.read_text())
ARROW_SHOTS = {
    "195016-raise-redirected.png",
    "195303-raise-redirected.png",
    "200429-raise-redirected.png",
    "200801-raise-redirected.png",
}


def replayed(frame):
    items = [{"t": text, "x": x, "y": y} for text, x, y in frame["buttons"]]
    with mock.patch.object(android, "ocr", return_value=items):
        info = table.read_table(frame["file"])
    return table.button_state(info), table.right_button_label(info)


class TestRaiseArrowFrames(unittest.TestCase):
    """9-max frames of 04.12: OCR read the red arrow over Raise as a lone 'T' (y 2044)."""

    def test_the_arrow_over_raise_leaves_the_raise_label(self):
        arrow = [
            frame for frame in ARROW_FRAMES if ["T", 866, 2044] in frame["buttons"]
        ]
        self.assertEqual({frame["file"] for frame in arrow}, ARROW_SHOTS)
        for frame in arrow:
            with self.subTest(file=frame["file"]):
                self.assertEqual(replayed(frame), ("active", "raise"))

    def test_other_saved_frames_keep_their_right_label(self):
        others = [frame for frame in ARROW_FRAMES if frame["file"] not in ARROW_SHOTS]
        self.assertEqual(len(others), 11)
        for frame in others:
            with self.subTest(file=frame["file"]):
                self.assertEqual(
                    replayed(frame), (frame["state"], frame["expected_label"])
                )


if __name__ == "__main__":
    unittest.main()
