"""Existing command-line options and paths anchored to the project directory."""

import argparse
import os
from dataclasses import dataclass
from typing import Optional

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TEMPLATES = os.path.join(HERE, "templates.json")
BADGE_TEMPLATES = os.path.join(HERE, "badge_templates.json")
OCR_BIN = os.path.join(HERE, "ocr")
SHOT_PNG = os.path.join(HERE, "debug", "last.png")
LOG = os.path.join(HERE, "bot.log")
UNKNOWN = os.path.join(HERE, "debug", "unknown.json")
PLAYERS_PATH = os.path.join(HERE, "players.json")
NOTES_PATH = os.path.join(HERE, "player-notes.json")
NOTE_PREFIX = "dev"
LEGACY_NOTE_PREFIX = "bot"
FIRST_NOTE_NUMBER = 1
HANDS_PATH = os.path.join(HERE, "hands.csv")
GAME_LOG_PATH = os.path.join(HERE, "game.log")
HISTORY_PATH = os.path.join(HERE, "history.jsonl")
HISTORY_DRY_PATH = os.path.join(HERE, "debug", "history-dry-run.jsonl")
IO_TIMEOUT = 5.0
HISTORY_INTERVAL = 0.8
KEEP_SHOTS = 20
SCREEN_LOST_AFTER = 30.0
SCREEN_LOST_REPEAT = 600.0
PHONE_LOST_WARN = 30.0
PHONE_LOST_STOP = 300.0


@dataclass(frozen=True)
class Settings:
    """Options for one invocation; strategic thresholds remain in the poker modules."""

    dry_run: bool = False
    collect: bool = False
    bb: Optional[int] = None
    varied_lines: bool = True
    auto_notes: bool = True
    timings: bool = False
    river_block_bet: bool = True
    seats: int = 5


TABLE_SIZES = (5, 9)


def table_path(path: str, seats: int) -> str:
    """Data file of a table size: the 5-max files keep their names, 9-max ones get a "-9" suffix
    (hands-9.csv, history-9.jsonl), so the two games never mix in results and audits."""
    if seats == 5:
        return path
    root, ext = os.path.splitext(path)
    return f"{root}-{seats}{ext}"


def path_table_size(path: str) -> int:
    """The table size a data file belongs to by its name: "-9" before the extension (table_path)
    marks 9-max; anything else, archives included, is 5-max."""
    name = os.path.basename(path)
    if name.endswith(".gz"):
        name = name[: -len(".gz")]
    root, _ = os.path.splitext(name)
    return 9 if root.endswith("-9") else 5


def _seats_option(arg: str) -> bool:
    """--seats as argparse accepts it: the full name or any unique prefix (--s, --sea, --seat),
    alone or with "=value"; no other option starts with "--s"."""
    name = arg.split("=", 1)[0]
    return len(name) > len("--") and "--seats".startswith(name)


def launch_command(argv, seats: int) -> str:
    """The bot command for another table size: the same options with only --seats changed."""
    kept, skip = [], False
    for arg in argv:
        if skip:
            skip = False
        elif _seats_option(arg):
            skip = "=" not in arg
        else:
            kept.append(arg)
    if seats != Settings.seats:
        kept += ["--seats", str(seats)]
    return " ".join(["python3 bot.py", *kept])


def positive_int(value: str) -> int:
    """Reject an invalid fallback blind before any phone I/O."""
    try:
        number = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("must be a positive integer") from exc
    if number <= 0:
        raise argparse.ArgumentTypeError("must be a positive integer")
    return number


def parse_args():
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--collect", action="store_true")
    parser.add_argument(
        "--auto-notes", action=argparse.BooleanOptionalAction, default=True
    )
    parser.add_argument(
        "--varied-lines", action=argparse.BooleanOptionalAction, default=True
    )
    parser.add_argument("--bb", type=positive_int, default=None)
    parser.add_argument(
        "--seats",
        type=int,
        choices=TABLE_SIZES,
        default=Settings.seats,
        help="seats at the table: 5 (default) or 9",
    )
    parser.add_argument(
        "--river-block-bet",
        action=argparse.BooleanOptionalAction,
        default=Settings.river_block_bet,
        help="use the river block bet (enabled by default)",
    )
    parser.add_argument(
        "--timings",
        action=argparse.BooleanOptionalAction,
        default=False,
        help="log per-action stage timings (disabled by default)",
    )
    return Settings(**vars(parser.parse_args()))


PHONE_SETTINGS_PATH = os.path.join(HERE, "phone-settings-pending.json")
PHONE_SETTING_KEYS = (
    ("system", "accelerometer_rotation"),
    ("system", "user_rotation"),
    ("global", "stay_on_while_plugged_in"),
)
