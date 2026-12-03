"""A 9-max table is played only when the bot is started with --seats 9 (agreed 2026-12-02).

Pixels and OCR tokens are the samples the vision reads on real 1080x2340 frames of a 9-max
table (2026-12-02, 500/1K) and of the user's 5-max table; see tests/fixtures/README.md.
"""

import csv
import gzip
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from pokerbot import settings
from pokerbot.adapters import journal, storage
from pokerbot.adapters.vision import cards, layout, table
from pokerbot.adapters.vision import player_notes as note_vision
from pokerbot.adapters.vision.image import Screen
from pokerbot.cli import history as history_cli
from pokerbot.cli import stats as stats_cli
from pokerbot.engine import loop, player_notes
from pokerbot.engine.state import SessionState
from pokerbot.poker import preflop, session_report, strategy

with gzip.open(
    Path(__file__).parent / "fixtures" / "nine-max-20261202.json.gz", "rt"
) as source:
    FIXTURE = json.load(source)["frames"]

NINE = ["TL", "T2", "T3", "TR", "BR", "B4", "ME", "B2", "BL"]

with gzip.open(
    Path(__file__).parent / "fixtures" / "nine-max-note-probes-20261203.json.gz", "rt"
) as source:
    PROBES = json.load(source)["frames"]


class ProbeScreen:
    """Only the stored note probe pixels of a real frame; any other read fails."""

    def __init__(self, name):
        self.w, self.h = layout.SCREEN_SIZE
        self.pixels = {(x, y): (r, g, b) for x, y, r, g, b in PROBES[name]}

    def px(self, x, y):
        return self.pixels[(x, y)]


class FixtureScreen:
    """Only the stored pixels; any other read fails instead of inventing the image."""

    def __init__(self, name):
        self.w, self.h = layout.SCREEN_SIZE
        self.pixels = {(x, y): (r, g, b) for x, y, r, g, b in FIXTURE[name]["pixels"]}

    def px(self, x, y):
        return self.pixels[(x, y)]


def frame(name):
    return FixtureScreen(name), FIXTURE[name]["items"]


def seats_of(name):
    s, items = frame(name)
    return s, table.read_history_seats(items, table.table_layout(9), s, True)


class TestNineSeatLayout(unittest.TestCase):
    def test_layout_follows_the_seat_count(self):
        self.assertEqual([n for n, _, _ in table.table_layout(9)], NINE)
        self.assertEqual(table.table_layout(5), layout.SEATS_5)
        me = [row for row in layout.SEATS_9 if row[0] == "ME"]
        self.assertEqual(me, [row for row in layout.SEATS_5 if row[0] == "ME"])
        shared = {row for row in layout.SEATS_5}
        self.assertTrue(shared <= set(layout.SEATS_9))

    def test_full_table_reads_every_seat(self):
        s, raw = seats_of("f01")
        seats = table.table_layout(9)
        self.assertEqual(table.occupied(s, seats), NINE)
        self.assertEqual(table.dealer_seat(s, seats), "B2")
        self.assertEqual(table.acting_seat(s, seats), "B2")
        self.assertEqual(
            {n: raw[n]["bet"] for n in ("TL", "T2", "T3", "B4", "B2", "BL", "TR")},
            {
                "TL": 1000,
                "T2": 0,
                "T3": 0,
                "B4": 0,
                "B2": 2750,
                "BL": 17000,
                "TR": 17000,
            },
        )
        self.assertEqual(
            {n: raw[n]["stack"] for n in ("T2", "B4", "B2")},
            {"T2": 196000, "B4": 60000, "B2": 57200},
        )
        self.assertEqual(
            {n: raw[n]["label"] for n in ("T3", "B4", "B2", "BL") if "label" in raw[n]},
            {"T3": "bot152", "B4": "bot1603", "B2": "bot711", "BL": "bot633"},
        )
        self.assertEqual(
            {n for n, rec in raw.items() if rec["cards"] is True},
            {"TR", "BR", "B2", "BL", "ME"},
        )

    def test_fold_badges_on_the_new_seats(self):
        _, raw = seats_of("f01")
        self.assertEqual(
            {n: raw[n]["badge"] for n in ("TL", "T2", "T3", "B4", "ME", "TR", "BR")},
            {
                "TL": "fold",
                "T2": "fold",
                "T3": "fold",
                "B4": "fold",
                "ME": "fold",
                "TR": "check_call",
                "BR": "check_call",
            },
        )
        self.assertIsNone(raw["B2"]["badge"])

    def test_tick_badge_on_a_bottom_new_seat(self):
        s, raw = seats_of("f18")
        self.assertEqual(raw["B4"]["badge"], "check_call")
        self.assertEqual(table.dealer_seat(s, table.table_layout(9)), "T2")
        self.assertEqual(
            {n: raw[n]["bet"] for n in ("T3", "TR", "B4")},
            {"T3": 500, "TR": 1000, "B4": 1000},
        )

    def test_empty_and_sitting_out_seats(self):
        s, raw = seats_of("f14")
        seats = table.table_layout(9)
        self.assertEqual(
            table.occupied(s, seats), ["TL", "T2", "T3", "TR", "B4", "ME", "BL"]
        )
        self.assertEqual(table.dealer_seat(s, seats), "TL")
        self.assertEqual(table.in_hand_seats(s, seats), ["TL", "T2", "TR"])
        self.assertEqual(raw["B4"]["badge"], "fold")
        self.assertEqual(
            {n: raw[n]["bet"] for n in ("TL", "T2", "TR", "B4", "BL")},
            {"TL": 1000, "T2": 1000, "TR": 6000, "B4": 1000, "BL": 1000},
        )
        dealt = {"TL", "T2", "TR", "B4", "ME", "BL"}
        self.assertEqual(table.position(s, seats, dealt=dealt), ("MP", 6, 9))

    def test_shown_cards_of_a_new_top_seat(self):
        _, raw = seats_of("f55")
        self.assertEqual(raw["B2"]["badge"], "fold")
        s, _ = frame("f55")
        board = ["Qc", "6s", "6h", "2s", "Ad"]
        templates = cards.load_templates()
        self.assertEqual(
            cards.read_shown(s, templates, board, table.table_layout(9)),
            {"T3": ["6d", "5d"], "BL": ["Js", "6c"]},
        )

    def test_shown_cards_of_the_new_left_seats(self):
        s, _ = frame("c184")
        board = ["8h", "3c", "9h", "Kd", "Ts"]
        self.assertEqual(
            cards.read_shown(s, cards.load_templates(), board, table.table_layout(9)),
            {"T2": ["Ac", "9c"], "B2": ["As", "5h"], "BL": ["Ad", "Qd"]},
        )

    def test_five_seat_table_never_reads_the_new_shown_spots(self):
        seats = {name for name, _, _ in layout.SEATS_5}
        self.assertTrue(set(layout.SHOWN_LEFT) - seats)
        with mock.patch.object(cards, "shown_present", return_value=False) as probe:
            cards.read_shown(object(), [], (), layout.SEATS_5)
        self.assertTrue(probe.call_args_list)
        self.assertEqual(
            {
                seat
                for seat in layout.SHOWN_LEFT
                if any(
                    c.args[1] in layout.SHOWN_LEFT[seat] for c in probe.call_args_list
                )
                and seat not in seats
            },
            set(),
        )


class TestTableSizeSeen(unittest.TestCase):
    def test_every_new_spot_shows_a_seat_on_the_nine_seat_table(self):
        for name in ("f01", "f14", "f18", "f55"):
            with self.subTest(name):
                self.assertEqual(table.seats_seen(FixtureScreen(name)), 9)

    def test_five_seat_table(self):
        self.assertEqual(table.seats_seen(FixtureScreen("five_plain")), 5)

    def test_chips_or_white_marks_prove_nothing(self):
        for name in ("five_chips", "five_white"):
            with self.subTest(name):
                self.assertIsNone(table.seats_seen(FixtureScreen(name)))


class TestTableSizeGuard(unittest.TestCase):
    def check(self, session, seen):
        w, h = layout.SCREEN_SIZE
        with mock.patch.object(table, "seats_seen", return_value=seen):
            loop.check_table_size(session, Screen(b"", w, h, 0))

    def test_five_seat_bot_stops_on_a_nine_seat_table(self):
        session = SessionState(table_size=5)
        for _ in range(loop.TABLE_SIZE_MISMATCH_FRAMES - 1):
            self.check(session, 9)
        with self.assertRaises(loop.WrongTableSize) as stop:
            self.check(session, 9)
        self.assertEqual((stop.exception.seen, stop.exception.launched), (9, 5))
        self.assertIn("Стол на 9 мест", str(stop.exception))

    def test_nine_seat_bot_stops_on_a_five_seat_table(self):
        session = SessionState(table_size=9)
        for _ in range(loop.TABLE_SIZE_MISMATCH_FRAMES - 1):
            self.check(session, 5)
        with self.assertRaises(loop.WrongTableSize) as stop:
            self.check(session, 5)
        self.assertEqual((stop.exception.seen, stop.exception.launched), (5, 9))

    def test_a_matching_frame_resets_and_unclear_frames_wait(self):
        session = SessionState(table_size=5)
        for seen in [9] * (loop.TABLE_SIZE_MISMATCH_FRAMES - 1) + [5]:
            self.check(session, seen)
        for seen in [None, 9, None] * (loop.TABLE_SIZE_MISMATCH_FRAMES - 1):
            self.check(session, seen)
        with self.assertRaises(loop.WrongTableSize):
            self.check(session, 9)

    def test_a_stand_in_frame_without_pixels_is_taken_as_the_launched_table(self):
        session = SessionState(table_size=5)
        with mock.patch.object(table, "seats_seen", return_value=9) as seen:
            for _ in range(2 * loop.TABLE_SIZE_MISMATCH_FRAMES):
                self.assertTrue(loop.check_table_size(session, object()))
        seen.assert_not_called()

    def go(self, session, seen):
        w, h = layout.SCREEN_SIZE
        with mock.patch.object(table, "seats_seen", return_value=seen):
            return loop.check_table_size(session, Screen(b"", w, h, 0))

    def test_no_game_step_before_a_frame_confirms_the_launch(self):
        session = SessionState(table_size=9)
        self.assertFalse(self.go(session, None))
        self.assertFalse(self.go(session, None))
        self.assertTrue(self.go(session, 9))
        self.assertTrue(self.go(session, None))

    def test_leaving_the_table_needs_a_new_confirmation(self):
        session = SessionState(table_size=9)
        self.assertTrue(self.go(session, 9))
        w, h = layout.SCREEN_SIZE
        with (
            mock.patch.object(loop.player_notes, "active", return_value=False),
            mock.patch.object(loop.player_notes, "close_stray", return_value=False),
            mock.patch.object(
                loop.timings, "capture", return_value=Screen(b"", w, h, 0)
            ),
            mock.patch.object(loop.cards, "read_cards", return_value=([], [], [])),
            mock.patch.object(
                loop.observations, "read_frame_table", return_value={"items": []}
            ),
            mock.patch.object(table, "screen_kind", return_value="other"),
            mock.patch.object(loop.tracking, "finish_results"),
            mock.patch.object(loop.events, "emit_history"),
            mock.patch.object(loop, "report_screen_loss"),
        ):
            self.assertFalse(loop.turn_step(session, mock.Mock(dry_run=False), []))
        self.assertFalse(self.go(session, None))
        self.assertTrue(self.go(session, 9))

    def test_no_game_step_while_a_frame_shows_the_other_table(self):
        session = SessionState(table_size=5)
        w, h = layout.SCREEN_SIZE
        screen = Screen(b"", w, h, 0)
        info = {"buttons": [("Fold", 179, 2106), ("Call", 540, 2106)], "items": []}
        with (
            mock.patch.object(loop.player_notes, "active", return_value=False),
            mock.patch.object(loop.player_notes, "close_stray", return_value=False),
            mock.patch.object(loop.timings, "capture", return_value=screen),
            mock.patch.object(loop.cards, "read_cards", return_value=([], [], [])),
            mock.patch.object(loop.observations, "read_frame_table", return_value=info),
            mock.patch.object(loop.observations, "felt_covered", return_value=False),
            mock.patch.object(table, "screen_kind", return_value="table"),
            mock.patch.object(table, "seats_seen", side_effect=[9, None, 5]),
            mock.patch.object(
                loop.actions, "handle_open_panel", return_value=False
            ) as panel,
            mock.patch.object(loop.tracking, "track_hand") as track,
        ):
            self.assertFalse(loop.turn_step(session, mock.Mock(dry_run=False), []))
            self.assertFalse(loop.turn_step(session, mock.Mock(dry_run=False), []))
            panel.assert_not_called()
            track.assert_not_called()
            loop.turn_step(session, mock.Mock(dry_run=False), [])
            self.assertTrue(track.called)

    def test_matching_tables_never_stop(self):
        for size in (5, 9):
            session = SessionState(table_size=size)
            for _ in range(3 * loop.TABLE_SIZE_MISMATCH_FRAMES):
                self.check(session, size)


class TestSeatsOption(unittest.TestCase):
    def parse(self, *argv):
        with mock.patch("sys.argv", ["bot.py", *argv]):
            return settings.parse_args()

    def test_five_seats_by_default(self):
        self.assertEqual(self.parse().seats, 5)
        self.assertEqual(settings.Settings().seats, 5)

    def test_nine_seats_by_option(self):
        self.assertEqual(self.parse("--seats", "9").seats, 9)

    def test_other_sizes_are_rejected(self):
        with mock.patch("sys.stderr"), self.assertRaises(SystemExit):
            self.parse("--seats", "6")

    def test_stop_hint_keeps_the_other_launch_options(self):
        self.assertEqual(
            settings.launch_command(["--dry-run"], 9),
            "python3 bot.py --dry-run --seats 9",
        )
        self.assertEqual(
            settings.launch_command(["--seats", "9", "--dry-run"], 5),
            "python3 bot.py --dry-run",
        )
        self.assertEqual(
            settings.launch_command(["--seats=9", "--no-auto-notes"], 5),
            "python3 bot.py --no-auto-notes",
        )
        for short in (["--sea", "9"], ["--s", "9"], ["--seat=9"]):
            with self.subTest(short):
                self.assertEqual(
                    settings.launch_command(["--dry-run", *short], 5),
                    "python3 bot.py --dry-run",
                )
        with mock.patch("sys.argv", ["bot.py", "--sea", "9"]):
            self.assertEqual(settings.parse_args().seats, 9)

    def test_nine_seat_data_files_are_separate(self):
        self.assertEqual(
            settings.table_path(settings.HANDS_PATH, 5), settings.HANDS_PATH
        )
        self.assertEqual(
            os.path.basename(settings.table_path(settings.HANDS_PATH, 9)), "hands-9.csv"
        )
        self.assertEqual(
            os.path.basename(settings.table_path(settings.HISTORY_PATH, 9)),
            "history-9.jsonl",
        )
        self.assertEqual(
            os.path.basename(settings.table_path(settings.HISTORY_DRY_PATH, 9)),
            "history-dry-run-9.jsonl",
        )


class TestNineSeatHands(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.five = os.path.join(self.tmp, "hands.csv")
        patch = mock.patch.object(storage, "HANDS", self.five)
        patch.start()
        self.addCleanup(patch.stop)

    def row(self, delta):
        return {
            "time": "2026-12-02 22:00:00",
            "hole": "AhKc",
            "pos": "EP",
            "bb": 1000,
            "stack_start": 100000,
            "stack_end": 100000 + delta,
            "delta": delta,
            "delta_bb": delta / 1000,
        }

    def test_nine_seat_results_never_mix_with_five_seat_results(self):
        storage.append_hand(self.row(5000), seats=9)
        storage.append_hand(self.row(-1000))
        self.assertEqual([r["delta"] for r in storage.load_hands(seats=9)], ["5000"])
        self.assertEqual([r["delta"] for r in storage.load_hands()], ["-1000"])
        with open(os.path.join(self.tmp, "hands-9.csv"), newline="") as f:
            self.assertEqual(len(list(csv.DictReader(f))), 1)


class TestNineSeatPlay(unittest.TestCase):
    def test_seat_avatar_square_sits_on_the_measured_picture(self):
        square = {}

        def capture(screen, left, top, size):
            square["center"] = (left + size // 2, top + size // 2)
            return ()

        with mock.patch.object(note_vision, "_avatar", side_effect=capture):
            for seat, center in (
                ("TL", (91, 339)),
                ("BL", (91, 1673)),
                ("T2", (316, 277)),
                ("T3", (764, 277)),
                ("B2", (316, 1713)),
                ("B4", (764, 1713)),
            ):
                with self.subTest(seat):
                    note_vision.seat_avatar(object(), seat, layout.SEATS_9)
                    self.assertEqual(square["center"], center)
            note_vision.seat_avatar(object(), "TL", layout.SEATS_5)
            self.assertEqual(square["center"], (91, 339))

    def test_nine_seats_have_no_five_seat_fold_rescue(self):
        ctx = {"hero_stack_low": 100000, "eff": 100000}
        hole = ["7h", "2c"]
        five = preflop.preflop(hole, 1000, 1000, "BB", 5, 13000, dict(ctx))
        self.assertEqual(five[:2], ("call", "72o BB cheap price7%"))
        nine = preflop.preflop(hole, 1000, 1000, "BB", 9, 13000, dict(ctx))
        self.assertEqual(nine[0], "fold")

    def test_nine_seats_have_no_five_seat_open_sizes(self):
        ctx = {"table_read": {"loose": 2, "vpip": 0.8, "known": 3}}
        hole = ["Ah", "Kc"]
        self.assertEqual(
            preflop.preflop(hole, 1000, 1000, "CO", 5, 1500, dict(ctx))[2], 5000
        )
        nine = preflop.preflop(hole, 1000, 1000, "CO", 9, 1500, dict(ctx))
        self.assertEqual(nine[0], "raise")
        self.assertEqual(nine[2], preflop.ranges.iso_size(1000, 0))
        self.assertNotIn("loose", nine[1])

    def test_nine_seats_keep_the_tight_chart(self):
        for hole in (["Kh", "9h"], ["Ah", "5h"], ["Kh", "Td"], ["9h", "8h"]):
            with self.subTest(hole):
                self.assertEqual(
                    strategy.decide(hole, [], 1000, 1500, 1000, "BTN", 9)[0], "fold"
                )
        deep = dict(eff=100000, eff_low=100000)
        self.assertEqual(
            strategy.decide(["Ah", "5h"], [], 500, 2500, 1000, "SB", 5, ctx=deep)[0],
            "raise",
        )
        self.assertEqual(
            strategy.decide(["Ah", "5h"], [], 500, 2500, 1000, "SB", 9, ctx=deep)[0],
            "fold",
        )
        action, why, _ = strategy.decide(
            ["Ah", "5h"], [], 1000, 2500, 1000, "BTN", 5, ctx=deep
        )
        self.assertEqual((action, why), ("call", "A5s BTN overlimp edge"))
        self.assertEqual(
            strategy.decide(["Ah", "5h"], [], 1000, 2500, 1000, "BTN", 9, ctx=deep)[0],
            "fold",
        )
        for pos in ("EP", "MP", "CO", "BTN"):
            with self.subTest(pos):
                self.assertEqual(
                    strategy.decide(["Ah", "Kd"], [], 1000, 1500, 1000, pos, 9)[0],
                    "raise",
                )


class TestNineSeatNoteProbes(unittest.TestCase):
    def test_a_grey_avatar_on_t3_is_not_an_overlay(self):
        for name in ("nine_grey_t3", "nine_grey_t3_flop"):
            with self.subTest(name):
                screen = ProbeScreen(name)
                self.assertTrue(note_vision._occluded(screen, 5))
                self.assertFalse(note_vision._occluded(screen, 9))

    def test_the_profile_card_still_covers_the_nine_seat_probes(self):
        screen = ProbeScreen("five_profile_card")
        self.assertTrue(note_vision._occluded(screen, 5))
        self.assertTrue(note_vision._occluded(screen, 9))

    def test_the_note_loop_reads_overlays_for_its_table_size(self):
        session = SessionState(table_size=9)
        args = settings.Settings(auto_notes=True)
        with mock.patch.object(
            note_vision, "read", return_value={"kind": "unknown", "occluded": False}
        ) as read:
            self.assertFalse(player_notes.close_stray(session, args, "frame", []))
        self.assertEqual(read.call_args.args, ([], "frame", 9))


class TestNineSeatTools(unittest.TestCase):
    def run_history(self, *argv):
        with mock.patch("sys.argv", ["history.py", *argv]):
            history_cli.main()

    def test_history_reads_the_nine_seat_journal_and_results(self):
        with mock.patch.object(history_cli, "short") as short:
            self.run_history("--seats", "9", "--short")
        path, _, _, seats = short.call_args.args
        self.assertEqual(os.path.basename(path), "history-9.jsonl")
        self.assertEqual(seats, 9)
        with mock.patch.object(history_cli, "short") as short:
            self.run_history("--short")
        self.assertEqual(os.path.basename(short.call_args.args[0]), "history.jsonl")
        self.assertEqual(short.call_args.args[3], 5)

    def test_short_story_takes_the_results_of_its_table(self):
        with (
            mock.patch.object(journal, "read_from", return_value=([], 0)),
            mock.patch.object(storage, "load_hands", return_value=[]) as hands,
            mock.patch("builtins.print"),
        ):
            history_cli.short("history-9.jsonl", 20, False, 9)
        hands.assert_called_once_with(seats=9)

    def test_rules_take_the_results_of_their_table(self):
        with (
            mock.patch.object(storage, "load_hands", return_value=[]) as hands,
            mock.patch.object(journal, "records", return_value=iter(())),
        ):
            history_cli.rules_report("history-9.jsonl", False, None, 9)
        hands.assert_called_once_with(seats=9)

    def test_five_seat_archives_never_join_a_nine_seat_report(self):
        with mock.patch("sys.stderr"), self.assertRaises(SystemExit):
            self.run_history("--seats", "9", "--rules", "--archive")

    def test_a_nine_seat_journal_needs_the_nine_seat_option(self):
        for argv in (
            ["--file", "/tmp/x/history-9.jsonl", "--short"],
            ["--file", "/tmp/x/history-9.jsonl", "--rules", "--archive"],
            ["--seats", "9", "--file", "/tmp/x/history.jsonl", "--short"],
        ):
            with self.subTest(argv):
                with mock.patch("sys.stderr"), self.assertRaises(SystemExit):
                    self.run_history(*argv)
        with mock.patch.object(history_cli, "short") as short:
            self.run_history(
                "--seats", "9", "--file", "/tmp/x/history-9.jsonl", "--short"
            )
        self.assertEqual(short.call_args.args[3], 9)

    def test_backfill_fills_shared_profiles_from_both_journals(self):
        five, nine = [{"hand_id": "a:1"}], [{"hand_id": "b:1"}]
        paths = {journal.PATH: five, settings.table_path(journal.PATH, 9): nine}
        with (
            mock.patch("sys.argv", ["stats.py", "--backfill-after-check"]),
            mock.patch.object(journal, "load", side_effect=lambda p: paths[p]),
            mock.patch.object(storage, "load_players_for_backfill", return_value={}),
            mock.patch.object(stats_cli, "backfill_after_check") as backfill,
        ):
            stats_cli.main()
        self.assertEqual(backfill.call_args.args[0], five + nine)

    def test_backfill_takes_no_table_size(self):
        with (
            mock.patch(
                "sys.argv", ["stats.py", "--backfill-after-check", "--seats", "9"]
            ),
            mock.patch.object(journal, "load", return_value=[{"hand_id": "a:1"}]),
            mock.patch.object(storage, "load_players_for_backfill", return_value={}),
            mock.patch.object(stats_cli, "backfill_after_check") as backfill,
            mock.patch("sys.stderr"),
            self.assertRaises(SystemExit),
        ):
            stats_cli.main()
        backfill.assert_not_called()

    def test_stats_reads_the_nine_seat_files(self):
        with (
            mock.patch("sys.argv", ["stats.py", "--seats", "9"]),
            mock.patch.object(journal, "load", return_value=[]) as load,
            mock.patch.object(storage, "load_hands", return_value=[]) as hands,
            mock.patch.object(storage, "load_players", return_value={}),
            mock.patch.object(session_report, "render", return_value=""),
            mock.patch("builtins.print"),
        ):
            stats_cli.main()
        self.assertEqual(os.path.basename(load.call_args.args[0]), "history-9.jsonl")
        hands.assert_called_once_with(seats=9)


if __name__ == "__main__":
    unittest.main()
