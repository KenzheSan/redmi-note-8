"""Source precision and all-in observations without touching the strategy's legacy seat reader."""

import os
import sys
import unittest
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pokerbot.adapters import android
from pokerbot.adapters.vision import layout
from pokerbot.adapters.vision import table as table_vision
from tests import test_history as history_tests


class TestPotVision(unittest.TestCase):
    def test_live_all_in_arrows_have_a_separate_kind(self):
        s = history_tests.TestHistoryVision().recorded("live-badges.json.gz")
        got = {
            n: table_vision.action_badge(s, x, y, include_allin=True)
            for n, x, y in layout.SEATS_5
        }
        self.assertEqual(
            got, {"TL": "allin", "TR": "allin", "BR": "fold", "ME": "fold", "BL": None}
        )

    def test_amount_resolution_is_not_invented_precision(self):
        for text, step in (
            ("1000", 1),
            ("1,250", 1),
            ("1K", 1000),
            ("1.25K", 10),
            ("1,5K", 100),
            ("1.000K", 1),
            ("1.2M", 100000),
            ("1,250K", 1000),
            ("37.50", 0),
            ("37.00", 1),
            ("1.2505K", 0),
            ("1,234,567K", 1000),
        ):
            self.assertEqual(table_vision.amount_step(text), step, text)

    def test_pot_display_retains_resolution(self):
        with mock.patch.object(
            android, "ocr", return_value=[{"t": "Pot: 1.2K", "x": 440, "y": 815}]
        ):
            info = table_vision.read_table("same.png")
        self.assertEqual((info["pot"], info["pot_step"]), (1200, 100))

    def read(self, items, raw, badge=None):
        with (
            mock.patch.object(table_vision, "read_seats", return_value=raw),
            mock.patch.object(table_vision, "occupied", return_value=list(raw)),
            mock.patch.object(
                table_vision,
                "in_hand_seats",
                return_value=[n for n in raw if n != "ME"],
            ),
            mock.patch.object(table_vision, "action_badge", return_value=badge),
        ):
            return table_vision.read_history_seats(
                items,
                layout.SEATS_5,
                SimpleNamespace(px=lambda x, y: (71, 107, 141)),
                True,
            )

    def test_rounded_bet_and_stack_are_marked(self):
        items = [
            {"t": "1.2K", "x": 530, "y": 1570, "w": 70, "h": 30},
            {"t": "120K", "x": 546, "y": 1652, "w": 61, "h": 30},
        ]
        r = self.read(items, {"ME": {"stack": 120000, "bet": 1200, "name": None}})["ME"]
        self.assertEqual(r["bet"], 1200)
        self.assertFalse(r["bet_exact"])
        self.assertFalse(r["stack_exact"])

    def test_literal_zero_to_the_right_of_all_in_badge_is_readable(self):
        items = [{"t": "0", "x": 1030, "y": 238, "w": 30, "h": 30}]
        r = self.read(items, {"TR": {"stack": None, "bet": 0, "name": None}}, "allin")[
            "TR"
        ]
        self.assertEqual(r["stack"], 0)
        self.assertTrue(r["stack_exact"])
        self.assertEqual(r["badge"], "allin")

    def test_no_zero_is_inferred_from_all_in_badge_alone(self):
        r = self.read([], {"TR": {"stack": None, "bet": 0, "name": None}}, "allin")[
            "TR"
        ]
        self.assertIsNone(r["stack"])


if __name__ == "__main__":
    unittest.main()
