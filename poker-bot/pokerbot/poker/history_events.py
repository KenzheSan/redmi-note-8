"""Select game observations independently of their journal envelope."""

from copy import deepcopy
from itertools import groupby

from pokerbot.poker import amounts


def is_observation_gap(event):
    """Only the retired range diagnostic is known not to lose game observations."""
    return (
        event.get("type") == "gap"
        and event.get("reason") != "decision_stale_after_ranges"
    )


def decision_observations(events):
    """Project the evidence consumed by the baseline; list order carries chronology."""
    result = []
    for event in events:
        kind = event.get("type")
        if kind == "action":
            fields = ("type", "street", "seat", "action", "to", "amount", "certainty")
        elif kind == "street":
            fields = ("type", "street", "board")
        elif is_observation_gap(event):
            fields = ("type", "street", "reason", "seat", "seats")
        else:
            continue
        result.append({key: deepcopy(event[key]) for key in fields if key in event})
    return result


def preflop_raiser_in_hand(events, seats):
    """True when a seat still in the hand was seen raising preflop; unknown actions do not count."""
    return any(
        event.get("type") == "action"
        and event.get("street") == "preflop"
        and event.get("action") in ("bet", "raise")
        and event.get("certainty") in ("observed", "inferred")
        and event.get("seat") != "ME"
        and event.get("seat") in seats
        for event in events
    )


# Gaps that can hide a preflop re-raise: after one, the last raiser is unproven (review 2026-11-17).
RAISE_HIDING_GAPS = frozenset({"unknown_action", "ambiguous_actions", "unread_bet"})


# A displayed bet above the proven raise beyond K/M rounding shows a raise we did not see.
RAISE_PRICE_TOLERANCE = 0.01


def last_preflop_raiser(events):
    """The opponent who made the last preflop raise, in proven wager order, or None.

    None when we raised last, the last raise was an All-in, or an unclassified contribution,
    unknown action or raise-hiding gap came after it (review 2026-11-17). An animated re-raise
    can also slip through unrecorded (review 2026-11-17: BL opens 3000, BR 3-bets 5000 unseen,
    we call), so a preflop price above the raise's amount - any displayed bet, or the price our
    own call matched - leaves it unproven as well."""
    raiser, raised_to = None, None
    preflop = [e for e in events if e.get("street") in (None, "preflop")]
    for event in ordered_wagers(preflop):
        if is_observation_gap(event):
            if event.get("reason") in RAISE_HIDING_GAPS:
                raiser = None
            continue
        if event.get("type") != "action":
            continue
        action = event.get("action")
        if action in ("bet", "raise"):
            proven = event.get("certainty") in ("observed", "inferred")
            raiser = event.get("seat") if proven and not event.get("allin") else None
            raised_to = event.get("to")
        elif action not in ("call", "check", "fold"):
            raiser = None
    if raiser in (None, "ME") or not _amount(raised_to):
        return None
    if _preflop_price(preflop) > raised_to * (1 + RAISE_PRICE_TOLERANCE):
        return None
    return raiser


def _amount(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0


def _preflop_price(events):
    """The highest preflop price seen: displayed bets and the price our own calls matched."""
    price, ours = 0, 0
    for event in events:
        if event.get("type") == "snapshot":
            for record in (event.get("seats") or {}).values():
                if _amount(record.get("bet")):
                    price = max(price, record["bet"])
            mine = (event.get("seats") or {}).get("ME") or {}
            ours = mine["bet"] if _amount(mine.get("bet")) else 0
        elif (
            event.get("type") == "decision"
            and event.get("action") == "call"
            and _amount(event.get("call"))
        ):
            price = max(price, ours + event["call"])
    return price


def ordered_wagers(events):
    """Restore proven same-frame wager order without crossing gaps or inputs."""
    snapshots = {
        (e.get("frame"), e.get("street")): e
        for e in events
        if e.get("type") == "snapshot"
    }

    def key(event):
        if event.get("type") == "action" and event.get("sequence") is True:
            return event.get("frame"), event.get("street")
        return None

    for frame, group in groupby(events, key=key):
        batch = list(group)
        if frame is not None:
            snapshot = snapshots.get(frame, {})
            order, actor = snapshot.get("seat_order"), snapshot.get("actor")
            seats = {e.get("seat") for e in batch}
            if (
                isinstance(order, list)
                and all(isinstance(n, str) for n in order)
                and len(order) == len(set(order))
                and actor in order
                and actor not in seats
                and seats <= set(order)
            ):
                at = order.index(actor)
                around = order[at + 1 :] + order[:at]
                batch.sort(key=lambda e: around.index(e.get("seat")))
        yield from batch


def paid_call_before_increase(events, street, shown_call):
    """A settled hero Call plus a price above its entire observed chip interval."""
    if (
        not isinstance(shown_call, int)
        or isinstance(shown_call, bool)
        or shown_call <= 0
    ):
        return False
    snapshots = {
        (e.get("frame"), e.get("street")): e
        for e in events
        if e.get("type") == "snapshot"
    }
    paid = None
    for event in events:
        if is_observation_gap(event):
            paid = None
        if (
            event.get("street") != street
            or event.get("type") != "action"
            or event.get("seat") != "ME"
        ):
            continue
        paid = None
        if event.get("action") != "call" or event.get("certainty") not in (
            "observed",
            "inferred",
        ):
            continue
        snapshot = snapshots.get((event.get("frame"), street), {})
        record = snapshot.get("seats", {}).get("ME")
        if record is not None:
            step = record.get("bet_step", 1)
            if record.get("bet_exact", True) is False and step == 1:
                continue
            paid = amounts.bounds(record.get("bet"), step)
        elif not event.get("rounded") and not event.get("sequence"):
            # Sequenced actions can be rounded without carrying the rounded flag.
            paid = amounts.bounds(event.get("to"), 1)
    return paid is not None and paid[0] > 0 and shown_call > paid[1]


def raise_after_bet(events, street):
    """A proven bet followed by another seat's raise, without an observation gap."""
    bettor = None
    for event in ordered_wagers(events):
        if event.get("street") != street:
            continue
        if is_observation_gap(event):
            bettor = None
        if event.get("type") != "action" or event.get("certainty") not in (
            "observed",
            "inferred",
        ):
            continue
        seat = event.get("seat")
        if event.get("action") == "bet":
            bettor = seat
        elif (
            event.get("action") == "raise"
            and bettor is not None
            and seat is not None
            and seat not in (bettor, "ME")
        ):
            return True
    return False


def _unordered_wager_frames(events, street):
    """Reject same-frame money actions unless their full rotation is proven."""
    snapshots = {
        e.get("frame"): e
        for e in events
        if e.get("type") == "snapshot" and e.get("street") == street
    }
    frames = {}
    for index, event in enumerate(events):
        if (
            event.get("street") == street
            and event.get("frame") is not None
            and event.get("type") == "action"
            and event.get("action") in ("bet", "call", "raise", "contribution")
        ):
            frames.setdefault(event["frame"], []).append((index, event))
    unknown = set()
    for frame, batch in frames.items():
        if len(batch) == 1 and not batch[0][1].get("sequence"):
            continue
        snapshot = snapshots.get(frame, {})
        order, actor = snapshot.get("seat_order"), snapshot.get("actor")
        seats = {e.get("seat") for _, e in batch}
        if (
            not all(e.get("sequence") is True for _, e in batch)
            or not isinstance(order, list)
            or not all(isinstance(seat, str) for seat in order)
            or len(order) != len(set(order))
            or actor not in order
            or actor in seats
            or not seats <= set(order)
            or any(
                e.get("type") != "action"
                or e.get("sequence") is not True
                or e.get("frame") != frame
                or e.get("street") != street
                for e in events[batch[0][0] : batch[-1][0] + 1]
            )
        ):
            unknown.add(frame)
    return unknown


def bet_call_before_hero(events, street):
    """Return the current opponent bettor/caller pair; lost evidence stays unknown."""
    events = list(events)
    unordered = _unordered_wager_frames(events, street)
    bettor, price, callers = None, None, []
    for event in ordered_wagers(events):
        kind = event.get("type")
        if kind == "street" or is_observation_gap(event):
            bettor, price, callers = None, None, []
        if event.get("street") != street:
            continue
        if kind == "input_sent":
            bettor, price, callers = None, None, []
        if kind != "action":
            continue
        seat, action = event.get("seat"), event.get("action")
        if (
            event.get("frame") in unordered
            or event.get("certainty") not in ("observed", "inferred")
            or action in ("contribution", "raise")
            or seat in (None, "ME")
        ):
            bettor, price, callers = None, None, []
            continue
        if action == "bet":
            value = amounts.bounds(event.get("to"), 1)
            bettor, price, callers = (
                (seat, value[0], []) if value and value[0] > 0 else (None, None, [])
            )
        elif action == "call":
            if bettor is None or seat == bettor or event.get("to") != price:
                bettor, price, callers = None, None, []
            elif seat not in callers:
                callers.append(seat)
        elif action == "fold":
            if seat == bettor:
                bettor, price, callers = None, None, []
            elif seat in callers:
                callers.remove(seat)
    return (bettor, callers[0]) if bettor and callers else None
