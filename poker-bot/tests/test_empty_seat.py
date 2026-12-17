"""An empty seat is proven only by a clean felt, no avatar and the dashed box (14.12 frames)."""

import gzip
import json
import unittest
from pathlib import Path

from pokerbot.adapters.vision import layout, table

with gzip.open(
    Path(__file__).parent / "fixtures" / "empty-seat-20261214.json.gz", "rt"
) as source:
    FRAMES = json.load(source)["frames"]


class FixtureScreen:
    """Only the stored probe pixels of a real frame; any other read fails."""

    def __init__(self, name):
        self.w, self.h = layout.SCREEN_SIZE
        self.pixels = {(x, y): (r, g, b) for x, y, r, g, b in FRAMES[name]["pixels"]}

    def px(self, x, y):
        return self.pixels[(x, y)]


def seat_point(seat):
    return next((cx, cy) for name, cx, cy in layout.SEATS_5 if name == seat)


class TestEmptySeat(unittest.TestCase):
    def test_dashed_box_on_a_clean_felt_is_an_empty_seat(self):
        self.assertTrue(table.empty_seat(FixtureScreen("clean"), *seat_point("TR")))

    def test_occupied_seats_are_not_empty_even_with_a_felt_coloured_avatar(self):
        screen = FixtureScreen("clean")
        for seat in ("TL", "BR", "BL"):
            with self.subTest(seat=seat):
                self.assertFalse(table.empty_seat(screen, *seat_point(seat)))

    def test_a_covered_felt_proves_no_empty_seat(self):
        screen = FixtureScreen("covered")
        self.assertTrue(table.felt_covered(screen))
        self.assertFalse(table.empty_seat(screen, *seat_point("TL")))


if __name__ == "__main__":
    unittest.main()
