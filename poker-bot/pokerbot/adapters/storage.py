"""Persist observations and diagnostics using project paths."""

import csv
import datetime
import json
import os
import shutil
import tempfile
from typing import Optional, Sequence

from pokerbot.adapters.vision import cards
from pokerbot.settings import HANDS_PATH as HANDS
from pokerbot.settings import HERE, KEEP_SHOTS, PLAYERS_PATH, SHOT_PNG, UNKNOWN

FIELDS = ["time", "hole", "pos", "bb", "stack_start", "stack_end", "delta", "delta_bb"]


def atomic_json_dump(path: str, data: object) -> None:
    """Replace a JSON file only after its temporary contents are fully synced."""
    directory = os.path.dirname(os.path.abspath(path))
    temporary_path: Optional[str] = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=directory,
            prefix=f".{os.path.basename(path)}.",
            suffix=".tmp",
            delete=False,
        ) as output:
            temporary_path = output.name
            json.dump(data, output, ensure_ascii=False, indent=1)
            output.flush()
            os.fsync(output.fileno())
        os.replace(temporary_path, path)
        temporary_path = None
    finally:
        if temporary_path is not None:
            os.unlink(temporary_path)


def load_players():
    try:
        with open(PLAYERS_PATH) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def save_players(db: object) -> None:
    """Persist opponent statistics without exposing a partial JSON file."""
    atomic_json_dump(PLAYERS_PATH, db)


def append_hand(row):
    new = not os.path.exists(HANDS)
    with open(HANDS, "a", newline="") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        if new:
            w.writeheader()
        w.writerow(row)


def load_hands():
    try:
        with open(HANDS, newline="") as f:
            return list(csv.DictReader(f))
    except OSError:
        return []


def save_unknown(glyphs: Sequence[dict]) -> int:
    try:
        with open(UNKNOWN) as source:
            items = json.load(source)
    except (OSError, ValueError):
        items = []
    for g in glyphs:
        if all(cards.distance(g, it) > 0.12 for it in items):
            items.append(g)
    os.makedirs(os.path.dirname(UNKNOWN), exist_ok=True)
    atomic_json_dump(UNKNOWN, items)
    return len(items)


def keep_debug(tag):
    folder = os.path.join(HERE, "debug")
    dst = os.path.join(folder, f"{datetime.datetime.now():%H%M%S}-{tag}.png")
    shutil.copy(SHOT_PNG, dst)
    shots = sorted(
        (f for f in os.listdir(folder) if f.endswith(f"-{tag}.png")),
        key=lambda f: os.path.getmtime(os.path.join(folder, f)),
    )
    for old in shots[:-KEEP_SHOTS]:
        os.remove(os.path.join(folder, old))
    return dst
