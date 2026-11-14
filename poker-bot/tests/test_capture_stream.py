"""Frame capture streamed by `screencap | nc` through `adb reverse` (2026-11-14: 1.47 -> 0.65 s)."""

import socket
import subprocess
import time
import unittest
from unittest import mock

from pokerbot.adapters import android
from tests.capture_fakes import COMMAND, FRAME, FakeSender, adb_ok


class TestCaptureStream(unittest.TestCase):
    def capture(self, sender, timeout=2.0, reverse_code=0):
        self.adb = []
        with (
            mock.patch.object(
                android.subprocess, "run", adb_ok(self.adb, reverse_code)
            ),
            mock.patch.object(android.subprocess, "Popen", sender),
            mock.patch.object(android.logger, "safe_log") as self.log,
        ):
            return android._capture(timeout=timeout)

    def test_frame_streams_through_a_tunnel_removed_afterwards(self):
        sender = FakeSender()
        self.assertEqual(self.capture(sender), FRAME)
        (reverse, _), (remove, cleanup) = self.adb
        tunnel = reverse[-1]
        self.assertEqual(reverse, ["adb", "reverse", "--no-rebind", tunnel, tunnel])
        self.assertEqual(remove, ["adb", "reverse", "--remove", tunnel])
        self.assertEqual(cleanup, android.REVERSE_REMOVE_TIMEOUT)
        (command,) = sender.commands
        self.assertEqual(command[:2], ["adb", "shell"])
        self.assertEqual(COMMAND.match(command[2]).group(2), tunnel.split(":")[1])
        # Review 14.11: the adb shell client must not read the bot's terminal.
        self.assertIs(sender.kwargs[0]["stdin"], subprocess.DEVNULL)
        self.log.assert_not_called()

    def test_failed_pipeline_is_no_frame_and_logs_why(self):
        # pipefail: a full frame from a screencap that then failed is not trusted.
        self.assertEqual(self.capture(FakeSender(code=1)), b"")
        self.assertIn("phone command exit 1", self.log.call_args.args[0])

    def test_phone_command_ending_without_a_connection_fails_fast(self):
        # Review 14.11: no nc / device offline used to wait the whole timeout.
        start = time.monotonic()
        self.assertEqual(self.capture(FakeSender(connect=False, code=127)), b"")
        self.assertLess(time.monotonic() - start, 0.5)
        self.assertIn("nc: not found", self.log.call_args.args[0])

    def test_foreign_stream_without_our_token_is_rejected(self):
        self.assertEqual(self.capture(FakeSender(token=False)), b"")

    def test_short_or_oversized_stream_is_no_frame(self):
        with (
            mock.patch.object(android.subprocess, "run", adb_ok([])),
            mock.patch.object(
                android.subprocess, "Popen", FakeSender(payload=FRAME[:-100])
            ),
            self.assertRaises(IOError),
        ):
            android.grab_once(timeout=2.0)
        self.assertEqual(self.capture(FakeSender(payload=FRAME + b"x" * 64)), b"")

    def test_refused_tunnel_is_never_removed(self):
        # --no-rebind refused: the phone port may be another tool's tunnel.
        sender = FakeSender()
        self.assertEqual(self.capture(sender, reverse_code=1), b"")
        self.assertEqual(sender.commands, [])
        self.assertEqual([command[2] for command, _ in self.adb], ["--no-rebind"])

    def test_silent_phone_ends_at_the_deadline_within_the_cleanup_bound(self):
        sender = FakeSender(connect=False, hang=True)
        start = time.monotonic()
        self.assertEqual(self.capture(sender, timeout=0.2), b"")
        self.assertLess(time.monotonic() - start, 0.2 + 0.5)
        self.assertTrue(sender.killed)
        self.assertEqual(self.adb[-1][0][:3], ["adb", "reverse", "--remove"])

    def test_failed_tunnel_removal_is_logged(self):
        self.adb = []
        with (
            mock.patch.object(
                android.subprocess,
                "run",
                side_effect=subprocess.TimeoutExpired("adb reverse", 0.3),
            ),
            mock.patch.object(android.logger, "safe_log") as log,
        ):
            android._remove_tunnel("tcp:1234")
        self.assertIn("tcp:1234 not removed", log.call_args.args[0])

    def test_listener_is_closed_after_the_capture(self):
        sender = FakeSender()
        self.capture(sender)
        port = int(COMMAND.match(sender.commands[0][2]).group(2))
        with self.assertRaises(OSError):
            socket.create_connection(("127.0.0.1", port), timeout=0.2).close()


if __name__ == "__main__":
    unittest.main()
