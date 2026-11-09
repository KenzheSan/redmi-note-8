"""Independent action evidence, including partial hands; not opportunity rates.

A known action type can have an unknown size. Rounded classifications retain
their own count and never authorize a response rate, a bluff read or a payment.
"""

from pokerbot.poker import hand_codes, players

COUNTERS = ("fold", "check", "call", "bet", "raise", "unknown", "rounded")
BOARD_LENGTHS = {"preflop": 0, "flop": 3, "turn": 4, "river": 5}


def _same_board(before, after):
    street, board = after.get("street"), after.get("board")
    return (
        street in BOARD_LENGTHS
        and isinstance(board, list)
        and len(board) == BOARD_LENGTHS[street]
        and all(
            isinstance(card, str)
            and len(card) == 2
            and card[0] in hand_codes.RV
            and card[1] in "shdc"
            for card in board
        )
        and len(set(board)) == len(board)
        and before.get("street") == street
        and before.get("board") == board
    )


def _count_frame(profiles, before, after, actions, shared, blocked, hero):
    if not before or not _same_board(before, after):
        return
    previous = players.identities(before.get("seats", {}), shared)
    current = players.identities(after.get("seats", {}), shared)
    actions = [
        event
        for event in actions
        if type(event.get("frame")) is int
        and event["frame"] == after.get("frame")
        and event.get("street") == after.get("street")
    ]
    wagers = [e for e in actions if e.get("action") not in ("fold", "check")]
    ordered = len(wagers) <= 1 or all(e.get("sequence") is True for e in wagers)
    for event in actions:
        seat, action = event.get("seat"), event.get("action")
        identity = current.get(seat)
        if (
            seat == hero
            or seat in blocked
            or not identity
            or previous.get(seat) != identity
        ):
            continue
        profile = profiles.setdefault(identity, {"hands": 1, "streets": {}})
        row = profile["streets"].setdefault(after["street"], dict.fromkeys(COUNTERS, 0))
        trusted = (
            action in COUNTERS[:5]
            and event.get("certainty") in ("observed", "inferred")
            and (action in ("fold", "check") or ordered)
        )
        row[action if trusted else "unknown"] += 1
        # Sequenced actions can omit event.rounded; their source bet precision still applies.
        imprecise = action in ("bet", "raise", "call") and any(
            snapshot.get("seats", {}).get(seat, {}).get("bet_exact") is False
            or snapshot.get("seats", {}).get(seat, {}).get("bet_step", 1) != 1
            for snapshot in (before, after)
        )
        row["rounded"] += int(trusted and (bool(event.get("rounded")) or imprecise))


def collect(events, hero="ME"):
    """Collect one finished hand, binding actions to adjacent labelled snapshots.

    Missing actions are never invented. Unknown counts describe recorded but
    unclassified actions, not all missed opportunities. Sequence-number clashes
    invalidate the sample; identical repeated records count once.
    """
    unique = {}
    for event in events:
        seq = event.get("seq")
        if type(seq) is not int or event.get("dry_run"):
            return {}
        if seq in unique and unique[seq] != event:
            return {}
        unique[seq] = event
    ordered = sorted(unique.values(), key=lambda event: event["seq"])
    starts = [e for e in ordered if e.get("type") == "hand_start"]
    ends = [e for e in ordered if e.get("type") == "hand_end"]
    hand_ids = {e["hand_id"] for e in ordered if e.get("hand_id")}
    if (
        len(starts) != 1
        or len(ends) != 1
        or ends[0].get("finished") is not True
        or starts[0]["seq"] >= ends[0]["seq"]
        or len(hand_ids) > 1
    ):
        return {}
    profiles, previous, pending = {}, None, []
    labels, shared, blocked = {}, set(), set()
    for event in ordered:
        if not starts[0]["seq"] <= event["seq"] <= ends[0]["seq"]:
            continue
        kind = event.get("type")
        identity_event = event.get("reason") if kind == "gap" else kind
        if identity_event in ("player_changed", "seat_joined"):
            seat = event.get("seat")
            if identity_event == "player_changed":
                blocked.add(seat)
            # A deferred frame can prove a shared label without emitting a snapshot.
            label = players.label_key(event.get("label"))
            if label:
                if any(
                    other != seat and value == label for other, value in labels.items()
                ):
                    shared.add(label)
                labels[seat] = label
        if kind in ("hand_start", "snapshot"):
            seats = event.get("players", event.get("seats", {}))
            shared.update(players.duplicate_labels(seats))
            for seat, record in seats.items():
                label = players.label_key(record.get("label"))
                if label:
                    if labels.get(seat) and labels[seat] != label:
                        blocked.add(seat)
                    labels[seat] = label
        if kind == "action":
            pending.append(event)
        elif kind == "snapshot":
            _count_frame(profiles, previous, event, pending, shared, blocked, hero)
            previous, pending = event, []
    return profiles


def merge(previous, sample):
    """Return bounded aggregates without retaining events or aliasing either input."""
    result = {"hands": previous.get("hands", 0) + sample.get("hands", 0), "streets": {}}
    for street in BOARD_LENGTHS:
        before = previous.get("streets", {}).get(street, {})
        after = sample.get("streets", {}).get(street, {})
        if before or after:
            result["streets"][street] = {
                key: before.get(key, 0) + after.get(key, 0) for key in COUNTERS
            }
    return result
