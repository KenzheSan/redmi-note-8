"""Prove that a rounded new-street pot cannot hide another legal payment."""

from pokerbot.poker.call_bounds import interval


def prove(ledger, current):
    """Use exact accepted totals plus the minimum possible unseen payment.

    This is deliberately limited to matched live players without all-in hints.
    A rounded pot agreeing with an old total alone is not closure evidence.
    """
    previous = ledger.last_good_raw
    if (
        previous is None
        or not ledger.initialized
        or ledger.awaiting_close
        or ledger.permanent
        or ledger.errors
        or ledger.required
        or ledger.all_in
        or not all(ledger.precise.values())
        or current.get("side_pots")
    ):
        return None
    seats = current.get("seats", {})
    old_seats = previous.get("seats", {})
    old_recoveries = previous.get("amount_recovery", {}).get("recoveries", [])
    new_recoveries = current.get("amount_recovery", {}).get("recoveries", [])
    bb = current.get("bb")
    if (
        seats.keys() != old_seats.keys()
        or seats.keys() != ledger.bets.keys()
        or type(bb) is not int
        or bb <= 0
        or previous.get("bb") != bb
        or any(
            interval(rec, "bet", new_recoveries, seat) != (0, 0)
            for seat, rec in seats.items()
        )
    ):
        return None
    total = sum(ledger._totals().values())
    pot = interval(current, "pot", new_recoveries)
    old_pot = interval(previous, "pot", old_recoveries)
    if (
        total <= 0
        or pot is None
        or old_pot is None
        or not pot[0] <= total <= pot[1]
        or not old_pot[0] <= total <= old_pot[1]
    ):
        return None
    target = max(ledger.bets.values(), default=0)
    available = []
    possible_decreases = []
    for seat, record in old_seats.items():
        if record.get("cards") is False and record.get("badge") == "fold":
            continue
        stack = interval(record, "stack", old_recoveries, seat)
        remaining = interval(seats[seat], "stack", new_recoveries, seat)
        if (
            record.get("cards") is not True
            or record.get("badge") in ("fold", "allin")
            or ledger.bets[seat] != target
            or stack is None
            or remaining is None
            or stack[0] <= 0
            or remaining[0] <= 0
            or max(stack[0], remaining[0]) > min(stack[1], remaining[1])
        ):
            return None
        available.append(stack[0])
        possible_decreases.append(stack[1] - remaining[0])
    if len(available) < 2:
        return None
    minimum_payment = min(bb, min(available))
    if pot[1] - total >= minimum_payment or any(
        decrease >= minimum_payment for decrease in possible_decreases
    ):
        return None
    return {
        "seat": None,
        "field": "pot",
        "before": current["pot"],
        "value": total,
        "step": current.get("pot_step", 1),
        "reason": "closed_street_contribution_sum",
        "min_unseen_payment": minimum_payment,
    }
