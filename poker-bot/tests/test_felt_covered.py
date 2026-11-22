"""History skips a frame whose felt sample is covered.

Journal 18-22.11: 1337 frames lost seats that came back a frame later (seat_left/seat_joined). The
felt colour comes from one sample below the board; showdown chips, a profile card, the emoji menu or
the bet panel over it widened the bounds until avatars read as felt. A remembered felt colour did not
help: the overlay over a seat probe then read as an invented player (review 2026-11-22). Pixels are
the felt sample of real screenshots of 2026-11-22.
"""

import gzip
import json
import unittest
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace

from pokerbot.adapters.vision import layout, table
from pokerbot.adapters.vision.image import Screen
from pokerbot.engine import observations
from pokerbot.poker import history

with gzip.open(
    Path(__file__).parent / "fixtures" / "felt-sample-20261122.json.gz", "rt"
) as source:
    FRAMES = json.load(source)["frames"]


def frame(name):
    w, h = layout.SCREEN_SIZE
    data = bytearray(w * h * 4)
    for x, y, r, g, b in FRAMES[name]:
        i = (y * w + x) * 4
        data[i : i + 4] = bytes((r, g, b, 255))
    return Screen(bytes(data), w, h, 0)


ORDER = ["TL", "TR", "BR", "ME", "BL"]


def seat(stack, bet=0, cards=True):
    return {
        "stack": stack,
        "bet": bet,
        "name": None,
        "cards": cards,
        "badge": None,
        "bet_step": 1,
        "stack_step": 1,
    }


def snapshot(time, seats, covered=False, board=()):
    return {
        "time": time,
        "board": list(board),
        "pot": 1500,
        "pot_step": 1,
        "bb": 1000,
        "dealer": "TL",
        "actor": None,
        "table_size": 5,
        "seat_order": list(ORDER),
        "seats": seats,
        "at_start": False,
        "felt_covered": covered,
    }


# The 12:32:32 profile card: TL, BR and BL read as gone on the covered frame.
FULL = {
    "TL": seat(64600),
    "TR": seat(9500, 500),
    "BR": seat(9500),
    "ME": seat(230000, 1000),
    "BL": seat(25300),
}
COVERED = {name: FULL[name] for name in ("TR", "ME")}


class FeltCoveredTests(unittest.TestCase):
    def test_real_overlays_cover_the_sample(self):
        for name, covered in (
            ("clean", False),
            ("showdown", True),
            ("profile_card", True),
            ("emoji_menu", True),
            ("bet_panel", True),
            ("white_screen", True),
        ):
            with self.subTest(frame=name):
                self.assertIs(table.felt_covered(frame(name)), covered)

    def test_observe_history_flags_the_frame(self):
        self.assertIs(observations._felt_covered(frame("profile_card")), True)
        self.assertIs(observations._felt_covered(frame("clean")), False)
        # A frame object without pixels (tests, replays) is not covered.
        self.assertIs(observations._felt_covered(SimpleNamespace()), False)


class HistorySkipTests(unittest.TestCase):
    def observe(self, *frames):
        hand = history.HandHistory("x:1", ["Ah", "Kd"])
        out = [hand.observe(deepcopy(f)) for f in frames]
        return hand, out

    def test_covered_frame_records_nothing_and_loses_no_seat(self):
        hand, out = self.observe(
            snapshot("t1", FULL),
            snapshot("t2", COVERED, covered=True),
            snapshot("t3", FULL),
        )
        self.assertEqual(out[1], [])
        reasons = [e.get("reason") for e in hand.events if e["type"] == "gap"]
        self.assertNotIn("seat_left", reasons)
        self.assertNotIn("seat_joined", reasons)
        # t3 repeats t1: nothing changed under the card, so nothing is recorded at all.
        self.assertEqual(
            [e["time"] for e in hand.events if e["type"] == "snapshot"], ["t1"]
        )

    def test_a_real_change_shows_on_the_next_clean_frame(self):
        left = {name: rec for name, rec in FULL.items() if name != "BL"}
        hand, _ = self.observe(
            snapshot("t1", FULL),
            snapshot("t2", COVERED, covered=True),
            snapshot("t3", left),
        )
        gaps = [e for e in hand.events if e["type"] == "gap"]
        self.assertEqual(
            [(e["reason"], e.get("seat")) for e in gaps], [("seat_left", "BL")]
        )
        self.assertEqual(gaps[0]["time"], "t3")

    def test_covered_first_frame_waits_for_a_clean_one(self):
        hand, out = self.observe(
            snapshot("t1", COVERED, covered=True), snapshot("t2", FULL)
        )
        self.assertEqual(out[0], [])
        start = hand.events[0]
        self.assertEqual((start["type"], start["time"]), ("hand_start", "t2"))
        self.assertEqual(set(start["players"]), set(ORDER))


if __name__ == "__main__":
    unittest.main()
