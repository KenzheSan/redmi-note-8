"""Face-up opponent cards at showdown, read from crops of real 2026-10-26 screenshots."""

import base64
import gzip
import json
import unittest
from pathlib import Path

from pokerbot.adapters.vision import cards, layout
from pokerbot.adapters.vision.image import Screen

TABLE_BLUE = (74, 110, 152)


def frame(name):
    with gzip.open(
        Path(__file__).parent / "fixtures" / "shown-cards-20261026.json.gz", "rt"
    ) as source:
        crops = json.load(source)["frames"][name]["crops"]
    w, h = layout.SCREEN_SIZE
    data = bytearray(bytes(TABLE_BLUE + (255,)) * (w * h))
    for crop in crops:
        rgb = base64.b64decode(crop["rgb"])
        for row in range(crop["h"]):
            for col in range(crop["w"]):
                i = (row * crop["w"] + col) * 3
                j = ((crop["y"] + row) * w + crop["x"] + col) * 4
                data[j : j + 3] = rgb[i : i + 3]
    return Screen(bytes(data), w, h, 0)


class TestShownCards(unittest.TestCase):
    templates = cards.load_templates()

    def test_two_seats_show_down(self):
        self.assertEqual(
            cards.read_shown(
                frame("171951"),
                self.templates,
                ["9h", "6s", "Th", "7h", "Ad"],
                layout.SEATS_5,
            ),
            {"TL": ["Kc", "7d"], "TR": ["9d", "2d"]},
        )

    def test_bottom_seat_and_a_river_bluff(self):
        self.assertEqual(
            cards.read_shown(
                frame("172543"),
                self.templates,
                ["3s", "7c", "Qh", "6c", "Th"],
                layout.SEATS_5,
            ),
            {"TL": ["Kh", "Jd"], "BL": ["3h", "2h"]},
        )

    def test_right_seats_show_down(self):
        self.assertEqual(
            cards.read_shown(
                frame("172656"),
                self.templates,
                ["Js", "2s", "4s", "7d", "4c"],
                layout.SEATS_5,
            ),
            {"TR": ["Qd", "Jh"], "BR": ["Th", "9h"]},
        )

    def test_river_without_showdown_shows_nothing(self):
        self.assertEqual(
            cards.read_shown(
                frame("172528"),
                self.templates,
                ["3s", "7c", "Qh", "6c", "Th"],
                layout.SEATS_5,
            ),
            {},
        )

    def test_a_board_card_is_not_a_shown_card(self):
        self.assertEqual(
            cards.read_shown(
                frame("171951"),
                self.templates,
                ["Kc", "6s", "Th", "7h", "Ad"],
                layout.SEATS_5,
            ),
            {"TR": ["9d", "2d"]},
        )


if __name__ == "__main__":
    unittest.main()
