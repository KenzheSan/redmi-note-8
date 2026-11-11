"""Persistent phone originals survive disconnection; every process is mocked."""

import json
import unittest
from pathlib import Path
from unittest import mock

from pokerbot import main
from pokerbot.adapters import storage
from tests import test_io_safety as scenes


class TestPhoneSettings(unittest.TestCase):
    def setUp(self):
        self.h = scenes.TestIOSafety()
        self.h.setUp()
        self.addCleanup(self.h.doCleanups)
        self.path = Path(storage.PHONE_SETTINGS_PATH)

    def test_saved_before_first_write_and_removed_after_restore(self):
        def run(cmd, **kwargs):
            if cmd[3:4] == ["put"]:
                self.assertTrue(self.path.exists())
            return self.h.fake_run(cmd, **kwargs)

        self.h.run.side_effect = run
        self.assertEqual(main.main(), 0)
        self.assertFalse(self.path.exists())

    def test_failed_restore_survives_restart_without_reading_corrupt_originals(self):
        def run(cmd, **kwargs):
            r = self.h.fake_run(cmd, **kwargs)
            if cmd[-2:] == ["accelerometer_rotation", "1"]:
                r.returncode = 1
            return r

        self.h.run.side_effect = run
        self.assertEqual(main.main(), 1)
        saved = self.path.read_bytes()
        self.h.commands.clear()
        self.h.originals = dict.fromkeys(self.h.originals, "2")
        self.h.run.side_effect = self.h.fake_run
        self.assertEqual(main.main(), 0)
        self.assertFalse(any(cmd[3:4] == ["get"] for cmd in self.h.commands))
        self.assertIn(
            [
                "adb",
                "shell",
                "settings",
                "put",
                "system",
                "accelerometer_rotation",
                "1",
            ],
            self.h.commands,
        )
        self.assertFalse(self.path.exists())
        self.assertIn(b'"value": "1"', saved)

    def test_null_is_saved_and_deleted(self):
        self.h.originals = dict.fromkeys(self.h.originals, "null")

        def run(cmd, **kwargs):
            if cmd[3:4] == ["put"]:
                self.assertTrue(
                    all(
                        r["value"] is None
                        for r in json.loads(self.path.read_text())["values"]
                    )
                )
            return self.h.fake_run(cmd, **kwargs)

        self.h.run.side_effect = run
        self.assertEqual(main.main(), 0)
        self.assertEqual(sum(cmd[3:4] == ["delete"] for cmd in self.h.commands), 3)

    def test_disconnected(self):
        self.h.run.side_effect = None
        self.h.run.return_value.returncode = 1
        with self.assertRaisesRegex(IOError, "телефон не подключён"):
            main.main()
        self.assertFalse(self.path.exists())
        self.h.run.assert_called_once()

    def test_corrupt_file_is_preserved(self):
        self.path.write_text("{bad")
        with self.assertRaisesRegex(ValueError, "Повреждён файл"):
            main.main()
        self.assertEqual(self.path.read_text(), "{bad")
        self.assertEqual(self.h.mutations(), [])

    def test_failed_save_never_mutates(self):
        with mock.patch.object(
            storage, "atomic_json_dump", side_effect=OSError("full")
        ):
            with self.assertRaises(OSError):
                main.main()
        self.assertEqual(self.h.mutations(), [])
