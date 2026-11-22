"""A covered felt sample no longer turns seated players into empty seats.

Journal 18-22.11: 1337 frames lost seats that came back a frame later (seat_left/seat_joined). The
felt colour was learned from one sample below the board; showdown chips, a profile card or the bet
panel over it widened the bounds until avatars read as felt. Pixels are the ones the probes read on
real screenshots of one table (2026-11-22 12:27-12:32) and a white screen.
"""

import gzip
import json
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from pokerbot.adapters.vision import layout, table
from pokerbot.adapters.vision.cache import VisionCache
from pokerbot.adapters.vision.image import Screen
from pokerbot.engine import loop, observations
from pokerbot.engine.state import SessionState

with gzip.open(
    Path(__file__).parent / "fixtures" / "felt-20261122.json.gz", "rt"
) as source:
    FRAMES = json.load(source)["frames"]


def frame(name):
    w, h = layout.SCREEN_SIZE
    data = bytearray(w * h * 4)
    for x, y, r, g, b in FRAMES[name]:
        i = (y * w + x) * 4
        data[i : i + 4] = bytes((r, g, b, 255))
    return Screen(bytes(data), w, h, 0)


def read(name, cache=None):
    s = frame(name)
    if cache is not None:
        table.attach_felt(s, cache)
    seats = table.table_layout(s)
    return s, table.occupied(s, seats), table.in_hand_seats(s, seats)


def learned():
    """The loop: a clean verified table frame teaches the felt colour."""
    cache = VisionCache()
    s, occupied, in_hand = read("clean", cache)
    table.remember_felt(s, cache)
    return cache, occupied, in_hand


class FeltSampleTests(unittest.TestCase):
    def test_clean_sample_is_felt_and_covered_or_grey_ones_are_not(self):
        for name, felt in (
            ("clean", True),
            ("showdown", False),
            ("profile_card", False),
            ("white_screen", False),
        ):
            with self.subTest(frame=name):
                bounds = table.table_color_bounds(frame(name))
                self.assertIs(table.felt_like(bounds), felt)

    def test_clean_frame_reads_the_table_as_shown(self):
        # 12:27:50: Cepre (TL), bot542 (TR, folded), Ismoil (BR, in the hand); BL is empty.
        cache, occupied, in_hand = learned()
        self.assertEqual(occupied, ["TL", "TR", "BR", "ME"])
        self.assertEqual(in_hand, ["BR"])
        self.assertIsNotNone(cache.felt_bounds)


class CoveredSampleTests(unittest.TestCase):
    def test_without_memory_covered_frames_lose_seated_players(self):
        # The old behaviour, kept when no clean frame was seen yet.
        self.assertEqual(read("showdown")[1], ["TL", "TR", "ME"])
        self.assertEqual(read("profile_card")[1], ["TR", "ME"])

    def test_showdown_chips_over_the_sample_keep_every_seat(self):
        # 12:27:53: the showdown chips and "Straight" cover the sample; Ismoil (BR) still sits.
        cache, _, _ = learned()
        s, occupied, _ = read("showdown", cache)
        self.assertEqual(occupied, ["TL", "TR", "BR", "ME"])
        self.assertIs(s._felt_fallback, True)

    def test_profile_card_over_the_sample_keeps_every_seat_and_card_back(self):
        # 12:32:32: the auto-note profile card covers the centre; all four opponents sit, TL, BR and
        # BL hold gold card backs, TR (Aleks) holds none.
        cache, _, _ = learned()
        _, occupied, in_hand = read("profile_card", cache)
        self.assertEqual(occupied, ["TL", "TR", "BR", "ME", "BL"])
        self.assertEqual(in_hand, ["TL", "BR", "BL"])

    def test_covered_frame_does_not_overwrite_the_memory(self):
        cache, _, _ = learned()
        remembered = cache.felt_bounds
        s, _, _ = read("profile_card", cache)
        table.remember_felt(s, cache)
        self.assertEqual(cache.felt_bounds, remembered)

    def test_white_screen_teaches_nothing(self):
        # Narrow but grey bounds (a lobby, a black or white screen) are no felt.
        cache = VisionCache()
        s, _, _ = read("white_screen", cache)
        table.remember_felt(s, cache)
        self.assertIsNone(cache.felt_bounds)

    def test_remember_before_any_read_learns(self):
        # Review 2026-11-22: the loop remembers right after screen_kind, before any seat probe.
        cache = VisionCache()
        s = frame("clean")
        table.attach_felt(s, cache)
        table.remember_felt(s, cache)
        self.assertIsNotNone(cache.felt_bounds)
        self.assertIs(s._felt_fallback, False)

    def test_dimmed_frame_keeps_its_own_sample(self):
        # A dimming overlay or fade: the left-edge felt no longer fits the remembered colour.
        cache, _, _ = learned()
        w, _ = layout.SCREEN_SIZE
        dimmed = bytearray(frame("showdown").data)
        for x, y, *_ in FRAMES["showdown"]:
            i = (y * w + x) * 4
            dimmed[i : i + 3] = bytes(v // 2 for v in dimmed[i : i + 3])
        s = Screen(bytes(dimmed), w, layout.SCREEN_SIZE[1], 0)
        table.attach_felt(s, cache)
        self.assertEqual(table.table_color_bounds(s), s._felt_sample)
        self.assertIs(s._felt_fallback, False)

    def test_frame_without_pixels_teaches_nothing(self):
        cache = VisionCache()
        table.remember_felt(SimpleNamespace(), cache)
        self.assertIsNone(cache.felt_bounds)


class _Stop(Exception):
    pass


class LoopFeltTests(unittest.TestCase):
    def turn(self, session, s, screen):
        args = SimpleNamespace(dry_run=True)
        with (
            mock.patch.object(loop.observations.timings, "capture", return_value=s),
            mock.patch.object(loop.cards, "read_cards", return_value=([], [], [])),
            mock.patch.object(
                loop.observations, "read_frame_table", return_value={"items": []}
            ),
            mock.patch.object(loop.player_notes, "close_stray", return_value=False),
            mock.patch.object(loop.table, "screen_kind", return_value=screen),
            mock.patch.object(loop, "report_screen_loss"),
            mock.patch.object(loop.events, "emit_history"),
            mock.patch.object(loop.tracking, "finish_results"),
            mock.patch.object(loop.logger, "safe_log"),
            mock.patch.object(loop.table, "dealer_seat", side_effect=_Stop),
            mock.patch.object(loop.tracking, "track_hand", side_effect=_Stop),
        ):
            try:
                loop._turn_step(session, args, [])
            except _Stop:
                pass

    def test_turn_step_learns_the_felt_and_uses_it_on_a_covered_frame(self):
        # Review 2026-11-22: the loop remembers before any seat read; it must still learn.
        session = SessionState()
        self.turn(session, frame("clean"), "table")
        self.assertIsNotNone(session.vision.felt_bounds)
        covered = frame("profile_card")
        self.turn(session, covered, "table")
        self.assertIs(covered._felt_fallback, True)
        self.assertIs(session.vision.felt_fallback, True)

    def test_lobby_forgets_the_felt(self):
        session = SessionState()
        self.turn(session, frame("clean"), "table")
        self.turn(session, frame("white_screen"), "other")
        self.assertIsNone(session.vision.felt_bounds)


class EngineFeltTests(unittest.TestCase):
    def test_game_capture_attaches_the_session_memory(self):
        session = SimpleNamespace(vision=VisionCache(), timings=None)
        s = frame("showdown")
        with mock.patch.object(observations.timings, "capture", return_value=s):
            self.assertIs(observations.capture(session), s)
        self.assertIs(s._felt_cache, session.vision)

    def test_log_names_only_a_change_of_mode(self):
        session = SimpleNamespace(vision=VisionCache())
        covered = SimpleNamespace(_felt_fallback=True)
        clean = SimpleNamespace(_felt_fallback=False)
        with mock.patch.object(observations.logger, "log") as log:
            for s in (covered, covered, clean, clean):
                observations.log_felt(session, s)
        self.assertEqual(log.call_count, 2)


if __name__ == "__main__":
    unittest.main()
