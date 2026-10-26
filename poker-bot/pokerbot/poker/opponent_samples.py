"""Evidence for opponent VPIP/PFR in the prefix before our first preflop decision.

A missing action is None, never a fold. Rounded current bets prove some positive
contributions without proving which player raised. Nothing here reads or stores data.
"""

from pokerbot.poker import amounts, history_events

IDENTITY_GAPS = ("player_changed", "seat_joined", "seat_left", "seat_changed")


def _amount(value):
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def _bet_interval(record):
    step = record.get("bet_step", 1)
    value = record.get("bet")
    if _amount(value) and step == 1 and record.get("bet_exact", True) is True:
        return value, value
    if record.get("bet_exact") is False and _amount(step) and step > 1:
        return amounts.bounds(record.get("shown_bet", value), step)
    return None


def _blinds(order, dealer, bb):
    if (
        not isinstance(order, (list, tuple))
        or len(order) < 2
        or any(not isinstance(seat, str) or not seat for seat in order)
        or len(set(order)) != len(order)
        or dealer not in order
        or "ME" not in order
        or not _amount(bb)
        or not bb
    ):
        return None
    button, n = order.index(dealer), len(order)
    small = dealer if n == 2 else order[(button + 1) % n]
    big = order[(button + 1 if n == 2 else button + 2) % n]
    # Only the maximum compulsory payment is needed. On an odd-chip blind,
    # rounding SB upward prevents mistaking the extra forced chip for VPIP.
    return {small: (bb + 1) // 2, big: bb}


def _affected(event, order):
    if event.get("seat") in order:
        return {event["seat"]}
    seats = event.get("seats")
    if isinstance(seats, (list, tuple, set)):
        return set(seats) & set(order)
    return set(order)


def _incomplete(state):
    state["complete"] = False
    for metric in ("vpip", "pfr"):
        if state[metric] is False:
            state[metric] = None


def _history(events, order, posted):
    evidence = {
        seat: {
            "vpip": None,
            "pfr": None,
            "complete": False,
            "acted": False,
            "held": False,
            "folded": False,
            "identity": False,
        }
        for seat in order
    }
    blocked, returns = set(), False
    for event in events:
        if event.get("street") not in (None, "preflop"):
            continue
        kind = event.get("type")
        if kind == "hand_start":
            complete = event.get("partial") is False
            for state in evidence.values():
                state["complete"] = complete
            _cards(evidence, event.get("players"))
        elif kind == "snapshot":
            _cards(evidence, event.get("seats"))
            for seat, record in event.get("seats", {}).items():
                if seat in evidence:
                    interval = _bet_interval(record)
                    if interval is not None and interval[0] > posted.get(seat, 0):
                        evidence[seat]["vpip"] = True
        elif history_events.is_observation_gap(event):
            affected = _affected(event, order)
            for seat in affected:
                _incomplete(evidence[seat])
            if event.get("reason") == "bet_decreased":
                returns = True
            if event.get("reason") in IDENTITY_GAPS:
                # Current occupied order may no longer describe the dealt blinds.
                blocked.update(order)
                if event.get("seat") in evidence:
                    evidence[event["seat"]]["identity"] = True
        elif kind == "uncalled_return":
            returns = True
        elif kind == "action" and event.get("seat") in evidence:
            _action(evidence[event["seat"]], event)
            if event.get("action") == "fold" and event.get("certainty") in (
                "observed",
                "inferred",
            ):
                evidence[event["seat"]]["folded"] = True
    return evidence, blocked, returns


def _cards(evidence, seats):
    """Remember who was dealt in and who shows a fold badge without cards."""
    if not isinstance(seats, dict):
        return
    for seat, record in seats.items():
        if seat not in evidence or not isinstance(record, dict):
            continue
        if record.get("cards") is True:
            evidence[seat]["held"] = True
        elif record.get("badge") == "fold":
            evidence[seat]["folded"] = True


def _folded_first(state):
    """Dealt in and folded before our first decision: nobody acts twice before it, so that fold was
    this player's first preflop action, whatever the hand's start or seat changes elsewhere. 2026-10-26
    left 328 such folds unknown against 22 known, as most hands are first seen after an action."""
    return (
        state["held"]
        and state["folded"]
        and not state["identity"]
        and state["vpip"] is not True
    )


def _action(state, event):
    action = event.get("action")
    confirmed = event.get("certainty") in ("observed", "inferred")
    if not confirmed or action not in ("call", "raise", "bet", "fold", "check"):
        # A contribution may be voluntary while its action and earlier line remain unknown.
        _incomplete(state)
        return
    state["acted"] = True
    if action in ("call", "raise"):
        state["vpip"] = True
    if action == "raise":
        state["pfr"] = True
    elif action == "bet":
        # A preflop bet may be a blind. Snapshot intervals establish voluntary chips.
        _incomplete(state)
    if state["complete"]:
        if state["vpip"] is None:
            state["vpip"] = False
        if state["pfr"] is None:
            state["pfr"] = False


def _unique_raiser(order, intervals, in_hand, evidence, bb, returns):
    if returns or any(intervals[seat] is None for seat in order):
        return None
    for seat in order:
        if seat == "ME" or seat in in_hand:
            continue
        state = evidence[seat]
        if not (state["complete"] and state["acted"] and state["vpip"] is False):
            # Folded chips may have disappeared. A visible caller can otherwise
            # look like the unique raiser after the real raiser folded.
            return None
    for seat in order:
        if seat == "ME" or seat not in in_hand or intervals[seat][0] <= bb:
            continue
        if all(
            intervals[seat][0] > intervals[other][1] for other in order if other != seat
        ):
            return seat
    return None


def collect(info, order, dealer, in_hand, bb, events=()):
    """Return {seat: {vpip: bool|None, pfr: bool|None}} for occupied opponents.

    order is the clockwise occupied-seat order, including ME. events must belong
    to this hand and stop at the current preflop decision. Confirmed actions use
    journal certainty='observed'/'inferred'; an initial complete hand_start plus
    no relevant gaps can also prove negative observations. In-hand card backs,
    an all-in badge, and an absent bet alone never prove that a player acted.

    The caller records every returned opponent once per hand, including unknown
    samples, so selecting readable voluntary bets cannot manufacture a style.
    """
    posted = _blinds(order, dealer, bb)
    if posted is None:
        return {
            seat: {"vpip": None, "pfr": None}
            for seat in (order if isinstance(order, (list, tuple)) else ())
            if isinstance(seat, str) and seat != "ME"
        }
    in_hand = set(in_hand)
    evidence, blocked, returns = _history(events, order, posted)
    intervals = {seat: _bet_interval(info.get(seat, {})) for seat in order}
    raiser = _unique_raiser(order, intervals, in_hand, evidence, bb, returns)
    result = {}
    for seat in order:
        if seat == "ME":
            continue
        state = evidence[seat]
        vpip, pfr = state["vpip"], state["pfr"]
        interval = intervals[seat]
        if interval is not None and interval[0] > posted.get(seat, 0):
            vpip = True
        if seat == raiser:
            pfr = True
        elif (
            pfr is None
            and not returns
            and seat in in_hand
            and vpip is True
            and interval is not None
            and interval[1] <= bb
        ):
            # A visible limp/short call did act, but never raised above the BB.
            pfr = False
        if _folded_first(state) and not (
            interval and interval[0] > posted.get(seat, 0)
        ):
            result[seat] = {"vpip": False, "pfr": False}
            continue
        result[seat] = (
            {"vpip": None, "pfr": None}
            if seat in blocked
            else {"vpip": vpip, "pfr": pfr}
        )
    return result
