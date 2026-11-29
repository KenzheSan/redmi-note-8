"""The user's Russian stream: the story of each finished hand, notices and the session total.

Printed in the bot's window and saved to game.log (`logging.say`); bot.log stays technical."""

import datetime

from pokerbot.adapters import logging as logger
from pokerbot.poker import hand_story

# A story bug must not stop the game; these are what bad journal data can raise.
STORY_ERRORS = (KeyError, TypeError, ValueError, AttributeError, IndexError)
DRY_RUN_RESULT = "  итог: пробный запуск, без нажатий и результата"


def _say(session, lines):
    if not logger.say(lines, to_file=not session.game_log_off):
        session.game_log_off = True
        logger.safe_log("game.log disabled: cannot append; the window still shows it")


def notice(session, text):
    """One timed Russian line for the user, e.g. a warning before a stop."""
    _say(session, [f"{datetime.datetime.now():%H:%M} {text}"])


def _story(session, result):
    """Story lines of the finished hand in memory, or [] when there is none or it is broken."""
    events = getattr(session.finished_history, "events", None)
    if not isinstance(events, list):
        return []
    try:
        start = next((e for e in events if e.get("type") == "hand_start"), None)
        if start is None:
            return []
        if result is not None and "".join(start.get("hole") or ()) != result.get(
            "hole"
        ):
            return []
        return hand_story.hand_lines(events, (), result=result)
    except STORY_ERRORS as exc:
        logger.safe_log(f"game.log: story skipped ({type(exc).__name__}: {exc})")
        return []


def hand_finished(session, row):
    """Show the hand whose hands.csv `row` was just written; only when its cards match the row."""
    try:
        session.game_bb += float(row.get("delta_bb") or 0)
        session.game_hands += 1
    except (TypeError, ValueError):
        pass  # the total skips an unreadable row; hands.csv keeps it
    lines = _story(session, row)
    if lines:
        _say(session, lines)


def dry_run_hand(session):
    """Dry-run writes no hands.csv: show the finished hand without a result."""
    lines = _story(session, None)
    if lines:
        _say(session, lines[:-1] + [DRY_RUN_RESULT])


def session_end(session, exit_code):
    """The last line of a run: stopped, with or without an error, and the session total."""
    text = "■ Бот остановлен"
    if exit_code:
        text += " с ошибкой, подробности в bot.log"
    text += f" · раздач {session.game_hands}"
    if session.game_hands:
        text += f" · итог {hand_story.signed_bb(round(session.game_bb, 1))}"
    notice(session, text)
