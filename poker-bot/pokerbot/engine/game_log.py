"""Write the short Russian story of each finished hand to game.log for the user."""

from pokerbot.adapters import logging as logger
from pokerbot.adapters import storage
from pokerbot.poker import hand_story

# A story bug must not stop the game; these are what bad journal data can raise.
STORY_ERRORS = (KeyError, TypeError, ValueError, AttributeError, IndexError)


def hand_finished(session, row):
    """Append the story of the hand whose hands.csv `row` was just written.

    The hand is the finished journal hand in memory, and only when its cards match the row."""
    if session.game_log_off:
        return
    events = getattr(session.finished_history, "events", None)
    if not isinstance(events, list):
        return
    try:
        start = next((e for e in events if e.get("type") == "hand_start"), None)
        if start is None or "".join(start.get("hole") or ()) != row.get("hole"):
            return
        lines = hand_story.hand_lines(events, (), result=row)
    except STORY_ERRORS as exc:
        logger.safe_log(f"game.log: story skipped ({type(exc).__name__}: {exc})")
        return
    if not lines:
        return
    try:
        storage.append_story(lines)
    except OSError as exc:
        session.game_log_off = True
        logger.safe_log(f"game.log disabled: {exc}")
