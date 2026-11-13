"""Diagnostics only: does a sent raise show up as our bet on the table?

13.11 three slider raises (AA 18:26 to 2500, 10880 at 15:55, 1000 at 14:03) were logged as sent,
yet the street went on with only our blind in front of us. The frames were gone by the audit, so
the open panel and the frame where the bet is missing are both kept. Nothing here sends input or
changes a decision."""

from pokerbot.adapters import logging as logger
from pokerbot.adapters import storage
from pokerbot.adapters.vision import image
from pokerbot.engine import events, timings

# Our bet must show at least this share of the sent amount (label rounding stays far above it).
SEEN_SHARE = 0.8
# History frames on the same street without that bet before it counts as missing.
MISSING_FRAMES = 3


def panel_opened(session, frame) -> None:
    """Remember the open panel frame; only a sent raise turns it into a watch."""
    session.hand.raise_watch = {"panel": frame}


def start(session, result: str, requested_to: int, board) -> None:
    """Watch a raise the panel reported as sent; anything else drops the pending frame."""
    pending = session.hand.raise_watch
    session.hand.raise_watch = None
    if not isinstance(pending, dict) or not result.startswith("raised via "):
        return
    preset, _, amount = result[len("raised via ") :].partition("=")
    try:
        expected = int(amount)
    except ValueError:
        return
    session.hand.raise_watch = dict(
        pending,
        preset=preset,
        requested_to=requested_to,
        expected=expected,
        street=len(board),
        history_id=session.hand.history_id,
        frames=0,
    )


def check(session, frame, board, seats) -> None:
    """Close the watch once our bet is seen; keep both frames when it never shows."""
    watch = session.hand.raise_watch
    if not isinstance(watch, dict) or "expected" not in watch:
        return
    if watch["history_id"] != session.hand.history_id:
        session.hand.raise_watch = None
        return
    bet = (seats.get("ME") or {}).get("bet")
    if type(bet) is int and bet >= watch["expected"] * SEEN_SHARE:
        session.hand.raise_watch = None
        return
    if len(board) == watch["street"]:
        watch["frames"] += 1
        if watch["frames"] < MISSING_FRAMES:
            return
        reason = "bet_not_seen"
    else:
        reason = "street_changed"
    session.hand.raise_watch = None
    try:
        _report(session, watch, frame, bet, reason)
    except OSError:
        pass  # a diagnostic never stops the game loop


def _report(session, watch, frame, bet, reason) -> None:
    timings.call(session, "png", image.png_from, watch["panel"])
    panel_shot = storage.keep_debug("raise-not-seen-panel")
    timings.call(session, "png", image.png_from, frame)
    shot = storage.keep_debug("raise-not-seen")
    logger.safe_log(
        f"  raise not seen: via {watch['preset']}={watch['expected']} "
        f"requested_to={watch['requested_to']} our_bet={bet} reason={reason}; "
        f"shot {shot}; panel {panel_shot}"
    )
    events.emit_history(
        session,
        "raise_not_seen",
        preset=watch["preset"],
        requested_to=watch["requested_to"],
        expected=watch["expected"],
        our_bet=bet,
        reason=reason,
        shot=shot,
        panel_shot=panel_shot,
    )
