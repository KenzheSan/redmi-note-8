"""Offline regression for the lost table after 96o CO, 2026-11-10 01:47:20."""

import unittest
from contextlib import ExitStack
from types import SimpleNamespace
from unittest.mock import patch

from pokerbot.engine import loop
from pokerbot.engine.state import SessionState
from pokerbot.settings import Settings


class TestScreenLoss(unittest.TestCase):
    def setUp(self):
        self.session = SessionState(screen_kind="table")
        self.session.hand.hole = ("9c", "6s")
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)

        def mocked(obj, name, **kwargs):
            return self.stack.enter_context(patch.object(obj, name, **kwargs))

        self.clock = mocked(loop.time, "monotonic", return_value=0.0)
        self.grab = mocked(loop.android, "grab")
        self.cards = mocked(loop.cards, "read_cards", return_value=([], [], []))
        self.read_frame = loop.observations.read_frame_table
        self.read = mocked(loop.observations, "read_frame_table", return_value={})
        self.kind = mocked(loop.table, "screen_kind", return_value="unknown")
        self.keep = mocked(loop.storage, "keep_debug", return_value="screen-lost.png")
        self.log = mocked(loop.logger, "safe_log")
        self.tap = mocked(loop.android, "tap")
        mocked(loop.events, "emit_history")
        mocked(loop.tracking, "commit_start")

    def frame(self, at):
        self.clock.return_value = at
        screen = SimpleNamespace()
        self.grab.return_value = screen
        self.assertFalse(loop.turn_step(self.session, Settings(), []))
        self.read.assert_called_with(screen, 5)
        return screen

    def test_night_gap_keeps_current_frame_after_threshold_then_every_ten_minutes(self):
        for at in (0, 1, 29.9):
            self.frame(at)
        self.keep.assert_not_called()
        self.frame(30)
        self.keep.assert_called_once_with("screen-lost")
        for at in (31, 60, 300, 629.9):
            self.frame(at)
        self.assertEqual(self.keep.call_count, 1)
        self.frame(630)
        self.assertEqual(self.keep.call_count, 2)
        self.assertEqual(self.grab.call_count, 9)
        self.assertEqual(self.read.call_count, 9)
        self.assertEqual(self.cards.call_count, 9)
        self.tap.assert_not_called()
        messages = [
            c.args[0] for c in self.log.call_args_list if "duration=" in c.args[0]
        ]
        self.assertEqual(len(messages), 2)
        self.assertIn("duration=30s", messages[0])
        self.assertIn("duration=630s", messages[1])

    def test_unknown_to_other_does_not_restart_loss_timer(self):
        self.frame(0)
        self.kind.return_value = "other"
        self.frame(30)
        self.keep.assert_called_once_with("screen-lost")

    def test_keeps_png_from_current_observation_without_extra_encoding_or_ocr(self):
        self.read.side_effect = self.read_frame
        encoded = []

        def encode(screen):
            encoded.append(screen)
            return "current.png"

        def keep(tag):
            self.assertIs(encoded[-1], self.grab.return_value)
            return "screen-lost.png"

        self.keep.side_effect = keep
        with (
            patch.object(
                loop.observations.image, "png_from", side_effect=encode
            ) as png,
            patch.object(loop.table, "read_table", return_value={"items": []}) as ocr,
            patch.object(loop.table, "repair_hero_stack", return_value=None),
        ):
            first = self.frame(0)
            current = self.frame(30)
            self.assertIsNot(first, current)
            self.assertEqual(encoded, [first, current])
            self.assertEqual(png.call_count, 2)
            self.assertEqual(ocr.call_count, 2)
        self.keep.assert_called_once_with("screen-lost")

    def test_storage_failure_is_throttled_and_still_waits_without_input(self):
        self.keep.return_value = "unavailable (disk full)"
        self.frame(0)
        self.frame(30)
        self.frame(31)
        self.keep.assert_called_once()
        self.tap.assert_not_called()

    def test_recovered_table_resets_timer_and_separate_sessions_do_not_share_it(self):
        self.frame(0)
        self.frame(30)
        self.kind.return_value = "table"
        with (
            patch.object(loop.actions, "handle_open_panel", return_value=True),
            patch.object(loop.time, "sleep"),
        ):
            self.assertTrue(loop.turn_step(self.session, Settings(), []))
        self.kind.return_value = "unknown"
        self.frame(1000)
        self.frame(1029)
        self.assertEqual(self.keep.call_count, 1)
        self.frame(1030)
        self.assertEqual(self.keep.call_count, 2)
        self.session = SessionState()
        self.frame(2000)
        self.assertEqual(self.keep.call_count, 2)

    def test_loss_behind_an_unverified_note_window_counts_from_the_first_frame(self):
        """03.12 16:32: the note window stayed unverified at 16:32:35; the first loss report
        came at 16:33:26, after the 20 s input block and 30 more seconds."""
        from pokerbot.engine import player_notes

        player_notes.recover_timeout(self.session)
        for at in (0, 10, 19.9):
            self.clock.return_value = at
            self.grab.return_value = SimpleNamespace()
            self.assertTrue(loop.turn_step(self.session, Settings(), []))
        for at in (20, 29.9):
            self.frame(at)
        self.keep.assert_not_called()
        self.frame(30)
        self.keep.assert_called_once_with("screen-lost")
        lines = [c.args[0] for c in self.log.call_args_list if "duration=" in c.args[0]]
        self.assertEqual(len(lines), 1)
        self.assertIn("duration=30s", lines[0])
        self.assertIn("still open", lines[0])
        self.tap.assert_not_called()
