"""Decision logging and cleanup-safe fallback output.

bot.log keeps the technical English lines that the code, tests and audits parse. The bot's window
and game.log get one Russian stream for the user: hand stories, start/stop and warnings."""

import datetime
import sys

from pokerbot.poker import notices
from pokerbot.settings import GAME_LOG_PATH as GAME_LOG
from pokerbot.settings import LOG


def log(msg):
    now = datetime.datetime.now()
    with open(LOG, "a") as f:
        f.write(f"{now:%H:%M:%S} {msg}\n")
    text = notices.russian(msg)
    if text:
        say([f"{now:%H:%M} {text}"])


def say(lines, to_file=True):
    """Show lines in the bot's window and append them to game.log.

    Returns False only when game.log could not be written; the window still got the lines."""
    text = "".join(line + "\n" for line in lines)
    try:
        print(text, end="", flush=True)
    except Exception:
        # A broken window must not stop the game or its cleanup (as in safe_log); the file
        # below still gets the lines.
        pass
    if not to_file:
        return True
    try:
        with open(GAME_LOG, "a", encoding="utf-8") as f:
            f.write(text)
    except OSError:
        return False
    return True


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
