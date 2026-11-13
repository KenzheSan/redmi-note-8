"""The long-lived OCR process: bounded, id-checked requests, restart after failure."""

import stat
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from pokerbot.adapters import android

# A stand-in for `ocr --serve` speaking the id protocol, or misbehaving on demand.
FAKE = """#!{python}
import json, sys, time
assert sys.argv[1:] == ["--serve"]
print("READY", flush=True)
for line in sys.stdin:
    request_id, path, *region = line.rstrip("\\n").split("\\t")
    if path == "bad.png":
        print(request_id + "\\tERR", flush=True)
    elif path == "slow.png":
        time.sleep(5)
    elif path == "die.png":
        sys.exit(3)
    elif path == "stray.png":
        print("objc warning: something", flush=True)
        print(request_id + "\\t" + json.dumps([{{"t": path}}]), flush=True)
    else:
        print(request_id + "\\t" + json.dumps([{{"t": path, "region": region}}]), flush=True)
"""
OLD_BINARY = """#!{python}
import sys
print("[]")
sys.exit(1)
"""
SLOW_START = """#!{python}
import time
time.sleep(3)
print("READY", flush=True)
"""
SILENT_EXIT = """#!{python}
import sys
sys.exit(2)
"""


def script(test, body):
    directory = tempfile.TemporaryDirectory()
    test.addCleanup(directory.cleanup)
    path = Path(directory.name) / "fake-ocr"
    path.write_text(body.format(python=sys.executable))
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return str(path)


class TestOcrServer(unittest.TestCase):
    def setUp(self):
        self.server = android.OcrServer(script(self, FAKE))
        self.addCleanup(self.server.close)

    def test_one_process_answers_requests_in_order(self):
        self.assertEqual(
            self.server.request("a.png", None, 5), [{"t": "a.png", "region": []}]
        )
        first = self.server.process.pid
        self.assertEqual(
            self.server.request("b.png", (1, 2, 3, 4), 5),
            [{"t": "b.png", "region": ["1", "2", "3", "4"]}],
        )
        self.assertEqual(self.server.process.pid, first)

    def test_unreadable_image_is_an_io_error_and_keeps_the_process(self):
        self.server.request("a.png", None, 5)
        first = self.server.process.pid
        with self.assertRaisesRegex(IOError, "unreadable"):
            self.server.request("bad.png", None, 5)
        self.assertEqual(self.server.process.pid, first)
        self.assertEqual(self.server.request("c.png", None, 5)[0]["t"], "c.png")

    def test_stray_line_never_shifts_answers_onto_the_next_frame(self):
        # Review 14.11: one extra stdout line used to shift every later answer by a frame.
        self.server.request("a.png", None, 5)
        with self.assertRaises(IOError):
            self.server.request("stray.png", None, 5)
        self.assertIsNone(self.server.process)
        self.assertEqual(self.server.request("next.png", None, 5)[0]["t"], "next.png")

    def test_timeout_kills_the_process_and_the_next_request_restarts(self):
        with self.assertRaises(android.OcrTimeout):
            self.server.request("slow.png", None, 0.2)
        self.assertIsNone(self.server.process)
        self.assertEqual(self.server.request("a.png", None, 5)[0]["t"], "a.png")

    def test_exited_process_is_an_io_error_and_restarts(self):
        with self.assertRaisesRegex(IOError, "exited"):
            self.server.request("die.png", None, 5)
        self.assertFalse(self.server.unsupported)
        self.assertEqual(self.server.request("a.png", None, 5)[0]["t"], "a.png")

    def test_interruption_mid_request_kills_the_process(self):
        self.server.request("a.png", None, 5)
        with mock.patch.object(
            self.server, "_read_line", side_effect=KeyboardInterrupt
        ):
            with self.assertRaises(KeyboardInterrupt):
                self.server.request("b.png", None, 5)
        self.assertIsNone(self.server.process)


class TestStartBounds(unittest.TestCase):
    def test_restart_stays_inside_the_caller_timeout(self):
        # Review 14.11: a 0.5 s request waited 3.7 s for a cold start.
        server = android.OcrServer(script(self, SLOW_START))
        self.addCleanup(server.close)
        started = time.monotonic()
        with self.assertRaises(android.OcrTimeout):
            server.request("a.png", None, 0.3)
        self.assertLess(time.monotonic() - started, 1.5)
        self.assertFalse(server.unsupported)

    def test_silent_exit_at_start_is_transient(self):
        server = android.OcrServer(script(self, SILENT_EXIT))
        with self.assertRaisesRegex(IOError, "exited"):
            server.start()
        self.assertFalse(server.unsupported)

    def test_old_binary_is_unsupported_and_logged(self):
        path = script(self, OLD_BINARY)
        real = android.OcrServer
        with (
            mock.patch.object(android, "OcrServer", lambda: real(path)),
            mock.patch.object(android.logger, "safe_log") as log,
            mock.patch.object(
                android.subprocess,
                "run",
                return_value=SimpleNamespace(returncode=1, stdout="[]"),
            ) as run,
        ):
            with android.persistent_ocr() as server:
                self.assertTrue(server.unsupported)
                for _ in range(2):
                    with self.assertRaisesRegex(IOError, "exit 1"):
                        android.ocr("x.png")
        self.assertEqual(run.call_count, 2)
        self.assertIn("one-shot", log.call_args.args[0])


class TestOcrRouting(unittest.TestCase):
    def test_one_shot_binary_outside_main(self):
        with mock.patch.object(
            android.subprocess,
            "run",
            return_value=SimpleNamespace(returncode=0, stdout="[]"),
        ) as run:
            self.assertEqual(android.ocr("x.png"), [])
        run.assert_called_once()

    def test_server_is_started_up_front_and_closed_after(self):
        with (
            mock.patch.object(android.OcrServer, "start") as start,
            mock.patch.object(
                android.OcrServer, "request", return_value=[{"t": "ok"}]
            ) as request,
            mock.patch.object(android.OcrServer, "close") as close,
        ):
            with android.persistent_ocr():
                start.assert_called_once_with()
                self.assertEqual(android.ocr("x.png", (1, 2, 3, 4)), [{"t": "ok"}])
            close.assert_called_once()
        request.assert_called_once_with("x.png", (1, 2, 3, 4), android.IO_TIMEOUT)
        self.assertIsNone(android._server)

    def test_nested_block_restores_the_outer_server(self):
        with mock.patch.object(android.OcrServer, "start"):
            with android.persistent_ocr() as outer:
                with android.persistent_ocr() as inner:
                    self.assertIs(android._server, inner)
                self.assertIs(android._server, outer)
        self.assertIsNone(android._server)

    def test_binary_is_read_when_the_server_is_made(self):
        with mock.patch.object(android, "OCR_BIN", "/fake/ocr"):
            self.assertEqual(android.OcrServer().binary, "/fake/ocr")


class TestMainUsesTheServer(unittest.TestCase):
    def test_main_runs_inside_persistent_ocr(self):
        from pokerbot import main

        seen = []
        with (
            mock.patch.object(android.OcrServer, "start"),
            mock.patch.object(
                main, "_run", side_effect=lambda args: seen.append(android._server) or 0
            ),
            mock.patch.object(main.settings, "parse_args"),
        ):
            self.assertEqual(main.main(), 0)
        self.assertIsInstance(seen[0], android.OcrServer)
        self.assertIsNone(android._server)


if __name__ == "__main__":
    unittest.main()
