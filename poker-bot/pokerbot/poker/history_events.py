"""Select game observations independently of their journal envelope."""

from copy import deepcopy
from itertools import groupby

from pokerbot.poker import amounts


def is_observation_gap(event):
    """Only the retired range diagnostic is known not to lose game observations. A stale think
    pause is a gap: no frame was observed while it slept (review 2026-11-18)."""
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


RAISE_HIDING_GAPS = frozenset({"unknown_action", "ambiguous_actions", "unread_bet"})


RAISE_PRICE_TOLERANCE = 0.01


def last_preflop_raiser(events):
    """The opponent who made the last preflop raise, in proven wager order, or None.

    None when we raised last, the last raise was an All-in, or an unclassified contribution,
    unknown action or raise-hiding gap came after it (review 2026-11-17). An animated re-raise
    can also slip through unrecorded (review 2026-11-17: BL opens 3000, BR 3-bets 5000 unseen,
    we call), so a preflop price above the raise's amount - any displayed bet, or the price our
    own call matched - leaves it unproven as well.

    A raise journaled only as an unclassified contribution (live 2026-11-17: BL opens to 3000 at
    1000, we call 2005 from the BB, twice) counts when it is the first contribution above the BB
    and above every amount before it, no other seat reached that level in the same frame, and
    the price our own call matched equals it. A later contribution or gap whose amount does not
    exceed the raise is a call or a blind, not a hidden re-raise."""
    raiser, raised_to, by_contribution, frame = None, None, False, None
    preflop = [e for e in events if e.get("street") in (None, "preflop")]
    bb = _big_blind(preflop)
    for event in ordered_wagers(preflop):
        amount = event.get("to") if _amount(event.get("to")) else None
        covered = (
            amount is not None and _amount(raised_to) and amount <= _upper(raised_to)
        )
        if is_observation_gap(event):
            if event.get("reason") in RAISE_HIDING_GAPS and not covered:
                raiser = None
            continue
        if event.get("type") != "action":
            continue
        action, seat = event.get("action"), event.get("seat")
        if action in ("bet", "raise"):
            proven = event.get("certainty") in ("observed", "inferred")
            raiser = seat if proven and not event.get("allin") else None
            raised_to, by_contribution = event.get("to"), False
        elif action == "contribution" and amount is not None:
            if covered:
                if (
                    by_contribution
                    and seat != raiser
                    and event.get("frame") == frame
                    and amount * (1 + RAISE_PRICE_TOLERANCE) >= raised_to
                ):
                    raiser = None
                continue
            opened = seat not in (None, "ME") and _amount(bb) and amount > _upper(bb)
            raiser = seat if opened and not event.get("allin") else None
            raised_to, by_contribution, frame = amount, bool(raiser), event.get("frame")
        elif action not in ("call", "check", "fold"):
            raiser = None
    if raiser in (None, "ME") or not _amount(raised_to):
        return None
    if _preflop_price(preflop) > _upper(raised_to):
        return None
    matched = _matched_price(preflop)
    if matched is not None and matched * (1 + RAISE_PRICE_TOLERANCE) < raised_to:
        return None
    if by_contribution and matched is None:
        return None
    return raiser


def _upper(amount):
    return amount * (1 + RAISE_PRICE_TOLERANCE)


def _big_blind(events):
    for event in events:
        if event.get("type") in ("hand_balance_start", "decision") and _amount(
            event.get("bb")
        ):
            return event["bb"]
    return None


def _matched_price(events):
    """The price our last preflop call matched: our displayed bet plus the call, or None."""
    matched, ours = None, 0
    for event in events:
        if event.get("type") == "snapshot":
            mine = (event.get("seats") or {}).get("ME") or {}
            ours = mine["bet"] if _amount(mine.get("bet")) else 0
        elif (
            event.get("type") == "decision"
            and event.get("action") == "call"
            and _amount(event.get("call"))
        ):
            matched = ours + event["call"]
    return matched


def _amount(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0


def _preflop_price(events):
    """The highest preflop price seen: displayed bets and the price our own calls matched."""
    price, ours = 0, 0
    for event in events:
        if event.get("type") == "snapshot":
            for record in (event.get("seats") or {}).values():
                if _amount(record.get("bet")):
                    price = max(price, record["bet"])
            mine = (event.get("seats") or {}).get("ME") or {}
            ours = mine["bet"] if _amount(mine.get("bet")) else 0
        elif (
            event.get("type") == "decision"
            and event.get("action") == "call"
            and _amount(event.get("call"))
        ):
            price = max(price, ours + event["call"])
    return price


def ordered_wagers(events):
    """Restore proven same-frame wager order without crossing gaps or inputs."""
    snapshots = {
        (e.get("frame"), e.get("street")): e
        for e in events
        if e.get("type") == "snapshot"
    }

    def key(event):
        if event.get("type") == "action" and event.get("sequence") is True:
            return event.get("frame"), event.get("street")
        return None

    for frame, group in groupby(events, key=key):
        batch = list(group)
        if frame is not None:
            snapshot = snapshots.get(frame, {})
            order, actor = snapshot.get("seat_order"), snapshot.get("actor")
            seats = {e.get("seat") for e in batch}
            if (
                isinstance(order, list)
                and all(isinstance(n, str) for n in order)
                and len(order) == len(set(order))
                and actor in order
                and actor not in seats
                and seats <= set(order)
            ):
                at = order.index(actor)
                around = order[at + 1 :] + order[:at]
                batch.sort(key=lambda e: around.index(e.get("seat")))
        yield from batch


def paid_call_before_increase(events, street, shown_call):
    """A settled hero Call plus a price above its entire observed chip interval."""
    if (
        not isinstance(shown_call, int)
        or isinstance(shown_call, bool)
        or shown_call <= 0
    ):
        return False
    snapshots = {
        (e.get("frame"), e.get("street")): e
        for e in events
        if e.get("type") == "snapshot"
    }
    paid = None
    for event in events:
        if is_observation_gap(event):
            paid = None
        if (
            event.get("street") != street
            or event.get("type") != "action"
            or event.get("seat") != "ME"
        ):
            continue
        paid = None
        if event.get("action") != "call" or event.get("certainty") not in (
            "observed",
            "inferred",
        ):
            continue
        snapshot = snapshots.get((event.get("frame"), street), {})
        record = snapshot.get("seats", {}).get("ME")
        if record is not None:
            step = record.get("bet_step", 1)
            if record.get("bet_exact", True) is False and step == 1:
                continue
            paid = amounts.bounds(record.get("bet"), step)
        elif not event.get("rounded") and not event.get("sequence"):
            paid = amounts.bounds(event.get("to"), 1)
    return paid is not None and paid[0] > 0 and shown_call > paid[1]


def raise_after_bet(events, street):
    """A proven bet followed by another seat's raise, without an observation gap."""
    bettor = None
    for event in ordered_wagers(events):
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


def hero_wagered(events, street):
    """Our own chips seen on the table this street (any certainty, amount above zero). A planned,
    dry-run or unconfirmed bet leaves no such observation (review 2026-11-22)."""
    for event in events:
        if (
            event.get("type") == "action"
            and event.get("street") == street
            and event.get("seat") == "ME"
            and event.get("action") in ("bet", "raise", "allin", "contribution")
        ):
            value = amounts.bounds(event.get("to"), 1)
            if value and value[0] > 0:
                return True
    return False


OPPONENT_WAGERS = ("bet", "raise", "allin", "contribution")
PREVIOUS_STREET_GAP = "street_end_unobserved"


def hero_opening_bet(events, street):
    """Our opening bet seen on the table this street (amount above zero): our 'bet', or our chips
    logged as a 'contribution' with no opponent wager and no observation gap before them that could
    hide one: gaps about our own seat (why our chips became a 'contribution') and the unobserved end
    of the previous street do not. A raise or all-in of ours there is a different line (no
    raise-then-fold), and so is any chip of ours after an opponent's wager."""
    opened, clean = False, True
    for event in ordered_wagers(events):
        if event.get("street") != street:
            continue
        if is_observation_gap(event):
            own = (
                event.get("seat") == "ME" or event.get("reason") == PREVIOUS_STREET_GAP
            )
            clean = clean and own
            continue
        if event.get("type") != "action":
            continue
        action = event.get("action")
        if event.get("seat") != "ME":
            if action in OPPONENT_WAGERS and not opened:
                return False
            continue
        if action in ("raise", "allin"):
            return False
        if action == "bet" or (action == "contribution" and clean):
            value = amounts.bounds(event.get("to"), 1)
            opened = opened or bool(value and value[0] > 0)
    return opened


def _unordered_wager_frames(events, street):
    """Reject same-frame money actions unless their full rotation is proven."""
    snapshots = {
        e.get("frame"): e
        for e in events
        if e.get("type") == "snapshot" and e.get("street") == street
    }
    frames = {}
    for index, event in enumerate(events):
        if (
            event.get("street") == street
            and event.get("frame") is not None
            and event.get("type") == "action"
            and event.get("action") in ("bet", "call", "raise", "contribution")
        ):
            frames.setdefault(event["frame"], []).append((index, event))
    unknown = set()
    for frame, batch in frames.items():
        if len(batch) == 1 and not batch[0][1].get("sequence"):
            continue
        snapshot = snapshots.get(frame, {})
        order, actor = snapshot.get("seat_order"), snapshot.get("actor")
        seats = {e.get("seat") for _, e in batch}
        if (
            not all(e.get("sequence") is True for _, e in batch)
            or not isinstance(order, list)
            or not all(isinstance(seat, str) for seat in order)
            or len(order) != len(set(order))
            or actor not in order
            or actor in seats
            or not seats <= set(order)
            or any(
                e.get("type") != "action"
                or e.get("sequence") is not True
                or e.get("frame") != frame
                or e.get("street") != street
                for e in events[batch[0][0] : batch[-1][0] + 1]
            )
        ):
            unknown.add(frame)
    return unknown


def resolved_wager_gap_frames(events, street):
    """Frames whose ambiguous-actions diagnostic is resolved for every changed seat."""
    unordered = _unordered_wager_frames(events, street)
    wagers = {}
    for event in events:
        frame = event.get("frame")
        if (
            type(frame) is int
            and event.get("street") == street
            and event.get("type") == "action"
            and event.get("action") in ("bet", "call", "raise", "contribution")
        ):
            wagers.setdefault(frame, []).append(event)
    resolved = set()
    for gap in events:
        frame, seats = gap.get("frame"), gap.get("seats")
        if (
            gap.get("type") != "gap"
            or gap.get("reason") != "ambiguous_actions"
            or gap.get("street") != street
            or frame in unordered
            or not isinstance(seats, list)
            or len(seats) < 2
            or not all(isinstance(seat, str) for seat in seats)
        ):
            continue
        batch = wagers.get(frame, ())
        if (
            len(batch) == len(seats) == len(set(seats))
            and {action.get("seat") for action in batch} == set(seats)
            and all(
                action.get("sequence") is True
                and action.get("certainty") in ("observed", "inferred")
                and action.get("action") != "contribution"
                for action in batch
            )
        ):
            resolved.add(frame)
    return resolved


def bet_call_before_hero(events, street):
    """Return the current opponent bettor/caller pair; lost evidence stays unknown.

    Two gaps of a third seat keep the pair (fix 2026-11-27, 25.11 Qc9c paid 9420 into a bet and a
    call): its cards vanishing waits for its observed fold (a vanished card may be an OCR miss), and
    a partial chip move below the price (a call still counting up) is pending until that seat calls
    the price exactly; either one left open proves nothing, and cards vanishing from a pending seat
    reset the pair, as does a fold of a pending seat (chips moved in are no fold). "Below" compares
    the snapshots' rounding intervals: the contribution's upper bound under the bet's lower bound.
    Any other gap, a gap of ours, the bettor or a caller, and a contribution at or above the price
    reset the pair as before."""
    events = list(events)
    unordered = _unordered_wager_frames(events, street)
    shown = _street_bet_bounds(events, street)
    bettor, price, callers, pending, vanished = None, None, [], set(), set()
    price_low = None
    for event in ordered_wagers(events):
        kind = event.get("type")
        if kind == "street":
            bettor, price, callers, pending, vanished = None, None, [], set(), set()
        if event.get("street") != street:
            continue
        if is_observation_gap(event):
            seat, reason = event.get("seat"), event.get("reason")
            third = bettor is not None and seat not in (None, "ME", bettor, *callers)
            if third and reason == "cards_disappeared" and seat not in pending:
                vanished.add(seat)
                continue
            if third and reason == "unknown_action" and _below(event, price_low, shown):
                pending.add(seat)
                continue
            bettor, price, callers, pending, vanished = None, None, [], set(), set()
            continue
        if kind == "input_sent":
            bettor, price, callers, pending, vanished = None, None, [], set(), set()
        if kind != "action":
            continue
        seat, action = event.get("seat"), event.get("action")
        if (
            action == "contribution"
            and seat in pending
            and event.get("frame") not in unordered
            and _below(event, price_low, shown)
        ):
            continue
        if (
            event.get("frame") in unordered
            or event.get("certainty") not in ("observed", "inferred")
            or action in ("contribution", "raise")
            or seat in (None, "ME")
        ):
            bettor, price, callers, pending, vanished = None, None, [], set(), set()
            continue
        if action == "bet":
            value = amounts.bounds(event.get("to"), 1)
            bettor, price, callers, pending, vanished = (
                (seat, value[0], [], set(), set())
                if value and value[0] > 0
                else (None, None, [], set(), set())
            )
            interval = shown.get((event.get("frame"), seat))
            price_low = interval[0] if interval else None
        elif action == "call":
            if bettor is None or seat == bettor or event.get("to") != price:
                bettor, price, callers, pending, vanished = None, None, [], set(), set()
            elif seat not in callers:
                callers.append(seat)
                pending.discard(seat)
        elif action == "fold":
            if seat == bettor or seat in pending:
                bettor, price, callers, pending, vanished = None, None, [], set(), set()
            elif seat in callers:
                callers.remove(seat)
            pending.discard(seat)
            vanished.discard(seat)
    if pending or vanished:
        return None
    return (bettor, callers[0]) if bettor and callers else None


def _street_bet_bounds(events, street):
    """Each seat's displayed bet interval on this street's snapshots, by frame."""
    result = {}
    for event in events:
        if event.get("type") != "snapshot" or event.get("street") != street:
            continue
        for seat, rec in (event.get("seats") or {}).items():
            interval = amounts.bounds(rec.get("bet"), rec.get("bet_step", 1))
            if interval is not None:
                result[(event.get("frame"), seat)] = interval
    return result


def _below(event, price_low, shown):
    """The seat's chips lie wholly below the bet's lower bound (a call counting up): both the event's
    own total and the snapshot interval of that frame must say so."""
    interval = shown.get((event.get("frame"), event.get("seat")))
    own = amounts.bounds(event.get("to"), 1)
    return (
        interval is not None
        and own is not None
        and price_low is not None
        and 0 < interval[1] < price_low
        and 0 < own[1] < price_low
    )


def _participant_records(event):
    if event.get("type") == "hand_start":
        return event.get("players") or {}
    if event.get("type") in ("snapshot", "deferred_cards"):
        return event.get("seats") or {}
    return {}


def held_seats(events):
    """Seats with directly observed cards, including during a bet animation."""
    return {
        seat
        for event in events
        for seat, rec in _participant_records(event).items()
        if rec.get("cards") is True
    }


def observed_fold_seat(event):
    """Return the seat only for a directly observed fold badge."""
    seat = event.get("seat")
    if (
        event.get("type") == "action"
        and event.get("action") == "fold"
        and event.get("source") == "fold_badge"
        and event.get("certainty") == "observed"
        and isinstance(seat, str)
        and seat
    ):
        return seat
    return None


def dealt_seats(events):
    """Seats seen in this deal with cards, an action badge or chips in front, plus ours.

    A deferred frame can still record cards or a fold badge without a snapshot.
    None when no frame shows anyone."""
    seen = set()
    for event in events:
        folded = observed_fold_seat(event)
        if folded is not None:
            seen.add(folded)
        for seat, rec in _participant_records(event).items():
            if rec.get("cards") or rec.get("badge") or (rec.get("bet") or 0) > 0:
                seen.add(seat)
    return seen | {"ME"} if seen else None


def sitting_out_seats(events):
    """Seats proven to sit out this deal: seated without cards since before the blinds
    (blinds_posted, history.sat_out_before_blinds)."""
    out = set()
    for event in events:
        if event.get("type") == "blinds_posted":
            out |= set(event.get("sitting_out") or ())
        elif (
            event.get("type") == "gap"
            and event.get("reason") == "sitting_out_contradicted"
        ):
            out -= set(event.get("seats") or ())
    return out


def proven_button(events):
    """The button proven by this hand's posted blinds (blinds_posted), None once a contradicted
    sit-out leaves the positions unproven. A complete first frame proves no button: the engine
    sets at_start from the 1.5 BB sum alone (reviews 2026-11-22)."""
    button = None
    for event in events:
        kind = event.get("type")
        if kind == "blinds_posted":
            button = event.get("button")
        elif kind == "gap" and event.get("reason") == "sitting_out_contradicted":
            button = None
    return button


def start_complete(events):
    """The hand's journal starts complete: hand_start said so, or it awaited the blinds and
    blinds_posted came before any observation gap (2026-11-22, history.pre_blind)."""
    start = next((e for e in events if e.get("type") == "hand_start"), None)
    if start is None:
        return False
    if start.get("partial") is False:
        return True
    if not start.get("awaiting_blinds"):
        return False
    for event in events[events.index(start) + 1 :]:
        if is_observation_gap(event):
            return False
        if event.get("type") == "blinds_posted":
            return True
    return False
