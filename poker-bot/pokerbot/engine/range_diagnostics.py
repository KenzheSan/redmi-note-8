"""Bookmark decision inputs before input, then save them for explicit offline replay."""

from pokerbot.engine import decision_context, events
from pokerbot.poker import (
    hand_eval,
    opponent_ranges,
    players,
    range_replay,
)


def _hand(session):
    journal = session.history
    if (
        journal is None
        or journal.hand is None
        or journal.disabled
        or journal.key != session.hand.history_id
    ):
        return None
    return journal.hand


def _reference(session, hand, profiles, seat_order):
    opponents = sorted(
        n
        for n, rec in hand.previous["seats"].items()
        if n != "ME"
        and (rec.get("cards") is True or n in hand.pot_ledger.all_in)
        and n not in hand.folded | hand.pot_ledger.folded
    )
    start = next((e for e in hand.events if e["type"] == "hand_start"), {})
    return {
        "opponents": opponents,
        "profiles": {
            n: profiles.get(n)
            or players.kind(session.players, hand.profile_ids.get(n))
            or "unknown"
            for n in opponents
        },
        "positions": decision_context.range_positions(session, hand, seat_order),
        "table_size": start.get("table_size") or (9 if len(seat_order) == 9 else 5),
        "analysis_known": False,
        "analysis_required": False,
    }


def prepare(session, hole, board, profiles, seat_order):
    """Copy small input fields only; the analysis model remains owned and read-only by the hand."""
    hand = _hand(session)
    if (
        hand is None
        or not hand_eval.valid_cards(hole, board)
        or hole != hand.hole
        or board != hand.pot_ledger.board
        or hand.previous is None
        or any(e["type"] in ("showdown", "hand_end") for e in hand.events)
    ):
        return None
    actual = hand.decision_ranges
    if actual is not None and (actual["hole"] != hole or actual["board"] != board):
        return None
    source = (
        actual
        if actual is not None
        else _reference(session, hand, profiles, seat_order)
    )
    if not source["opponents"]:
        return None
    context = {
        "hand_id": hand.hand_id,
        "through_seq": hand.events[-1]["seq"],
        "hole": list(hole),
        "board": list(board),
        "opponents": list(source["opponents"]),
        "profiles": dict(source["profiles"]),
        "positions": dict(source["positions"]),
        "table_size": source["table_size"],
        "baseline_source": "equity_analysis" if actual is not None else "reference",
        "analysis_known": source["analysis_known"],
        "analysis_required": source["analysis_required"],
    }
    evidence_seq = next(
        e["seq"]
        for e in reversed(hand.events)
        if e["type"] in ("hand_start", "street", "action", "gap")
    )
    key = (
        tuple(hole),
        tuple(board),
        tuple(context["opponents"]),
        tuple(sorted(context["profiles"].items())),
        tuple(sorted(context["positions"].items())),
        context["table_size"],
        context["baseline_source"],
        context["analysis_known"],
        context["analysis_required"],
        source.get("version", opponent_ranges.VERSION),
        evidence_seq,
    )
    if key == hand.range_request_key:
        return None
    return {
        "context": context,
        "baseline": actual["model"] if actual is not None else None,
        "key": key,
    }


def record(session, prepared):
    """Serialize after input and cooldown; never rebuild either range in the game loop."""
    hand = _hand(session)
    if (
        prepared is None
        or hand is None
        or prepared["context"]["hand_id"] != hand.hand_id
        or prepared["key"] == hand.range_request_key
        or any(e["type"] in ("showdown", "hand_end") for e in hand.events)
    ):
        return False
    hand.range_request_key = prepared["key"]
    try:
        request = range_replay.make_request(prepared["context"], prepared["baseline"])
    except ValueError as exc:
        events.emit_history(
            session, "range_request_skipped", diagnostic_only=True, reason=str(exc)
        )
        return False
    events.emit_history(session, "range_request", diagnostic_only=True, **request)
    return True
