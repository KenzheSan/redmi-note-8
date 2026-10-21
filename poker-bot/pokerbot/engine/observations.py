"""Read each frame once and feed raw observations to hand history."""

import time

from pokerbot.adapters.vision import image, table
from pokerbot.engine import events
from pokerbot.poker import strategy
from pokerbot.settings import HISTORY_INTERVAL


def read_frame_table(s):
    """Share full-screen OCR between history and decisions, only within this exact frame."""
    cached = getattr(s, "__dict__", {}).get("_bot_table")
    if isinstance(cached, dict):
        return cached
    info = table.read_table(image.png_from(s))
    try:
        s._bot_table = info
    except (AttributeError, TypeError):
        pass
    return info


def observe_history(session, s, args, hole, board, info=None, force=False):
    """Observe raw values without strategy caches; keep watching after our cards disappear."""
    if session.history is None or not session.hand.hole or not session.hand.history_id:
        return
    now = time.monotonic()
    if (
        not force
        and session.history.key == session.hand.history_id
        and now - session.history_last_at < HISTORY_INTERVAL
    ):
        return
    info = info if info is not None else read_frame_table(s)
    seats = table.table_layout(s)
    hero_cards = False if not hole else True if strategy.valid_cards(hole, []) else None
    raw = table.read_history_seats(
        info["items"], seats, s, hero_cards, cache=session.vision
    )
    bb = info.get("bb") or args.bb
    dealer = table.dealer_seat(s, seats)
    at_start = (
        not board
        and bb
        and dealer in raw
        and len(raw) >= 2
        and all(
            rec["bet"] is not None and rec.get("cards") is True for rec in raw.values()
        )
        and sum(rec["bet"] for rec in raw.values()) == bb * 1.5
    )
    session.history.observe(
        session.hand.history_id,
        session.hand.hole,
        {
            "time": getattr(s, "__dict__", {}).get("_history_time", events.timestamp()),
            "board": board,
            "pot": info.get("pot"),
            "pot_step": info.get("pot_step", 1),
            "bb": bb,
            "dealer": dealer,
            "table_size": len(seats),
            "actor": table.acting_seat(s, seats),
            "seats": raw,
            "at_start": bool(at_start),
        },
    )
    session.history_last_at = time.monotonic()
