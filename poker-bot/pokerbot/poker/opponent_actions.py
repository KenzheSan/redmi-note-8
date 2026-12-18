"""Independent action evidence and first responses to delivered hero checks.

A known action type can have an unknown size. Rounded classifications retain
their own count and never authorize a response rate, a bluff read or a payment.
"""

from itertools import groupby

from pokerbot.poker import (
    hand_codes,
    history_events,
    limits,
    opponent_responses,
    players,
)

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


def _street_counts(profiles, identity, street):
    profile = profiles.setdefault(identity, {"hands": 1, "streets": {}})
    return profile["streets"].setdefault(street, dict.fromkeys(COUNTERS, 0))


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
        row = _street_counts(profiles, identity, after["street"])
        row[action if trusted else "unknown"] += 1
        if trusted:
            evidence[event["seq"]] = identity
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


def _unbet_frame(snapshot, before, active):
    seats = snapshot.get("seats", {})
    return (
        not snapshot.get("interrupted_before")
        and snapshot.get("seat_order") == before["seat_order"]
        and snapshot.get("dealer") == before["dealer"]
        and seats.keys() == before["seats"].keys()
        and snapshot.get("pot") == before["pot"]
        and limits.valid_amount(snapshot.get("pot_step"), positive=True)
        and not snapshot.get("pot_conflict")
        and not snapshot.get("all_in")
        and all(
            rec.get("cards") is (seat in active)
            and rec.get("bet") == 0
            and rec.get("bet_exact") is True
            and rec.get("bet_step") == 1
            and not rec.get("bet_conflict")
            and rec.get("badge") != "allin"
            for seat, rec in seats.items()
        )
        and all(
            seats[seat].get("badge") != "fold"
            and snapshot.get("all_in_states", {}).get(seat) not in ("all_in", "folded")
            and limits.valid_amount(seats[seat].get("stack"), positive=True)
            and seats[seat]["stack"] == before["seats"][seat].get("stack")
            for seat in active
        )
    )


def _unbet_street(events, before, seat, hero):
    """Reject any earlier response by this seat, even a tick that later faded."""
    for event in events:
        kind = event.get("type")
        if event.get("street") != before["street"] or kind in ("gap", "deferred_cards"):
            return False
        if kind == "action" and (
            event.get("action") != "check"
            or event.get("seat") in (hero, seat)
            or event["seq"] >= before["seq"]
        ):
            return False
        if kind == "snapshot":
            seats = event.get("seats", {})
            if (
                not _same_board(event, before)
                or seats.get(seat, {}).get("badge") is not None
                or any(rec.get("bet") != 0 for rec in seats.values())
            ):
                return False
    return True


def _closing_identity(prefix, window, pair, hero):
    before, tick = pair["before"], pair["after"]
    following = window[-1]
    seats = before["seats"]
    active = {n for n, rec in seats.items() if rec.get("cards") is True}
    folded = {history_events.observed_fold_seat(e) for e in prefix}
    folded.update(n for n, rec in seats.items() if rec.get("badge") == "fold")
    possible = active | (history_events.held_seats(prefix) - folded)
    order = opponent_responses.after_hero(
        before.get("seat_order"), before.get("dealer"), possible, hero
    )
    if active & folded or not order or len(order) != 1 or order[0] not in active:
        return None
    seat = order[0]
    identity = pair["identities"].get(seat)
    if (
        not identity
        or tick["seats"][seat].get("badge") != "check_call"
        or players.identities(following.get("seats", {})).get(seat) != identity
        or not limits.valid_amount(before.get("pot"), positive=True)
        or not _unbet_street(window[:-3], before, seat, hero)
        or not all(_unbet_frame(s, before, active) for s in (before, tick, following))
    ):
        return None
    return identity


def _closing_pair(window, frames, hero):
    """Bind hero's check to adjacent frames immediately before the next street."""
    sent = [e for e in window if e.get("type") == "input_sent"]
    if len(sent) != 1 or sent[0].get("action") != "check":
        return None
    check = sent[0]
    tick, marker, following = window[-3:]
    pair = frames.get(tick["seq"])
    if not pair or following.get("type") != "snapshot":
        return None
    before = pair["before"]
    frame = before.get("frame")
    if (
        type(frame) is not int
        or not window[0]["seq"] < before["seq"] < check["seq"] < tick["seq"]
        or check.get("frame") != frame
        or before.get("actor") != hero
        or tick.get("actor") is not None
        or tick.get("frame") != frame + 1
        or marker.get("frame") != frame + 2
        or following.get("frame") != frame + 2
        or not _same_board(window[0], before)
        or not _same_board(marker, following)
        or following["board"][:-1] != before["board"]
        or following["seq"] - window[0]["seq"] != len(window) - 1
    ):
        return None
    return pair


def _closing_checks(details, hero):
    events = details.get("events", [])
    markers = [i for i, e in enumerate(events) if e.get("type") == "street"]
    for start, end in zip(markers, markers[1:]):
        street = events[start].get("street")
        if street not in ("flop", "turn") or end + 1 >= len(events):
            continue
        window = events[start : end + 2]
        pair = _closing_pair(window, details["frames"], hero)
        if pair:
            identity = _closing_identity(events[:end], window, pair, hero)
            if identity:
                yield identity, street


def collect(events, hero="ME"):
    """Collect action totals from one finished hand with adjacent identity proofs."""
    details = {}
    profiles, _ = _collect(events, hero, details)
    for identity, street in _closing_checks(details, hero):
        _street_counts(profiles, identity, street)["check"] += 1
    return profiles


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
    details = {}
    _, evidence = _collect(events, hero, details)
    result = {}
    for identity, _ in _closing_checks(details, hero):
        result.setdefault(identity, {"bet": 0, "check": 0})["check"] += 1
    if not evidence:
        return result
    ordered = details["events"]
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
    pending, snapshot = set(), None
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
                if (
                    actor != hero
                    or (snapshot and snapshot.get("actor") != hero)
                    or wagered
                ):
                    _expire_passed(pending, response_order, actor, hero)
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
            if seat != hero or action != "check":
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
