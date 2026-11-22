"""Pure, conservative response opportunities from completed labelled hand histories."""

from collections import defaultdict
from copy import deepcopy

from pokerbot.poker import history_events, players

STREETS = ("preflop", "flop", "turn", "river")
BANDS = ("<=1/3", "1/3..2/3", ">2/3")


def dealt_identities(events, identities):
    """{seat: identity} without the players proven to sit out this hand (review 2026-11-22: a
    sitting-out label got seen/hands for a deal it was not in)."""
    out = history_events.sitting_out_seats(events)
    return {seat: identity for seat, identity in identities.items() if seat not in out}


def complete(events):
    """A closed recording alone does not prove that every action was observed."""
    starts = [e for e in events if e.get("type") == "hand_start"]
    ends = [e for e in events if e.get("type") == "hand_end"]
    return (
        len(starts) == 1
        and history_events.start_complete(events)
        and len(ends) == 1
        and ends[0].get("finished") is True
        and ends[0].get("partial") is False
        and not any(history_events.is_observation_gap(e) for e in events)
    )


def size_band(event):
    """Bet/pot, or raise increment/pot after call; exact integer boundaries."""
    size = event.get("sizing") or {}
    if (
        size.get("known") is not True
        or event.get("rounded")
        or event.get("certainty") not in ("observed", "inferred")
        or event.get("action") not in ("bet", "raise")
        or any(
            type(size.get(k)) is not int
            for k in ("pot_before", "prior_bet", "previous_to")
        )
        or any(type(event.get(k)) is not int for k in ("amount", "to"))
    ):
        return None
    pot, paid = size["pot_before"], event["amount"]
    prior, previous, total = size["prior_bet"], size["previous_to"], event["to"]
    if pot <= 0 or paid <= 0 or prior < 0 or prior > previous or paid != total - prior:
        return None
    if total <= previous or (event["action"] == "bet" and previous != 0):
        return None
    if event["action"] == "raise":
        paid, pot = total - previous, pot + previous - prior
    return (
        BANDS[0] if paid * 3 <= pot else BANDS[1] if paid * 3 <= pot * 2 else BANDS[2]
    )


def _counts():
    return {"opportunities": 0, "fold": 0, "call": 0, "raise": 0, "unknown": 0}


def _profile():
    return {"hands": 0, "responses": {}, "after_check": {}}


def _response(profile, key, action):
    row = profile["responses"].setdefault(key, _counts())
    row["opportunities"] += 1
    row[action if action in ("fold", "call", "raise") else "unknown"] += 1


def _check(profile, key, action):
    row = profile["after_check"].setdefault(
        key, {"opportunities": 0, "bet": 0, "check": 0, "unknown": 0}
    )
    row["opportunities"] += 1
    row[action if action in ("bet", "check") else "unknown"] += 1


def after_hero(order, dealer, active, hero):
    """Postflop order is clockwise from the button, including heads-up."""
    if (
        not isinstance(order, (list, tuple))
        or len(order) != len(set(order))
        or dealer not in order
        or hero not in order
        or not active <= set(order)
    ):
        return None
    button = order.index(dealer)
    rotation = list(order[button + 1 :]) + list(order[: button + 1])
    active_order = [seat for seat in rotation if seat in active]
    if hero not in active_order:
        return None
    return active_order[active_order.index(hero) + 1 :]


def collect(events, hero="ME"):
    """Return per-label counts; never manufacture a fold from an absent response.

    Opportunities are stratified by street, size and heads-up/multiway. A later
    raise replaces an offer a player has not yet answered. Partial/gapped hands
    contribute no rates. Unresolved eligible responses keep an unknown counter.
    """
    events = sorted(events, key=lambda e: e.get("seq", 0))
    if not complete(events):
        return {"profiles": {}, "skipped": "incomplete_or_gapped_hand"}
    by_frame = defaultdict(list)
    for event in events:
        if event.get("type") == "action" and event.get("frame") is not None:
            by_frame[event["frame"]].append(event)
    for actions in by_frame.values():
        if (
            len(actions) > 1
            and not all(event.get("sequence") is True for event in actions)
            and not all(event.get("action") == "fold" for event in actions)
        ):
            # Event serialization order cannot establish who answered which bet.
            return {"profiles": {}, "skipped": "action_order_unknown"}
    start = next(e for e in events if e.get("type") == "hand_start")
    seats = start.get("players", {})
    # A start that awaited the blinds is dealt as on the blinds frame: cards may arrive after the
    # first frame (review 2026-11-22).
    posted = next((e for e in events if e.get("type") == "blinds_posted"), {})
    dealt = (
        set(posted["dealt"])
        if "dealt" in posted
        else {n for n, rec in seats.items() if rec.get("cards") is True}
    )
    # A player proven to sit out was not in this hand (review 2026-11-22).
    identities = players.history_identities(
        events, hero, outside=history_events.sitting_out_seats(events)
    )
    if identities is None:
        return {"profiles": {}, "skipped": "ambiguous_identity"}
    observed_folds = set()
    for event in events:
        if (
            event.get("type") == "action"
            and event.get("action") == "fold"
            and event.get("certainty") in ("observed", "inferred")
        ):
            observed_folds.add(event.get("seat"))
        if event.get("type") == "snapshot":
            if any(
                rec.get("badge") == "fold"
                and rec.get("cards") is False
                and seat in dealt
                and seat not in observed_folds
                for seat, rec in event.get("seats", {}).items()
            ):
                # The fold is proven, but its order relative to wagers is not.
                return {"profiles": {}, "skipped": "snapshot_fold_without_action"}
    profiles = {identity: _profile() for identity in identities.values()}
    for profile in profiles.values():
        profile["hands"] = 1
    active = set(dealt)
    allin, pending, checks = set(), {}, set()
    order, dealer = None, start.get("dealer")
    check_order, check_key = [], None
    street = start.get("street") or "preflop"
    mode = "heads_up" if len(active) == 2 else "multiway"

    def flush():
        for seat, key in pending.items():
            _response(profiles[identities[seat]], key, "unknown")
        for seat in checks:
            _check(profiles[identities[seat]], check_key, "unknown")
        pending.clear()
        checks.clear()

    for event in events:
        kind = event.get("type")
        if kind == "street":
            flush()
            street = event.get("street")
        elif kind == "snapshot":
            order = event.get("seat_order")
            if event.get("dealer") != dealer:
                order = None
        elif kind == "all_in_status":
            allin = set(event.get("confirmed", []))
        elif kind == "action":
            seat, action = event.get("seat"), event.get("action")
            trusted = event.get("certainty") in (
                "observed",
                "inferred",
            ) and not event.get("rounded")
            if seat in pending:
                exact = (
                    action == "fold" or (event.get("sizing") or {}).get("known") is True
                )
                _response(
                    profiles[identities[seat]],
                    pending.pop(seat),
                    action if trusted and exact else "unknown",
                )
            if checks and seat in check_order:
                for earlier in check_order[: check_order.index(seat)]:
                    if earlier in checks:
                        _check(profiles[identities[earlier]], check_key, "unknown")
                        checks.discard(earlier)
            if seat in checks:
                exact = action == "check" or size_band(event) is not None
                _check(
                    profiles[identities[seat]],
                    check_key,
                    action if trusted and exact else "unknown",
                )
                checks.discard(seat)
            if action == "fold" and trusted:
                active.discard(seat)
            if action in ("bet", "raise"):
                checks.clear()
                band = size_band(event) or "unknown_size"
                mode = "heads_up" if len(active) == 2 else "multiway"
                key = "|".join((street or "unknown", band, mode))
                for other in active - allin - {seat, hero}:
                    pending[other] = key
            elif (
                seat == hero
                and action == "check"
                and trusted
                and street in ("flop", "turn", "river")
            ):
                flush()
                mode = "heads_up" if len(active) == 2 else "multiway"
                check_order = after_hero(order, dealer, active, hero) or []
                check_key = street + "|" + mode
                checks = (set(check_order) - allin) & identities.keys()
    flush()
    return {"profiles": profiles, "skipped": None}


def merge(profiles, observations):
    """Return new aggregates, suitable for a decision-prefix accumulator."""
    result = deepcopy(profiles)
    for identity, sample in observations.items():
        profile = result.setdefault(identity, _profile())
        profile["hands"] += sample.get("hands", 0)
        for field in ("responses", "after_check"):
            for key, row in sample.get(field, {}).items():
                target = profile[field].setdefault(key, dict.fromkeys(row, 0))
                for metric, count in row.items():
                    target[metric] = target.get(metric, 0) + count
    return result


def aggregate(rows):
    """Gather completed journal hands in their stored chronological order."""
    hands = defaultdict(list)
    for event in rows:
        if not event.get("dry_run") and event.get("hand_id"):
            hands[event["hand_id"]].append(event)
    profiles, skipped = {}, defaultdict(int)
    for events in hands.values():
        observation = collect(events)
        profiles = merge(profiles, observation["profiles"])
        if observation["skipped"]:
            skipped[observation["skipped"]] += 1
    return {"profiles": profiles, "skipped": dict(skipped)}
