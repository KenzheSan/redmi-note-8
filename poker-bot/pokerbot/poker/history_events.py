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
