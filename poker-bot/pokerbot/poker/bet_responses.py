"""Diagnostic first responses to locally proven bets, including partial hands.

These counters describe visible opportunities only. They never authorize a
strategy action, infer a bluff, or prove calls with worse hands.
"""

from pokerbot.poker import history_events, opponent_actions, opponent_responses

STREETS = ("flop", "turn", "river")
BANDS = (*opponent_responses.BANDS, "unknown_size")
MODES = ("heads_up", "multiway")
COUNTERS = ("opportunities", "fold", "call", "raise", "unknown")
KEYS = tuple("|".join((s, b, m)) for s in STREETS for b in BANDS for m in MODES)


def _valid_containers(events):
    """Malformed identity/all-in containers cannot prove an eligible opponent."""
    for event in events:
        if not isinstance(event, dict):
            return False
        for field in ("type", "seat", "street", "hand_id"):
            value = event.get(field)
            if value is not None and not isinstance(value, str):
                return False
        if event.get("frame") is not None and type(event["frame"]) is not int:
            return False
        kind = event.get("type")
        if (
            kind == "gap"
            and event.get("seats") is not None
            and (
                not isinstance(event["seats"], (list, tuple))
                or not all(isinstance(seat, str) for seat in event["seats"])
            )
        ):
            return False
        if kind in ("hand_start", "snapshot"):
            for field in ("players", "seats"):
                if field in event and (
                    not isinstance(event[field], dict)
                    or not all(isinstance(rec, dict) for rec in event[field].values())
                ):
                    return False
        lists = (
            ("all_in",)
            if kind == "snapshot"
            else (("confirmed",) if kind == "all_in_status" else ())
        )
        for field in lists:
            value = event.get(field, [])
            if not isinstance(value, (list, tuple)) or not all(
                isinstance(seat, str) for seat in value
            ):
                return False
        if kind == "snapshot" and not isinstance(event.get("all_in_states", {}), dict):
            return False
    return True


def _recovered_gap(event, wagers, actions, invalid_frames):
    key = event.get("frame"), event.get("street")
    return (
        event.get("reason") == "ambiguous_actions"
        and event.get("seats")
        and key not in invalid_frames
        and set(event["seats"])
        <= {
            e.get("seat")
            for e in wagers.get(key, [])
            if e.get("sequence") is True
            and e["seq"] in actions
            and actions[e["seq"]]["trusted"]
        }
    )


def _record(profiles, identity, key, action):
    profile = profiles.setdefault(identity, {"hands": 1, "responses": {}})
    row = profile["responses"].setdefault(key, dict.fromkeys(COUNTERS, 0))
    row["opportunities"] += 1
    row[action if action in ("fold", "call", "raise") else "unknown"] += 1


def _ordered_frame(proof):
    """A multi-wager capture needs both its sequence proof and seating anchor."""
    before, after = proof["before"], proof["after"]
    order, actor = after.get("seat_order"), after.get("actor")
    return (
        isinstance(order, list)
        and all(isinstance(n, str) for n in order)
        and len(order) == len(set(order))
        and actor in order
        and before.get("seat_order") == order
    )


def _band(event, proof):
    seat = event.get("seat")
    if any(
        snapshot.get("seats", {}).get(seat, {}).get("bet_exact") is False
        or snapshot.get("seats", {}).get(seat, {}).get("bet_step", 1) != 1
        for snapshot in (proof["before"], proof["after"])
    ):
        return "unknown_size"
    return opponent_responses.size_band(event) or "unknown_size"


def _all_in(snapshot):
    return set(snapshot.get("all_in", [])) | {
        seat
        for seat, rec in snapshot.get("seats", {}).items()
        if rec.get("badge") == "allin"
        or rec.get("stack") == 0
        or snapshot.get("all_in_states", {}).get(seat) == "all_in"
    }


def _offer(event, proof, folded, allin, hero):
    before = proof["before"]
    seats = before.get("seats", {})
    actor = event.get("seat")
    active = {seat for seat, rec in seats.items() if rec.get("cards") is True} - folded
    # Unknown card presence cannot establish heads-up versus multiway.
    if (
        actor not in active
        or not _ordered_frame(proof)
        or not active <= set(proof["after"]["seat_order"])
        or proof["after"].get("actor") not in active - {actor}
        or len(active) < 2
        or any(rec.get("cards") not in (True, False) for rec in seats.values())
        or type(event.get("to")) is not int
        or event["to"] <= 0
    ):
        return {}
    mode = "heads_up" if len(active) == 2 else "multiway"
    key = "|".join((event["street"], _band(event, proof), mode))
    excluded = allin | _all_in(before) | {actor, hero}
    return {
        seat: (identity, key)
        for seat, identity in proof["identities"].items()
        if seat in active - excluded
    }


def collect(events, hero="ME"):
    """Collect one finished hand; gaps and unresolved first responses stay unknown.

    Each new proven raise replaces offers that have not yet been answered.
    Bet types and labels require adjacent snapshots on the same valid board;
    exact size requires the existing financial-context proof as well.
    """
    events = tuple(events)
    if not _valid_containers(events):
        return {}
    evidence = opponent_actions.adjacent_evidence(events, hero)
    if not evidence:
        return {}
    actions = evidence["actions"]
    wagers, frame_actions = {}, {}
    for event in evidence["events"]:
        if event.get("type") == "action":
            key = event.get("frame"), event.get("street")
            frame_actions.setdefault(key, []).append(event)
            if event.get("action") not in ("fold", "check"):
                wagers.setdefault(key, []).append(event)
    invalid_frames = {
        key
        for key, batch in frame_actions.items()
        if len(batch) > 1
        and any(e.get("action") in ("bet", "raise") for e in batch)
        and (
            not all(e.get("sequence") is True for e in batch)
            or not all(
                e["seq"] in actions
                and _ordered_frame(actions[e["seq"]]["frame"])
                and actions[e["seq"]]["frame"]["after"].get("actor")
                not in {other.get("seat") for other in batch}
                for e in batch
            )
        )
    }
    gapped_frames = {
        (e.get("frame"), e.get("street"))
        for e in evidence["events"]
        if history_events.is_observation_gap(e)
        and not _recovered_gap(e, wagers, actions, invalid_frames)
    }
    profiles, pending, folded, allin = {}, {}, set(), set()
    street, origin, response_order = None, None, []

    def flush(seats=None):
        for seat in list(pending) if seats is None else list(seats & pending.keys()):
            identity, key = pending.pop(seat)
            _record(profiles, identity, key, "unknown")

    for event in history_events.ordered_wagers(evidence["events"]):
        kind = event.get("type")
        if kind in ("street", "snapshot") and event.get("street") != street:
            flush()
            street = event.get("street")
        if history_events.is_observation_gap(event):
            if not _recovered_gap(event, wagers, actions, invalid_frames):
                flush()
        elif kind == "all_in_status":
            allin = set(event.get("confirmed", []))
        elif kind == "snapshot":
            frame = evidence["frames"].get(event["seq"], {})
            identities = frame.get("identities", {})
            actor = event.get("actor")
            if pending and actor == origin:
                flush()
            elif pending and actor in response_order:
                flush(set(response_order[: response_order.index(actor)]))
            # Vanishing cards/labels prove neither a fold nor a call.
            flush(
                {
                    seat
                    for seat, (identity, _) in pending.items()
                    if identities.get(seat) != identity
                    or event.get("seats", {}).get(seat, {}).get("cards") is not True
                }
            )
        elif kind == "action" and event.get("street") in STREETS:
            seat, action = event.get("seat"), event.get("action")
            proof = actions.get(event["seq"])
            trusted = bool(
                proof
                and proof["trusted"]
                and (event.get("frame"), event.get("street")) not in invalid_frames
                and (event.get("frame"), event.get("street")) not in gapped_frames
            )
            if seat in pending:
                identity, key = pending.pop(seat)
                known = trusted and proof["identity"] == identity
                _record(profiles, identity, key, action if known else "unknown")
            if not trusted:
                # An unread action can change the price/order for every pending seat.
                flush()
                continue
            if action == "fold":
                folded.add(seat)
            if event.get("allin") is True:
                allin.add(seat)
            if (
                trusted
                and action in ("bet", "raise")
                and (event.get("frame"), event.get("street")) not in gapped_frames
            ):
                offered = _offer(event, proof["frame"], folded, allin, hero)
                order = proof["frame"]["after"].get("seat_order", [])
                if offered:
                    origin = seat
                    at = order.index(seat)
                    response_order = order[at + 1 :] + order[:at]
                # Earlier unresponded offers are superseded, never fake folds/calls.
                flush(pending.keys() - offered.keys())
                pending.update(offered)
    flush()
    return profiles


def merge(previous, sample):
    """Return bounded counters without retaining events or aliasing either input."""
    result = {
        "hands": previous.get("hands", 0) + sample.get("hands", 0),
        "responses": {},
    }
    for key in KEYS:
        before = previous.get("responses", {}).get(key, {})
        after = sample.get("responses", {}).get(key, {})
        if before or after:
            result["responses"][key] = {
                name: before.get(name, 0) + after.get(name, 0) for name in COUNTERS
            }
    return result
