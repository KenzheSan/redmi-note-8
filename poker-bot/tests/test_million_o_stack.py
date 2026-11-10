"""2026-11-10 15:25/15:30: a 1.00x M hero stack printed as '1.0M' left the bot waiting forever.

Full-frame OCR read the label as '1.OM' (letter O), the label crop read '1.0M'. The amount parser
already treats that O as a zero, but the numeric token filter dropped '1.OM' first, so the
full-frame stack was missing and balance verification never agreed with the crop.
"""

import gzip
import json
import unittest
from pathlib import Path
from unittest import mock

from pokerbot.adapters import android
from pokerbot.adapters.vision import image, layout, table
from pokerbot.engine import observations


class TestMillionLetterOStack(unittest.TestCase):
    def setUp(self):
        with gzip.open(
            Path(__file__).parent / "fixtures" / "hero-stack-1om.json.gz", "rt"
        ) as source:
            self.fixture = json.load(source)

    def test_recorded_full_frame_reads_letter_o_as_zero(self):
        texts = [it["t"] for it in self.fixture["full_items"]]
        self.assertIn("1.OM", texts)
        seats = table.read_seats(
            self.fixture["full_items"], [layout.SEATS_5[3]], precision=True
        )
        self.assertEqual(seats["ME"]["stack"], 1000000)
        self.assertEqual(seats["ME"]["stack_step"], 10000)

    def test_recorded_frame_verifies_balance_against_the_crop(self):
        seats = table.read_seats(
            self.fixture["full_items"], [layout.SEATS_5[3]], precision=True
        )
        seats["ME"].update(bet=0, bet_step=1, bet_exact=True)
        with (
            mock.patch.object(table, "table_layout", return_value=layout.SEATS_5),
            mock.patch.object(image, "png_from", return_value="frame.png"),
            mock.patch.object(android, "ocr", return_value=self.fixture["crop_items"]),
        ):
            verified = observations.balance_info(object.__new__(_Frame), seats)
        self.assertTrue(verified["_balance_verified"])

    def test_letter_o_tokens_are_numeric_like_the_parser_reads_them(self):
        for text, value, step in (
            ("1.OM", 1000000, 10000),
            ("1.0M", 1000000, 10000),
            # The same label at the next millions (asked by the user 2026-11-10).
            ("2.OM", 2000000, 10000),
            ("3.OM", 3000000, 10000),
            ("4.OM", 4000000, 10000),
            ("2.O5M", 2050000, 10000),
            ("3M", 3000000, 10000),
            ("13.OK", 13000, 100),
            ("1O0K", 100000, 1000),
        ):
            with self.subTest(text=text):
                self.assertTrue(table.numeric_token(text))
                self.assertEqual(table.parse_amount(text), value)
                self.assertEqual(table.amount_step(text), step)

    def test_names_and_lone_letters_stay_non_numeric(self):
        for text in ("O", "OM", "OK", "OOM", "Олех", "ios", "olexpitux", "X"):
            with self.subTest(text=text):
                self.assertFalse(table.numeric_token(text))

    def test_turn_ring_damage_with_letter_o_still_requests_the_label_crop(self):
        for text in ("I.OM", ".OM", "l.OM"):
            with self.subTest(text=text):
                self.assertTrue(table.DAMAGED_MILLIONS.fullmatch(text))


class _Frame:
    pass


if __name__ == "__main__":
    unittest.main()
