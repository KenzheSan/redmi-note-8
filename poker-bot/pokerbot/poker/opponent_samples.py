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


def _blinds(order, dealer, bb, heads_up=False):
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
    if n == 2:
        # Heads-up the app posts the BB from the button (journal 18-22.11: 6 of 6), against the
        # usual rule: the blinds stay unproven (review 2026-11-22). heads_up=True only checks the
        # order and returns the seats, each up to the BB.
        return dict.fromkeys(order, bb) if heads_up else None
    small, big = order[(button + 1) % n], order[(button + 2) % n]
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
            complete = history_events.start_complete(events)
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
    # Heads-up who posted which blind is unproven, but chips above the BB are voluntary for
    # either seat (review 2026-11-22). posted_blinds stays None there: nothing is deferred.
    posted = _blinds(order, dealer, bb, heads_up=True)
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


def posted_blinds(order, dealer, bb):
    """{seat: its compulsory blind} for the dealt order, or None when the order is unproven."""
    return _blinds(order, dealer, bb)


def seat_changed(events):
    """A seat changed hands in this preflop prefix: the current order may not describe the blinds."""
    return any(
        history_events.is_observation_gap(event)
        and event.get("reason") in IDENTITY_GAPS
        for event in events
        if event.get("street") in (None, "preflop")
    )


# Gaps that cannot hide a voluntary preflop payment of the seat they name: cards leaving a seat is how
# a fold shows before its badge, and ambiguous action names still read every bet.
FOLD_SAFE_GAPS = ("cards_disappeared", "ambiguous_actions")


def untouched(events, order, posted):
    """Opponents proven still to act in this prefix: no action, no gap of theirs, and the last
    snapshot shows them holding cards without a fold badge, their bet read at most their blind.
    Posting a blind is no action: the journal records it as an unknown contribution up to the blind.
    An unread or missing bet proves nothing: the player may have limped before our first frame; a
    seat already folded when we started watching may have limped or raised first (reviews 2026-11-16)."""
    seats = {seat for seat in order if seat != "ME"}
    bets, live = {}, {}
    for event in events:
        if event.get("street") not in (None, "preflop"):
            continue
        kind = event.get("type")
        if kind in ("snapshot", "hand_start"):
            records = event.get("seats") if kind == "snapshot" else event.get("players")
            for seat in seats:
                record = ((records or {}).get(seat)) or {}
                bets[seat] = _bet_interval(record)
                live[seat] = (
                    record.get("cards") is True and record.get("badge") != "fold"
                )
        elif kind == "action":
            seat = event.get("seat")
            blind = (
                event.get("action") == "contribution"
                and _amount(event.get("to"))
                and event["to"] <= posted.get(seat, 0)
            )
            if not blind:
                seats.discard(seat)
        elif history_events.is_observation_gap(event) and not _blind_gap(event, posted):
            seats -= _affected(event, order)
    return {
        seat
        for seat in seats
        if live.get(seat)
        and bets.get(seat) is not None
        and bets[seat][1] <= posted.get(seat, 0)
    }


def _blind_gap(event, posted):
    """A gap that only records posted blinds: names read ambiguously, or an action up to a blind."""
    reason = event.get("reason")
    if reason in FOLD_SAFE_GAPS:
        return True
    to = event.get("to")
    return (
        reason == "unknown_action"
        and _amount(to)
        and to <= posted.get(event.get("seat"), 0)
    )


def _names(event, seat):
    """A gap concerns the seat it names, the seats it lists, or else the whole table."""
    if event.get("seat") is not None:
        return event["seat"] == seat
    listed = event.get("seats")
    if isinstance(listed, (list, tuple, set)):
        return seat in listed
    return True


# Gaps the journal writes after the next street's start when the preflop's end was not seen.
CLOSE_GAPS = ("street_end_unobserved", "skipped_street")


def _preflop_closed(rest):
    """The preflop's end was observed: the next street is the flop, with no unseen end or skipped
    street among the street/gap events that open it (they may follow the street event itself)."""
    for event in rest:
        kind = event.get("type")
        if kind == "street":
            if event.get("street") != "flop":
                return False
        elif kind == "gap":
            if event.get("reason") in CLOSE_GAPS:
                return False
        else:
            return True
    return True


def after_decision(events, seat, posted, clean, after_seq):
    """(vpip, pfr) of one opponent from the preflop after our first decision, or None if unproven.

    posted is the seat's compulsory blind (0 for others). Entry is an observed call/raise, a visible
    bet above the blind, or a contribution above it whose kind is unknown (then pfr stays unknown). A
    fold proves vpip=False only for a seat untouched before our decision (`clean`) with no chip of
    unknown size before it (a contribution up to the blind is compulsory). After a call the rest of
    the preflop is read: no raise, no gap of the seat and an observed close (the flop opening cleanly,
    or the seat's own later fold) give pfr=False. Any other gap of the seat before the proof
    leaves it unknown in both directions: a gap that only blocked folds would select callers and
    manufacture stations."""
    entered = called = pfr_unknown = doubtful = closed = False
    for index, event in enumerate(events):
        if event.get("seq", 0) <= after_seq:
            continue
        if event.get("street") not in (None, "preflop"):
            closed = _preflop_closed(events[index:])
            break
        kind = event.get("type")
        if kind == "snapshot":
            record = (event.get("seats") or {}).get(seat) or {}
            interval = _bet_interval(record)
            if interval is not None and interval[0] > posted:
                entered = True
            elif record.get("badge") == "fold" and record.get("cards") is not True:
                if entered:
                    closed = True  # its own fold ends the seat's preflop
                    break
                return (False, False) if clean and not doubtful else None
        elif kind == "action" and event.get("seat") == seat:
            action = event.get("action")
            if event.get("certainty") not in ("observed", "inferred"):
                to = event.get("to")
                if not _amount(to):
                    doubtful = True  # chips of unknown size may be voluntary
                elif to > posted:
                    entered = pfr_unknown = True
                continue
            if action == "raise":
                return True, True
            if action == "call":
                entered = called = True
            elif action == "fold":
                if entered:
                    closed = True
                    break
                return (False, False) if clean and not doubtful else None
        elif history_events.is_observation_gap(event) and _names(event, seat):
            if not _blind_gap(event, {seat: posted}):
                return (True, None) if entered else None
    if not entered:
        return None
    # A hand that ends before a flop is seen (hand_end) proves no close: a raise may be unseen.
    return True, (False if called and closed and not pfr_unknown else None)
