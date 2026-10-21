"""Append passive hand observations to a JSONL journal and read complete records."""

import json
import os
import uuid

from pokerbot.poker.history import HandHistory
from pokerbot.settings import HISTORY_DRY_PATH, HISTORY_PATH

PATH = HISTORY_PATH
DRY_PATH = HISTORY_DRY_PATH


class Journal:
    """Append each observation immediately. A journal write failure must not interrupt the game."""

    def __init__(self, path, dry_run=False, session_id=None, on_error=None):
        self.path, self.dry_run = path, dry_run
        self.session_id = session_id or uuid.uuid4().hex[:12]
        self.hand, self.key, self.disabled = None, None, False
        self.on_error = on_error

    def _write(self, events):
        if not events or self.disabled:
            return
        try:
            folder = os.path.dirname(os.path.abspath(self.path))
            os.makedirs(folder, exist_ok=True)
            needs_newline = False
            if os.path.exists(self.path) and os.path.getsize(self.path):
                with open(self.path, "rb") as f:
                    f.seek(-1, os.SEEK_END)
                    needs_newline = f.read(1) != b"\n"
            with open(self.path, "a", encoding="utf-8") as f:
                if needs_newline:
                    f.write("\n")
                f.write(
                    "".join(
                        json.dumps(e, ensure_ascii=False, separators=(",", ":")) + "\n"
                        for e in events
                    )
                )
        except OSError as e:
            self.disabled = True
            if self.on_error:
                self.on_error(f"history disabled: {e}")

    def observe(self, key, hole, snapshot):
        if self.hand is None or key != self.key:
            self.close("new_hand", snapshot["time"])
            self.key = key
            self.hand = HandHistory(f"{self.session_id}:{key}", hole, self.dry_run)
        self._write(self.hand.observe(snapshot))

    def event(self, kind, time, **fields):
        if self.hand is not None:
            self._write([self.hand.record(kind, time, **fields)])

    def close(self, reason, time):
        if self.hand is not None:
            self._write([self.hand.finish(reason, time)])
            self.hand = None


def load(path=PATH):
    """Read complete records; retain later sessions even after an interrupted JSONL line."""
    rows = []
    try:
        with open(path, "rb") as f:
            for line in f:
                try:
                    row = json.loads(line)
                except (ValueError, UnicodeDecodeError):
                    continue
                if (
                    isinstance(row, dict)
                    and row.get("schema") == 1
                    and row.get("hand_id")
                    and row.get("type")
                ):
                    rows.append(row)
    except OSError:
        pass
    return rows
