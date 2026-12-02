"""Backfill only isolated profile files, never real players.json."""

import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from copy import deepcopy
from pathlib import Path
from unittest import mock

from pokerbot.adapters import journal, storage
from pokerbot.cli import stats
from pokerbot.poker import opponent_actions
from tests.test_check_trap_stab import checked_hand, same_frame_responses


class TestAfterCheckBackfill(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "players.json"
        self.history = Path(self.tmp.name) / "history.jsonl"
        self.db = {
            "label:oleg": {"hands": 20, "other": {"x": [1, "текст"]}},
            "label:missing": {"hands": 1},
        }
        self.original = json.dumps(self.db, ensure_ascii=False).encode()
        self.path.write_bytes(self.original)
        self.events = checked_hand()
        for e in self.events:
            e.update(schema=1, hand_id="s:1")
        self.history.write_text("".join(json.dumps(e) + "\n" for e in self.events))
        patch = mock.patch.object(storage, "PLAYERS_PATH", str(self.path))
        patch.start()
        self.addCleanup(patch.stop)

    def run_command(self, write=False):
        output = io.StringIO()
        load = journal.load
        argv = ["stats.py", "--backfill-after-check"] + (["--write"] if write else [])

        def five_seat_journal(path):
            self.assertIn(
                path, (journal.PATH, journal.PATH[: -len(".jsonl")] + "-9.jsonl")
            )
            return load(str(self.history)) if path == journal.PATH else []

        with (
            mock.patch("sys.argv", argv),
            mock.patch.object(stats.journal, "load", side_effect=five_seat_journal),
            redirect_stdout(output),
            redirect_stderr(output),
        ):
            stats.main()
        return output.getvalue()

    def test_preview_does_not_write_and_uses_existing_collector(self):
        result = self.run_command()
        self.assertIn("oleg", result)
        self.assertEqual(self.path.read_bytes(), self.original)
        self.assertFalse(Path(str(self.path) + ".bak").exists())
        self.assertEqual(
            opponent_actions.collect_after_check(self.events),
            {"label:oleg": {"bet": 1, "check": 0}},
        )

    def test_write_replaces_only_counts_backs_up_and_is_idempotent(self):
        self.run_command(True)
        saved = json.loads(self.path.read_bytes())
        self.assertEqual(Path(str(self.path) + ".bak").read_bytes(), self.original)
        self.assertEqual(
            saved["label:oleg"]["after_hero_check"], {"bet": 1, "check": 0}
        )
        expected = deepcopy(self.db)
        expected["label:oleg"]["after_hero_check"] = {"bet": 1, "check": 0}
        expected["label:missing"]["after_hero_check"] = {"bet": 0, "check": 0}
        self.assertEqual(saved, expected)
        first = self.path.read_bytes()
        self.run_command(True)
        self.assertEqual(self.path.read_bytes(), first)
        self.assertEqual(Path(str(self.path) + ".bak").read_bytes(), self.original)

    def test_backfill_keeps_same_frame_check_and_sequenced_bet(self):
        events = []
        hands = [
            same_frame_responses(),
            same_frame_responses(wagers=True),
            same_frame_responses(wagers=True, actor="TR", wager_seats=("BL", "TL")),
        ]
        for i, hand in enumerate(hands):
            for event in hand.events:
                event["hand_id"] = f"s:{i}"
            events.extend(hand.events)
        self.history.write_text("".join(json.dumps(e) + "\n" for e in events))
        self.path.write_text(json.dumps({"label:bl": {}, "label:tr": {}}))
        self.run_command(True)
        saved = json.loads(self.path.read_bytes())
        self.assertEqual(saved["label:bl"]["after_hero_check"], {"bet": 1, "check": 1})
        self.assertEqual(saved["label:tr"]["after_hero_check"], {"bet": 1, "check": 0})

    def test_missing_profiles_not_created_and_nonzero_unproven_counts_preserved(self):
        self.db = {
            "label:someone": {"hands": 1},
            "label:oleg": {"after_hero_check": {"bet": 3, "check": 1}},
        }
        self.path.write_text(json.dumps(self.db))
        output = self.run_command(True)
        saved = json.loads(self.path.read_bytes())
        self.assertEqual(saved["label:oleg"], self.db["label:oleg"])
        self.assertIn("пропущен", output.lower())
        self.db.pop("label:oleg")
        self.path.write_text(json.dumps(self.db))
        output = self.run_command(True)
        self.assertNotIn("label:oleg", json.loads(self.path.read_bytes()))
        self.assertIn("нет в players.json", output.lower())

    def test_invalid_profiles_backup_failure_and_changed_snapshot_do_not_write(self):
        with mock.patch.object(
            storage.shutil, "copyfile", side_effect=OSError("backup failed")
        ):
            with self.assertRaises(SystemExit):
                self.run_command(True)
        self.assertEqual(self.path.read_bytes(), self.original)
        with self.assertRaises(ValueError):
            storage.backfill_after_check({}, {"label:oleg": {"bet": 1, "check": 0}})
        self.assertEqual(self.path.read_bytes(), self.original)
        self.path.write_bytes(b"broken json")
        with self.assertRaises(SystemExit):
            self.run_command(True)
        self.assertEqual(self.path.read_bytes(), b"broken json")
