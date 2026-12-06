"""Persist observations and diagnostics using project paths."""

import csv
import datetime
import json
import os
import re
import shutil
import tempfile
from copy import deepcopy
from typing import Optional, Sequence

from pokerbot.adapters.vision import cards
from pokerbot.poker import players
from pokerbot.settings import (
    FIRST_NOTE_NUMBER,
    HERE,
    KEEP_SHOTS,
    NOTE_PREFIX,
    NOTES_PATH,
    PHONE_SETTING_KEYS,
    PHONE_SETTINGS_PATH,
    PLAYERS_PATH,
    SHOT_PNG,
    UNKNOWN,
    table_path,
)
from pokerbot.settings import HANDS_PATH as HANDS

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


def load_players_for_backfill():
    """Explicit maintenance refuses unreadable profiles instead of treating them as empty."""
    with open(PLAYERS_PATH, encoding="utf-8") as source:
        db = json.load(source)
    if not isinstance(db, dict) or any(not isinstance(p, dict) for p in db.values()):
        raise ValueError("invalid players.json profiles")
    return db


def backfill_after_check(expected, replacements):
    """Back up original bytes, then atomically change only existing counters."""
    db = load_players_for_backfill()
    if db != expected:
        raise ValueError("players.json changed during backfill; stop the bot and retry")
    updated = deepcopy(db)
    for identity, counts in replacements.items():
        updated[identity]["after_hero_check"] = dict(counts)
    if updated == db:
        return False
    shutil.copyfile(PLAYERS_PATH, str(PLAYERS_PATH) + ".bak")
    atomic_json_dump(PLAYERS_PATH, updated)
    return True


def reserve_player_note(profiles, labels=()):
    """Reserve a never-reused neutral identity for the single phone controller.

    The counter belongs to one prefix; a file without one is the botNNN counter (bot001 was set by
    hand during the UI calibration). On 2026-12-06 the user ended botNNN: devNNN starts anew at
    dev001 and existing botNNN notes stay as they are. The first number from the counter that no
    known or visible devNNN note holds is taken, comparing notes as profiles do (players.label_key:
    'dev 007' and 'dev00/' hold 7). A corrupt counter or an unknown prefix stops allocation,
    rather than quietly reusing an existing identity.
    """
    try:
        with open(NOTES_PATH) as source:
            state = json.load(source)
    except FileNotFoundError:
        state = {"schema": 1, "prefix": NOTE_PREFIX, "next_number": FIRST_NOTE_NUMBER}
    if (
        not isinstance(state, dict)
        or type(state.get("schema")) is not int
        or state["schema"] != 1
        or type(state.get("next_number")) is not int
        or state["next_number"] < FIRST_NOTE_NUMBER
        or state.get("prefix", NOTE_PREFIX) != NOTE_PREFIX
    ):
        raise ValueError("invalid player note counter; refusing to reuse identities")
    number = state["next_number"] if "prefix" in state else FIRST_NOTE_NUMBER
    held = _held_note_numbers([*profiles, *labels])
    while number in held:
        number += 1
    atomic_json_dump(
        NOTES_PATH, {"schema": 1, "prefix": NOTE_PREFIX, "next_number": number + 1}
    )
    return f"{NOTE_PREFIX}{number:03d}"


def _held_note_numbers(labels):
    numbered = re.compile(rf"(?:label:)?{NOTE_PREFIX}([0-9]+)")
    keys = (players.label_key(label) for label in labels if isinstance(label, str))
    return {int(m[1]) for m in map(numbered.fullmatch, keys) if m}


def append_hand(row, seats=5):
    path = table_path(HANDS, seats)
    new = not os.path.exists(path)
    with open(path, "a", newline="") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        if new:
            w.writeheader()
        w.writerow(row)


def load_hands(seats=5):
    try:
        with open(table_path(HANDS, seats), newline="") as f:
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
    """Copy the last encoded frame for diagnosis; a file error is never a reason to fail a decision.

    14.11: with debug/ emptied by hand no frame existed and the UNSURE path raised; files
    removed while the bot runs could break the rotation the same way."""
    folder = os.path.join(HERE, "debug")
    dst = os.path.join(folder, f"{datetime.datetime.now():%H%M%S}-{tag}.png")
    try:
        shutil.copy(SHOT_PNG, dst)
    except OSError as exc:
        return f"unavailable ({exc})"
    try:
        shots = sorted(
            (f for f in os.listdir(folder) if f.endswith(f"-{tag}.png")),
            key=lambda f: os.path.getmtime(os.path.join(folder, f)),
        )
        for old in shots[:-KEEP_SHOTS]:
            os.remove(os.path.join(folder, old))
    except OSError:
        pass
    return dst


def load_phone_settings():
    """Reject corrupt recovery data instead of overwriting the user's originals."""
    try:
        with open(PHONE_SETTINGS_PATH, encoding="utf-8") as source:
            data = json.load(source)
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as exc:
        raise ValueError(
            "Повреждён файл ожидающего возврата настроек телефона"
        ) from exc
    if (
        not isinstance(data, dict)
        or type(data.get("schema")) is not int
        or data.get("schema") != 1
        or not isinstance(data.get("values"), list)
        or len(data["values"]) != 3
    ):
        raise ValueError("Повреждён файл ожидающего возврата настроек телефона")
    result = []
    for record, (ns, key) in zip(data["values"], PHONE_SETTING_KEYS):
        if (
            not isinstance(record, dict)
            or record.get("ns") != ns
            or record.get("key") != key
            or "value" not in record
            or not (
                record["value"] is None
                or isinstance(record["value"], str)
                and record["value"].strip()
            )
        ):
            raise ValueError("Повреждён файл ожидающего возврата настроек телефона")
        result.append((ns, key, record["value"]))
    return result


def save_phone_settings(values):
    atomic_json_dump(
        PHONE_SETTINGS_PATH,
        {
            "schema": 1,
            "values": [
                dict(ns=ns, key=key, value=None if value == "null" else value)
                for ns, key, value in values
            ],
        },
    )


def clear_phone_settings():
    os.unlink(PHONE_SETTINGS_PATH)
