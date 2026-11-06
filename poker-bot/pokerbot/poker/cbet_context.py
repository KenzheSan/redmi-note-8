"""Read current-hand evidence for selective bets without inventing exact amounts."""

from pokerbot.poker import analysis, call_bounds, history_events, opponent_responses

MONEY_CONFLICTS = {
    "amount_conflict",
    "pot_mismatch",
    "bet_regressed",
    "all_in_closure_invalidated",
    "call_mismatch",
}


def _interval(record, field, recoveries, seat=None):
    matches = [
        r for r in recoveries if r.get("seat") == seat and r.get("field") == field
    ]
    if len(matches) > 1:
        return None
    source = matches[0] if matches else record
    value = source.get("before") if matches else record.get(field)
    step = source.get("step") if matches else record.get(field + "_step", 1)
    if type(value) is not int or type(step) is not int or step <= 0:
        return None
    if step > 1 and step * 100 > value:
        return None
    return call_bounds.interval(record, field, recoveries, seat)


def _checked(events, snapshot, opponent):
    street = {3: "flop", 4: "turn", 5: "river"}.get(len(snapshot["board"]))
    indices = [
        i
        for i, e in enumerate(events)
        if e.get("type") == "action" and e.get("street") == street
    ]
    if not indices or snapshot.get("actor") != "ME":
        return False
    index = indices[-1]
    last = events[index]
    return (
        last.get("seat") == opponent
        and last.get("action") == "check"
        and last.get("certainty") == "observed"
        and type(last.get("to")) is int
        and last["to"] == 0
        and not any(
            history_events.is_observation_gap(e) or e.get("type") == "input_sent"
            for e in events[index + 1 :]
        )
    )


def build(
    hand,
    hole,
    board,
    call,
    *,
    observed_at,
    dealer=None,
    aggressor=False,
    villain=None,
    attempted=False,
    call_known=True,
):
    """Use an explicitly proven dealer and bind other evidence to the accepted frame."""
    result = {
        "hole": list(hole),
        "board": list(board),
        "aggressor": aggressor,
        "dealer": dealer,
        "villain": villain,
        "attempted": attempted,
        "call": call,
        "call_known": False,
        "opponents": None,
        "last_to_act": False,
        "opponent_checked": False,
        "participation_known": False,
        "possible_all_in": None,
        "pot_bounds": None,
        "effective_bounds": None,
        "money_conflicts": [],
    }
    snapshot = hand.previous if hand is not None else None
    if (
        not isinstance(snapshot, dict)
        or observed_at is None
        or snapshot.get("time") != observed_at
        or snapshot.get("board") != list(board)
        or hand.hole != list(hole)
    ):
        return result
    opponents = analysis.showdown_opponents(hand)
    result["opponents"] = opponents
    if opponents is None or len(opponents) != 1:
        return result
    active = {"ME", opponents[0]}
    result["participation_known"] = not any(
        e.get("type") == "gap"
        and e.get("reason")
        in {"player_changed", "seat_left", "seat_joined", "cards_disappeared"}
        and (e.get("seat") in active or e.get("seat") is None)
        for e in hand.events
    )
    order = snapshot.get("seat_order")
    if isinstance(order, list) and all(isinstance(n, str) for n in order):
        result["last_to_act"] = (
            opponent_responses.after_hero(order, dealer, active, "ME") == []
        )
    result["opponent_checked"] = _checked(hand.events, snapshot, opponents[0])
    if result["opponent_checked"]:
        check = next(e for e in reversed(hand.events) if e.get("type") == "action")
        result["check_evidence"] = {
            key: check.get(key)
            for key in ("seq", "frame", "seat", "source", "certainty")
        }
    ledger = hand.pot_ledger
    result["money_conflicts"] = sorted(
        MONEY_CONFLICTS & set(ledger.context(call)["reasons"])
    )
    recovery = snapshot.get("amount_recovery", {})
    recoveries = recovery.get("recoveries", []) if isinstance(recovery, dict) else None
    if not isinstance(recoveries, list) or any(
        not isinstance(r, dict) for r in recoveries
    ):
        result["money_conflicts"].append("recovery_invalid")
        return result
    pot = _interval(snapshot, "pot", recoveries)
    result["pot_bounds"] = list(pot) if pot else None
    result["pot_source"] = (
        "recovered_interval"
        if any(r.get("field") == "pot" for r in recoveries)
        else "raw_exact"
        if pot and pot[0] == pot[1]
        else "rounded_interval"
    )
    records = snapshot["seats"]
    result["amount_recovery"] = recoveries
    result["source_steps"] = {
        n: {field: records[n].get(field + "_step", 1) for field in ("stack", "bet")}
        for n in sorted(active)
    }
    stacks = [_interval(records[n], "stack", recoveries, n) for n in active]
    bets = [_interval(records[n], "bet", recoveries, n) for n in active]
    result["call_known"] = (
        call_known is True
        and type(call) is int
        and call == 0
        and all(b == (0, 0) for b in bets)
    )
    if all(s is not None and s[0] > 0 for s in stacks):
        result["effective_bounds"] = [
            min(s[0] for s in stacks),
            min(s[1] for s in stacks),
        ]
        tracker = getattr(ledger, "all_in_status", None)
        result["possible_all_in"] = bool(
            ledger.all_in
            or getattr(ledger, "required", False)
            or getattr(tracker, "seen_hint", False)
            or snapshot.get("side_pots")
            or any(records[n].get("badge") == "allin" for n in active)
        )
    result["snapshot_time"] = observed_at
    return result
