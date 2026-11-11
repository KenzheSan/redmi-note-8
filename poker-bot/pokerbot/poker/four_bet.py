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
# An incomplete blind ledger reports call_mismatch in both reference hands.
# Preflop uses the fresh displayed Call; cold sizing also proves its total below.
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
            # All active bets disappeared together: collection, not a new price anchor.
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
                    return None  # an increase without a classified raise
                if raises and maximum[1] < price[0]:
                    return None  # partial collection / regression
                for n, bound in bets.items():
                    prior = _bets(previous)[n]
                    if bound[1] < prior[0] and event["seats"][n].get("cards"):
                        return None
                    # Unknown contributions cannot conceal another raise below a newly raised price.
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
