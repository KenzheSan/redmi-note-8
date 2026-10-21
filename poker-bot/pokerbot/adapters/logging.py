"""Decision logging and cleanup-safe fallback output."""

import datetime
import sys

from pokerbot.settings import LOG


def log(msg):
    line = f"{datetime.datetime.now():%H:%M:%S} {msg}"
    print(line, flush=True)
    with open(LOG, "a") as f:
        f.write(line + "\n")


def safe_log(message: str) -> None:
    """A failing log destination must not interrupt the remaining cleanup."""
    try:
        log(message)
    except Exception as exc:
        try:
            print(f"{message} (logging failed: {exc})", file=sys.stderr, flush=True)
        except Exception:
            # Both output destinations failed; cleanup still has to continue.
            return
