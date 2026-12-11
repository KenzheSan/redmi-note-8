"""Append passive hand observations to a JSONL journal and read complete records."""

import gzip
import json
import os
import re
import uuid
import zlib

from pokerbot.poker.history import HandHistory
from pokerbot.settings import HISTORY_DRY_PATH, HISTORY_PATH

PATH = HISTORY_PATH
DRY_PATH = HISTORY_DRY_PATH
HAND_ID_FIELD = re.compile(rb'"hand_id"\s*:\s*("(?:[^"\\]|\\.)*")')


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


def _record(line):
    try:
        row = json.loads(line)
    except (ValueError, UnicodeDecodeError):
        return None
    if (
        isinstance(row, dict)
        and row.get("schema") == 1
        and row.get("hand_id")
        and row.get("type")
    ):
        return row
    return None


def load(path=PATH):
    """Read complete records; retain later sessions even after an interrupted JSONL line.

    A gzip archive (archive/history-*.jsonl.gz) reads the same way."""
    rows = []
    opener = gzip.open if str(path).endswith(".gz") else open
    try:
        with opener(path, "rb") as f:
            for line in f:
                row = _record(line)
                if row is not None:
                    rows.append(row)
    except (OSError, EOFError, zlib.error):
        pass
    return rows


def records(path, types, problems=None, *, hand_ids=None):
    """Stream the complete records of the given types, without keeping the rest in memory.

    Only lines that name one of the types are parsed (snapshots are most of the journal). A cut or
    corrupt file ends the stream where the damage starts and its path goes to `problems`.
    When hand IDs are supplied, skip other hands before decoding the row."""
    wanted = set(types)
    names = [name.encode() for name in types]
    if hand_ids is not None and not hand_ids:
        return
    encoded_ids = (
        {json.dumps(hand, ensure_ascii=False).encode() for hand in hand_ids}
        if hand_ids is not None
        else None
    )
    opener = gzip.open if str(path).endswith(".gz") else open
    try:
        with opener(path, "rb") as f:
            for line in f:
                if encoded_ids is not None and not any(
                    match.group(1) in encoded_ids
                    for match in HAND_ID_FIELD.finditer(line)
                ):
                    continue
                if not any(name in line for name in names):
                    continue
                row = _record(line)
                if (
                    row is not None
                    and row["type"] in wanted
                    and (hand_ids is None or row["hand_id"] in hand_ids)
                ):
                    yield row
    except FileNotFoundError:
        return
    except (OSError, EOFError, zlib.error):
        if problems is not None:
            problems.append(path)


def archive_paths():
    """The rotated gzip 5-max journals next to the live one, oldest first; 9-max archives
    (history-9-*) belong to their own table and never join them."""
    folder = os.path.join(os.path.dirname(os.path.abspath(PATH)), "archive")
    try:
        names = sorted(os.listdir(folder))
    except OSError:
        return []
    return [
        os.path.join(folder, name)
        for name in names
        if name.startswith("history-")
        and not name.startswith("history-9-")
        and name.endswith(".jsonl.gz")
    ]


def read_from(path, offset):
    """Records of the complete lines after `offset` and the offset after the last of them.

    A line the bot is still writing (no newline yet) is left for the next read."""
    rows = []
    try:
        with open(path, "rb") as f:
            f.seek(offset)
            for line in f:
                if not line.endswith(b"\n"):
                    break
                offset += len(line)
                row = _record(line)
                if row is not None:
                    rows.append(row)
    except OSError:
        pass
    return rows, offset
