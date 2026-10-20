"""Items 4-5 without a phone: seat reading, opponent types, hands.csv."""
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import bot  # noqa: E402
import players  # noqa: E402
import stats  # noqa: E402
import vision  # noqa: E402

# Full-screen OCR recorded from a 5-seat 5/10 table: Bars 1.22K, Davro 1.82K (SB, 5 in), Эльна 590 (BB, 10 in),
# us 590, Malka 1.19K. Small numbers under stacks are player levels and must be ignored.
TABLE = [
    {"t": "1.22K", "x": 61, "y": 234, "w": 98, "h": 34}, {"t": "1.82K", "x": 957, "y": 238, "w": 95, "h": 30},
    {"t": "32", "x": 1025, "y": 268, "w": 30, "h": 23}, {"t": "KBars", "x": 26, "y": 410, "w": 102, "h": 35},
    {"t": "Davro", "x": 923, "y": 411, "w": 98, "h": 34}, {"t": "5", "x": 975, "y": 560, "w": 30, "h": 37},
    {"t": "1.19K", "x": 64, "y": 1571, "w": 95, "h": 30}, {"t": "14", "x": 129, "y": 1601, "w": 33, "h": 23},
    {"t": "10", "x": 957, "y": 1516, "w": 54, "h": 37}, {"t": "590", "x": 991, "y": 1567, "w": 67, "h": 34},
    {"t": "53", "x": 1025, "y": 1601, "w": 30, "h": 27}, {"t": "590", "x": 546, "y": 1652, "w": 61, "h": 30},
    {"t": "85", "x": 577, "y": 1683, "w": 33, "h": 27}, {"t": "Malka", "x": 30, "y": 1744, "w": 91, "h": 34},
    {"t": "Ольна", "x": 923, "y": 1744, "w": 105, "h": 31}, {"t": "5 / 10", "x": 489, "y": 128, "w": 95, "h": 34},
]


class TestSeats(unittest.TestCase):
    def test_read_seats(self):
        got = vision.read_seats(TABLE, vision.SEATS_5)
        self.assertEqual(got["TL"], {"stack": 1220, "bet": 0, "name": "KBars"})
        self.assertEqual(got["TR"], {"stack": 1820, "bet": 5, "name": "Davro"})
        self.assertEqual(got["BR"], {"stack": 590, "bet": 10, "name": "Ольна"})
        self.assertEqual(got["ME"]["stack"], 590)
        self.assertEqual(got["BL"]["stack"], 1190)

    def test_header_bb(self):
        self.assertEqual(vision.read_table_bb(TABLE), 10)


class TestPlayers(unittest.TestCase):
    def test_kinds_need_enough_hands(self):
        db = {}
        for _ in range(10):
            players.observe(db, "Station...", True, False)
        self.assertIsNone(players.kind(db, "Station"))
        for _ in range(15):
            players.observe(db, "Station", True, False)
        self.assertEqual(players.kind(db, "station…"), "station")

    def test_nit_and_regular(self):
        db = {}
        for i in range(30):
            players.observe(db, "Nit", i == 0, False)
            players.observe(db, "Reg", i % 4 == 0, False)
        self.assertEqual(players.kind(db, "Nit"), "nit")
        self.assertIsNone(players.kind(db, "Reg"))


class TestHandsCsv(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.patch = mock.patch.object(stats, "HANDS", os.path.join(self.tmp, "hands.csv"))
        self.patch.start()
        bot.HAND.update(hole=("Ah", "Kd"), start=None, bb=None, pos=None)

    def tearDown(self):
        self.patch.stop()

    def test_delta_includes_posted_blind(self):
        bot.record_hand_start({"ME": {"stack": 590, "bet": 0}}, 10, "BTN")
        bot.HAND["hole"] = ("7c", "2d")
        bot.record_hand_start({"ME": {"stack": 640, "bet": 10}}, 10, "BB")  # 650 incl. the posted BB
        rows = stats.load()
        self.assertEqual(len(rows), 1)
        self.assertEqual((rows[0]["hole"], rows[0]["pos"], rows[0]["delta"], rows[0]["delta_bb"]),
                         ("AhKd", "BTN", "60", "6.0"))

    def test_unreadable_stack_skips(self):
        bot.record_hand_start({"ME": {"stack": None}}, 10, "BTN")
        self.assertEqual(stats.load(), [])


if __name__ == "__main__":
    unittest.main()
