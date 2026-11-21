"""Soft ranges from ordered current-hand observations; sized v3 stays diagnostic."""

from collections import Counter
from copy import deepcopy
from itertools import combinations

from pokerbot.poker import hand_codes, opponent_ranges, range_sizing, strategy
from pokerbot.poker import ranges as preflop_ranges
from pokerbot.poker.history_events import is_observation_gap, start_complete

VERSION = "sequential-actions-v2"
SIZED_VERSION = "sequential-actions-v3"
TAIL = opponent_ranges.TAIL
STREETS = opponent_ranges.STREETS
ACTIONS = {"bet", "raise", "call", "check"}
IDENTITY_GAPS = {"player_changed", "seat_joined", "seat_left"}


def _sequence(event):
    value = event.get("seq")
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if value > 0 and value % 1 == 0:
            return int(value)
    return None


def _records(events):
    """Deduplicate journal identities; legacy actions also require an equal frame."""
    seen = set()
    for event in events:
        seq = _sequence(event)
        if seq is not None:
            signature = ("seq", seq)
        elif event.get("type") == "action":
            signature = ("legacy",) + tuple(
                event.get(k)
                for k in ("frame", "street", "seat", "action", "to", "amount")
            )
        else:
            yield event
            continue
        if signature not in seen:
            seen.add(signature)
            yield event


def _metadata(event, **fields):
    result = {k: event.get(k) for k in ("seq", "frame", "street", "action")}
    result.update(fields)
    for key in ("to", "amount", "sizing"):
        if key in event:
            result[key] = deepcopy(event[key])
    return result


def _through_board(events, board):
    """Exclude the first future frame, including gaps emitted before its street event."""
    lengths = {street: length for length, street in STREETS.items()}
    first_frame = {}
    for index, event in enumerate(events):
        frame = event.get("frame")
        if isinstance(frame, (int, float)):
            first_frame.setdefault(frame, index)
        observed = event.get("board")
        future_board = (
            isinstance(observed, (list, tuple))
            and len(observed) in STREETS
            and len(observed) > len(board)
            and list(observed[: len(board)]) == board
            and all(card in strategy.DECK for card in observed)
            and len(set(observed)) == len(observed)
        )
        if lengths.get(event.get("street"), 0) > len(board) or future_board:
            boundary = first_frame.get(frame, index)
            return events[:boundary]
    return events


def _boards(board, events):
    boards = {STREETS[len(board)]: list(board)}
    for event in events:
        if event.get("type") in ("street", "snapshot"):
            observed = event.get("board", [])
            if len(observed) in STREETS and observed == board[: len(observed)]:
                boards[STREETS[len(observed)]] = list(observed)
    return boards


def _lines(events, current_street):
    """Keep input order and decline to infer raise levels across incomplete history."""
    streets = list(STREETS.values())
    last_seq, last_frame, last_street = None, None, 0
    raise_level, order_known = 0, False
    frames = Counter(
        event.get("frame")
        for event in events
        if event.get("type") == "action"
        and event.get("street") == "preflop"
        and event.get("action") in ACTIONS
        and event.get("certainty") in ("observed", "inferred")
    )
    lines = []
    for event in events:
        kind, street = event.get("type"), event.get("street")
        seq, frame = _sequence(event), event.get("frame")
        seq_reversed = seq is not None and last_seq is not None and seq < last_seq
        frame_reversed = (
            isinstance(frame, (int, float))
            and last_frame is not None
            and frame < last_frame
        )
        if seq is not None:
            if seq != (last_seq or 0) + 1:
                order_known = False
            last_seq = max(seq, last_seq or 0)
        if isinstance(frame, (int, float)):
            last_frame = max(frame, last_frame or 0)
        if kind == "hand_start":
            # A start awaiting the blinds counts once blinds_posted completes it (2026-11-22).
            order_known = start_complete(events) and seq in (None, 1)
            if street in streets:
                last_street = streets.index(street)
            continue
        if kind in ("street", "snapshot") and street in streets:
            last_street = max(last_street, streets.index(street))
        if is_observation_gap(event) and street in (None, "preflop"):
            order_known = False
        if kind != "action":
            continue
        action = event.get("action")
        if street == "preflop" and (
            action == "contribution"
            or (
                action in ACTIONS
                and event.get("certainty") not in ("observed", "inferred")
            )
        ):
            order_known = False
        if action not in ACTIONS or event.get("certainty") not in (
            "observed",
            "inferred",
        ):
            continue
        if seq is None and (not isinstance(frame, (int, float)) or frames[frame] > 1):
            order_known = False
        if (
            street not in streets
            or streets.index(street) > streets.index(current_street)
            or streets.index(street) < last_street
            or seq_reversed
            or frame_reversed
        ):
            order_known = False
            lines.append((event, None, "unsupported_chronology"))
            continue
        last_street = streets.index(street)
        if not event.get("seat"):
            order_known = False
            lines.append((event, None, "identity_unknown"))
            continue
        label = None
        if street == "preflop" and action in ("bet", "raise"):
            raise_level += 1
            label = (
                {1: "open", 2: "3bet", 3: "4bet"}.get(raise_level, "5bet+")
                if order_known
                else "raise_order_unknown"
            )
        lines.append((event, label, None))
    return lines


def _supported(combos, event, label, boards, position, table_size):
    street, action = event["street"], event["action"]
    if action == "check":
        return None, "check"
    if street == "preflop":
        if action == "call":
            group, label = strategy.LIMP_CALL | preflop_ranges.BB_DEFEND, "call"
        elif label in ("3bet", "4bet", "5bet+"):
            group = strategy.VS_BIG_RAISE
        else:
            group = strategy.open_range(position, table_size)
    elif street not in boards:
        return None, None
    else:
        label = "made_or_draw"
    supported = []
    for cards in combos:
        supported.append(
            hand_codes.hand_code(*cards) in group
            if street == "preflop"
            else opponent_ranges._supports(cards, boards[street], action)
        )
    return supported, label


def build(
    hole,
    board,
    seats,
    events,
    profiles=None,
    positions=None,
    table_size=5,
    *,
    version=VERSION,
):
    """Return diagnostic weighted combos and the chronological evidence for each seat."""
    if version not in (VERSION, SIZED_VERSION):
        raise ValueError("unsupported diagnostic range version")
    known = hole + board
    if (
        len(hole) != 2
        or len(board) not in STREETS
        or len(set(known)) != len(known)
        or any(card not in strategy.DECK for card in known)
        or "ME" in seats
        or len(set(seats)) != len(seats)
    ):
        raise ValueError("invalid cards or opponent seats")
    profiles, positions = profiles or {}, positions or {}
    events = list(_records(events))
    events = _through_board(events, board)
    combos = list(
        combinations([card for card in strategy.DECK if card not in known], 2)
    )
    boards = _boards(board, events)
    lines = _lines(events, STREETS[len(board)])
    identity_gaps = [
        event
        for event in events
        if event.get("type") == "gap" and event.get("reason") in IDENTITY_GAPS
    ]
    result = {"ranges": {}, "assumptions": {}}
    support_cache = {}
    for seat in seats:
        profile = profiles.get(seat) if profiles.get(seat) in TAIL else "unknown"
        tail = TAIL[profile]
        replaced = [event for event in identity_gaps if event.get("seat") == seat]
        weights, applied = [1.0] * len(combos), []
        skipped = [_metadata(event, reason="identity_unknown") for event in replaced]
        for event, label, reason in lines:
            if event.get("seat") not in (seat, None):
                continue
            if replaced:
                reason = "identity_unknown"
            if reason:
                skipped.append(_metadata(event, reason=reason))
                continue
            support_key = (event["street"], event["action"], label, positions.get(seat))
            if support_key not in support_cache:
                support_cache[support_key] = _supported(
                    combos, event, label, boards, positions.get(seat), table_size
                )
            supported, label = support_cache[support_key]
            if label is None:
                skipped.append(_metadata(event, reason="board_unknown"))
                continue
            details = _metadata(event, group=label)
            penalty = tail
            if version == SIZED_VERSION:
                effect = range_sizing.describe(event, label)
                if effect["known"]:
                    penalty = tail ** effect["exponent"]
                effect["penalty"] = penalty if supported is not None else 1.0
                details["size_effect"] = effect
            if supported is not None:
                weights = [
                    max(tail**2, w * (1 if ok else penalty))
                    for w, ok in zip(weights, supported)
                ]
            applied.append(details)
        result["ranges"][seat] = list(zip(combos, weights))
        result["assumptions"][seat] = {
            "model": version,
            "profile": profile,
            "position": positions.get(seat),
            "table_size": table_size,
            "actions": applied,
            "skipped": skipped,
            "combos": len(combos),
            "tail": tail,
            "min_weight": min(weights),
            "calibrated": False,
        }
    return result
