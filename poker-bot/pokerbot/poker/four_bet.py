"""Local preflop raise evidence, independent of range-model completeness."""

from pokerbot.poker import amounts, history_events

MONEY_CONFLICTS = {
    "amount_conflict",
    "pot_mismatch",
    "bet_regressed",
    "call_mismatch",
    "all_in_closure_invalidated",
    "money_frame_deferred",
}
PREFLOP_CONFLICTS = MONEY_CONFLICTS - {"call_mismatch"}


def _bets(snapshot):
    if snapshot.get("amount_recovery", {}).get("conflicts"):
        return None
    result = {}
    for seat, record in snapshot.get("seats", {}).items():
        step = record.get("bet_step", 1)
        if record.get("bet_exact", True) is False and step == 1:
            return None
        bound = amounts.bounds(record.get("bet"), step)
        if bound is None:
            return None
        result[seat] = bound
    return result or None


def preflop_context(events, bb):
    """Prove raises from a blind-only anchor; unknown price increases invalidate it.

    Rounded calls below the current price and blind posting cannot hide raises.
    A collected final hero raise survives collection gaps, but never a later hero
    Call or an unidentified/unsupported gap. This does not repair range history.
    """
    if type(bb) is not int or bb <= 0:
        return None
    previous, price, raises, batch = None, (bb, bb), [], []
    closed = False
    for event in events:
        if event.get("street") not in (None, "preflop"):
            break
        if (
            event.get("type") == "input_sent"
            and event.get("action") == "call"
            and raises
            and raises[-1]["seat"] == "ME"
        ):
            return None
        if history_events.is_observation_gap(event) and event.get("reason") not in {
            "unknown_action",
            "ambiguous_actions",
            "cards_disappeared",
            "bet_decreased",
        }:
            return None
        batch.append(event)
        if event.get("type") != "snapshot":
            continue
        bets = _bets(event)
        if bets is None:
            return None
        if previous is None:
            if max(b[1] for b in bets.values()) > bb * 1.01:
                return None
        else:
            old = previous["seats"]
            if bets.keys() != old.keys() or event.get("dealer") != previous.get(
                "dealer"
            ):
                return None
            if any(old[n].get("label") != event["seats"][n].get("label") for n in bets):
                return None
            collected = all(
                bets[n] == (0, 0) for n, r in event["seats"].items() if r.get("cards")
            )
            if collected and raises:
                closed = True
            elif closed:
                return None
            else:
                before = price
                for action in history_events.ordered_wagers(batch):
                    if action.get("type") != "action" or action.get("action") not in (
                        "bet",
                        "raise",
                    ):
                        continue
                    seat = action.get("seat")
                    bound = bets.get(seat)
                    if (
                        action.get("certainty") not in ("observed", "inferred")
                        or bound is None
                        or action.get("to") != event["seats"][seat].get("bet")
                        or bound[0] <= price[1]
                        or raises
                        and raises[-1]["seat"] == seat
                    ):
                        return None
                    raises.append(dict(seat=seat, to=action["to"], bounds=bound))
                    price = bound
                maximum = max(bets.values(), key=lambda b: b[0])
                if maximum[0] > price[1]:
                    return None
                if raises and maximum[1] < price[0]:
                    return None
                for n, bound in bets.items():
                    prior = _bets(previous)[n]
                    if bound[1] < prior[0] and event["seats"][n].get("cards"):
                        return None
                    if bound[0] > before[1] and not any(
                        r["seat"] == n and r["to"] == event["seats"][n]["bet"]
                        for r in raises
                    ):
                        if not any(
                            a.get("seat") == n
                            and a.get("action") == "call"
                            and a.get("certainty") in ("observed", "inferred")
                            for a in batch
                        ):
                            return None
        previous, batch = event, []
    if previous is None or any(history_events.is_observation_gap(e) for e in batch):
        return None
    return dict(
        raises=raises,
        level=len(raises),
        last=raises[-1] if raises else None,
        hero_raised=any(r["seat"] == "ME" for r in raises),
        closed=closed,
        hero_bet=_bets(previous).get("ME", (0, 0))[0],
    )


def _stack_ceiling(snapshots, seat):
    """The most this seat can hold in the hand: its highest read of stack plus preflop bet."""
    totals = []
    for snapshot in snapshots:
        record = snapshot.get("seats", {}).get(seat) or {}
        stack = amounts.bounds(record.get("stack"), record.get("stack_step", 1))
        bet = amounts.bounds(record.get("bet"), record.get("bet_step", 1))
        if stack is not None and bet is not None:
            totals.append(stack[1] + bet[1])
    return max(totals, default=None)


def _raised_before_us(snapshots, bb):
    """An opponent had already bet above the big blind before our current bet.

    An unread bet counts, and so does a journal that starts after our bet: nothing shows what came first."""
    ours = (snapshots[-1]["seats"].get("ME") or {}).get("bet")
    for index, snapshot in enumerate(snapshots):
        seats = snapshot.get("seats", {})
        if (seats.get("ME") or {}).get("bet") == ours:
            return index == 0
        bets = [(rec or {}).get("bet") for seat, rec in seats.items() if seat != "ME"]
        if any(bet is None or bet > bb for bet in bets):
            return True
    return False


def _bet_bounds(snapshot, seat):
    record = snapshot.get("seats", {}).get(seat) or {}
    return amounts.bounds(record.get("bet"), record.get("bet_step", 1))


def _hides_a_raise(later, seat, price):
    """The seat's unread bet may be a raise unless its next read bet is within the price it faced."""
    reads = (_bet_bounds(snapshot, seat) for snapshot in later)
    known = next((bound for bound in reads if bound is not None), None)
    return known is None or known[0] > price


def _several_raisers(snapshots, bb):
    """Two opponents may each have opened a new bet level, even if their bets match now.

    A level belongs to the seats that show it first. One level is one raise; more levels are one player's
    only when each is proven his alone. An unread bet is a possible level of its seat."""
    price, owners = bb, []
    for index, snapshot in enumerate(snapshots):
        seats = snapshot.get("seats", {})
        bets = {seat: _bet_bounds(snapshot, seat) for seat in seats if seat != "ME"}
        ours = _bet_bounds(snapshot, "ME") or (0, 0)
        price = max(price, ours[1])
        read = {seat: bound for seat, bound in bets.items() if bound is not None}
        fresh = [bound for bound in read.values() if bound[0] > price]
        owners += {
            frozenset(n for n, b in read.items() if b[0] <= high and low <= b[1])
            for low, high in fresh
        }
        price = max([price, *(high for _, high in fresh)])
        later = snapshots[index + 1 :]
        owners += [
            {seat}
            for seat in bets.keys() - read.keys()
            if _hides_a_raise(later, seat, price)
        ]
    return len(owners) > 1 and any(
        len(level) > 1 or level != owners[0] for level in owners
    )


def lone_raise(events, bb, opponents, hero_raised):
    """The raise we face when a single opponent raised, with callers at most (agreed 2026-12-22).

    Every bet above the big blind, a folded player's too, must match the top bet or the raise we made
    ourselves: another level is a second raiser, also when he has matched the top bet since. `ceiling`
    bounds the effective stack from above, since eff_low is only a lower bound; `four_bet` marks a raise
    over our own 3-bet. An unread bet, a missing seat, a never read stack or our own bet above the big
    blind that the bot does not remember raising (a restart) gives None."""
    snapshots = [e for e in events if e.get("type") == "snapshot"]
    bets = _bets(snapshots[-1]) if snapshots else None
    if not bets or "ME" not in bets or snapshots[-1].get("board"):
        return None
    if not hero_raised and bets["ME"][0] > bb:
        return None
    seats = snapshots[-1]["seats"]
    live = [seat for seat in bets if seat != "ME" and seats[seat].get("cards")]
    if not live or len(live) != opponents:
        return None
    top = max((bets[seat] for seat in live), key=lambda bound: bound[0])
    levels = [top, bets["ME"]] if hero_raised else [top]
    if any(
        bound[0] > bb
        and not any(bound[0] <= high and low <= bound[1] for low, high in levels)
        for seat, bound in bets.items()
        if seat != "ME"
    ):
        return None
    if _several_raisers(snapshots, bb):
        return None
    hero = _stack_ceiling(snapshots, "ME")
    villains = [_stack_ceiling(snapshots, seat) for seat in live]
    if hero is None or None in villains:
        return None
    return dict(
        raise_to=top[1],
        ceiling=min(hero, max(villains)),
        four_bet=bool(hero_raised) and _raised_before_us(snapshots, bb),
    )
