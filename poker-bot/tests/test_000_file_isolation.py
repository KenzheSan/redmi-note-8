"""Discovery must isolate test output before any engine case runs."""

import unittest
from pathlib import Path

from pokerbot import settings
from pokerbot.adapters import logging
from tests.io_isolation import load_tests as load_tests


class TestFileIsolation(unittest.TestCase):
    def test_logging_target_is_not_the_working_log(self):
        self.assertNotEqual(Path(logging.LOG).resolve(), Path(settings.LOG).resolve())

    def test_real_raise_diagnostic_goes_only_to_temporary_log(self):
        import io
        from contextlib import redirect_stdout

        from tests.io_isolation import WorkingFilesGuard

        before = WorkingFilesGuard().snapshot()
        message = "open_raise_panel input sent; requested_to=100 allin=False"
        with redirect_stdout(io.StringIO()):
            logging.log(message)
        self.assertIn(message, Path(logging.LOG).read_text())
        self.assertEqual(before, WorkingFilesGuard().snapshot())

    def test_guard_blocks_working_files_and_debug_before_writing(self):
        import os
        import sys
        import tempfile

        from tests.io_isolation import WORKING_NAMES, WorkingFilesGuard

        with tempfile.TemporaryDirectory() as directory:
            guard = WorkingFilesGuard(directory)
            sys.addaudithook(guard.audit)
            guard.active = True
            try:
                for name in (*WORKING_NAMES, "debug/new.png", ".players.json.test.tmp"):
                    with (
                        self.subTest(name=name),
                        self.assertRaisesRegex(AssertionError, "working data"),
                    ):
                        with open(Path(directory) / name, "wb"):
                            pass
                with self.assertRaisesRegex(AssertionError, "working data"):
                    os.mkdir(Path(directory) / "debug")
            finally:
                guard.active = False
            self.assertEqual(guard.before, guard.snapshot())
            self.assertTrue(guard.violations)

    def test_swallowed_safe_log_error_still_fails_guard(self):
        import io
        import sys
        import tempfile
        from contextlib import redirect_stderr, redirect_stdout
        from unittest import mock

        from tests.io_isolation import WorkingFilesGuard

        with tempfile.TemporaryDirectory() as directory:
            guard = WorkingFilesGuard(directory)
            sys.addaudithook(guard.audit)
            guard.active = True
            target = Path(directory) / "bot.log"
            try:
                with (
                    mock.patch.object(logging, "LOG", str(target)),
                    redirect_stdout(io.StringIO()),
                    redirect_stderr(io.StringIO()),
                ):
                    logging.safe_log("open_raise_panel input sent")
            finally:
                guard.active = False
            self.assertFalse(target.exists())
            with self.assertRaisesRegex(AssertionError, "working data"):
                guard.verify()

    def test_guard_detects_size_and_mtime_change(self):
        import os
        import tempfile

        from tests.io_isolation import WorkingFilesGuard

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "bot.log"
            path.write_text("original")
            guard = WorkingFilesGuard(directory)
            stat = path.stat()
            os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1000000))
            with self.assertRaisesRegex(AssertionError, "size/mtime"):
                guard.verify()
            os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns))
            path.write_text("changed size")
            with self.assertRaisesRegex(AssertionError, "size/mtime"):
                guard.verify()

    def test_discovery_rejects_unisolated_import_even_if_safe_log_swallows_it(self):
        import subprocess
        import sys
        import tempfile

        from tests.io_isolation import PROJECT, WorkingFilesGuard

        before = WorkingFilesGuard().snapshot()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            fake_project = root / "working"
            fake_project.mkdir()
            (root / "test_000_bootstrap.py").write_text(
                "import sys, types\n"
                "from pokerbot import settings\n"
                f"settings.HERE = {str(fake_project)!r}\n"
                f"settings.LOG = {str(fake_project / 'bot.log')!r}\n"
                # Explicitly skip tests/__init__.py: load_tests must suffice on its own.
                "package = types.ModuleType('tests')\n"
                f"package.__path__ = {[str(PROJECT / 'tests')]!r}\n"
                "sys.modules['tests'] = package\n"
                "from tests.io_isolation import load_tests as load_tests\n"
            )
            (root / "test_forgotten.py").write_text(
                "import unittest\n"
                "from pokerbot import settings\n"
                "from pokerbot.adapters import logging\n"
                "logging.LOG = settings.LOG\n"
                "logging.safe_log('open_raise_panel input sent')\n"
                "class Forgotten(unittest.TestCase):\n"
                "    def test_example(self): pass\n"
            )
            result = subprocess.run(
                [sys.executable, "-m", "unittest", "discover", "-s", directory],
                cwd=PROJECT,
                capture_output=True,
                text=True,
                timeout=15,
            )
            self.assertFalse((fake_project / "bot.log").exists())
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Test attempted open on working data", result.stderr)
        self.assertEqual(before, WorkingFilesGuard().snapshot())

    def test_discovery_start_directory_does_not_import_its_init(self):
        import tempfile

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "__init__.py").write_text("raise AssertionError('init imported')\n")
            (root / "test_no_init_probe.py").write_text(
                "import unittest\n"
                "class Probe(unittest.TestCase):\n"
                "    def test_example(self): pass\n"
            )
            loader = unittest.TestLoader()
            suite = loader.discover(directory)
            self.assertEqual(loader.errors, [])
            self.assertEqual(suite.countTestCases(), 1)

    def test_guard_resolves_directory_descriptors_without_false_positives(self):
        import os
        import sys
        import tempfile

        from tests.io_isolation import WorkingFilesGuard

        with tempfile.TemporaryDirectory() as directory:
            project, other = Path(directory) / "project", Path(directory) / "other"
            project.mkdir()
            other.mkdir()
            (project / "bot.log").write_text("keep")
            (other / "bot.log").write_text("remove")
            guard = WorkingFilesGuard(project)
            sys.addaudithook(guard.audit)
            guard.active = True
            project_fd = os.open(project, os.O_RDONLY)
            other_fd = os.open(other, os.O_RDONLY)
            try:
                os.remove("bot.log", dir_fd=other_fd)
                with self.assertRaisesRegex(AssertionError, "working data"):
                    os.remove("bot.log", dir_fd=project_fd)
            finally:
                os.close(project_fd)
                os.close(other_fd)
                guard.active = False
            self.assertEqual(guard.before, guard.snapshot())
