"""Select one range model from explicit current-hand evidence without I/O."""

from pokerbot.poker import (
    hand_eval,
    history_events,
    limits,
    opponent_ranges,
    range_lines,
)

POSITIONS = {"BTN", "SB", "BB", "UTG", "EP", "MP", "CO"}


def _history_reasons(events, board):
    reasons = []
    if any(
        type(e.get("seq")) is not int or e["seq"] != i for i, e in enumerate(events, 1)
    ):
        reasons.append("sequence_incomplete")
    if any(history_events.is_observation_gap(e) for e in events):
        reasons.append("observation_gap")
    if any(e.get("type") in ("shown_cards", "showdown", "hand_end") for e in events):
        reasons.append("revealed_or_finished")
    if sum(e.get("type") == "hand_start" for e in events) != 1:
        reasons.append("hand_boundary_unknown")
    streets = ["preflop", "flop", "turn", "river"]
    current = streets.index(opponent_ranges.STREETS[len(board)])
    last_street, last_frame, seen = 0, 0, set()
    for event in events:
        frame = event.get("frame")
        if type(frame) is not int or frame < last_frame or frame <= 0:
            reasons.append("frame_order_unknown")
            break
        last_frame = frame
        street = event.get("street")
        if street is not None:
            if (
                street not in streets
                or not last_street <= streets.index(street) <= current
            ):
                reasons.append("street_order_unknown")
                break
            last_street = streets.index(street)
        if event.get("type") in ("street", "snapshot"):
            observed = event.get("board")
            if (
                not isinstance(observed, list)
                or len(observed) not in opponent_ranges.STREETS
                or observed != board[: len(observed)]
                or street != opponent_ranges.STREETS[len(observed)]
            ):
                reasons.append("board_history_conflict")
                break
            seen.add(street)
        if event.get("type") == "action":
            action = event.get("action")
            if (
                action not in ("bet", "raise", "call", "check", "fold")
                or event.get("certainty") not in ("observed", "inferred")
                or not isinstance(event.get("seat"), str)
                or street not in streets
                or action in ("bet", "raise", "call")
                and not all(
                    limits.valid_amount(event.get(f), positive=True)
                    for f in ("to", "amount")
                )
            ):
                reasons.append("action_unconfirmed")
                break
    if not set(streets[: current + 1]) <= seen:
        reasons.append("street_missing")
    return reasons


def evaluate(hand, hole, board, opponents, positions, observed_at):
    """Keep the existing model unless sequential evidence is complete."""
    result = dict(
        version="range-selection-v1",
        selected_version=opponent_ranges.VERSION,
        reasons=[],
    )
    reasons = result["reasons"]
    if not hand_eval.valid_cards(hole, board) or len(board) not in (3, 4, 5):
        reasons.append("postflop_cards_required")
        return result
    events = getattr(hand, "events", None)
    if (
        not isinstance(events, list)
        or not events
        or any(not isinstance(e, dict) for e in events)
    ):
        reasons.append("history_missing")
        return result
    start = events[0]
    if start.get("type") != "hand_start" or start.get("hole") != list(hole):
        reasons.append("hand_start_unknown")
    if getattr(hand, "partial", True) is not False or not history_events.start_complete(
        events
    ):
        reasons.append("partial_history")
    snapshot = getattr(hand, "previous", None)
    if (
        not isinstance(snapshot, dict)
        or observed_at is None
        or snapshot.get("time") != observed_at
        or snapshot.get("board") != list(board)
        or getattr(hand, "hole", None) != list(hole)
        or snapshot.get("actor") != "ME"
    ):
        reasons.append("current_frame_unproven")
    seats = (snapshot or {}).get("seats", {})
    if (
        not opponents
        or len(set(opponents)) != len(opponents)
        or "ME" in opponents
        or any(
            n not in seats or n not in start.get("players", {})
            for n in ["ME", *opponents]
        )
        or any(positions.get(n) not in POSITIONS for n in opponents)
        or start.get("dealer") not in start.get("players", {})
    ):
        reasons.append("participants_or_positions_unknown")
    reasons.extend(_history_reasons(events, board))
    result["reasons"] = list(dict.fromkeys(reasons))
    if not reasons:
        result.update(
            selected_version=range_lines.VERSION, reasons=["complete_current_history"]
        )
    return result
