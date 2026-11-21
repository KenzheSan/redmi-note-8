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


def _blind_seats(snapshot):
    """Return compulsory blind positions only with an explicit unique order."""
    order, seats = snapshot.get("seat_order"), snapshot.get("seats")
    dealer = snapshot.get("dealer")
    if (
        not isinstance(order, list)
        or not all(isinstance(seat, str) and seat for seat in order)
        or len(set(order)) != len(order)
        or not isinstance(seats, dict)
        or len(seats) < 2
        or any(not isinstance(record, dict) for record in seats.values())
        or any(seat not in order for seat in seats)
        or not isinstance(dealer, str)
        or dealer not in seats
    ):
        return None
    occupied = [seat for seat in order if seat in seats]
    button = occupied.index(dealer)
    if len(occupied) == 2:
        return dealer, occupied[(button + 1) % 2]
    return (
        occupied[(button + 1) % len(occupied)],
        occupied[(button + 2) % len(occupied)],
    )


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
        return None  # an unread dealt seat could sit between the blinds and the button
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


def blind_seats(snapshot):
    """(small blind, big blind) seats by the explicit seat order and dealer, or None."""
    return _blind_seats(snapshot)


def proves_blinds(snapshot):
    """The frame shows the posted blinds and nothing else, by the same proof as recover()."""
    if (
        not isinstance(snapshot, dict)
        or snapshot.get("board") != []
        or snapshot.get("side_pots")
    ):
        return False
    bb = snapshot.get("bb")
    if not isinstance(bb, int) or isinstance(bb, bool) or bb <= 0 or bb % 2:
        return False
    positions = _blind_seats(snapshot)
    return positions is not None and _proved(snapshot, *positions, bb)


def _proved(snapshot, small, big, bb):
    posted = {small: bb // 2, big: bb}
    next_action = {small: bb, big: 2 * bb}
    for seat, record in snapshot["seats"].items():
        stack, bet = _interval(record, "stack"), _interval(record, "bet")
        if (
            record.get("cards") is not True
            or record.get("badge") is not None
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
    # With every other bet exactly zero, SB can next call to BB; BB can
    # next raise to 2BB. A strictly positive raw remainder excludes short
    # all-ins between these values. Raises need not be multiples of BB.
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
