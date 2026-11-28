"""Items 4-5 without a phone: seat reading, opponent types, hands.csv."""

import gzip
import json
import os
import sys
import tempfile
import time
import unittest
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from pokerbot.adapters import android, storage
from pokerbot.adapters import logging as logger
from pokerbot.adapters.vision import cards as card_vision
from pokerbot.adapters.vision import image as screen_image
from pokerbot.adapters.vision import layout
from pokerbot.adapters.vision import table as table_vision
from pokerbot.engine import actions, loop, observations, tracking
from pokerbot.engine.state import HandState, SessionState  # noqa: E402
from pokerbot.poker import players, strategy

# Full-screen OCR recorded from a 5-seat 5/10 table: Bars 1.22K, Davro 1.82K (SB, 5 in), Эльна 590 (BB, 10 in),
# us 590, Malka 1.19K. Small numbers under stacks are player levels and must be ignored.
TABLE = [
    {"t": "1.22K", "x": 61, "y": 234, "w": 98, "h": 34},
    {"t": "1.82K", "x": 957, "y": 238, "w": 95, "h": 30},
    {"t": "32", "x": 1025, "y": 268, "w": 30, "h": 23},
    {"t": "KBars", "x": 26, "y": 410, "w": 102, "h": 35},
    {"t": "Davro", "x": 923, "y": 411, "w": 98, "h": 34},
    {"t": "5", "x": 975, "y": 560, "w": 30, "h": 37},
    {"t": "1.19K", "x": 64, "y": 1571, "w": 95, "h": 30},
    {"t": "14", "x": 129, "y": 1601, "w": 33, "h": 23},
    {"t": "10", "x": 957, "y": 1516, "w": 54, "h": 37},
    {"t": "590", "x": 991, "y": 1567, "w": 67, "h": 34},
    {"t": "53", "x": 1025, "y": 1601, "w": 30, "h": 27},
    {"t": "590", "x": 546, "y": 1652, "w": 61, "h": 30},
    {"t": "85", "x": 577, "y": 1683, "w": 33, "h": 27},
    {"t": "Malka", "x": 30, "y": 1744, "w": 91, "h": 34},
    {"t": "Ольна", "x": 923, "y": 1744, "w": 105, "h": 31},
    {"t": "5 / 10", "x": 489, "y": 128, "w": 95, "h": 34},
]


class TestSeats(unittest.TestCase):
    def test_read_seats(self):
        got = table_vision.read_seats(TABLE, layout.SEATS_5)
        self.assertEqual(got["TL"], {"stack": 1220, "bet": 0, "name": "KBars"})
        self.assertEqual(got["TR"], {"stack": 1820, "bet": 5, "name": "Davro"})
        self.assertEqual(got["BR"], {"stack": 590, "bet": 10, "name": "Ольна"})
        self.assertEqual(got["ME"]["stack"], 590)
        self.assertEqual(got["BL"]["stack"], 1190)

    def test_header_bb(self):
        self.assertEqual(table_vision.read_table_bb(TABLE), 10)

    def test_buyin_title_with_ocr_slash_does_not_mask_blinds(self):
        # Actual OCR from the 08:54:15 live frame: the title precedes the correct blind line.
        items = [
            {"t": "40K - 400K /", "x": 417, "y": 82, "w": 299, "h": 61},
            {"t": "1K / 2K", "x": 475, "y": 128, "w": 119, "h": 36},
        ]
        self.assertEqual(table_vision.read_table_bb(items), 2000)

    def test_nonblind_numbers_with_slash_are_ignored(self):
        items = [{"t": "40K - 400K / 100", "y": 82}, {"t": "1K / 2K", "y": 128}]
        self.assertEqual(table_vision.read_table_bb(items), 2000)


class TableScreen:
    """Seat geometry with texture colours sampled from the actual 1K/2K green table."""

    GREEN = [
        (0, 106, 53),
        (0, 147, 116),
        (0, 151, 122),
        (0, 148, 114),
        (0, 118, 74),
        (0, 134, 101),
    ]

    def __init__(self, seats, occupied, green=True):
        self.seats, self.occupied, self.green = seats, occupied, green

    def px(self, x, y):
        for name, cx, cy in self.seats:
            if (
                name in self.occupied
                and abs(x - int(cx * layout.K)) < 50
                and abs(y - int(cy * layout.K)) < 50
            ):
                return (200, 180, 160)
        return (
            self.GREEN[(x // 7 + y // 11) % len(self.GREEN)]
            if self.green
            else (71, 107, 141)
        )


class TestTableThemes(unittest.TestCase):
    def test_real_flop_pot_chips_do_not_hide_players(self):
        path = os.path.join(os.path.dirname(__file__), "fixtures", "green-flop.json.gz")
        with gzip.open(path, "rt") as f:
            fixture = json.load(f)
        pixels = {(x, y): (r, g, b) for x, y, r, g, b in fixture["pixels"]}
        frame = SimpleNamespace(px=lambda x, y: pixels[(x, y)])
        self.assertEqual(
            table_vision.position(frame), tuple(fixture["expected_position"])
        )

    def test_real_green_texture_is_five_seats(self):
        frame = TableScreen(layout.SEATS_5, {s[0] for s in layout.SEATS_5})
        self.assertEqual(table_vision.table_layout(frame), layout.SEATS_5)

    def test_empty_green_seats_are_not_players(self):
        frame = TableScreen(layout.SEATS_5, {"TL", "ME", "BL"})
        self.assertEqual(
            table_vision.occupied(frame, layout.SEATS_5), ["TL", "ME", "BL"]
        )

    def test_spots_of_a_nine_seat_table_never_switch_the_layout(self):
        # 28.11: the user plays 5-max only. 946 of 3603 hands 24-28.11 had frames read as 9-max
        # (about 5% of their frames, never a real 9-max table); phantom T2/T3 seats with cards
        # broke the hand history (equity known 62% vs 78%). The layout is always five seats.
        nine = [
            ("TL", 78, 290),
            ("T2", 270, 240),
            ("T3", 653, 240),
            ("TR", 845, 290),
            ("BR", 845, 1440),
            ("B4", 653, 1470),
            ("ME", 461, 1490),
            ("B2", 270, 1470),
            ("BL", 78, 1440),
        ]
        for green in (False, True):
            frame = TableScreen(nine, {s[0] for s in nine}, green)
            self.assertEqual(table_vision.table_layout(frame), layout.SEATS_5)

    def test_blue_five_seat_table_is_preserved(self):
        frame = TableScreen(layout.SEATS_5, {s[0] for s in layout.SEATS_5}, green=False)
        self.assertEqual(table_vision.table_layout(frame), layout.SEATS_5)


class TestPlayers(unittest.TestCase):
    def test_kinds_need_enough_hands(self):
        db = {}
        for _ in range(players.MIN_HANDS - 1):
            players.observe(db, "Station...", True, False)
        self.assertIsNone(players.kind(db, "Station"))
        for _ in range(1):
            players.observe(db, "Station", True, False)
        self.assertEqual(players.kind(db, "station…"), "station")

    def test_station_from_known_hands_when_unknowns_dominate(self):
        # players.json 2026-10-26: geist entered 61 of 61 known pots with 67 unknown, диас 21 of 23 with
        # 113 unknown; counting every unknown as a fold kept both unlabelled (agreed with the user).
        db = {
            "geist": {"vpip_hands": 61, "vpip": 61, "vpip_unknown": 67},
            "диас": {"vpip_hands": 23, "vpip": 21, "vpip_unknown": 113},
            "few": {"vpip_hands": 14, "vpip": 14, "vpip_unknown": 40},
            "loose": {"vpip_hands": 20, "vpip": 12, "vpip_unknown": 40},
        }
        self.assertEqual(players.kind(db, "geist"), "station")
        self.assertEqual(players.kind(db, "диас"), "station")
        self.assertIsNone(players.kind(db, "few"))  # under 15 known hands
        self.assertIsNone(players.kind(db, "loose"))  # 60% is not above 60%

    def test_nit_and_regular(self):
        db = {}
        for i in range(30):
            players.observe(db, "Nit", i == 0, False)
            players.observe(db, "Reg", i % 4 == 0, False)
        self.assertEqual(players.kind(db, "Nit"), "nit")
        self.assertIsNone(players.kind(db, "Reg"))


class TestHandsCsv(unittest.TestCase):
    def setUp(self):
        # The first deal of a session waits for its start like any new deal.
        self.session = SessionState(
            hand=HandState(hole=("Ah", "Kd"), start_pending=True)
        )
        self.tmp = tempfile.mkdtemp()
        self.patch = mock.patch.object(
            storage, "HANDS", os.path.join(self.tmp, "hands.csv")
        )
        self.patch.start()

    def tearDown(self):
        self.patch.stop()

    def test_delta_includes_posted_blind(self):
        for _ in range(2):  # a start needs two agreeing frames
            tracking.record_hand_start(
                self.session, {"ME": {"stack": 590, "bet": 0}}, 10, "BTN"
            )
        self.session.hand.hole = ("7c", "2d")
        self.session.hand.start_pending = True
        for _ in range(2):
            tracking.record_hand_start(
                self.session, {"ME": {"stack": 640, "bet": 10}}, 10, "BB"
            )  # 650 incl. the posted BB
        rows = storage.load_hands()
        self.assertEqual(len(rows), 1)
        self.assertEqual(
            (rows[0]["hole"], rows[0]["pos"], rows[0]["delta"], rows[0]["delta_bb"]),
            ("AhKd", "BTN", "60", "6.0"),
        )

    def test_animated_first_frame_is_not_a_start(self):
        # 18:07:53 QhJs -> 8h4s: the deal's first frame read '208K' + 625 instead of 628K + 2.5K, and
        # hands.csv got -426K then +419K. The start now needs a second agreeing frame.
        for _ in range(2):
            tracking.record_hand_start(
                self.session, {"ME": {"stack": 635000, "bet": 0}}, 5000, "CO"
            )
        self.session.hand.hole = ("8h", "4s")
        self.session.hand.start_pending = True
        for stack, bet in ((208000, 625), (628000, 2500), (628000, 2500)):
            tracking.record_hand_start(
                self.session, {"ME": {"stack": stack, "bet": bet}}, 5000, "SB"
            )
        rows = storage.load_hands()
        self.assertEqual([r["delta"] for r in rows], ["-4500"])
        self.assertEqual(self.session.hand.start, 630500)

    def test_single_read_is_not_used_when_the_deal_ends(self):
        # We fold first and never see a second preflop frame: one unconfirmed frame never becomes a
        # start, and the next deal does not merge its result across the gap.
        self.session.hand.hole = ("9h", "4d")
        tracking.record_hand_start(
            self.session, {"ME": {"stack": 75000, "bet": 0}}, 2000, "MP"
        )
        self.assertTrue(self.session.hand.start_pending)
        tracking.commit_start(self.session)
        self.assertIsNone(self.session.hand.start)
        self.assertFalse(self.session.hand.start_pending)
        self.assertEqual(storage.load_hands(), [])

    def test_single_preflop_read_does_not_survive_the_flop(self):
        # Our first preflop frame was our turn; we called and the next frame we saw was the flop.
        for _ in range(2):
            tracking.record_hand_start(
                self.session, {"ME": {"stack": 75000, "bet": 0}}, 2000, "BTN"
            )
        self.session.hand.hole = ("9h", "4d")
        self.session.hand.start_pending = True
        tracking.record_hand_start(
            self.session, {"ME": {"stack": 72000, "bet": 2000}}, 2000, "SB"
        )
        tracking.record_hand_start(
            self.session, {"ME": {"stack": 70000, "bet": 0}}, 2000, "SB", board=["2c"]
        )
        self.assertEqual(storage.load_hands(), [])
        self.assertIsNone(self.session.hand.start)
        self.assertFalse(self.session.hand.start_pending)
        self.assertIsNone(self.session.hand.start_candidate)

    def test_unreadable_stack_skips(self):
        tracking.record_hand_start(self.session, {"ME": {"stack": None}}, 10, "BTN")
        self.assertEqual(storage.load_hands(), [])

    def test_unreadable_stack_retries_without_losing_previous_result(self):
        # Real 1K/2K table: our 75K stack is briefly hidden during the next deal.
        self.session.hand.hole = ("9h", "4d")
        self.session.hand.start_pending = True
        for _ in range(2):
            tracking.record_hand_start(
                self.session, {"ME": {"stack": 75000, "bet": 0}}, 2000, "BTN"
            )
        self.session.hand.hole = ("7h", "4s")
        self.session.hand.start_pending = True
        tracking.record_hand_start(self.session, {"ME": {"stack": None}}, 2000, "SB")
        self.assertTrue(self.session.hand.start_pending)
        self.assertEqual(self.session.hand.start, 75000)
        for _ in range(2):
            tracking.record_hand_start(
                self.session, {"ME": {"stack": 72000, "bet": 1000}}, 2000, "SB"
            )
        self.assertEqual(float(storage.load_hands()[0]["delta"]), -2000)

    def test_missing_blind_retries_start(self):
        self.session.hand.start_pending = True
        tracking.record_hand_start(self.session, {"ME": {"stack": 75000}}, None, "BTN")
        self.assertTrue(self.session.hand.start_pending)

    def test_late_postflop_stack_does_not_become_a_hand_start(self):
        self.session.hand.start_pending = True
        self.session.hand.start = 75000
        tracking.record_hand_start(
            self.session,
            {"ME": {"stack": 65000, "bet": 0}},
            2000,
            "BTN",
            board=["Kh", "8s", "2d"],
        )
        self.assertEqual(storage.load_hands(), [])
        self.assertIsNone(self.session.hand.start)
        self.assertFalse(self.session.hand.start_pending)

    def test_dry_run_does_not_append_results(self):
        self.session.hand.hole = ("9h", "4d")
        self.session.hand.start = 75000
        self.session.hand.bb = 2000
        self.session.hand.pos = "BTN"
        self.session.hand.start_pending = True
        for _ in range(2):
            tracking.record_hand_start(
                self.session,
                {"ME": {"stack": 73000, "bet": 0}},
                2000,
                "CO",
                persist=False,
            )
        self.assertEqual(storage.load_hands(), [])
        self.assertEqual(self.session.hand.start, 73000)


class TestDryRunTracking(unittest.TestCase):
    def setUp(self):
        self.session = SessionState()

    def test_turn_does_not_write_results_or_observe_players(self):
        frame = TableScreen(layout.SEATS_5, {s[0] for s in layout.SEATS_5})
        info = {
            "bb": 2000,
            "pot": 5000,
            "call": 2000,
            "items": [],
            "buttons": [
                ("Fold", 140, 2150),
                ("Call 2K", 500, 2140),
                ("Raise", 835, 2150),
            ],
        }
        with (
            mock.patch.multiple(
                self.session.hand,
                hole=("9h", "4d"),
                start=75000,
                bb=2000,
                pos="BTN",
                prev_hole=("7h", "4s"),
                start_pending=True,
                observed=False,
                aggressor=False,
                between_hands=False,
            ),
            mock.patch.object(android, "grab", return_value=frame),
            mock.patch.object(table_vision, "our_turn", return_value=True),
            mock.patch.object(table_vision, "dealer_seat", return_value=None),
            mock.patch.object(
                card_vision, "read_cards", return_value=(["9h", "4d"], [], [])
            ),
            mock.patch.object(screen_image, "png_from"),
            mock.patch.object(table_vision, "read_table", return_value=info),
            mock.patch.object(
                tracking,
                "table_context",
                return_value=(layout.SEATS_5, {"ME": {"stack": 73000}}, ["TL"], None),
            ),
            mock.patch.object(tracking, "observe_opponents") as observe,
            mock.patch.object(storage, "append_hand") as append,
            mock.patch.object(logger, "log"),
            mock.patch.object(loop.time, "sleep"),
            mock.patch.object(actions, "tap") as tap,
        ):
            loop.turn_step(self.session, mock.Mock(dry_run=True, bb=None), [])
        append.assert_not_called()
        observe.assert_not_called()
        tap.assert_not_called()

    def test_pre_action_retries_unread_start_in_same_street(self):
        # Pre-action signature is unchanged while OCR retries the hidden 75K stack.
        # Each pre_step gets its own frame: one Screen never confirms its own read.
        frames = [
            TableScreen(layout.SEATS_5, {s[0] for s in layout.SEATS_5})
            for _ in range(3)
        ]
        hole = ["7h", "4s"]
        with (
            mock.patch.multiple(
                self.session.hand,
                hole=tuple(hole),
                start=None,
                start_pending=True,
                bb=2000,
                pos="BTN",
                observed=False,
                aggressor=False,
                between_hands=False,
            ),
            mock.patch.object(self.session, "pre_sig", None),
            mock.patch.object(table_vision, "pre_buttons", return_value=True),
            mock.patch.object(table_vision, "our_turn", return_value=True),
            mock.patch.object(card_vision, "read_cards", return_value=(hole, [], [])),
            mock.patch.object(table_vision, "position", return_value=("BTN", 5, 5)),
            mock.patch.object(table_vision, "opponents_in_hand", return_value=2),
            mock.patch.object(screen_image, "png_from"),
            mock.patch.object(
                table_vision, "read_table", return_value={"items": TABLE}
            ),
            mock.patch.object(
                tracking,
                "table_context",
                side_effect=[
                    (layout.SEATS_5, {"ME": {"stack": None}}, [], None),
                    # An unread bet must not become zero in a starting total.
                    (layout.SEATS_5, {"ME": {"stack": 75000, "bet": 0}}, [], None),
                    (layout.SEATS_5, {"ME": {"stack": 75000, "bet": 0}}, [], None),
                ],
            ),
            mock.patch.object(strategy, "pre_check_fold", return_value=False),
            mock.patch.object(
                table_vision, "read_balance_stack", return_value=(75000, 1)
            ),
        ):
            args = mock.Mock(dry_run=True, bb=2000)
            loop.pre_step(self.session, frames[0], args, [])
            loop.pre_step(self.session, frames[1], args, [])
            self.assertTrue(self.session.hand.start_pending)  # one read is not enough
            loop.pre_step(self.session, frames[2], args, [])
            self.assertFalse(self.session.hand.start_pending)
            self.assertEqual(self.session.hand.start, 75000)


class TestHandBoundaries(unittest.TestCase):
    def setUp(self):
        self.session = SessionState(
            hand=HandState(
                hole=("9h", "4d"),
                aggressor=True,
                start=75000,
                bb=2000,
                pos="BTN",
                dealer="ME",
            ),
            pre_sig=(("9h", "4d"), ()),
        )

    def test_identical_cards_after_confirmed_gap_are_a_new_hand(self):
        tracking.track_hand(self.session, [], board=[])
        tracking.track_hand(self.session, [], board=[])
        self.assertTrue(
            tracking.track_hand(self.session, ["9h", "4d"], board=[], dealer="ME")
        )
        self.assertFalse(self.session.hand.aggressor)
        self.assertIsNone(self.session.pre_sig)

    def test_one_missing_frame_does_not_reset_same_hand(self):
        tracking.track_hand(self.session, [], board=[])
        self.assertFalse(
            tracking.track_hand(self.session, ["9h", "4d"], board=[], dealer="ME")
        )
        self.assertTrue(self.session.hand.aggressor)

    def test_missing_cards_on_unchanged_flop_do_not_reset_check_toggle(self):
        flop = ["Kh", "8s", "2d"]
        sig = (("9h", "4d"), tuple(flop))
        self.session.pre_sig = sig
        tracking.track_hand(self.session, [], board=flop)
        tracking.track_hand(self.session, [], board=flop)
        self.assertFalse(tracking.track_hand(self.session, ["9h", "4d"], board=flop))
        self.assertTrue(self.session.hand.aggressor)
        self.assertEqual(self.session.pre_sig, sig)

    def test_identical_cards_with_new_dealer_are_a_new_hand(self):
        # A dealer-only boundary needs a second agreeing frame, after the old button had time to settle.
        self.session.hand.seen_at = (
            time.monotonic() - 2 * tracking.DEALER_INITIAL_SECONDS
        )
        self.assertFalse(
            tracking.track_hand(self.session, ["9h", "4d"], board=[], dealer="BL")
        )
        self.assertTrue(self.session.hand.aggressor)
        self.assertTrue(
            tracking.track_hand(self.session, ["9h", "4d"], board=[], dealer="BL")
        )
        self.assertFalse(self.session.hand.aggressor)

    def test_missing_dealer_does_not_reset_same_hand(self):
        self.assertFalse(
            tracking.track_hand(self.session, ["9h", "4d"], board=[], dealer=None)
        )
        self.assertTrue(self.session.hand.aggressor)

    def test_unknown_cards_break_a_missing_frame_sequence(self):
        tracking.track_hand(self.session, [], board=[])
        tracking.track_hand(self.session, ["?h", "4d"], board=[])
        tracking.track_hand(self.session, [], board=[])
        self.assertFalse(
            tracking.track_hand(self.session, ["9h", "4d"], board=[], dealer="ME")
        )
        self.assertTrue(self.session.hand.aggressor)

    def test_skipped_hand_start_does_not_merge_results(self):
        self.session.hand.start_pending = (
            True  # never read the stack for the previous deal
        )
        tracking.track_hand(self.session, ["7h", "4s"], board=[], dealer="BL")
        with mock.patch.object(storage, "append_hand") as append:
            tracking.record_hand_start(
                self.session, {"ME": {"stack": 65000, "bet": 0}}, 2000, "CO"
            )
        append.assert_not_called()

    def test_first_observation_on_flop_invalidates_previous_baseline(self):
        # No turn/pre-action OCR runs for this flop; the next deal repeats these hole cards.
        tracking.track_hand(self.session, ["7h", "4s"], board=["Kh", "8s", "2d"])
        tracking.track_hand(self.session, ["7h", "4s"], board=[], dealer="BL")
        with mock.patch.object(storage, "append_hand") as append:
            tracking.record_hand_start(
                self.session, {"ME": {"stack": 65000}}, 2000, "CO"
            )
        append.assert_not_called()

    def test_pending_start_observed_on_flop_invalidates_baseline_without_ocr(self):
        self.session.hand.start_pending = True
        tracking.track_hand(self.session, ["9h", "4d"], board=["Kh", "8s", "2d"])
        self.assertIsNone(self.session.hand.start)

    def test_waiting_frames_are_also_observed(self):
        # Cardless frames have no pre-action bar; they still separate identical deals.
        with (
            mock.patch.object(android, "grab"),
            mock.patch.object(table_vision, "panel_open", return_value=False),
            mock.patch.object(table_vision, "our_turn", return_value=False),
            mock.patch.object(card_vision, "read_cards", return_value=([], [], [])),
            mock.patch.object(
                observations,
                "read_frame_table",
                return_value={"items": TABLE, "buttons": []},
            ),
            mock.patch.object(loop, "pre_step"),
            mock.patch.object(tracking, "track_hand") as track,
        ):
            loop.turn_step(self.session, mock.Mock(dry_run=False), [])
        self.assertTrue(track.called)


class TestHeroMillionStack(unittest.TestCase):
    """10:48 session a0a0ee5f6f74: the turn ring damaged our 1.17M label in full-screen OCR."""

    def setUp(self):
        self.screen = SimpleNamespace(w=1080, h=2340)
        self.seats = [("ME", 500, 1600)]
        self.center = 500 * layout.K, 1600 * layout.K

    def _token(self, text):
        cx, cy = self.center
        return {"t": text, "c": 1.0, "x": int(cx), "y": int(cy) - 100, "w": 60, "h": 30}

    def _repair(self, items, crop):
        with (
            mock.patch.object(table_vision, "table_layout", return_value=self.seats),
            mock.patch.object(android, "ocr", return_value=crop) as ocr,
        ):
            return table_vision.repair_hero_stack(items, "frame.png", self.screen), ocr

    def test_damaged_labels_take_the_crop_reading(self):
        for damaged in ("17M", "7M", "119M", ".17M", "I.17M"):
            with self.subTest(damaged=damaged):
                items = [self._token(damaged)]
                crop = [self._token("1.17M")]
                self._repair(items, crop)
                self.assertEqual([it["t"] for it in items], ["1.17M"])
                self.assertEqual(table_vision.parse_amount(items[0]["t"]), 1170000)

    def test_crop_without_million_units_is_refused(self):
        # '117' for 1.17M must not become an exact stack accepted by the balance check.
        for crop in ("117", "117K", "1.17", ".17M"):
            with self.subTest(crop=crop):
                items = [self._token("17M")]
                result, _ = self._repair(items, [self._token(crop)])
                self.assertEqual(result, [])
                self.assertEqual([it["t"] for it in items], ["17M"])

    def test_refused_crop_cannot_pass_balance_verification(self):
        session = SessionState(
            balance_bb=5000,
        )
        crop = [self._token("117")]
        for _ in range(2):
            items = [self._token("17M")]
            shot = SimpleNamespace(w=1080, h=2340)
            with (
                mock.patch.object(
                    table_vision, "table_layout", return_value=self.seats
                ),
                mock.patch.object(android, "ocr", return_value=crop),
                mock.patch.object(screen_image, "png_from", return_value="frame.png"),
                mock.patch.object(
                    table_vision, "read_table", return_value={"items": items}
                ),
            ):
                observations.read_frame_table(shot)
                # The seat comes from the frame's own tokens, as table.read_seats reads it.
                step = table_vision.amount_step(items[0]["t"])
                seat = {
                    "ME": {
                        "stack": table_vision.parse_amount(items[0]["t"]),
                        "bet": 0,
                        "stack_step": step,
                        "bet_step": 1,
                        "stack_exact": step == 1,
                        "bet_exact": True,
                    }
                }
                info = observations.balance_info(shot, seat)
            self.assertFalse(info["_balance_verified"])
            self.assertFalse(
                tracking.check_balance(
                    session, info, bb=5000, pos="BB", observation=shot
                )
            )

    def test_k_label_and_other_seats_cost_no_ocr(self):
        far = dict(self._token("1.17M"), x=10)
        for items in ([self._token("808K")], [far]):
            with self.subTest(items=items):
                result, ocr = self._repair(list(items), [])
                self.assertIsNone(result)
                ocr.assert_not_called() if items[0]["t"] == "808K" else None

    def test_refused_or_empty_crop_is_read_once_per_frame(self):
        for crop in ([self._token("117")], []):
            with self.subTest(crop=crop):
                shot = SimpleNamespace(w=1080, h=2340)
                items = [self._token("17M")]
                seat = {"ME": {"stack": 17000000, "bet": 0, "stack_step": 100000}}
                with (
                    mock.patch.object(
                        table_vision, "table_layout", return_value=self.seats
                    ),
                    mock.patch.object(android, "ocr", return_value=crop) as ocr,
                    mock.patch.object(screen_image, "png_from", return_value="f.png"),
                    mock.patch.object(
                        table_vision, "read_table", return_value={"items": items}
                    ),
                ):
                    observations.read_frame_table(shot)
                    info = observations.balance_info(shot, seat)
                self.assertEqual(ocr.call_count, 1)
                self.assertFalse(info["_balance_verified"])

    def test_unread_crop_keeps_the_frame_as_it_was(self):
        items = [self._token("17M")]
        self._repair(items, [])
        self.assertEqual([it["t"] for it in items], ["17M"])


class TestDealerLeftMidHand(unittest.TestCase):
    def setUp(self):
        self.session = SessionState(
            hand=HandState(
                hole=("3s", "3h"),
                aggressor=True,
                dealer="BR",
                street_actions={0: "raise"},
            )
        )
        self.session.hand.seen_at = (
            time.monotonic() - 2 * tracking.DEALER_INITIAL_SECONDS
        )

    def _two_frames(self, occupied):
        return [
            tracking.track_hand(
                self.session,
                ["3s", "3h"],
                board=[],
                dealer="ME",
                occupied=lambda: occupied,
            )
            for _ in range(2)
        ]

    def test_chip_moved_by_a_leaving_dealer_is_the_same_hand(self):
        # 23:46:00 c44e2847f1f9:8: BR left, the chip moved to us and 3s3h became a second hand.
        self.assertEqual(self._two_frames(["TL", "TR", "ME", "BL"]), [False, False])
        self.assertTrue(self.session.hand.aggressor)
        self.assertEqual(self.session.hand.dealer, "ME")

    def test_new_dealer_after_observed_postflop_is_a_new_hand(self):
        self.session.hand.board_seen = True
        self.assertEqual(self._two_frames(["TL", "TR", "BR", "ME"]), [False, True])
        self.assertFalse(self.session.hand.aggressor)

    def test_waiting_for_our_first_action_keeps_the_departing_dealer_guard(self):
        self.session.hand.street_actions = {}
        self.session.hand.aggressor = False
        self.session.hand.history_id = 7
        self.assertEqual(self._two_frames(["TL", "TR", "ME", "BL"]), [False, False])
        self.assertEqual(self.session.hand.history_id, 7)
        self.assertEqual(self.session.hand.dealer, "ME")
        self.assertFalse(self.session.hand.aggressor)

    def test_identical_cards_after_fold_are_new_even_when_the_old_dealer_left(self):
        # No cardless gap was captured after our preflop fold; the next deal repeats 3s3h.
        for elapsed in (1, 2 * tracking.DEALER_INITIAL_SECONDS):
            with self.subTest(elapsed=elapsed):
                hand = HandState(
                    hole=("3s", "3h"),
                    aggressor=True,
                    dealer="BR",
                    seen_at=100,
                    history_id=7,
                    observed=True,
                    position=("CO", 5, 5),
                    street_actions={0: "fold"},
                )
                self.session.hand = hand
                with mock.patch.object(
                    tracking.time, "monotonic", return_value=100 + elapsed
                ):
                    self.assertEqual(
                        self._two_frames(["TL", "TR", "ME", "BL"]), [False, True]
                    )
                self.assertEqual(hand.history_id, 8)
                self.assertFalse(hand.observed)
                self.assertFalse(hand.aggressor)
                self.assertIsNone(hand.position)
                self.assertTrue(hand.start_pending)
                self.assertEqual(hand.street_actions, {})
                self.assertEqual(hand.dealer, "ME")


class TestBalanceBreak(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.patch = mock.patch.object(
            storage, "HANDS", os.path.join(self.tmp, "hands.csv")
        )
        self.patch.start()
        self.addCleanup(self.patch.stop)
        self.session = SessionState(
            hand=HandState(
                hole=("Th", "5h"),
                start=1170000,
                start_bounds=(1165000, 1179999),
                start_history_id=1,
                bb=5000,
                pos="BB",
                prev_hole=("9s", "6h"),
            )
        )
        self.session.history = SimpleNamespace(session_id="s")

    def _finish(self, *events):
        self.session.finished_history = SimpleNamespace(
            hand_id="s:1", events=list(events), profile_ids={}, pot_ledger=None
        )

    def _commit(self, now, bounds=None):
        with mock.patch.object(tracking.events, "emit_history") as emit:
            tracking._commit_start(
                self.session, now, 5000, "BTN", True, bounds or (now - 500, now + 500)
            )
        return emit

    @staticmethod
    def _frame(bet=5000, cards=True, board=(), frame=1):
        return {
            "type": "snapshot",
            "frame": frame,
            "board": list(board),
            "seats": {"ME": {"stack": 1170000, "bet": bet, "cards": cards}},
        }

    @staticmethod
    def _fold(frame=5):
        return {
            "type": "action",
            "frame": frame,
            "seat": "ME",
            "street": "preflop",
            "action": "fold",
            "amount": 0,
            "certainty": "observed",
        }

    def test_reentry_after_folding_is_not_a_hand_result(self):
        # 10:50 5e530006e298:1: the user re-entered the table with 709000 after folding 9s6h.
        self._finish(
            self._frame(0),
            self._frame(5000, frame=2),
            self._fold(),
            self._frame(0, cards=False, frame=6),
        )
        emit = self._commit(709000)
        self.assertEqual(storage.load_hands(), [])
        self.assertEqual(emit.call_args[0][1], "balance_break")
        self.assertEqual(self.session.hand.start, 709000)

    def test_note_inputs_after_observed_fold_do_not_create_a_false_csv_loss(self):
        # Re-entry 1.17M -> 709K stays outside the hand after any known note UI input.
        for action in (
            "note_open",
            "note_add",
            "note_text",
            "note_yellow",
            "note_fill",
            "note_save",
            "note_cancel",
            "note_close",
        ):
            with self.subTest(action=action):
                if os.path.exists(storage.HANDS):
                    os.remove(storage.HANDS)
                self.session.hand.start = 1170000
                self.session.hand.start_bounds = (1165000, 1179999)
                self.session.hand.start_history_id = 1
                self._finish(
                    self._frame(5000),
                    self._fold(frame=2),
                    {"type": "gap", "frame": 3, "reason": "player_note_ui"},
                    {"type": "input_sent", "frame": 3, "action": action},
                    self._frame(0, cards=False, frame=4),
                )
                emit = self._commit(709000)
                self.assertEqual(storage.load_hands(), [])
                self.assertEqual(emit.call_args[0][1], "balance_break")
                self.assertEqual(self.session.hand.start, 709000)

    def test_game_or_unknown_inputs_after_fold_still_block_balance_break_proof(self):
        for action in (
            "call",
            "raise",
            "allin",
            "check",
            "open_raise_panel",
            "unknown",
            "note_call",
        ):
            with self.subTest(action=action):
                if os.path.exists(storage.HANDS):
                    os.remove(storage.HANDS)
                self.session.hand.start = 1170000
                self.session.hand.start_bounds = (1165000, 1179999)
                self.session.hand.start_history_id = 1
                self._finish(
                    self._frame(5000),
                    self._fold(frame=2),
                    {"type": "input_sent", "frame": 3, "action": action},
                    self._frame(0, cards=False, frame=4),
                )
                self._commit(709000)
                rows = storage.load_hands()
                self.assertEqual(len(rows), 1)
                self.assertEqual(float(rows[0]["delta_bb"]), -92.2)

    def test_note_input_before_observed_fold_does_not_prove_no_payments(self):
        self._finish(
            self._frame(5000),
            {"type": "input_sent", "frame": 2, "action": "note_open"},
            self._fold(frame=3),
        )
        self._commit(709000)
        self.assertEqual(len(storage.load_hands()), 1)

    def test_note_inputs_do_not_remove_an_ordinary_blind_loss_from_csv(self):
        self._finish(
            self._frame(5000),
            self._fold(frame=2),
            {"type": "input_sent", "frame": 3, "action": "note_open"},
            {"type": "input_sent", "frame": 4, "action": "note_close"},
        )
        self._commit(1165000, (1165000, 1165000))
        rows = storage.load_hands()
        self.assertEqual(len(rows), 1)
        self.assertEqual(float(rows[0]["delta_bb"]), -1.0)

    def test_gaps_that_cannot_hide_our_chips_keep_the_proof(self):
        before = (
            {"type": "gap", "frame": 2, "reason": "ambiguous_actions"},
            {"type": "gap", "frame": 2, "reason": "unknown_action", "seat": "TL"},
            {
                "type": "gap",
                "frame": 2,
                "reason": "deferred_action_order_unknown",
                "seats": ["TL"],
            },
            # The fold's own frame: our bet leaves the table just before the fold is recorded.
            {"type": "gap", "frame": 5, "reason": "bet_decreased", "seat": "ME"},
        )
        after = (
            {"type": "gap", "frame": 6, "reason": "unread_board"},
            {"type": "gap", "frame": 6, "reason": "street_end_unobserved"},
        )
        for events in [(gap, self._fold()) for gap in before] + [
            (self._fold(), gap) for gap in after
        ]:
            with self.subTest(events=events):
                self.session.hand.start = 1170000
                self.session.hand.start_bounds = (1165000, 1179999)
                self.session.hand.start_history_id = 1
                self._finish(self._frame(5000), *events)
                emit = self._commit(709000)
                self.assertEqual(emit.call_args[0][1], "balance_break")
        self.assertEqual(storage.load_hands(), [])

    def test_gap_on_the_folds_own_frame_still_blocks_the_proof(self):
        # A deferred fold keeps the frame number of a capture error that really came first.
        for gap in (
            {"type": "gap", "frame": 5, "reason": "capture_error"},
            {"type": "gap", "frame": 5, "reason": "unread_bet", "seat": "ME"},
            {
                "type": "gap",
                "frame": 5,
                "reason": "deferred_action_order_unknown",
                "seats": ["ME"],
            },
            {"type": "gap", "frame": 2, "reason": "bet_decreased", "seat": "ME"},
        ):
            with self.subTest(gap=gap):
                if os.path.exists(storage.HANDS):
                    os.remove(storage.HANDS)
                self.session.hand.start = 1170000
                self.session.hand.start_bounds = (1165000, 1179999)
                self.session.hand.start_history_id = 1
                self._finish(self._frame(5000), gap, self._fold())
                self._commit(709000)
                self.assertEqual(len(storage.load_hands()), 1)

    def test_rounded_blind_change_is_a_normal_result(self):
        # 1.18M + 5000 to 1.17M + 2500 reads as -12500 but can be the 5000 we lost.
        self.session.hand.start = 1185000
        self.session.hand.start_bounds = (1180000, 1194999)
        self._finish(self._frame(5000), self._fold())
        self._commit(1172500, (1167500, 1182499))
        self.assertEqual(len(storage.load_hands()), 1)

    def test_chips_in_front_when_we_joined_are_a_real_loss(self):
        # Joined mid-preflop with 20000 in front, no action event, then folded.
        self.session.hand.start_bounds = (1170000, 1170000)
        self._finish(
            {
                "type": "hand_start",
                "frame": 1,
                "players": {"ME": {"stack": 1150000, "bet": 20000}},
            },
            self._frame(20000),
            self._fold(),
        )
        self._commit(1150000, (1150000, 1150000))
        self.assertEqual(len(storage.load_hands()), 1)

    def test_unproven_hands_stay_ordinary_changes(self):
        def gap(reason, **fields):
            return {"type": "gap", "frame": 2, "reason": reason, **fields}

        unknown_contribution = {
            "type": "action",
            "frame": 2,
            "seat": "ME",
            "action": "contribution",
            "amount": None,
        }
        by_hand = {
            "type": "action",
            "frame": 2,
            "seat": "ME",
            "action": "call",
            "amount": 180000,
        }
        held = {
            "type": "hand_end",
            "frame": 9,
            "partial": True,
            "deferred_snapshot": {"seats": {"ME": {"stack": 970000, "bet": 200000}}},
        }
        restored = {
            "type": "observation_restored",
            "frame": 3,
            "snapshot": {"seats": {"ME": {"stack": 970000, "bet": 200000}}},
        }
        for name, event in (
            ("paid input", {"type": "input_sent", "frame": 2, "action": "call"}),
            ("checked", {"type": "input_sent", "frame": 2, "action": "check"}),
            ("pressed by hand", by_hand),
            ("unknown contribution", unknown_contribution),
            ("cards on a board", self._frame(0, board=["2c"], frame=2)),
            ("unread bet", self._frame(None, frame=2)),
            ("capture gap", gap("capture_error")),
            ("unread board", gap("unread_board")),
            ("skipped street", gap("skipped_street")),
            ("note UI before fold", gap("player_note_ui")),
            ("our unread bet gap", gap("unread_bet", seat="ME")),
            ("our deferred amount", gap("deferred_amount_unconfirmed", seat="ME")),
            ("held-back frame", held),
            ("restored frame", restored),
        ):
            with self.subTest(name=name):
                if os.path.exists(storage.HANDS):
                    os.remove(storage.HANDS)
                self.session.hand.start = 1170000
                self.session.hand.start_bounds = (1165000, 1179999)
                self.session.hand.start_history_id = 1
                self._finish(self._frame(0), event, self._fold())
                self._commit(709000)
                self.assertEqual(len(storage.load_hands()), 1)

    def test_board_before_the_fold_is_no_proof_even_without_our_cards(self):
        # The flop's first frame already lost our cards and the fold badge came one frame later.
        flop = ["2c", "3d", "4h"]
        for street in ("flop", "preflop"):
            with self.subTest(street=street):
                if os.path.exists(storage.HANDS):
                    os.remove(storage.HANDS)
                self.session.hand.start = 1170000
                self.session.hand.start_bounds = (1165000, 1179999)
                self.session.hand.start_history_id = 1
                self._finish(
                    self._frame(5000),
                    self._frame(0, cards=False, board=flop, frame=2),
                    dict(self._fold(frame=3), street=street),
                )
                self._commit(709000)
                self.assertEqual(len(storage.load_hands()), 1)

    def test_board_after_a_preflop_fold_keeps_the_proof(self):
        self._finish(
            self._frame(5000),
            self._fold(frame=2),
            self._frame(0, cards=False, board=["2c", "3d", "4h"], frame=3),
        )
        self.assertEqual(self._commit(709000).call_args[0][1], "balance_break")

    def test_no_observed_fold_is_no_proof(self):
        self._finish(self._frame(0), self._frame(5000, frame=2))
        self._commit(709000)
        self.assertEqual(len(storage.load_hands()), 1)

    def test_without_the_journal_the_old_behaviour_stays(self):
        self.session.finished_history = None
        self._commit(709000)
        self.assertEqual(len(storage.load_hands()), 1)


class TestBalanceUnreadFrames(unittest.TestCase):
    def test_unread_frames_do_not_keep_the_balance_unconfirmed(self):
        # 10:48:51-10:48:59: 1.17M alternated with unread frames and input stayed blocked.
        session = SessionState(
            balance_bb=5000,
            balance_pending=True,
        )
        read = {
            "ME": {
                "stack": 1170000,
                "bet": 0,
                "stack_step": 10000,
                "bet_step": 1,
                "stack_exact": False,
                "bet_exact": True,
            },
            "_balance_verified": True,
        }
        unread = {"ME": {"stack": None, "bet": 0}, "_balance_verified": False}

        def check(info, frame):
            return tracking.check_balance(
                session, info, bb=5000, pos="BB", observation=frame
            )

        self.assertFalse(check(read, object()))
        self.assertFalse(check(unread, object()))
        self.assertTrue(check(read, object()))

    def test_a_contradicting_view_still_clears_the_read(self):
        session = SessionState(
            balance_bb=5000,
            balance_pending=True,
        )
        read = {
            "ME": {
                "stack": 1170000,
                "bet": 0,
                "stack_step": 10000,
                "bet_step": 1,
                "stack_exact": False,
                "bet_exact": True,
            },
            "_balance_verified": True,
        }
        wrong = dict(read, _balance_verified=False)

        def check(info, frame):
            return tracking.check_balance(
                session, info, bb=5000, pos="BB", observation=frame
            )

        self.assertFalse(check(read, object()))
        self.assertFalse(check(wrong, object()))
        self.assertFalse(check(read, object()))


if __name__ == "__main__":
    unittest.main()
