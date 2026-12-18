"""Conservative recovery of compulsory posted blinds from one raw snapshot."""

from copy import deepcopy

from pokerbot.poker.amounts import bounds


def _interval(record, field):
    """Validate raw precision, including the legacy pot_step-only contract."""
    step = record.get(field + "_step", 1)
    interval = bounds(record.get(field), step)
    exact = record.get(field + "_exact", step == 1 if field == "pot" else True)
    if (
        interval is None
        or (exact is not True and exact is not False)
        or exact != (step == 1)
    ):
        return None
    return interval


def sitting_out(record):
    """A seated player outside the deal: no cards, no badge and nothing in front of the seat."""
    return (
        record.get("cards") is False
        and record.get("badge") is None
        and _interval(record, "bet") == (0, 0)
    )


def _blind_seats(snapshot, out=frozenset()):
    """Return compulsory blind positions only with an explicit unique order.

    Positions count the seats dealt in (cards shown). A seated player without cards takes none
    only when `out` proves it sat out before the blinds (journal 18-22.11: 448 hands had one;
    counting it moved the blinds) and it still shows nothing: on a frame with both blinds a fresh
    fold also shows no cards before its badge (review 2026-11-22). The button must be dealt in:
    32 first frames read it on a leaving seat and the next frame moved it."""
    order, seats = snapshot.get("seat_order"), snapshot.get("seats")
    dealer = snapshot.get("dealer")
    if (
        not isinstance(order, list)
        or not all(isinstance(seat, str) and seat for seat in order)
        or len(set(order)) != len(order)
        or not isinstance(seats, dict)
        or any(not isinstance(record, dict) for record in seats.values())
        or any(seat not in order for seat in seats)
        or not isinstance(dealer, str)
    ):
        return None
    dealt = [seat for seat in order if seats.get(seat, {}).get("cards") is True]
    if (
        len(dealt) < 2
        or dealer not in dealt
        or any(
            seat not in out or not sitting_out(seats[seat])
            for seat in seats
            if seat not in dealt
        )
    ):
        return None
    button = dealt.index(dealer)
    if len(dealt) == 2:
        return dealer, dealt[(button + 1) % 2]
    return (
        dealt[(button + 1) % len(dealt)],
        dealt[(button + 2) % len(dealt)],
    )


def unresolved_sit_out(events, dealt):
    """A contradicted exclusion needs direct evidence that the seat was dealt in."""
    return any(
        e.get("type") == "gap"
        and e.get("reason") == "sitting_out_contradicted"
        and not set(e.get("seats") or ()).issubset(dealt)
        for e in events
    )


def first_blind_button(events, dealt, *, fallback=None):
    """Prefer preflop blind evidence. A disputed roster invalidates even a confirmed chip."""
    if unresolved_sit_out(events, dealt):
        return None
    for event in events:
        if event.get("type") != "snapshot":
            continue
        if event.get("board") or event.get("street", "preflop") != "preflop":
            break
        button = button_from_blinds(event, dealt)
        if button is not None:
            return button
    return fallback


def button_from_blinds(snapshot, dealt):
    """The button proven by posted blinds in one raw snapshot, or None.

    Exactly one seat of the deal shows the small blind (its interval holds BB/2 and stays below BB),
    and the next seat of the deal has at least the big blind; the button is the seat before the small
    blind, or the small blind itself heads-up. Limpers bet a full BB, so they cannot look like the
    small blind. Any unread bet of a dealt seat proves nothing."""
    order, seats, bb = (
        snapshot.get("seat_order"),
        snapshot.get("seats"),
        snapshot.get("bb"),
    )
    if (
        not isinstance(order, list)
        or not isinstance(seats, dict)
        or not isinstance(bb, int)
        or isinstance(bb, bool)
        or bb < 2
    ):
        return None
    if any(seat not in seats for seat in dealt if seat in order):
        return None
    deal = [seat for seat in order if seat in dealt]
    if len(deal) < 2:
        return None
    blinds = {bb // 2, (bb + 1) // 2}
    bets = {}
    for seat in deal:
        record = seats[seat]
        interval = _interval(record, "bet") if isinstance(record, dict) else None
        if interval is None:
            return None
        bets[seat] = interval
    small = [
        seat
        for seat, (low, high) in bets.items()
        if any(low <= blind <= high for blind in blinds) and high < bb
    ]
    if len(small) != 1:
        return None
    i = deal.index(small[0])
    low, high = bets[deal[(i + 1) % len(deal)]]
    if low <= max(blinds) or high < bb:
        return None
    return small[0] if len(deal) == 2 else deal[i - 1]


def blind_seats(snapshot, out=frozenset()):
    """(small blind, big blind) seats by the explicit seat order and dealer, or None; `out` are
    the seats proven to sit out (see _blind_seats)."""
    return _blind_seats(snapshot, out)


def proves_blinds(snapshot, out=frozenset()):
    """The frame shows the posted blinds and nothing else, by the same proof as recover(); `out`
    are the seats proven to sit out before the blinds (recover() has none)."""
    if (
        not isinstance(snapshot, dict)
        or snapshot.get("board") != []
        or snapshot.get("side_pots")
    ):
        return False
    bb = snapshot.get("bb")
    if not isinstance(bb, int) or isinstance(bb, bool) or bb <= 0 or bb % 2:
        return False
    positions = _blind_seats(snapshot, out)
    return positions is not None and _proved(snapshot, *positions, bb)


def _proved(snapshot, small, big, bb):
    posted = {small: bb // 2, big: bb}
    next_action = {small: bb, big: 2 * bb}
    for seat, record in snapshot["seats"].items():
        if record.get("cards") is not True:
            continue
        stack, bet = _interval(record, "stack"), _interval(record, "bet")
        if (
            record.get("badge") is not None
            or stack is None
            or stack[0] <= 0
            or bet is None
        ):
            return False
        if seat not in posted:
            if bet != (0, 0):
                return False
        elif not (bet[0] <= posted[seat] <= bet[1] and bet[1] < next_action[seat]):
            return False
    pot = _interval(snapshot, "pot")
    return pot is not None and pot[0] <= bb + bb // 2 <= pot[1]


def recover(snapshot):
    """Return a deep copy and prove only initial blinds, without antes.

    Any missing, conflicting or ambiguous evidence leaves the copy unchanged.
    Stacks remain raw; their positive lower bounds only rule out short all-ins.
    """
    normalized, recoveries = deepcopy(snapshot), []
    if (
        not isinstance(snapshot, dict)
        or snapshot.get("board") != []
        or snapshot.get("side_pots")
    ):
        return normalized, recoveries
    bb = snapshot.get("bb")
    if not isinstance(bb, int) or isinstance(bb, bool) or bb <= 0 or bb % 2:
        return normalized, recoveries
    positions = _blind_seats(snapshot)
    if positions is None or not _proved(snapshot, *positions, bb):
        return normalized, recoveries
    small, big = positions
    for seat, field, value, reason in (
        (small, "bet", bb // 2, "posted_blind"),
        (big, "bet", bb, "posted_blind"),
        (None, "pot", bb + bb // 2, "posted_blind_pot"),
    ):
        raw = snapshot if seat is None else snapshot["seats"][seat]
        if raw.get(field + "_step", 1) == 1:
            continue
        target = normalized if seat is None else normalized["seats"][seat]
        target.update({field: value, field + "_exact": True, field + "_step": 1})
        recoveries.append(
            {
                "seat": seat,
                "field": field,
                "before": raw[field],
                "value": value,
                "step": raw[field + "_step"],
                "reason": reason,
            }
        )
    normalized["at_start"] = True
    return normalized, recoveries
