"""Select game observations independently of their journal envelope."""

from copy import deepcopy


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


def raise_after_bet(events, street):
    """A proven bet followed by another seat's raise, without an observation gap."""
    bettor = None
    for event in events:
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
