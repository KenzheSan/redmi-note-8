"""Independent action evidence and first responses to delivered hero checks.

A known action type can have an unknown size. Rounded classifications retain
their own count and never authorize a response rate, a bluff read or a payment.
"""

from itertools import groupby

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


def _count_frame(profiles, before, after, actions, shared, blocked, hero, details=None):
    evidence = {}
    if not before or not _same_board(before, after):
        return evidence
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
    stable = {
        seat: identity
        for seat, identity in current.items()
        if previous.get(seat) == identity and seat not in blocked
    }
    if details is not None:
        details["frames"][after["seq"]] = {
            "before": before,
            "after": after,
            "identities": stable,
        }
    for event in actions:
        seat, action = event.get("seat"), event.get("action")
        identity = current.get(seat)
        trusted = (
            action in COUNTERS[:5]
            and event.get("certainty") in ("observed", "inferred")
            and (action in ("fold", "check") or ordered)
        )
        if details is not None and (
            seat in stable
            or (
                seat == hero
                and seat in before.get("seats", {})
                and seat in after.get("seats", {})
            )
        ):
            details["actions"][event["seq"]] = {
                "identity": hero if seat == hero else stable[seat],
                "trusted": trusted,
                "frame": details["frames"][after["seq"]],
            }
        if (
            seat == hero
            or seat in blocked
            or not identity
            or previous.get(seat) != identity
        ):
            continue
        profile = profiles.setdefault(identity, {"hands": 1, "streets": {}})
        row = profile["streets"].setdefault(after["street"], dict.fromkeys(COUNTERS, 0))
        row[action if trusted else "unknown"] += 1
        if trusted:
            evidence[event["seq"]] = identity
        # Sequenced actions can omit event.rounded; their source bet precision still applies.
        imprecise = action in ("bet", "raise", "call") and any(
            snapshot.get("seats", {}).get(seat, {}).get("bet_exact") is False
            or snapshot.get("seats", {}).get(seat, {}).get("bet_step", 1) != 1
            for snapshot in (before, after)
        )
        row["rounded"] += int(trusted and (bool(event.get("rounded")) or imprecise))

    return evidence


def _collect(events, hero="ME", details=None):
    """Collect one finished hand, binding actions to adjacent labelled snapshots.

    Missing actions are never invented. Unknown counts describe recorded but
    unclassified actions, not all missed opportunities. Sequence-number clashes
    invalidate the sample; identical repeated records count once.
    """
    unique = {}
    for event in events:
        seq = event.get("seq")
        if type(seq) is not int or event.get("dry_run"):
            return {}, {}
        if seq in unique and unique[seq] != event:
            return {}, {}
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
        return {}, {}
    if details is not None:
        details.update(
            events=[
                e for e in ordered if starts[0]["seq"] <= e["seq"] <= ends[0]["seq"]
            ],
            frames={},
            actions={},
        )
    profiles, previous, pending = {}, None, []
    evidence = {}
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
            evidence.update(
                _count_frame(
                    profiles, previous, event, pending, shared, blocked, hero, details
                )
            )
            previous, pending = event, []
    return profiles, evidence


def adjacent_evidence(events, hero="ME"):
    """Local action/frame proofs, reusing finished-hand and stable-label validation.

    Returned references live only for this collection pass. They are never saved
    in a player profile. Hero actions have the same adjacency/type/order checks.
    """
    details = {}
    _collect(events, hero, details)
    return details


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


def collect(events, hero="ME"):
    """Collect action totals from one finished hand with adjacent identity proofs."""
    return _collect(events, hero)[0]


def _response_order(snapshot, pending, hero):
    """Clockwise first responses after the delivered check, if seating is known."""
    order = snapshot.get("seat_order")
    if (
        not isinstance(order, list)
        or not all(isinstance(n, str) for n in order)
        or len(order) != len(set(order))
        or hero not in order
        or not pending <= set(order)
    ):
        return []
    at = order.index(hero)
    return [n for n in order[at + 1 :] + order[:at] if n in pending]


def _expire_passed(pending, order, actor, hero, known_checks=()):
    """A later turn proves earlier first responses were missed, not checks."""
    if actor == hero:
        pending.intersection_update(known_checks)
    elif actor in order:
        pending.difference_update(set(order[: order.index(actor)]) - set(known_checks))


def _response_events(events):
    """Restore proven wager order without moving actions across gaps or inputs."""
    snapshots = {
        (e.get("frame"), e.get("street")): e
        for e in events
        if e.get("type") == "snapshot"
    }

    def group_key(event):
        if event.get("type") == "action" and event.get("sequence") is True:
            return event.get("frame"), event.get("street")
        return None

    for key, group in groupby(events, key=group_key):
        batch = list(group)
        if key is not None:
            snapshot = snapshots.get(key, {})
            order = _response_order(
                snapshot, {e.get("seat") for e in batch}, snapshot.get("actor")
            )
            if order:
                batch.sort(key=lambda e: order.index(e.get("seat")))
        yield from batch


def collect_after_check(events, hero="ME"):
    """Count each opponent's first known bet/check after a delivered unbet hero check.

    Reuse the same finished-hand, duplicate, ordering and identity proofs as action
    totals. An unknown first response consumes its opportunity rather than a check.
    """
    _, evidence = _collect(events, hero)
    if not evidence:
        return {}
    ordered = sorted({e["seq"]: e for e in events}.values(), key=lambda e: e["seq"])
    start = next(e["seq"] for e in ordered if e.get("type") == "hand_start")
    end = next(e["seq"] for e in ordered if e.get("type") == "hand_end")
    ordered = [e for e in ordered if start <= e["seq"] <= end]
    known_checks, sequenced = {}, {}
    for event in ordered:
        key = event.get("frame"), event.get("street")
        if event["seq"] in evidence and event.get("action") == "check":
            known_checks.setdefault(key, set()).add(event["seat"])
        if (
            event.get("type") == "action"
            and event.get("sequence") is True
            and event.get("certainty") in ("observed", "inferred")
            and event.get("action") in ("bet", "raise", "call")
        ):
            sequenced.setdefault(key, set()).add(event.get("seat"))
    result, pending, snapshot = {}, set(), None
    street, wagered, response_order = None, False, []
    for event in _response_events(ordered):
        kind = event.get("type")
        if kind == "street":
            street, wagered, pending = event.get("street"), False, set()
        if kind == "snapshot":
            if event.get("street") != street:
                street, wagered, pending = event.get("street"), False, set()
            if pending:
                actor = event.get("actor")
                # Seeing our still-active turn again is not a completed orbit.
                if (
                    actor != hero
                    or (snapshot and snapshot.get("actor") != hero)
                    or wagered
                ):
                    _expire_passed(pending, response_order, actor, hero)
                # A newly observed tick proves a response happened, even when its
                # Check/Call type could not be classified by HandHistory.
                before = snapshot.get("seats", {}) if snapshot else {}
                for seat, rec in event.get("seats", {}).items():
                    if (
                        rec.get("badge") == "check_call"
                        and before.get(seat, {}).get("badge") != "check_call"
                    ):
                        pending.discard(seat)
            snapshot = event
            wagered |= any(
                (r.get("bet") or 0) > 0 for r in event.get("seats", {}).values()
            )
        elif (
            kind == "gap"
            and event.get("street") == street
            and event.get("reason")
            in {
                "unknown_action",
                "ambiguous_actions",
                "missing_street_action",
                "skipped_street",
                "street_end_unobserved",
                "player_changed",
                "seat_left",
                "seat_joined",
                "deferred_amount_unconfirmed",
                "cards_disappeared",
                "unread_bet",
                "unread_board",
                "screen_not_table",
                "deferred_action_order_unknown",
                "street_started_before_capture",
            }
        ):
            # HandHistory emits this gap before attempting to recover the order.
            # Every changed seat must have a proven sequence in this same frame.
            if (
                event.get("reason") == "ambiguous_actions"
                and event.get("seats")
                and set(event["seats"])
                <= sequenced.get((event.get("frame"), street), set())
            ):
                continue
            if event.get("seat"):
                pending.discard(event["seat"])
            else:
                pending.clear()
            # Without the intervening actions a later check may follow an unseen bet.
            wagered = True
        elif kind == "input_sent" and event.get("action") == "check":
            if (
                street in ("flop", "turn")
                and not wagered
                and snapshot
                and event.get("street") == street
                and event.get("frame") == snapshot.get("frame")
            ):
                pending = {
                    seat
                    for seat, r in snapshot.get("seats", {}).items()
                    if seat != hero and r.get("cards") is True
                }
                response_order = _response_order(snapshot, pending, hero)
        elif kind == "action" and event.get("street") == street:
            seat, action = event.get("seat"), event.get("action")
            # HandHistory can confirm our delivered check only on the next frame.
            if seat != hero or action != "check":
                # Actions in one capture are emitted in seat order. A later fold
                # must not erase a check already proven in that same capture.
                _expire_passed(
                    pending,
                    response_order,
                    seat,
                    hero,
                    known_checks.get((event.get("frame"), street), ()),
                )
            if seat in pending:
                pending.remove(seat)
                identity = evidence.get(event["seq"])
                if identity and action in ("bet", "raise", "check"):
                    row = result.setdefault(identity, {"bet": 0, "check": 0})
                    row["check" if action == "check" else "bet"] += 1
            if action not in ("fold", "check"):
                wagered = True
    return result


def merge_after_check(previous, sample):
    """Return fixed-size counters without aliasing saved profiles."""
    return {key: previous.get(key, 0) + sample.get(key, 0) for key in ("bet", "check")}
