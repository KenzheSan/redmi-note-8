"""Prove call-related chip bounds without inventing exact stacks or pots."""

import math
import re
from decimal import Decimal

from pokerbot.poker import hand_eval, history_events, limits, players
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


def _adjacent_frames(hand, hole, board, observed_at):
    """Bind the last two accepted frames to the live decision, rejecting intervening gaps."""
    current = getattr(hand, "previous", None)
    if (
        not isinstance(current, dict)
        or not hand_eval.valid_cards(hole, board)
        or len(board) not in (3, 4, 5)
        or getattr(hand, "hole", None) != list(hole)
        or observed_at is None
        or current.get("time") != observed_at
        or current.get("board") != list(board)
        or current.get("actor") != "ME"
    ):
        return None
    frames = []
    for event in reversed(getattr(hand, "events", [])):
        if (
            history_events.is_observation_gap(event)
            or event.get("type")
            in (
                "identity_unavailable",
                "player_changed",
                "observation_restored",
                "hand_end",
            )
            or event.get("source") == "raw_deferred_frame"
        ):
            return None
        if event.get("type") == "snapshot":
            frames.append(event)
            if len(frames) == 2:
                break
    if len(frames) != 2:
        return None
    latest, before = frames
    street = {3: "flop", 4: "turn", 5: "river"}[len(board)]
    if (
        type(before.get("frame")) is not int
        or type(latest.get("frame")) is not int
        or latest["frame"] != before["frame"] + 1
        or latest["frame"] != getattr(hand, "frame", None)
        or latest.get("time") != observed_at
        or latest.get("actor") != "ME"
        or latest.get("seats") != current.get("seats")
        or latest.get("amount_recovery") != current.get("amount_recovery")
        or any(
            frame.get("board") != list(board)
            or frame.get("street") != street
            or frame.get("hand_id") != getattr(hand, "hand_id", None)
            or frame.get("amount_recovery", {}).get("conflicts")
            for frame in frames
        )
    ):
        return None
    return before, latest


def _total_interval(snapshot, seat):
    record = snapshot.get("seats", {}).get(seat, {})
    recoveries = snapshot.get("amount_recovery", {}).get("recoveries", [])
    stack = interval(record, "stack", recoveries, seat)
    bet = interval(record, "bet", recoveries, seat)
    return (stack[0] + bet[0], stack[1] + bet[1]) if stack and bet else None


def _source_total(hand, source, seat, identity, excluded):
    """Older same-street totals may veto a transient stack-first source frame."""
    total = _total_interval(source, seat)
    if total is None:
        return None
    for event in reversed(hand.events):
        if event.get("seq", 0) >= source["seq"]:
            continue
        if event.get("type") in ("street", "hand_start"):
            break
        if event.get("type") != "snapshot":
            continue
        if event.get("board") != source.get("board"):
            break
        if (
            event.get("amount_recovery", {}).get("conflicts")
            or players.identities(event.get("seats", {}), excluded).get(seat)
            != identity
        ):
            continue
        previous = _total_interval(event, seat)
        if previous is not None and max(previous[0], total[0]) > min(
            previous[1], total[1]
        ):
            return None
    return total


def effective_stack_upper(hand, hole, board, opponents, observed_at):
    """Bound the current street's effective total using adjacent labelled frames.

    Within one betting street stack plus posted bet cannot increase. A hidden
    current stack may use the previous total's upper bound; every opponent must
    be covered. This is call-limit evidence, never an observed stack or All-in.
    """
    frames = _adjacent_frames(hand, hole, board, observed_at)
    if (
        frames is None
        or not opponents
        or "ME" in opponents
        or len(set(opponents)) != len(opponents)
    ):
        return None
    before, current = frames
    expected = {"ME", *opponents}
    if before.get("seats", {}).keys() != current.get("seats", {}).keys():
        return None
    for frame in frames:
        seats = frame.get("seats", {})
        if (
            any(type(record.get("cards")) is not bool for record in seats.values())
            or {n for n, r in seats.items() if r.get("cards") is True} != expected
            or not set(frame.get("all_in", [])) <= expected
            or any(seats[n].get("badge") == "fold" for n in expected)
        ):
            return None
    excluded = getattr(hand, "ambiguous_labels", set())
    old_ids = players.identities(before["seats"], excluded)
    current_ids = players.identities(current["seats"], excluded)
    profiles = {}
    upper = []
    for seat in opponents:
        identity = current_ids.get(seat)
        total = _source_total(hand, before, seat, identity, excluded)
        recoveries = current.get("amount_recovery", {}).get("recoveries", [])
        bet = interval(current["seats"][seat], "bet", recoveries, seat)
        if (
            not identity
            or old_ids.get(seat) != identity
            or getattr(hand, "profile_ids", {}).get(seat) != identity
            or total is None
            or bet is None
            or bet[0] > total[1]
        ):
            return None
        now = _total_interval(current, seat)
        if now is not None:
            total = max(total[0], now[0]), min(total[1], now[1])
            if total[0] > total[1]:
                return None
        profiles[seat] = identity
        upper.append(total[1])
    ours = _total_interval(current, "ME")
    if ours is None or min(ours[1], max(upper)) <= 0:
        return None
    return {
        "known": True,
        "upper": min(ours[1], max(upper)),
        "hole": list(hole),
        "board": list(board),
        "opponents": sorted(opponents),
        "profiles": profiles,
        "source_seq": before["seq"],
        "through_seq": current["seq"],
        "frame": current["frame"],
    }


ALLIN_PROOF_MIN_READS = 2
ALLIN_PROOF_BREAKS = ("identity_unavailable", "observation_restored", "hand_end")
ALLIN_PROOF_SEAT_GAPS = ("player_changed", "seat_left", "seat_joined")


def _street_totals(hand, current, seat, identity, excluded):
    """Stack+bet intervals of one seat on this street's earlier frames, newest first."""
    totals = []
    for event in reversed(hand.events):
        if event.get("seq", 0) >= current["seq"]:
            continue
        kind = event.get("type")
        if kind in ("street", "hand_start") or kind in ALLIN_PROOF_BREAKS:
            break
        if (
            kind == "gap"
            and event.get("reason") in ALLIN_PROOF_SEAT_GAPS
            and event.get("seat") in (seat, None)
        ):
            break
        if kind != "snapshot" or event.get("source") == "raw_deferred_frame":
            continue
        if event.get("board") != current.get("board"):
            break
        if event.get("amount_recovery", {}).get("conflicts"):
            continue
        if players.identities(event.get("seats", {}), excluded).get(seat) != identity:
            continue
        total = _total_interval(event, seat)
        if total is not None:
            totals.append(total)
    return totals


def _chips_behind(hand, current, seat, excluded, bb):
    """Upper bound of the seat's chips behind its current bet, or None when unproven.

    Within a street stack plus posted bet cannot increase, so every earlier read of the same player
    on this street bounds the current total; the reads must agree (a stack-first animation frame
    disagrees) and there must be at least ALLIN_PROOF_MIN_READS of them. A visible stack under a BB
    proves it alone only with the All-in badge: one OCR read of '4' for a deep stack must not, nor
    may it shrink what the earlier reads leave behind (review 2026-11-26)."""
    record = current["seats"].get(seat, {})
    recoveries = current.get("amount_recovery", {}).get("recoveries", [])
    bet = interval(record, "bet", recoveries, seat)
    if bet is None:
        return None
    stack = interval(record, "stack", recoveries, seat)
    if stack is None and limits.valid_amount(record.get("stack"), positive=True):
        return None
    if stack is not None and (stack[1] >= bb or record.get("badge") == "allin"):
        return stack[1]
    identity = players.identities(current["seats"], excluded).get(seat)
    totals = _street_totals(hand, current, seat, identity, excluded)
    if not totals or len(totals) < ALLIN_PROOF_MIN_READS:
        return None
    low = max(total[0] for total in totals)
    high = min(total[1] for total in totals)
    if low > high or bet[0] > high:
        return None
    return high - bet[0]


def street_depth_upper(hand, hole, board, opponents, observed_at):
    """Bounds of the effective total (stack plus this street's bet) and of the pot on our decision frame.

    Within a street stack plus posted bet cannot increase, so agreeing reads of a seat on this street
    bound its current total even when the raiser's stack hides behind his bet (K♠J♥ 02.12: 33.9K read
    twice before the raise, step 0 on the decision frame). Every seat's bound, ours included, needs
    ALLIN_PROOF_MIN_READS agreeing reads, one of them on our turn of this street before anyone bet: a
    stack-first animation frame of the raise then disagrees instead of setting the bound (review
    2026-12-02); an opponent must be a confirmed player. A bet or an unread stack above a seat's reads
    is a misread and voids the whole proof. `lower` needs every seat's bound; `pot_low` is the pot of
    that unbet frame plus the bets now, a check on the pot label. Evidence for
    facing_bet.committed_raise_allin only, never an observed stack or All-in."""
    current = _decision_snapshot(hand, observed_at)
    if not _depth_frame_ready(hand, current, hole, board, opponents, observed_at):
        return None
    excluded = getattr(hand, "ambiguous_labels", set())
    seats = ("ME", *opponents)
    reference = _unbet_turn_frame(hand, current, seats)
    pot = interval(reference, "pot") if reference is not None else None
    if pot is None:
        return None
    bounds_by_seat = {}
    for seat in seats:
        bound = _seat_depth_bound(hand, current, seat, excluded, reference)
        if bound is None:
            return None
        bounds_by_seat[seat] = bound
    totals = {seat: bounds_by_seat[seat][1] for seat in seats}
    villain = [totals[seat] for seat in opponents]
    villain_upper = max(t[1] for t in villain) if None not in villain else None
    hero_upper = totals["ME"][1] if totals["ME"] is not None else None
    known = [upper for upper in (villain_upper, hero_upper) if upper is not None]
    if not known:
        return None
    lower = None
    if None not in totals.values():
        lower = min(totals["ME"][0], max(t[0] for t in villain))
    top = max((bounds_by_seat[seat][0] for seat in opponents), key=lambda b: b[1])
    return {
        "known": True,
        "upper": min(known),
        "lower": lower,
        "pot_low": pot[0] + sum(bounds_by_seat[seat][0][0] for seat in seats),
        "villain_upper": villain_upper,
        "hero_upper": hero_upper,
        "hole": list(hole),
        "board": list(board),
        "opponents": sorted(opponents),
        "hero_bet": list(bounds_by_seat["ME"][0]),
        "top_bet": list(top),
        "through_seq": current["seq"],
    }


def _depth_frame_ready(hand, current, hole, board, opponents, observed_at):
    """The decision frame shows exactly us and these opponents live, no all-in and no money conflict."""
    if (
        current is None
        or not hand_eval.valid_cards(hole, board)
        or len(board) not in (3, 4, 5)
        or getattr(hand, "hole", None) != list(hole)
        or current.get("time") != observed_at
        or current.get("board") != list(board)
        or current.get("actor") != "ME"
        or current.get("amount_recovery", {}).get("conflicts")
        or current.get("pot_conflict")
        or current.get("all_in")
        or not opponents
        or "ME" in opponents
        or len(set(opponents)) != len(opponents)
    ):
        return False
    seats = current.get("seats", {})
    expected = {"ME", *opponents}
    return not (
        any(type(record.get("cards")) is not bool for record in seats.values())
        or {n for n, r in seats.items() if r.get("cards") is True} != expected
        or any(seats[n].get("badge") in ("fold", "allin") for n in expected)
    )


def _unbet_turn_frame(hand, current, seats):
    """The latest earlier frame of this street on our turn where none of these seats has bet yet."""
    for event in reversed(hand.events):
        if event.get("seq", 0) >= current["seq"]:
            continue
        kind = event.get("type")
        if kind in ("street", "hand_start") or kind in ALLIN_PROOF_BREAKS:
            return None
        if (
            kind == "gap"
            and event.get("reason") in ALLIN_PROOF_SEAT_GAPS
            and event.get("seat") in (*seats, None)
        ):
            return None
        if kind != "snapshot" or event.get("source") == "raw_deferred_frame":
            continue
        if event.get("board") != current.get("board"):
            return None
        if (
            event.get("actor") == "ME"
            and not event.get("amount_recovery", {}).get("conflicts")
            and all(
                interval(event.get("seats", {}).get(seat, {}), "bet") == (0, 0)
                for seat in seats
            )
        ):
            return event
    return None


def _seat_depth_bound(hand, current, seat, excluded, reference):
    """(bet interval, (total low, total high) or None) of one seat on the decision frame; None on a
    misread. The bound needs a read on the unbet reference frame of our turn."""
    record = current["seats"][seat]
    recoveries = current.get("amount_recovery", {}).get("recoveries", [])
    bet = interval(record, "bet", recoveries, seat)
    if bet is None:
        return None
    identity = players.identities(current["seats"], excluded).get(seat)
    if seat != "ME" and (
        not identity or getattr(hand, "profile_ids", {}).get(seat) != identity
    ):
        return bet, None
    now = _total_interval(current, seat)
    reads = [now] if now is not None else []
    reads += _street_totals(hand, current, seat, identity, excluded)
    if not reads:
        return bet, None
    ceiling = max(read[1] for read in reads)
    stack = record.get("stack")
    if bet[0] > ceiling or (
        now is None
        and limits.valid_amount(stack, positive=True)
        and stack + bet[0] > ceiling
    ):
        return None
    low, high = max(read[0] for read in reads), min(read[1] for read in reads)
    anchored = (
        players.identities(reference["seats"], excluded).get(seat) == identity
        and _total_interval(reference, seat) is not None
    )
    if len(reads) < ALLIN_PROOF_MIN_READS or low > high or not anchored:
        return bet, None
    return bet, (low, high)


def _decision_snapshot(hand, observed_at):
    """The journal snapshot of the accepted decision frame, which carries its `seq`.

    The observer keeps hand.previous without a journal number (review 2026-11-26): the proof binds to
    the latest snapshot event, which must be that same frame."""
    previous = getattr(hand, "previous", None)
    if not isinstance(previous, dict) or observed_at is None:
        return None
    latest = next(
        (
            e
            for e in reversed(getattr(hand, "events", []))
            if e.get("type") == "snapshot"
        ),
        None,
    )
    if (
        latest is None
        or type(latest.get("seq")) is not int
        or latest.get("time") != observed_at
        or previous.get("time") != observed_at
        or latest.get("board") != previous.get("board")
        or latest.get("actor") != previous.get("actor")
    ):
        return None
    return latest


FRACTION_LABEL = re.compile(r"\d+\.\d{2}")
FRACTION_LOST_UNIT = 1000
FRACTION_LABEL_SLACK = 1


def fractional_call(hand, label, pot, pot_step):
    """The Call total a two-decimal label without K or M stands for, or None.

    RST prints fractional chips with two decimals ('Call 52.90': a 52.9-chip river all-in on
    2026-12-04, folded as unknown), while OCR may drop the K of '5.29K'. The pot rules the lost unit
    out: the Pot label now minus the Pot label on the first frame of this street, where every seat's
    bet read zero, each label widened by a chip for fractions, must stay below the label read in
    thousands. Later frames that read every bet zero may already count chips in flight, so they never
    serve. The decision frame carries no money conflict, an opponent's chips show the same whole
    amount at step 0, and no bet read with a known step exceeds the label. Returns the label rounded
    up, a conservative price, and the pot bound; any doubt returns None and the label stays unknown."""
    value = _label_fraction(label)
    current = getattr(hand, "previous", None)
    now = bounds(pot, pot_step)
    if value is None or now is None or not isinstance(current, dict):
        return None
    board = current.get("board")
    if not isinstance(board, list) or len(board) not in (3, 4, 5):
        return None
    latest = _latest_snapshot(hand)
    if latest is None or _money_conflict(latest):
        return None
    reference = _unbet_street_frame(hand, current)
    if reference is None:
        return None
    recoveries = reference.get("amount_recovery", {}).get("recoveries", ())
    start = interval(reference, "pot", recoveries)
    if start is None:
        return None
    bound = now[1] - start[0] + 2 * FRACTION_LABEL_SLACK
    total = math.ceil(value)
    if not value <= bound < value * FRACTION_LOST_UNIT:
        return None
    if not _chips_show_fraction(current.get("seats"), value, total):
        return None
    return {"call": total, "bound": bound}


def _label_fraction(label):
    if type(label) is not str or not FRACTION_LABEL.fullmatch(label):
        return None
    value = Decimal(label)
    return value if value != value.to_integral_value() else None


def _latest_snapshot(hand):
    return next(
        (
            e
            for e in reversed(getattr(hand, "events", []))
            if e.get("type") == "snapshot"
        ),
        None,
    )


def _money_conflict(frame):
    return bool(
        frame.get("pot_conflict") or frame.get("amount_recovery", {}).get("conflicts")
    )


def _street_snapshots(hand):
    """This street's snapshots, newest first; None past an observation break or without its start."""
    street = []
    for event in reversed(getattr(hand, "events", [])):
        kind = event.get("type")
        if kind in ("street", "hand_start"):
            return street
        if kind in ALLIN_PROOF_BREAKS:
            return None
        if kind == "snapshot" and event.get("source") != "raw_deferred_frame":
            street.append(event)
    return None


def _unbet_street_frame(hand, current):
    """The first frame of this street when every seat's bet read zero on it; never the decision frame,
    which is the latest snapshot."""
    seats = current.get("seats")
    street = _street_snapshots(hand)
    if not isinstance(seats, dict) or street is None or len(street) < 2:
        return None
    if any(e.get("board") != current.get("board") for e in street):
        return None
    first = street[-1]
    frame = first.get("seats")
    if (
        not isinstance(frame, dict)
        or not frame.keys() >= seats.keys()
        or _money_conflict(first)
        or any(interval(rec, "bet") != (0, 0) for rec in frame.values())
    ):
        return None
    return first


def _chips_show_fraction(seats, value, total):
    """An opponent's bet reads the label's whole amount at step 0, the reading of a fraction (it
    compares the rounding, not the digits), and no bet read with a known step exceeds the label."""
    if not isinstance(seats, dict):
        return False
    for rec in seats.values():
        read = interval(rec, "bet")
        if read is not None and read[0] > total:
            return False
    shown = round(value)
    return any(
        seat != "ME"
        and type(rec.get("bet")) is int
        and rec["bet"] == shown
        and rec.get("bet_step") == 0
        and rec.get("bet_conflict") is not True
        and rec.get("badge") != "fold"
        for seat, rec in seats.items()
    )


def raise_allin_proof(hand, hole, board, opponents, observed_at, bb):
    """Prove that every opponent in the hand has less than a big blind behind on our decision frame.

    A visible stack proves it directly; a hidden one (the raiser's last chips leave no stack label)
    needs agreeing earlier reads of this street. This is only evidence that nobody can bet again
    (facing_bet.allin_raise_pair_call, _closes_betting), never an observed All-in status."""
    current = _decision_snapshot(hand, observed_at)
    if (
        current is None
        or not hand_eval.valid_cards(hole, board)
        or len(board) not in (3, 4, 5)
        or getattr(hand, "hole", None) != list(hole)
        or observed_at is None
        or current.get("time") != observed_at
        or current.get("board") != list(board)
        or current.get("actor") != "ME"
        or current.get("amount_recovery", {}).get("conflicts")
        or current.get("pot_conflict")
        or not limits.valid_amount(bb, positive=True)
        or not opponents
        or "ME" in opponents
        or len(set(opponents)) != len(opponents)
    ):
        return None
    seats = current.get("seats", {})
    expected = {"ME", *opponents}
    if (
        any(type(record.get("cards")) is not bool for record in seats.values())
        or {n for n, r in seats.items() if r.get("cards") is True} != expected
        or not set(current.get("all_in", [])) <= expected
        or any(seats[n].get("badge") == "fold" for n in expected)
    ):
        return None
    excluded = getattr(hand, "ambiguous_labels", set())
    identities = players.identities(seats, excluded)
    behind = {}
    for seat in opponents:
        identity = identities.get(seat)
        if not identity or getattr(hand, "profile_ids", {}).get(seat) != identity:
            return None
        chips = _chips_behind(hand, current, seat, excluded, bb)
        if chips is None or chips >= bb:
            return None
        behind[seat] = chips
    recoveries = current.get("amount_recovery", {}).get("recoveries", [])
    ours = interval(seats["ME"], "bet", recoveries, "ME")
    bets = [interval(seats[seat], "bet", recoveries, seat) for seat in opponents]
    return {
        "known": True,
        "hole": list(hole),
        "board": list(board),
        "opponents": sorted(opponents),
        "behind": behind,
        "hero_bet": list(ours) if ours else None,
        "top_bet": list(max(bets, key=lambda b: b[1])) if all(bets) else None,
        "through_seq": current["seq"],
    }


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
