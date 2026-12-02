"""Bounded external I/O and restoration without any real subprocess or runtime files."""

import contextlib
import importlib.util
import io
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from pokerbot import main as bot_main
from pokerbot.adapters import android, storage
from pokerbot.adapters import journal as journal_adapter
from pokerbot.adapters import logging as logger
from pokerbot.adapters.vision import cards as card_vision
from pokerbot.adapters.vision import table as table_vision
from pokerbot.engine import actions, game_log, loop
from pokerbot.engine.state import SessionState
from tests.capture_fakes import FRAME, FakeSender
from tests.test_parsing import REAL_PANEL, TABLE_HEADER


class TestIOSafety(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        patch = mock.patch.object(
            storage, "PHONE_SETTINGS_PATH", str(Path(directory.name) / "pending.json")
        )
        patch.start()
        self.addCleanup(patch.stop)
        self.session = SessionState()
        self.originals = {
            ("system", "accelerometer_rotation"): "1",
            ("system", "user_rotation"): "3",
            ("global", "stay_on_while_plugged_in"): "5",
        }
        self.commands = []
        patches = {
            "run": mock.patch("subprocess.run", side_effect=self.fake_run),
            "popen": mock.patch(
                "subprocess.Popen",
                side_effect=AssertionError("Test started a real process"),
            ),
            "ocr_server": mock.patch.object(
                android, "persistent_ocr", contextlib.nullcontext
            ),
            "log": mock.patch.object(logger, "log"),
            "journal_factory": mock.patch.object(journal_adapter, "Journal"),
            "sleep": mock.patch.object(loop.time, "sleep"),
            "templates": mock.patch.object(
                card_vision, "load_templates", return_value=[]
            ),
            "turn": mock.patch.object(loop, "turn_step", side_effect=KeyboardInterrupt),
            "players_load": mock.patch.object(storage, "load_players", return_value={}),
            "journal_load": mock.patch.object(journal_adapter, "load", return_value=[]),
            "hands_load": mock.patch.object(storage, "load_hands", return_value=[]),
            "session_factory": mock.patch.object(
                bot_main, "SessionState", return_value=self.session
            ),
            "argv": mock.patch.object(sys, "argv", ["bot.py"]),
        }
        for name, patch in patches.items():
            setattr(self, name, patch.start())
            self.addCleanup(patch.stop)
        self.journal = self.journal_factory.return_value

    def fake_run(self, cmd, **kwargs):
        self.commands.append(cmd)
        if cmd == ["adb", "get-state"]:
            return SimpleNamespace(returncode=0, stdout="device", stderr="")
        output = self.originals.get(tuple(cmd[4:6]), "") if cmd[3:4] == ["get"] else ""
        return SimpleNamespace(returncode=0, stdout=output, stderr="")

    def mutations(self):
        return [
            cmd
            for cmd in self.commands
            if cmd[3:4] in (["put"], ["delete"]) or cmd[2:3] == ["svc"]
        ]

    def assert_bounded(self):
        self.assertTrue(self.run.call_args_list)
        for call in self.run.call_args_list:
            self.assertGreater(call.kwargs.get("timeout", 0), 0)
            self.assertLessEqual(call.kwargs["timeout"], 10)

    def assert_originals_restored(self):
        writes = [cmd for cmd in self.commands if cmd[3:4] == ["put"]]
        for (namespace, key), value in self.originals.items():
            if value == "null":
                self.assertIn(
                    ["adb", "shell", "settings", "delete", namespace, key],
                    self.commands,
                )
            else:
                self.assertIn(
                    ["adb", "shell", "settings", "put", namespace, key, value], writes
                )

    def test_capture_timeouts_retry_exactly_five_bounded_attempts(self):
        self.run.side_effect = subprocess.TimeoutExpired("adb reverse", 5)
        with self.assertRaises(IOError):
            android.grab()
        tunnels = [c for c in self.run.call_args_list if c.args[0][2] != "--remove"]
        self.assertEqual(len(tunnels), 5)
        self.popen.assert_not_called()
        self.assertEqual(self.sleep.call_args_list, [mock.call(0.5)] * 5)
        self.assert_bounded()

    def test_nonzero_capture_is_not_accepted_even_with_a_valid_frame(self):
        self.run.side_effect = None
        self.run.return_value = SimpleNamespace(returncode=0, stderr=b"")
        self.popen.side_effect = FakeSender(payload=FRAME, code=1)
        with self.assertRaises(IOError):
            android.grab()
        self.assertEqual(self.popen.call_count, 5)
        self.assert_bounded()

    def test_ocr_timeout_becomes_recoverable_ioerror_without_local_retry(self):
        self.run.side_effect = subprocess.TimeoutExpired("ocr", 5)
        with self.assertRaises(IOError):
            android.ocr("unused.png")
        self.run.assert_called_once()
        self.assert_bounded()

    def test_ocr_nonzero_exit_is_not_treated_as_empty_or_valid_text(self):
        self.run.side_effect = None
        self.run.return_value = SimpleNamespace(returncode=1, stdout="[]")
        with self.assertRaises(IOError):
            android.ocr("unused.png")
        self.assert_bounded()

    def test_png_timeout_and_nonzero_exit_raise_ioerror(self):
        for outcome in (
            subprocess.TimeoutExpired("screencap", 5),
            SimpleNamespace(returncode=1),
        ):
            with (
                self.subTest(outcome=outcome),
                mock.patch.object(android.os, "makedirs"),
                mock.patch("builtins.open", mock.mock_open()),
            ):
                self.run.reset_mock()
                self.run.side_effect = (
                    outcome if isinstance(outcome, Exception) else None
                )
                self.run.return_value = outcome
                with self.assertRaises(IOError):
                    android.grab_png("unused/last.png")
                self.run.assert_called_once()
                self.assert_bounded()

    def test_tap_timeout_records_gap_and_raises_nonretryable_input_uncertain(self):
        self.session.history = self.journal
        self.run.side_effect = subprocess.TimeoutExpired("tap", 5)
        with self.assertRaises(RuntimeError) as raised:
            actions.tap_at(self.session, 12, 34, "raise", requested_to=100)
        self.assertEqual(type(raised.exception).__name__, "InputTimedOut")
        self.assertIsInstance(raised.exception, actions.InputUncertain)
        self.assertNotIsInstance(raised.exception, IOError)
        self.run.assert_called_once()
        self.assert_bounded()
        self.journal.event.assert_called_once_with(
            "gap",
            mock.ANY,
            reason="input_unconfirmed",
            action="raise",
            certainty="unknown",
            coordinates=[12, 34],
            requested_to=100,
        )

    def test_success_and_confirmed_failure_keep_distinct_history_events(self):
        self.session.history = self.journal
        self.run.side_effect = None
        for code, kind in ((0, "input_sent"), (1, "gap")):
            self.run.return_value = SimpleNamespace(returncode=code)
            self.assertEqual(
                actions.tap_at(self.session, 12, 34, "fold").returncode, code
            )
            self.assertEqual(self.journal.event.call_args.args[0], kind)
        self.assertEqual(self.journal.event.call_args.kwargs["reason"], "input_failed")
        self.assert_bounded()

    def test_history_error_after_delivery_is_not_a_retryable_read_error(self):
        self.session.history = self.journal
        self.journal.event.side_effect = IOError("history unavailable after input")
        with self.assertRaises(RuntimeError) as raised:
            actions.tap_at(self.session, 12, 34, "call")
        self.assertEqual(type(raised.exception).__name__, "InputUncertain")
        self.assertNotIsInstance(raised.exception, IOError)
        self.run.assert_called_once()

    def test_main_never_repeats_a_sent_input_when_its_history_fails(self):
        self.journal.event.side_effect = IOError("history unavailable after input")
        self.turn.side_effect = lambda session, *args: actions.tap_at(
            session, 12, 34, "call"
        )
        self.assertEqual(bot_main.main(), 1)
        self.turn.assert_called_once()
        self.assertEqual(
            len([cmd for cmd in self.commands if cmd[2:4] == ["input", "tap"]]), 1
        )

    def test_failed_log_after_panel_cancel_cannot_become_a_read_retry(self):
        self.log.side_effect = IOError("log full after cancel")
        info = {"items": TABLE_HEADER + REAL_PANEL, "buttons": []}
        cancel = table_vision.panel_from_items(REAL_PANEL)["cancel"]
        with (
            mock.patch.object(table_vision, "panel_open", return_value=True),
            mock.patch.object(
                actions, "tap_at", return_value=SimpleNamespace(returncode=0)
            ) as tap,
            mock.patch.object(sys, "stderr", new_callable=io.StringIO),
        ):
            self.assertTrue(
                actions.handle_open_panel(self.session, SimpleNamespace(), info)
            )
        tap.assert_called_once_with(self.session, cancel.x, cancel.y, "cancel_raise")

    def test_tap_timeout_stays_nonretryable_when_gap_logging_fails(self):
        self.session.history = self.journal
        self.run.side_effect = subprocess.TimeoutExpired("tap", 5)
        self.journal.event.side_effect = IOError("history and log full")
        with self.assertRaises(RuntimeError) as raised:
            actions.tap_at(self.session, 12, 34, "call")
        self.assertEqual(type(raised.exception).__name__, "InputTimedOut")
        self.assertIsInstance(raised.exception, actions.InputUncertain)
        self.run.assert_called_once()

    def test_settings_timeout_or_nonzero_exit_raise_ioerror(self):
        for operation in (None, "0"):
            for outcome in (
                subprocess.TimeoutExpired("settings", 5),
                SimpleNamespace(returncode=1, stdout="1"),
            ):
                with self.subTest(operation=operation, outcome=outcome):
                    self.run.reset_mock()
                    self.run.side_effect = (
                        outcome if isinstance(outcome, Exception) else None
                    )
                    self.run.return_value = outcome
                    with self.assertRaises(IOError):
                        android.setting("system", "user_rotation", operation)
                    self.run.assert_called_once()
                    self.assert_bounded()

    def test_failed_or_empty_original_settings_never_mutate_device(self):
        for outcome in (
            SimpleNamespace(returncode=1, stdout="1"),
            SimpleNamespace(returncode=0, stdout=" \n"),
        ):
            with self.subTest(outcome=outcome):
                self.commands.clear()

                def failed_read(cmd, **kwargs):
                    self.commands.append(cmd)
                    return outcome

                self.run.side_effect = failed_read
                with self.assertRaises(IOError):
                    bot_main.main()
                self.assertEqual(self.mutations(), [])
                self.journal_factory.assert_not_called()

    def test_all_originals_are_read_before_first_mutation_and_restored_on_interrupt(
        self,
    ):
        self.assertEqual(bot_main.main(), 0)
        self.assertEqual([cmd[3] for cmd in self.commands[1:4]], ["get"] * 3)
        self.assert_originals_restored()
        self.journal.close.assert_called_once_with("stop", mock.ANY)
        self.assertIsNone(self.session.history)

    def test_mock_report_source_does_not_close_stdout(self):
        saved_stdout = os.dup(1)
        try:
            self.assertEqual(bot_main.main(), 0)
            os.fstat(1)
        finally:
            os.dup2(saved_stdout, 1)
            os.close(saved_stdout)

    def test_start_log_and_loop_agree_on_enabled_lines(self):
        for argv, enabled, notes_enabled, timings_enabled in (
            (["bot.py"], True, True, False),
            (["bot.py", "--no-varied-lines"], False, True, False),
            (["bot.py", "--no-auto-notes"], True, False, False),
            (["bot.py", "--no-varied-lines", "--no-auto-notes"], False, False, False),
            (["bot.py", "--no-timings"], True, True, False),
            (["bot.py", "--timings"], True, True, True),
        ):
            self.log.reset_mock()
            with mock.patch.object(sys, "argv", argv):
                self.assertEqual(bot_main.main(), 0)
            self.log.assert_any_call(
                f"start PLAY varied-lines={'on' if enabled else 'off'}"
                + (" auto-notes=on" if notes_enabled else "")
                + (" timings=on" if timings_enabled else "")
            )
            self.assertIs(self.turn.call_args.args[1].varied_lines, enabled)
            self.assertIs(self.turn.call_args.args[1].auto_notes, notes_enabled)
            self.assertIs(self.turn.call_args.args[1].timings, timings_enabled)
        self.assert_bounded()

    def test_nine_seats_get_their_own_journal_and_results(self):
        with (
            mock.patch.object(sys, "argv", ["bot.py", "--seats", "9"]),
            mock.patch.object(game_log, "notice") as notice,
        ):
            self.assertEqual(bot_main.main(), 0)
        self.session_factory.assert_called_once_with(table_size=9)
        self.assertEqual(
            os.path.basename(self.journal_factory.call_args.args[0]), "history-9.jsonl"
        )
        self.log.assert_any_call("start PLAY varied-lines=on auto-notes=on seats=9")
        self.assertIn("hands-9.csv", notice.call_args_list[0].args[1])
        self.hands_load.assert_called_with(seats=9)
        self.assert_bounded()

    def test_five_seats_keep_the_existing_files(self):
        with mock.patch.object(game_log, "notice") as notice:
            self.assertEqual(bot_main.main(), 0)
        self.assertEqual(
            os.path.basename(self.journal_factory.call_args.args[0]), "history.jsonl"
        )
        self.assertFalse([c for c in notice.call_args_list if "Стол на" in c.args[1]])

    def test_wrong_table_size_stops_and_restores(self):
        self.turn.side_effect = loop.WrongTableSize(9, 5)
        with (
            mock.patch.object(sys, "argv", ["bot.py", "--dry-run"]),
            mock.patch.object(game_log, "notice") as notice,
        ):
            self.assertEqual(bot_main.main(), 1)
        self.assertIn(
            "Запустите: python3 bot.py --dry-run --seats 9",
            notice.call_args_list[0].args[1],
        )
        self.journal.close.assert_called_once_with("stop", mock.ANY)
        self.assert_bounded()

    def test_startup_log_failure_after_mutation_restores_originals(self):
        self.log.side_effect = OSError("log full")
        with (
            mock.patch.object(sys, "stderr", new_callable=io.StringIO),
            self.assertRaisesRegex(OSError, "log full"),
        ):
            bot_main.main()
        self.assert_originals_restored()
        self.turn.assert_not_called()
        self.assertTrue(
            any("log full" in str(call) for call in self.log.call_args_list[1:])
        )

    def test_partial_startup_mutation_failure_still_restores_all_originals(self):
        def failed_write(cmd, **kwargs):
            result = self.fake_run(cmd, **kwargs)
            if cmd[3:4] == ["put"] and cmd[-2:] == ["user_rotation", "0"]:
                result.returncode = 1
            return result

        self.run.side_effect = failed_write
        with self.assertRaises(IOError):
            bot_main.main()
        self.assert_originals_restored()
        self.turn.assert_not_called()

    def test_restore_failure_does_not_prevent_other_restores_or_stop(self):
        def failed_restore(cmd, **kwargs):
            result = self.fake_run(cmd, **kwargs)
            if cmd[3:4] == ["put"] and cmd[-2:] == ["accelerometer_rotation", "1"]:
                result.returncode = 1
            return result

        self.run.side_effect = failed_restore
        self.assertEqual(bot_main.main(), 1)
        self.assert_originals_restored()
        self.assertTrue(any("restore" in str(call) for call in self.log.call_args_list))

    def test_journal_close_and_cleanup_logging_failures_do_not_block_restore(self):
        self.journal.close.side_effect = RuntimeError("journal failed")

        def fail_cleanup_log(message):
            if message.startswith("start") or message.startswith("history:"):
                return
            raise OSError("log full")

        self.log.side_effect = fail_cleanup_log
        with mock.patch.object(sys, "stderr", new_callable=io.StringIO):
            self.assertEqual(bot_main.main(), 1)
        self.assert_originals_restored()
        self.assertIsNone(self.session.history)

    def test_console_and_log_failure_do_not_interrupt_remaining_cleanup(self):
        self.journal.close.side_effect = RuntimeError("journal failed")

        def fail_cleanup_log(message):
            if message.startswith("start") or message.startswith("history:"):
                return
            raise OSError("log full")

        self.log.side_effect = fail_cleanup_log
        with mock.patch("builtins.print", side_effect=RuntimeError("console failed")):
            self.assertEqual(bot_main.main(), 1)
        self.assert_originals_restored()

    def test_original_null_values_are_restored_with_delete(self):
        self.originals = dict.fromkeys(self.originals, "null")
        self.assertEqual(bot_main.main(), 0)
        self.assert_originals_restored()
        self.assertFalse(
            any(cmd[3:4] == ["put"] and cmd[-1] == "null" for cmd in self.commands)
        )

    def test_invalid_bb_is_rejected_before_any_subprocess(self):
        for value in ("0", "-1", "1.5"):
            with (
                self.subTest(value=value),
                mock.patch.object(sys, "argv", ["bot.py", "--bb", value]),
                mock.patch.object(sys, "stderr", new_callable=io.StringIO),
            ):
                with self.assertRaises(SystemExit) as raised:
                    bot_main.main()
                self.assertEqual(raised.exception.code, 2)
                self.run.assert_not_called()
                self.journal_factory.assert_not_called()

    def test_positive_bb_is_preserved(self):
        with mock.patch.object(sys, "argv", ["bot.py", "--bb", "50"]):
            self.assertEqual(bot_main.main(), 0)
        self.assertEqual(self.turn.call_args.args[1].bb, 50)

    def test_import_does_not_load_opponent_file(self):
        spec = importlib.util.spec_from_file_location(
            "pokerbot_main_import_probe", bot_main.__file__
        )
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        self.players_load.assert_not_called()
        self.assertEqual(module.SessionState().players, {})

    def test_main_loads_opponents_before_phone_mutations(self):
        profiles = {"player": {"hands": 25, "vpip": 15, "pfr": 4}}
        self.players_load.return_value = profiles

        def verify_loaded(cmd, **kwargs):
            self.players_load.assert_called_once_with()
            self.assertIs(self.session.players, profiles)
            return self.fake_run(cmd, **kwargs)

        self.run.side_effect = verify_loaded
        self.assertEqual(bot_main.main(), 0)

    def test_repeated_main_runs_start_with_fresh_runtime_state(self):
        sessions = []
        profiles = [{"first": {"hands": 25}}, {"second": {"hands": 30}}]

        def create_session(**kwargs):
            self.assertEqual(kwargs, {"table_size": 5})
            session = SessionState(**kwargs)
            self.assertEqual(session, SessionState())
            sessions.append(session)
            return session

        def observe_run(session, args, templates):
            self.assertIs(session, sessions[-1])
            self.assertIs(session.players, profiles[len(sessions) - 1])
            session.hand.hole = ("As", "Ad")
            session.hand.aggressor = True
            session.hand.start_pending = True
            session.hand.stacks["ME"] = 100
            session.pre_sig = (("As", "Ad"), ())
            session.history_last_at = 42.0
            session.action_ready_at = float("inf")
            session.players["stale"] = {"hands": 1}
            session.vision.templates_mtime = 42.0
            session.vision.templates.append({"rank": "A"})
            session.vision.action_templates = [{"kind": "raise"}]
            raise KeyboardInterrupt

        self.session_factory.side_effect = create_session
        self.players_load.side_effect = profiles
        self.turn.side_effect = observe_run
        for _ in range(2):
            self.assertEqual(bot_main.main(), 0)

        self.assertEqual(len(sessions), 2)
        for attribute in ("hand", "players", "vision"):
            self.assertIsNot(
                getattr(sessions[0], attribute), getattr(sessions[1], attribute)
            )
        self.assertIsNot(sessions[0].hand.stacks, sessions[1].hand.stacks)
        self.assertIsNot(sessions[0].vision.templates, sessions[1].vision.templates)
        self.assertTrue(all(session.history is None for session in sessions))
        self.assertEqual(self.journal.close.call_count, 2)
        self.templates.assert_has_calls(
            [mock.call(session.vision) for session in sessions]
        )
        self.assert_originals_restored()
        self.assert_bounded()

    def test_main_stops_after_two_input_timeouts_without_retry(self):
        def input_timeout(cmd, **kwargs):
            if cmd[2:4] == ["input", "tap"]:
                self.commands.append(cmd)
                raise subprocess.TimeoutExpired(cmd, 5)
            return self.fake_run(cmd, **kwargs)

        self.run.side_effect = input_timeout
        self.turn.side_effect = lambda session, *args: actions.tap_at(
            session, 12, 34, "call"
        )
        self.assertEqual(bot_main.main(), 1)
        self.assertEqual(self.turn.call_count, 2)
        self.assertEqual(
            len([cmd for cmd in self.commands if cmd[2:4] == ["input", "tap"]]), 2
        )
        self.assert_originals_restored()
        self.sleep.assert_not_called()
        self.assertEqual(
            self.journal.event.call_args.kwargs["reason"], "input_unconfirmed"
        )
        self.assert_bounded()


if __name__ == "__main__":
    unittest.main()
