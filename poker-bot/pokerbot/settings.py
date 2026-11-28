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
HANDS_PATH = os.path.join(HERE, "hands.csv")
# Short Russian story of each hand for the user; bot.log keeps the machine-parsed lines.
GAME_LOG_PATH = os.path.join(HERE, "game.log")
HISTORY_PATH = os.path.join(HERE, "history.jsonl")
HISTORY_DRY_PATH = os.path.join(HERE, "debug", "history-dry-run.jsonl")
IO_TIMEOUT = 5.0
HISTORY_INTERVAL = 0.8
KEEP_SHOTS = 20
SCREEN_LOST_AFTER = 30.0
SCREEN_LOST_REPEAT = 600.0
# Capture failing this long without one good frame stops the bot (user request 2026-11-28: the
# phone disconnected at 15:24 and the bot retried for 4.5 hours).
# The bot window warns once per outage after this long without a good capture.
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
