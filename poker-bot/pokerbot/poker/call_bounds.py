"""Prove a closing river call using displayed intervals, without inventing exact pots."""

from pokerbot.poker.amounts import bounds


def interval(record, field, recoveries=(), seat=None):
    """Keep the original precision of a recovered field for status/closure evidence."""
    recovery = next(
        (r for r in recoveries if r.get("seat") == seat and r.get("field") == field),
        None,
    )
    if recovery is not None:
        return bounds(recovery.get("before"), recovery.get("step"))
    step = record.get(field + "_step", 1)
    exact = record.get(field + "_exact", step == 1)
    if type(exact) is not bool or exact != (step == 1):
        return None
    return bounds(record.get(field), step)


def closing_river(hand, opponents, displayed, call):
    """Return conservative chip bounds only for a fully matched, uncapped river.

    With no short all-ins, different posted river prices differ by at least BB.
    Opponent intervals whose entire spread is less than BB therefore prove a
    single matched price. This does not turn any displayed amount into an exact
    contribution, and does not assume that full raises are multiples of BB.
    """
    snapshot = hand.previous
    ledger = hand.pot_ledger
    reasons = set(ledger.context(call)["reasons"])
    if (
        not isinstance(displayed, dict)
        or snapshot is None
        or len(snapshot.get("board", [])) != 5
        or snapshot.get("actor") != "ME"
        or not opponents
        or ledger.required
        or ledger.all_in
        or snapshot.get("side_pots")
        or displayed.get("call_known", True) is not True
        or type(call) is not int
        or call <= 0
        or reasons
        & {
            "amount_conflict",
            "pot_mismatch",
            "pot_unread",
            "bet_regressed",
            "all_in_closure_invalidated",
        }
        or ("call_mismatch" in reasons and ledger.initialized)
    ):
        return None
    bb = snapshot.get("bb")
    if type(bb) is not int or bb <= 0 or displayed.get("bb") != bb:
        return None
    pot = interval(displayed, "pot")
    price = interval(displayed, "call")
    recoveries = snapshot.get("amount_recovery", {}).get("recoveries", [])
    if pot is None or price is None or pot[0] <= 0 or price[0] <= 0:
        return None
    if pot != interval(snapshot, "pot", recoveries):
        return None
    if not price[0] <= call <= price[1]:
        return None
    seats = snapshot.get("seats", {})
    bets = {}
    stacks = {}
    for seat in ["ME"] + list(opponents):
        record = seats.get(seat, {})
        if record.get("cards") is not True or record.get("badge") in ("fold", "allin"):
            return None
        bets[seat] = interval(record, "bet", recoveries, seat)
        stacks[seat] = interval(record, "stack", recoveries, seat)
        if bets[seat] is None or stacks[seat] is None or stacks[seat][0] <= 0:
            return None
    target = (
        max(bets[n][0] for n in opponents),
        min(bets[n][1] for n in opponents),
    )
    spread = max(bets[n][1] for n in opponents) - min(bets[n][0] for n in opponents)
    if target[0] > target[1] or spread >= bb:
        return None
    own = bets["ME"]
    paid = max(price[0], target[0] - own[1]), min(price[1], target[1] - own[0])
    if (
        paid[0] <= 0
        or not paid[0] <= call <= paid[1]
        or paid[1] >= stacks["ME"][0]
        or pot[1] < sum(bets[n][0] for n in bets)
    ):
        return None
    return {
        "pot": list(pot),
        "call": list(paid),
        "matched_price": list(target),
        "reason": "matched_live_river",
    }


def apply(result, money_bounds, nominal_call):
    """Attach a lower EV bound; unit-pot equity and chip-valued outputs stay distinct."""
    if not result.get("known") or money_bounds is None:
        return
    share, error = result["equity"], result["stderr_equity"]
    pot_low = money_bounds["pot"][0]
    call_high = money_bounds["call"][1]
    result.update(
        scope="bounded_call",
        required=True,
        call_cost=nominal_call,
        call_ev=share * pot_low - (1 - share) * call_high,
        stderr_return=error * (pot_low + call_high),
        pot_odds=call_high / (pot_low + call_high),
        money_bounds=money_bounds,
        ev_bound="lower",
    )
