"""The T2 note under the top bar is read from an upscaled crop of its box (2026-12-04).

On real 9-max frames of 03-04.12 full-screen OCR read the T2 note as '12', nothing, 'bot21',
'h 1759' or 'bot218'; the crop of the note box read every one. Pixels and OCR tokens are the
samples the vision reads on those frames; see tests/fixtures/README.md.
"""

import gzip
import json
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from pokerbot.adapters.vision import layout, table
from pokerbot.engine import observations, player_notes
from pokerbot.engine.state import SessionState

with gzip.open(
    Path(__file__).parent / "fixtures" / "nine-max-t2-label-20261204.json.gz", "rt"
) as source:
    FRAMES = json.load(source)["frames"]

NOTES = {
    "card_12": "bot2174",
    "card_none": "bot2174",
    "card_bot21": "bot2174",
    "card_h1759": "bot759",
    "card_bot218": "bot2187",
    "table_read": "bot2174",
}
T2_NOTE_BOX = (205, 90, 220, 90)


class FixtureScreen:
    """Only the stored pixels; any other read fails instead of inventing the image."""

    def __init__(self, name):
        self.w, self.h = layout.SCREEN_SIZE
        self.pixels = {(x, y): (r, g, b) for x, y, r, g, b in FRAMES[name]["pixels"]}

    def px(self, x, y):
        return self.pixels[(x, y)]


def labels(items, name):
    seats = table.read_seats(items, table.table_layout(9), FixtureScreen(name))
    return {seat: rec.get("label") for seat, rec in seats.items()}


def cropped(name, crop=None):
    items = [dict(it) for it in FRAMES[name]["items"]]
    reply = FRAMES[name]["crop"] if crop is None else crop
    with mock.patch.object(table.android, "ocr", return_value=reply) as ocr:
        table.repair_crowded_labels(items, "frame.png", 9)
    return items, ocr


class TestT2NoteCrop(unittest.TestCase):
    def test_full_screen_ocr_misreads_the_t2_note(self):
        self.assertEqual(
            {name: labels(FRAMES[name]["items"], name)["T2"] for name in NOTES},
            {
                "card_12": None,
                "card_none": None,
                "card_bot21": "bot21",
                "card_h1759": "h 1759",
                "card_bot218": "bot218",
                "table_read": "bot2174",
            },
        )

    def test_the_crop_reads_every_t2_note(self):
        for name, note in NOTES.items():
            with self.subTest(frame=name):
                items, ocr = cropped(name)
                ocr.assert_called_once_with("frame.png", T2_NOTE_BOX, timeout=mock.ANY)
                self.assertEqual(labels(items, name)["T2"], note)

    def test_other_seats_keep_their_full_screen_notes(self):
        for name in NOTES:
            with self.subTest(frame=name):
                before = labels(FRAMES[name]["items"], name)
                after = labels(cropped(name)[0], name)
                before.pop("T2")
                after.pop("T2")
                self.assertEqual(after, before)

    def shared_rows_stack(self, extra_crop):
        items = [dict(it) for it in FRAMES["table_read"]["items"]]
        stack = next(it for it in items if it["t"] == "14.6K")
        stack["y"] -= 12
        crop = FRAMES["table_read"]["crop"] + [
            dict(stack, t=text) for text in extra_crop
        ]
        with mock.patch.object(table.android, "ocr", return_value=crop):
            table.repair_crowded_labels(items, "frame.png", 9)
        return table.read_seats(items, table.table_layout(9))["T2"]["stack"]

    def test_a_stack_in_the_rows_shared_with_the_note_box_stays(self):
        self.assertEqual(self.shared_rows_stack([]), 14600)

    def test_cut_digits_in_the_crop_never_become_the_t2_stack(self):
        self.assertEqual(self.shared_rows_stack(["4.6K"]), 14600)

    def test_an_empty_crop_leaves_no_t2_note(self):
        items, _ = cropped("card_bot21", crop=[])
        self.assertIsNone(labels(items, "card_bot21")["T2"])

    def test_a_five_seat_table_reads_no_crop(self):
        items = [dict(it) for it in FRAMES["card_bot21"]["items"]]
        with mock.patch.object(table.android, "ocr") as ocr:
            table.repair_crowded_labels(items, "frame.png", 5)
        ocr.assert_not_called()
        self.assertEqual(items, FRAMES["card_bot21"]["items"])


class TestFrameReadCropsTheT2Note(unittest.TestCase):
    def read(self, size):
        frame = SimpleNamespace()
        items = [dict(it) for it in FRAMES["card_bot218"]["items"]]
        with (
            mock.patch.object(observations.image, "png_from", return_value="frame.png"),
            mock.patch.object(
                observations.table, "read_table", return_value={"items": items}
            ),
            mock.patch.object(
                observations.table, "repair_hero_stack", return_value=None
            ),
            mock.patch.object(
                table.android, "ocr", return_value=FRAMES["card_bot218"]["crop"]
            ) as ocr,
        ):
            info = observations.read_frame_table(frame, size)
        return info, ocr

    def test_nine_seat_frames_take_the_t2_note_from_the_crop(self):
        info, ocr = self.read(9)
        ocr.assert_called_once_with("frame.png", T2_NOTE_BOX, timeout=mock.ANY)
        self.assertEqual(labels(info["items"], "card_bot218")["T2"], "bot2187")

    def test_five_seat_frames_read_no_crop(self):
        info, ocr = self.read(5)
        ocr.assert_not_called()
        self.assertEqual(info["items"], FRAMES["card_bot218"]["items"])


class TestSavedT2NoteIsConfirmed(unittest.TestCase):
    def test_the_save_check_reads_the_t2_note_from_the_crop(self):
        session = SessionState(table_size=9)
        attempt = dict(
            seat="T2",
            name="",
            label="bot2187",
            stage="saving",
            started=100.0,
            deadline=110.0,
            frames=4,
            timings={},
        )
        session.player_notes["attempt"] = attempt
        statuses = []
        items = [dict(it) for it in FRAMES["card_bot218"]["items"]]
        with (
            mock.patch.object(player_notes.time, "monotonic", return_value=105.0),
            mock.patch.object(player_notes.table, "screen_kind", return_value="table"),
            mock.patch.object(
                table.android, "ocr", return_value=FRAMES["card_bot218"]["crop"]
            ),
            mock.patch.object(
                player_notes.events,
                "emit_history",
                side_effect=lambda session, kind, **fields: statuses.append(
                    fields.get("status")
                ),
            ),
            mock.patch.object(player_notes.logger, "safe_log"),
        ):
            done = player_notes._on_table(
                session,
                attempt,
                FixtureScreen("card_bot218"),
                items,
                {"occluded": False},
                "frame.png",
            )
        self.assertTrue(done)
        self.assertEqual(statuses, ["saved"])


if __name__ == "__main__":
    unittest.main()
