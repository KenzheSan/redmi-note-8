"""Exercise JSON persistence using isolated files and injected I/O failures."""

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from typing import TextIO
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from pokerbot import settings
from pokerbot.adapters import storage
from pokerbot.adapters.vision import cards as card_vision
from pokerbot.cli import label


class PersistenceFiles(unittest.TestCase):
    """Keep every file operation inside a disposable debug directory."""

    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory(
            prefix="storage-tests-", dir=os.path.join(settings.HERE, "debug")
        )
        self.addCleanup(self.temporary.cleanup)
        self.directory = Path(self.temporary.name)
        self.players_path = self.directory / "players.json"
        self.original = b'{"existing": {"hands": 4, "vpip": 2, "pfr": 1}}\n'
        self.players_path.write_bytes(self.original)
        player_path = mock.patch.object(storage, "PLAYERS_PATH", str(self.players_path))
        player_path.start()
        self.addCleanup(player_path.stop)

    def assert_players_unchanged(self) -> None:
        """Check original bytes and reject leaked temporary files."""
        self.assertEqual(self.players_path.read_bytes(), self.original)
        self.assertEqual(set(self.directory.iterdir()), {self.players_path})


class TestAtomicJsonPersistence(PersistenceFiles):
    def test_save_preserves_unicode_and_existing_json_format(self) -> None:
        data = {"игрок": {"hands": 5, "vpip": 3, "pfr": 1}}

        storage.save_players(data)

        self.assertEqual(
            self.players_path.read_text(encoding="utf-8"),
            json.dumps(data, ensure_ascii=False, indent=1),
        )
        self.assertEqual(set(self.directory.iterdir()), {self.players_path})

    def test_serialization_failure_preserves_original_and_cleans_temp(self) -> None:
        with self.assertRaises(TypeError):
            storage.save_players({"unfinished": object()})

        self.assert_players_unchanged()

    def test_write_failure_preserves_original_and_cleans_temp(self) -> None:
        def fail_write(data: object, output: TextIO, **options: object) -> None:
            """Simulate a disk write failing after partial JSON output."""
            output.write('{"partial":')
            raise OSError("disk write failed")

        with mock.patch.object(json, "dump", side_effect=fail_write):
            with self.assertRaisesRegex(OSError, "disk write failed"):
                storage.save_players({"new": 1})

        self.assert_players_unchanged()

    def test_fsync_failure_preserves_original_and_cleans_temp(self) -> None:
        with mock.patch.object(os, "fsync", side_effect=OSError("sync failed")):
            with self.assertRaisesRegex(OSError, "sync failed"):
                storage.save_players({"new": 1})

        self.assert_players_unchanged()

    def test_replace_failure_preserves_original_and_cleans_temp(self) -> None:
        with mock.patch.object(os, "replace", side_effect=OSError("replace failed")):
            with self.assertRaisesRegex(OSError, "replace failed"):
                storage.save_players({"new": 1})

        self.assert_players_unchanged()

    def test_failed_first_save_does_not_create_blank_target(self) -> None:
        self.players_path.unlink()

        with self.assertRaises(TypeError):
            storage.save_players({"unfinished": object()})

        self.assertFalse(self.players_path.exists())
        self.assertEqual(list(self.directory.iterdir()), [])

    def test_flush_and_fsync_precede_replace_of_closed_temp_in_same_directory(
        self,
    ) -> None:
        data = {"new": 2}
        expected = json.dumps(data, ensure_ascii=False, indent=1).encode("utf-8")
        synced_fds: list[int] = []
        real_fsync = os.fsync
        real_replace = os.replace

        def sync(fd: int) -> None:
            """Check that flush exposed the complete JSON before syncing."""
            temporary_files = set(self.directory.iterdir()) - {self.players_path}
            self.assertEqual(len(temporary_files), 1)
            self.assertEqual(temporary_files.pop().read_bytes(), expected)
            real_fsync(fd)
            synced_fds.append(fd)

        def replace(source: str, target: str) -> None:
            """Check that the synced temporary file was closed before replacing."""
            self.assertEqual(Path(source).parent, self.directory)
            self.assertEqual(Path(target), self.players_path)
            self.assertEqual(len(synced_fds), 1)
            with self.assertRaises(OSError):
                os.fstat(synced_fds[0])
            self.assertEqual(self.players_path.read_bytes(), self.original)
            real_replace(source, target)

        with mock.patch.object(os, "fsync", side_effect=sync) as fsync:
            with mock.patch.object(os, "replace", side_effect=replace) as replace_file:
                storage.save_players(data)

        fsync.assert_called_once()
        replace_file.assert_called_once()
        self.assertEqual(self.players_path.read_bytes(), expected)
        self.assertEqual(set(self.directory.iterdir()), {self.players_path})


class TestUnknownGlyphPersistence(PersistenceFiles):
    def test_unknown_symbols_use_atomic_replace_and_preserve_old_file_on_failure(
        self,
    ) -> None:
        path = self.directory / "unknown.json"
        path.write_bytes(b"[]\n")
        with (
            mock.patch.object(storage, "UNKNOWN", str(path)),
            mock.patch.object(os, "replace", side_effect=OSError("replace failed")),
        ):
            with self.assertRaisesRegex(OSError, "replace failed"):
                storage.save_unknown([{"grid": [1], "aspect": 1.0}])
        self.assertEqual(path.read_bytes(), b"[]\n")
        self.assertEqual(set(self.directory.iterdir()), {self.players_path, path})

    def test_first_collection_creates_missing_debug_parent_and_saves_symbols(
        self,
    ) -> None:
        path = self.directory / "new-debug" / "unknown.json"
        with mock.patch.object(storage, "UNKNOWN", str(path)):
            self.assertEqual(storage.save_unknown([{"grid": [1], "aspect": 1.0}]), 1)
        self.assertEqual(json.loads(path.read_text()), [{"grid": [1], "aspect": 1.0}])


class TestAtomicLabelPersistence(PersistenceFiles):
    def setUp(self) -> None:
        super().setUp()
        self.templates_path = self.directory / "templates.json"
        self.unknown_path = self.directory / "unknown.json"
        self.cache = [{"rank": "K", "grid": [1], "aspect": 1.0}]
        self.items = [
            {"grid": [2], "aspect": 0.8},
            {"grid": [3], "aspect": 0.9},
        ]
        self.templates_original = b'[{"rank":"K","grid":[1],"aspect":1.0}]\n'
        self.unknown_original = json.dumps(self.items).encode("utf-8")
        self.templates_path.write_bytes(self.templates_original)
        self.unknown_path.write_bytes(self.unknown_original)
        for patcher in (
            mock.patch.object(label, "UNKNOWN", str(self.unknown_path)),
            mock.patch.object(card_vision, "TEMPLATES", str(self.templates_path)),
            mock.patch.object(card_vision, "load_templates", return_value=self.cache),
            mock.patch("builtins.print"),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    def assert_label_sources_unchanged(self) -> None:
        """Check both source files and the shared template cache after failure."""
        self.assertEqual(self.templates_path.read_bytes(), self.templates_original)
        self.assertEqual(self.unknown_path.read_bytes(), self.unknown_original)
        self.assertEqual(self.cache, [{"rank": "K", "grid": [1], "aspect": 1.0}])
        self.assertEqual(
            set(self.directory.iterdir()),
            {self.players_path, self.templates_path, self.unknown_path},
        )

    def test_success_replaces_templates_then_removes_unknown_without_mutating_cache(
        self,
    ) -> None:
        label.set_labels("10,-")

        expected = self.cache + [{"rank": "T", "grid": [2], "aspect": 0.8}]
        self.assertEqual(
            json.loads(self.templates_path.read_text(encoding="utf-8")), expected
        )
        self.assertFalse(self.unknown_path.exists())
        self.assertEqual(self.cache, [{"rank": "K", "grid": [1], "aspect": 1.0}])
        self.assertEqual(
            set(self.directory.iterdir()), {self.players_path, self.templates_path}
        )

    def test_replace_failure_preserves_templates_unknown_and_cache(self) -> None:
        with mock.patch.object(os, "replace", side_effect=OSError("replace failed")):
            with self.assertRaisesRegex(OSError, "replace failed"):
                label.set_labels("A,Q")

        self.assert_label_sources_unchanged()

    def test_serialization_failure_preserves_templates_unknown_and_cache(self) -> None:
        self.items[1]["grid"] = object()
        with mock.patch.object(label, "load_unknown", return_value=self.items):
            with self.assertRaises(TypeError):
                label.set_labels("A,Q")

        self.assert_label_sources_unchanged()

    def test_invalid_later_label_leaves_all_sources_unchanged(self) -> None:
        with self.assertRaises(SystemExit):
            label.set_labels("A,KA")

        self.assert_label_sources_unchanged()

    def test_label_count_mismatch_leaves_all_sources_unchanged(self) -> None:
        with self.assertRaises(SystemExit):
            label.set_labels("A")

        self.assert_label_sources_unchanged()


if __name__ == "__main__":
    unittest.main()
