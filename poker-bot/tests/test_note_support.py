"""Persistent neutral note identities and bounded, non-shell Android input."""

import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from pokerbot import settings
from pokerbot.adapters import android, storage
from pokerbot.adapters.vision import layout
from pokerbot.engine import actions
from pokerbot.engine.state import SessionState


class TestNoteSupport(unittest.TestCase):
    def reserve(self, profiles=None, labels=()):
        self.assertTrue(callable(getattr(storage, "reserve_player_note", None)))
        return storage.reserve_player_note(profiles or {}, labels)

    def test_flag_is_on_by_default(self):
        self.assertIs(getattr(settings.Settings(), "auto_notes", None), True)
        with mock.patch("sys.argv", ["bot.py"]):
            self.assertTrue(settings.parse_args().auto_notes)

    def test_flag_can_be_explicitly_enabled(self):
        with mock.patch("sys.argv", ["bot.py", "--auto-notes", "--dry-run"]):
            args = settings.parse_args()
        self.assertTrue(args.auto_notes)
        self.assertTrue(args.dry_run)

    def test_flag_can_be_explicitly_disabled(self):
        self.assertTrue(settings.Settings().auto_notes)
        with mock.patch("sys.argv", ["bot.py", "--no-auto-notes"]):
            self.assertFalse(settings.parse_args().auto_notes)

    def test_reserved_number_is_not_reused_after_restart(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "notes.json"
            with mock.patch.object(storage, "NOTES_PATH", str(path), create=True):
                self.assertEqual(self.reserve(), "dev001")
                self.assertEqual(self.reserve(), "dev002")
            self.assertEqual(
                json.loads(path.read_text()),
                {"schema": 1, "prefix": "dev", "next_number": 3},
            )

    def test_dev_numbering_starts_anew_after_the_bot_counter(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "notes.json"
            path.write_text('{"schema":1,"next_number":2373}')
            with mock.patch.object(storage, "NOTES_PATH", str(path), create=True):
                self.assertEqual(
                    self.reserve({"label:bot2372": {}}, ["bot2379"]), "dev001"
                )
                self.assertEqual(self.reserve(), "dev002")
            self.assertEqual(
                json.loads(path.read_text()),
                {"schema": 1, "prefix": "dev", "next_number": 3},
            )

    def test_first_free_number_skips_known_and_visible_dev_labels(self):
        dev7 = '{"schema":1,"prefix":"dev","next_number":7}'
        for counter, profiles, labels, expected, saved in (
            (None, {"label:bot012": {}}, ["BOT099", "station"], "dev001", 2),
            (None, {"label:dev001": {}}, ["DEV002"], "dev003", 4),
            (None, {}, ["dev 001"], "dev002", 3),
            (dev7, {}, ["dev00/"], "dev008", 9),
            (None, {"label:dev005": {}}, [], "dev001", 2),
        ):
            with (
                self.subTest(expected=expected, labels=labels),
                tempfile.TemporaryDirectory() as tmp,
            ):
                path = Path(tmp) / "notes.json"
                if counter:
                    path.write_text(counter)
                with mock.patch.object(storage, "NOTES_PATH", str(path), create=True):
                    self.assertEqual(self.reserve(profiles, labels), expected)
                self.assertEqual(json.loads(path.read_text())["next_number"], saved)

    def test_dev_labels_of_the_06_12_test_run_do_not_hold_the_count_back(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "notes.json"
            path.write_text('{"schema":1,"next_number":2383}')
            profiles = {f"label:dev{n}": {} for n in (2380, 2381, 2382)}
            with mock.patch.object(storage, "NOTES_PATH", str(path), create=True):
                self.assertEqual(self.reserve(profiles), "dev001")
                self.assertEqual(self.reserve(profiles), "dev002")

    def test_corrupt_counter_never_resets_or_overwrites(self):
        for original in (
            "broken",
            '{"schema":1,"next_number":true}',
            '{"schema":2,"next_number":4}',
            '{"schema":true,"next_number":4}',
            '{"schema":1,"prefix":5,"next_number":4}',
            '{"schema":1,"prefix":"dev","next_number":0}',
            '{"schema":1,"prefix":"deev","next_number":4}',
            '{"schema":1,"prefix":"bot","next_number":4}',
        ):
            with self.subTest(original=original), tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / "notes.json"
                path.write_text(original)
                with mock.patch.object(storage, "NOTES_PATH", str(path), create=True):
                    self.assertTrue(
                        callable(getattr(storage, "reserve_player_note", None))
                    )
                    with self.assertRaises(ValueError):
                        storage.reserve_player_note({})
                self.assertEqual(path.read_text(), original)

    def test_failed_atomic_reservation_preserves_previous_counter(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "notes.json"
            original = '{"schema":1,"next_number":8}'
            path.write_text(original)
            with (
                mock.patch.object(storage, "NOTES_PATH", str(path), create=True),
                mock.patch.object(
                    storage.os, "replace", side_effect=OSError("disk full")
                ),
            ):
                self.assertTrue(callable(getattr(storage, "reserve_player_note", None)))
                with self.assertRaises(OSError):
                    storage.reserve_player_note({})
            self.assertEqual(path.read_text(), original)

    def test_text_input_accepts_only_neutral_generated_labels(self):
        self.assertTrue(callable(getattr(android, "type_text", None)))
        with mock.patch.object(
            android.subprocess, "run", return_value=mock.Mock(returncode=0)
        ) as run:
            android.type_text("dev002", timeout=0.4)
        self.assertEqual(
            run.call_args.args[0], ["adb", "shell", "input", "text", "dev002"]
        )
        self.assertEqual(run.call_args.kwargs["timeout"], 0.4)
        self.assertNotIn("shell", run.call_args.kwargs)
        for text in (
            "dev002;input tap 0 0",
            "station",
            "dev 002",
            "dev002\n",
            "",
            "дев002",
            "bot002",
            "DEV002",
        ):
            with (
                self.subTest(text=text),
                mock.patch.object(android.subprocess, "run") as run,
            ):
                with self.assertRaises(ValueError):
                    android.type_text(text)
                run.assert_not_called()

    def test_single_capture_has_no_retry_after_timeout(self):
        self.assertTrue(callable(getattr(android, "grab_once", None)))
        with (
            mock.patch.object(
                android.subprocess,
                "run",
                side_effect=subprocess.TimeoutExpired("adb", 0.2),
            ) as run,
            mock.patch.object(android.logger, "safe_log"),
        ):
            with self.assertRaises(IOError):
                android.grab_once(timeout=0.2)
        tunnel, remove = run.call_args_list
        self.assertGreater(tunnel.kwargs["timeout"], 0)
        self.assertLessEqual(tunnel.kwargs["timeout"], 0.2)
        self.assertEqual(remove.args[0][:3], ["adb", "reverse", "--remove"])
        self.assertEqual(remove.kwargs["timeout"], android.REVERSE_REMOVE_TIMEOUT)

    def test_note_fill_sends_text_and_layout_yellow_in_one_bounded_command(self):
        self.assertTrue(callable(getattr(android, "fill_note", None)))
        for text in ("dev002", "dev123456789012"):
            with (
                self.subTest(text=text),
                mock.patch.object(layout, "NOTE_EDITOR_YELLOW", (123, 456)),
                mock.patch.object(
                    android.subprocess,
                    "run",
                    return_value=subprocess.CompletedProcess([], 0),
                ) as run,
            ):
                result = android.fill_note(text, timeout=0.4)
            self.assertIs(result, run.return_value)
            run.assert_called_once_with(
                ["adb", "shell", f"input text {text} && input tap 123 456"],
                timeout=0.4,
            )

    def test_note_fill_refuses_the_old_prefix(self):
        with mock.patch.object(android.subprocess, "run") as run:
            with self.assertRaises(ValueError):
                android.fill_note("bot002")
        run.assert_not_called()

    def test_note_fill_defaults_to_the_existing_io_timeout(self):
        self.assertTrue(callable(getattr(android, "fill_note", None)))
        with mock.patch.object(android.subprocess, "run") as run:
            android.fill_note("dev002")
        self.assertEqual(run.call_count, 1)
        self.assertEqual(run.call_args.kwargs, {"timeout": settings.IO_TIMEOUT})

    def test_note_fill_rejects_invalid_text_before_starting_adb(self):
        self.assertTrue(callable(getattr(android, "fill_note", None)))
        for text in (
            None,
            2,
            b"dev002",
            "",
            "station",
            "dev01",
            "dev1234567890123",
            "DEV002",
            "dev 002",
            "dev002\n",
            "дев002",
            "dev００２",
            "dev002;input tap 0 0",
            "dev002 && input tap 0 0",
            "dev002$(input tap 0 0)",
            "dev002`input tap 0 0`",
        ):
            with (
                self.subTest(text=text),
                mock.patch.object(android.subprocess, "run") as run,
            ):
                with self.assertRaises(ValueError):
                    android.fill_note(text)
                run.assert_not_called()

    def test_note_fill_success_records_label_and_yellow_coordinates(self):
        self.assertTrue(callable(getattr(actions, "fill_note", None)))
        session = SessionState()
        session.history = mock.Mock()
        with mock.patch.object(
            android.subprocess,
            "run",
            return_value=subprocess.CompletedProcess([], 0),
        ) as run:
            result = actions.fill_note(session, "dev002", timeout=0.3)
        self.assertIs(result, run.return_value)
        run.assert_called_once()
        self.assertEqual(run.call_args.kwargs, {"timeout": 0.3})
        session.history.event.assert_called_once_with(
            "input_sent",
            mock.ANY,
            action="note_fill",
            coordinates=list(layout.NOTE_EDITOR_YELLOW),
            label="dev002",
        )

    def test_note_fill_nonzero_exit_records_failed_input_without_retry(self):
        self.assertTrue(callable(getattr(actions, "fill_note", None)))
        session = SessionState()
        session.history = mock.Mock()
        with mock.patch.object(
            android.subprocess,
            "run",
            return_value=subprocess.CompletedProcess([], 1),
        ) as run:
            result = actions.fill_note(session, "dev002", timeout=0.3)
        self.assertEqual(result.returncode, 1)
        run.assert_called_once()
        session.history.event.assert_called_once_with(
            "gap",
            mock.ANY,
            reason="input_failed",
            action="note_fill",
            certainty="unknown",
            label="dev002",
        )

    def test_note_fill_timeout_records_gap_and_raises_input_uncertain(self):
        self.assertTrue(callable(getattr(actions, "fill_note", None)))
        session = SessionState()
        session.history = mock.Mock()
        timeout = subprocess.TimeoutExpired("adb", 0.2)
        with mock.patch.object(android.subprocess, "run", side_effect=timeout) as run:
            with self.assertRaises(actions.InputUncertain) as raised:
                actions.fill_note(session, "dev002", timeout=0.2)
        self.assertIs(raised.exception.__cause__, timeout)
        run.assert_called_once()
        self.assertEqual(run.call_args.kwargs, {"timeout": 0.2})
        session.history.event.assert_called_once_with(
            "gap",
            mock.ANY,
            reason="input_unconfirmed",
            action="note_fill",
            certainty="unknown",
            coordinates=list(layout.NOTE_EDITOR_YELLOW),
            label="dev002",
        )

    def test_note_text_timeout_uses_the_existing_uncertain_input_stop(self):
        self.assertTrue(callable(getattr(actions, "type_note", None)))
        with mock.patch.object(
            android,
            "type_text",
            side_effect=subprocess.TimeoutExpired("adb", 0.2),
            create=True,
        ):
            with self.assertRaises(actions.InputUncertain):
                actions.type_note(SessionState(), "dev002", timeout=0.2)

    def test_note_tap_passes_its_remaining_deadline(self):
        with mock.patch.object(
            android, "tap", return_value=mock.Mock(returncode=0)
        ) as tap:
            actions.tap_at(SessionState(), 184, 735, "note_close", timeout=0.3)
        self.assertEqual(tap.call_args.kwargs, {"timeout": 0.3})
