"""Items 4-5 without a phone: seat reading, opponent types, hands.csv."""
import os
import gzip
import json
import sys
import tempfile
import unittest
from unittest import mock
from types import SimpleNamespace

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

    def test_buyin_title_with_ocr_slash_does_not_mask_blinds(self):
        # Actual OCR from the 08:54:15 live frame: the title precedes the correct blind line.
        items = [{"t": "40K - 400K /", "x": 417, "y": 82, "w": 299, "h": 61},
                 {"t": "1K / 2K", "x": 475, "y": 128, "w": 119, "h": 36}]
        self.assertEqual(vision.read_table_bb(items), 2000)

    def test_nonblind_numbers_with_slash_are_ignored(self):
        items = [{"t": "40K - 400K / 100", "y": 82}, {"t": "1K / 2K", "y": 128}]
        self.assertEqual(vision.read_table_bb(items), 2000)


class TableScreen:
    """Seat geometry with texture colours sampled from the actual 1K/2K green table."""

    GREEN = [(0, 106, 53), (0, 147, 116), (0, 151, 122),
             (0, 148, 114), (0, 118, 74), (0, 134, 101)]

    def __init__(self, seats, occupied, green=True):
        self.seats, self.occupied, self.green = seats, occupied, green

    def px(self, x, y):
        for name, cx, cy in self.seats:
            if name in self.occupied and abs(x - int(cx * vision.K)) < 50 and abs(y - int(cy * vision.K)) < 50:
                return (200, 180, 160)
        return self.GREEN[(x // 7 + y // 11) % len(self.GREEN)] if self.green else (71, 107, 141)


class TestTableThemes(unittest.TestCase):
    def test_real_flop_pot_chips_do_not_hide_players(self):
        path = os.path.join(os.path.dirname(__file__), "fixtures", "green-flop.json.gz")
        with gzip.open(path, "rt") as f:
            fixture = json.load(f)
        pixels = {(x, y): (r, g, b) for x, y, r, g, b in fixture["pixels"]}
        frame = SimpleNamespace(px=lambda x, y: pixels[(x, y)])
        self.assertEqual(vision.position(frame), tuple(fixture["expected_position"]))

    def test_real_green_texture_is_five_seats(self):
        frame = TableScreen(vision.SEATS_5, {s[0] for s in vision.SEATS_5})
        self.assertEqual(vision.table_layout(frame), vision.SEATS_5)

    def test_empty_green_seats_are_not_players(self):
        frame = TableScreen(vision.SEATS_5, {"TL", "ME", "BL"})
        self.assertEqual(vision.occupied(frame, vision.SEATS_5), ["TL", "ME", "BL"])

    def test_nine_seats_remain_detectable_in_both_themes(self):
        for green in (False, True):
            frame = TableScreen(vision.SEATS_9, {s[0] for s in vision.SEATS_9}, green)
            self.assertEqual(vision.table_layout(frame), vision.SEATS_9)

    def test_blue_five_seat_table_is_preserved(self):
        frame = TableScreen(vision.SEATS_5, {s[0] for s in vision.SEATS_5}, green=False)
        self.assertEqual(vision.table_layout(frame), vision.SEATS_5)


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

    def test_unreadable_stack_retries_without_losing_previous_result(self):
        # Real 1K/2K table: our 75K stack is briefly hidden during the next deal.
        bot.HAND.update(hole=("9h", "4d"), start_pending=True)
        bot.record_hand_start({"ME": {"stack": 75000, "bet": 0}}, 2000, "BTN")
        bot.HAND.update(hole=("7h", "4s"), start_pending=True)
        bot.record_hand_start({"ME": {"stack": None}}, 2000, "SB")
        self.assertTrue(bot.HAND["start_pending"])
        self.assertEqual(bot.HAND["start"], 75000)
        bot.record_hand_start({"ME": {"stack": 72000, "bet": 1000}}, 2000, "SB")
        self.assertEqual(float(stats.load()[0]["delta"]), -2000)

    def test_missing_blind_retries_start(self):
        bot.HAND.update(start_pending=True)
        bot.record_hand_start({"ME": {"stack": 75000}}, None, "BTN")
        self.assertTrue(bot.HAND["start_pending"])

    def test_late_postflop_stack_does_not_become_a_hand_start(self):
        bot.HAND.update(start_pending=True, start=75000)
        bot.record_hand_start({"ME": {"stack": 65000, "bet": 0}}, 2000, "BTN", board=["Kh", "8s", "2d"])
        self.assertEqual(stats.load(), [])
        self.assertIsNone(bot.HAND["start"])
        self.assertFalse(bot.HAND["start_pending"])

    def test_dry_run_does_not_append_results(self):
        bot.HAND.update(hole=("9h", "4d"), start=75000, bb=2000, pos="BTN", start_pending=True)
        bot.record_hand_start({"ME": {"stack": 73000, "bet": 0}}, 2000, "CO", persist=False)
        self.assertEqual(stats.load(), [])
        self.assertEqual(bot.HAND["start"], 73000)


class TestDryRunTracking(unittest.TestCase):
    def test_turn_does_not_write_results_or_observe_players(self):
        frame = TableScreen(vision.SEATS_5, {s[0] for s in vision.SEATS_5})
        info = {"bb": 2000, "pot": 5000, "call": 2000, "items": [],
                "buttons": [("Fold", 140, 2150), ("Call 2K", 500, 2140), ("Raise", 835, 2150)]}
        with mock.patch.dict(bot.HAND, {"hole": ("9h", "4d"), "start": 75000, "bb": 2000,
                                       "pos": "BTN", "prev_hole": ("7h", "4s"), "start_pending": True,
                                       "observed": False, "aggressor": False, "between_hands": False}), \
                mock.patch.object(vision, "grab", return_value=frame), \
                mock.patch.object(vision, "our_turn", return_value=True), \
                mock.patch.object(vision, "dealer_seat", return_value=None), \
                mock.patch.object(vision, "read_cards", return_value=(["9h", "4d"], [], [])), \
                mock.patch.object(vision, "png_from"), mock.patch.object(vision, "read_table", return_value=info), \
                mock.patch.object(bot, "table_context", return_value=(vision.SEATS_5, {"ME": {"stack": 73000}}, ["TL"], None)), \
                mock.patch.object(bot, "observe_opponents") as observe, \
                mock.patch.object(stats, "append") as append, mock.patch.object(bot, "log"), \
                mock.patch.object(bot.time, "sleep"), mock.patch.object(bot, "tap") as tap:
            bot.turn_step(mock.Mock(dry_run=True, bb=None), [])
        append.assert_not_called()
        observe.assert_not_called()
        tap.assert_not_called()

    def test_pre_action_retries_unread_start_in_same_street(self):
        # Pre-action signature is unchanged while OCR retries the hidden 75K stack.
        frame = TableScreen(vision.SEATS_5, {s[0] for s in vision.SEATS_5})
        hole = ["7h", "4s"]
        with mock.patch.dict(bot.HAND, {"hole": tuple(hole), "start": None, "start_pending": True,
                                       "bb": 2000, "pos": "BTN", "observed": False, "aggressor": False,
                                       "between_hands": False}), \
                mock.patch.dict(bot.PRE_DONE, {"sig": None}), \
                mock.patch.object(vision, "pre_buttons", return_value=True), \
                mock.patch.object(vision, "our_turn", return_value=True), \
                mock.patch.object(vision, "read_cards", return_value=(hole, [], [])), \
                mock.patch.object(vision, "position", return_value=("BTN", 5, 5)), \
                mock.patch.object(vision, "opponents_in_hand", return_value=2), \
                mock.patch.object(vision, "png_from"), \
                mock.patch.object(vision, "read_table", return_value={"items": TABLE}), \
                mock.patch.object(bot, "table_context", side_effect=[
                    (vision.SEATS_5, {"ME": {"stack": None}}, [], None),
                    (vision.SEATS_5, {"ME": {"stack": 75000}}, [], None)]), \
                mock.patch.object(bot.strategy, "pre_check_fold", return_value=False):
            args = mock.Mock(dry_run=True, bb=2000)
            bot.pre_step(frame, args, [])
            bot.pre_step(frame, args, [])
            self.assertFalse(bot.HAND["start_pending"])
            self.assertEqual(bot.HAND["start"], 75000)


class TestHandBoundaries(unittest.TestCase):
    def setUp(self):
        self.state = mock.patch.dict(bot.HAND, {"hole": ("9h", "4d"), "aggressor": True,
                                               "start": 75000, "start_pending": False,
                                               "bb": 2000, "pos": "BTN",
                                               "dealer": "ME", "empty_frames": 0,
                                               "between_hands": False}, clear=True)
        self.state.start()
        self.pre = mock.patch.dict(bot.PRE_DONE, {"sig": (("9h", "4d"), ())}, clear=True)
        self.pre.start()
        self.addCleanup(self.state.stop)
        self.addCleanup(self.pre.stop)

    def test_identical_cards_after_confirmed_gap_are_a_new_hand(self):
        bot.track_hand([], board=[])
        bot.track_hand([], board=[])
        self.assertTrue(bot.track_hand(["9h", "4d"], board=[], dealer="ME"))
        self.assertFalse(bot.HAND["aggressor"])
        self.assertIsNone(bot.PRE_DONE["sig"])

    def test_one_missing_frame_does_not_reset_same_hand(self):
        bot.track_hand([], board=[])
        self.assertFalse(bot.track_hand(["9h", "4d"], board=[], dealer="ME"))
        self.assertTrue(bot.HAND["aggressor"])

    def test_missing_cards_on_unchanged_flop_do_not_reset_check_toggle(self):
        flop = ["Kh", "8s", "2d"]
        sig = (("9h", "4d"), tuple(flop))
        bot.PRE_DONE["sig"] = sig
        bot.track_hand([], board=flop)
        bot.track_hand([], board=flop)
        self.assertFalse(bot.track_hand(["9h", "4d"], board=flop))
        self.assertTrue(bot.HAND["aggressor"])
        self.assertEqual(bot.PRE_DONE["sig"], sig)

    def test_identical_cards_with_new_dealer_are_a_new_hand(self):
        self.assertTrue(bot.track_hand(["9h", "4d"], board=[], dealer="BL"))
        self.assertFalse(bot.HAND["aggressor"])

    def test_missing_dealer_does_not_reset_same_hand(self):
        self.assertFalse(bot.track_hand(["9h", "4d"], board=[], dealer=None))
        self.assertTrue(bot.HAND["aggressor"])

    def test_unknown_cards_break_a_missing_frame_sequence(self):
        bot.track_hand([], board=[])
        bot.track_hand(["?h", "4d"], board=[])
        bot.track_hand([], board=[])
        self.assertFalse(bot.track_hand(["9h", "4d"], board=[], dealer="ME"))
        self.assertTrue(bot.HAND["aggressor"])

    def test_skipped_hand_start_does_not_merge_results(self):
        bot.HAND["start_pending"] = True  # never read the stack for the previous deal
        bot.track_hand(["7h", "4s"], board=[], dealer="BL")
        with mock.patch.object(stats, "append") as append:
            bot.record_hand_start({"ME": {"stack": 65000, "bet": 0}}, 2000, "CO")
        append.assert_not_called()

    def test_first_observation_on_flop_invalidates_previous_baseline(self):
        # No turn/pre-action OCR runs for this flop; the next deal repeats these hole cards.
        bot.track_hand(["7h", "4s"], board=["Kh", "8s", "2d"])
        bot.track_hand(["7h", "4s"], board=[], dealer="BL")
        with mock.patch.object(stats, "append") as append:
            bot.record_hand_start({"ME": {"stack": 65000}}, 2000, "CO")
        append.assert_not_called()

    def test_pending_start_observed_on_flop_invalidates_baseline_without_ocr(self):
        bot.HAND["start_pending"] = True
        bot.track_hand(["9h", "4d"], board=["Kh", "8s", "2d"])
        self.assertIsNone(bot.HAND["start"])

    def test_waiting_frames_are_also_observed(self):
        # Cardless frames have no pre-action bar; they still separate identical deals.
        with mock.patch.object(vision, "grab"), mock.patch.object(vision, "panel_open", return_value=False), \
                mock.patch.object(vision, "our_turn", return_value=False), \
                mock.patch.object(vision, "read_cards", return_value=([], [], [])), \
                mock.patch.object(bot, "pre_step"), mock.patch.object(bot, "track_hand") as track:
            bot.turn_step(mock.Mock(dry_run=False), [])
        self.assertTrue(track.called)


if __name__ == "__main__":
    unittest.main()
