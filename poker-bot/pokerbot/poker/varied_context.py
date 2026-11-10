"""Read already accepted hand evidence for optional postflop lines."""

from pokerbot.poker import history_events, opponent_responses


def _checked_flop(events, board, opponent):
    streets = [
        e for e in events if e.get("type") == "street" and e.get("street") == "flop"
    ]
    if len(streets) != 1 or streets[0].get("board") != board[:3]:
        return False
    actions = [
        e for e in events if e.get("type") == "action" and e.get("street") == "flop"
    ]
    if any(
        e.get("action") != "check"
        or e.get("certainty") != "observed"
        or e.get("to") != 0
        for e in actions
    ):
        return False
    if not any(e.get("seat") == opponent for e in actions):
        return False
    inputs = [
        e for e in events if e.get("type") == "input_sent" and e.get("street") == "flop"
    ]
    if any(e.get("action") != "check" for e in inputs):
        return False
    return bool(inputs) or any(e.get("seat") == "ME" for e in actions)


def extend(evidence, hand, *, identity_confirmed=False):
    """Keep missing observations explicit; never read another screen."""
    result = dict(
        evidence,
        hand_id=None,
        hero_first=False,
        history_complete=False,
        flop_checked=False,
        identity_confirmed=identity_confirmed,
    )
    snapshot = hand.previous if hand is not None else None
    if (
        not isinstance(snapshot, dict)
        or evidence.get("snapshot_time") is None
        or evidence["snapshot_time"] != snapshot.get("time")
        or evidence.get("board") != snapshot.get("board")
        or evidence.get("hole") != hand.hole
    ):
        return result
    result["hand_id"] = getattr(hand, "hand_id", None)
    result["history_complete"] = getattr(hand, "partial", True) is False and not any(
        history_events.is_observation_gap(e) for e in hand.events
    )
    opponents = evidence.get("opponents")
    if not isinstance(opponents, list) or not opponents:
        return result
    order = snapshot.get("seat_order")
    if isinstance(order, list) and all(isinstance(n, str) for n in order):
        after = opponent_responses.after_hero(
            order, evidence.get("dealer"), {"ME", *opponents}, "ME"
        )
        result["hero_first"] = after is not None and len(after) == len(opponents)
    if len(opponents) != 1:
        return result
    result["flop_checked"] = (
        result["history_complete"]
        and len(evidence["board"]) == 4
        and _checked_flop(hand.events, evidence["board"], opponents[0])
    )
    return result
