"""Unittest-only output isolation and a fail-closed guard for working data."""

import atexit
import fcntl
import os
import sys
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest import mock

from pokerbot import settings
from pokerbot.adapters import logging, storage

PROJECT = Path(settings.HERE).resolve()
WORKING_NAMES = (
    "bot.log",
    "phone-settings-pending.json",
    "history.jsonl",
    "players.json",
    "hands.csv",
    "game.log",
    "player-notes.json",
    "templates.json",
    "badge_templates.json",
)
_running = False
_session = None


class WorkingFilesGuard:
    """Block mutations before they happen; also detect errors swallowed by safe_log."""

    def __init__(self, project=PROJECT):
        self.project = Path(project).resolve()
        self.active = False
        self.violations = []
        self.before = self.snapshot()

    def snapshot(self):
        paths = [self.project / name for name in WORKING_NAMES]
        debug = self.project / "debug"
        if debug.exists():
            paths.extend([debug, *debug.rglob("*")])
        return {
            str(path): (path.stat().st_size, path.stat().st_mtime_ns)
            if path.exists()
            else None
            for path in paths
        }

    def protected(self, path, dir_fd=None):
        if not isinstance(path, (str, bytes, os.PathLike)):
            return False
        path = Path(os.fsdecode(path))
        if not path.is_absolute() and dir_fd is not None and dir_fd >= 0:
            if sys.platform == "darwin":
                directory = fcntl.fcntl(dir_fd, fcntl.F_GETPATH, b"\0" * 1024).split(
                    b"\0"
                )[0]
            else:
                directory = os.readlink(f"/proc/self/fd/{dir_fd}")
            path = Path(os.fsdecode(directory)) / path
        path = path.resolve()
        if path == self.project / "debug" or self.project / "debug" in path.parents:
            return True
        return path.parent == self.project and any(
            path.name == name
            or path.name.startswith(name + ".")
            or path.name.startswith("." + name + ".")
            for name in WORKING_NAMES
        )

    def audit(self, event, args):
        if not self.active:
            return
        paths = ()
        if event == "open":
            path, mode, flags = args
            if flags & (
                os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND
            ):
                paths = ((path, None),)
        elif event == "os.rename":
            paths = ((args[0], args[2]), (args[1], args[3]))
        elif event in ("os.remove", "os.rmdir"):
            paths = ((args[0], args[1]),)
        elif event in ("os.mkdir", "os.chmod"):
            paths = ((args[0], args[2]),)
        elif event == "os.utime":
            paths = ((args[0], args[3]),)
        elif event == "os.truncate":
            paths = ((args[0], None),)
        for path, dir_fd in paths:
            if self.protected(path, dir_fd):
                message = f"Test attempted {event} on working data: {os.fsdecode(path)}; use a temporary path"
                self.violations.append(message)
                raise AssertionError(message)

    def verify(self):
        case = unittest.TestCase()
        case.assertFalse(self.violations, "\n".join(self.violations))
        case.assertEqual(
            self.before, self.snapshot(), "Tests changed working data (size/mtime)"
        )


class FileIsolation:
    """Keep the same guard active from discovery through the last test cleanup."""

    def __init__(self):
        self.guard = WorkingFilesGuard()
        self.stack = ExitStack()
        directory = self.stack.enter_context(
            tempfile.TemporaryDirectory(prefix="poker-tests-")
        )
        root = Path(directory)
        (root / "debug").mkdir()
        self.stack.enter_context(
            mock.patch.object(logging, "LOG", str(root / "bot.log"))
        )
        self.stack.enter_context(
            mock.patch.object(logging, "GAME_LOG", str(root / "game.log"))
        )
        # keep_debug may read an existing screenshot, but its destination is disposable.
        self.stack.enter_context(mock.patch.object(storage, "HERE", str(root)))
        sys.addaudithook(self.guard.audit)
        self.guard.active = True

    def close(self):
        try:
            self.stack.close()
        finally:
            self.guard.active = False


def begin_isolation():
    global _session
    if _session is None:
        _session = FileIsolation()
        atexit.register(_session.close)
    return _session


class IsolatedSuite(unittest.TestSuite):
    """One temporary log and a final guard check around the whole nested run."""

    def run(self, result, debug=False):
        global _running, _session
        if _running:
            return super().run(result, debug)
        session = begin_isolation()
        _running = True
        try:
            return super().run(result, debug)
        finally:
            try:
                unittest.FunctionTestCase(
                    session.guard.verify,
                    description="Working files unchanged after discovery and the complete test run",
                ).run(result)
            finally:
                session.close()
                _session = None
                _running = False


def load_tests(loader, tests, pattern):
    """Unittest calls this for the first discovery module and explicit module runs."""
    begin_isolation()
    loader.suiteClass = IsolatedSuite
    return IsolatedSuite(tests)
