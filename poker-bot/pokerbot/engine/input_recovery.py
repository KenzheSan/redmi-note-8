"""Block further input while a timed-out action may still be delivered."""

import time

from pokerbot.adapters import logging as logger
from pokerbot.adapters.vision import table
from pokerbot.engine import actions, events, player_notes

INPUT_TIMEOUT_LIMIT = 2
INPUT_TIMEOUT_WINDOW = 600.0
INPUT_TIMEOUT_SETTLE = 3.0
INPUT_BLOCK_MAX = 60.0


def recover_input_timeout(session, exc, board=None):
    """Keep running after one timed-out input; re-raise when the bot must stop.

    A note tap is not a game action: 18.11 four note timeouts in 20 min stopped the bot. It
    ends the note attempt and auto notes for the session; the same settle and limit apply."""
    if exc.action is None:
        raise exc
    note = exc.action.startswith("note_")
    now = time.monotonic()
    recent = [t for t in session.input_timeouts if now - t < INPUT_TIMEOUT_WINDOW]
    session.input_timeouts = recent + [now]
    if len(session.input_timeouts) >= INPUT_TIMEOUT_LIMIT:
        raise actions.InputUncertain(
            f"{exc}; {len(session.input_timeouts)} input timeouts within "
            f"{INPUT_TIMEOUT_WINDOW:.0f}s, stopping"
        ) from exc
    session.input_block = {
        "since": now,
        "action": exc.action,
        "hand": session.hand.history_id,
        "board": None if board is None else len(board),
        "note": note,
    }
    if note:
        player_notes.recover_timeout(session)
        events.emit_history(
            session, "decision_wait", reason="input_timeout", action=exc.action
        )
        logger.safe_log(
            f"{exc}; no retry, auto notes off for this session, play continues"
        )
        return
    if exc.action == "open_raise_panel":
        session.hand.raise_panel_pending = True
    events.emit_history(
        session, "decision_wait", reason="input_timeout", action=exc.action
    )
    logger.safe_log(f"{exc}; no retry, game input waits until our turn passes")


def input_settling(session):
    """A late delivery may still land: no input of any kind, panel cancels included."""
    block = session.input_block
    return (
        block is not None and time.monotonic() - block["since"] < INPUT_TIMEOUT_SETTLE
    )


def input_blocked(session, info, board):
    """True while a timed-out input may still be pending on our current turn.

    Only positive evidence clears it: a new hand, a new street or the pre-action bar.
    Unread buttons (None) are no proof that the turn passed."""
    block = session.input_block
    if block is None:
        return False
    if input_settling(session):
        return True
    if block.get("note"):
        session.input_block = None
        events.emit_history(
            session,
            "decision_wait",
            reason="input_timeout_cleared",
            action=block["action"],
        )
        logger.safe_log(f"{block['action']} timeout cleared: note input settled")
        return False
    passed = (
        session.hand.history_id != block["hand"]
        or (block["board"] is not None and len(board) != block["board"])
        or table.button_state(info) == "pre"
    )
    if passed:
        session.input_block = None
        events.emit_history(
            session,
            "decision_wait",
            reason="input_timeout_cleared",
            action=block["action"],
        )
        logger.safe_log(f"{block['action']} timeout cleared: our turn passed")
        return False
    if time.monotonic() - block["since"] > INPUT_BLOCK_MAX:
        raise actions.InputUncertain(
            f"{block['action']} timed out and the same turn is still current after "
            f"{INPUT_BLOCK_MAX:.0f}s; stopping"
        )
    return True
