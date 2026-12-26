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


def _breaks_frame_pair(event):
    return (
        history_events.is_observation_gap(event)
        or event.get("type")
        in (
            "identity_unavailable",
            "player_changed",
            "observation_restored",
            "hand_end",
        )
        or event.get("source") == "raw_deferred_frame"
    )


def _adjacent_frames(hand, hole, board, observed_at):
    """Bind the last two accepted frames to the live decision, rejecting intervening gaps."""
    current = getattr(hand, "previous", None)
    if (
        not isinstance(current, dict)
        or not hand_eval.valid_cards(hole, board)
        or len(board) not in (0, 3, 4, 5)
        or getattr(hand, "hole", None) != list(hole)
        or observed_at is None
        or current.get("time") != observed_at
        or current.get("board") != list(board)
        or current.get("actor") != "ME"
    ):
        return None
    frames = []
    for event in reversed(getattr(hand, "events", [])):
        if _breaks_frame_pair(event):
            return None
        if event.get("type") == "snapshot":
            frames.append(event)
            if len(frames) == 2:
                break
    if len(frames) != 2:
        return None
    latest, before = frames
    street = {0: "preflop", 3: "flop", 4: "turn", 5: "river"}[len(board)]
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


def _clean_preflop_frame(frame, order, dealer, bb):
    seats = frame.get("seats", {})
    return (
        frame.get("table_size") == 5
        and frame.get("seat_order") == order
        and frame.get("dealer") == dealer
        and frame.get("bb") == bb
        and seats.keys() == set(order)
        and not frame.get("pot_conflict")
        and not frame.get("all_in")
        and all(
            item.get("field") == "pot"
            and item.get("reason") == "exact_contribution_sum"
            for item in frame.get("amount_recovery", {}).get("recoveries", ())
        )
        and all(
            limits.valid_amount(row.get("bet"))
            and row.get("bet_exact") is True
            and row.get("bet_step") == 1
            and not row.get("bet_conflict")
            and row.get("badge") in (None, "fold", "check_call")
            and frame.get("all_in_states", {}).get(seat)
            == ("active" if row.get("cards") else "folded")
            for seat, row in seats.items()
        )
    )


def _matches_posted_pot(frame):
    total = sum(row["bet"] for row in frame["seats"].values())
    shown = interval(
        frame, "pot", frame.get("amount_recovery", {}).get("recoveries", ())
    )
    return (
        frame.get("pot") == total
        and shown is not None
        and shown[0] <= total <= shown[1]
    )


def _opening_source(hand, before, ids, clockwise):
    """Only the immediately preceding uninterrupted frame can prove a hidden limper's balance."""
    if before.get("interrupted_before"):
        return {}
    earlier = reversed(hand.events)
    for event in earlier:
        if event is before:
            break
    for event in earlier:
        if _breaks_frame_pair(event):
            return {}
        if event.get("type") != "snapshot":
            continue
        if (
            event.get("hand_id") != hand.hand_id
            or event.get("board") != []
            or event.get("frame") != before["frame"] - 1
            or event.get("amount_recovery", {}).get("conflicts")
            or not _clean_preflop_frame(
                event, before["seat_order"], before["dealer"], before["bb"]
            )
            or not _matches_posted_pot(event)
            or not _opening_turn_matches(event, clockwise)
            or any(
                row["bet"] > before["seats"][seat]["bet"]
                for seat, row in event["seats"].items()
            )
            or players.identities(event["seats"], hand.ambiguous_labels) != ids
        ):
            return {}
        return event["seats"]
    return {}


def _stack_covers_opening(prior, row, owed, source):
    """Reconcile visible balances with the chips held before the limp, even if the bet has settled."""
    spent = row["bet"] - prior["bet"]
    old, now = interval(prior, "stack"), interval(row, "stack")
    balance = interval(source, "stack")
    if balance:
        low, high = (value + source["bet"] for value in balance)
        if source.get("cards") is not True or low <= row["bet"] + owed:
            return False
        for reading, bet in ((old, prior["bet"]), (now, row["bet"])):
            if reading and (reading[1] + bet < low or reading[0] + bet > high):
                return False
    if not spent and not owed and (old is None or now is None):
        if row.get("stack") == 0 or prior.get("stack") == 0:
            return False
        if old or now:
            return (old or now)[0] > 0
        return balance is not None
    if old is None or old[0] <= spent + owed:
        return False
    if now is None:
        return (
            row.get("stack") is None and row.get("badge") == "check_call" and not owed
        )
    return now[0] > owed and old[0] <= now[1] + spent and now[0] + spent <= old[1]


def _opening_turn_matches(frame, order):
    """Check posted blinds and a prefix of completed folds and limps, even without a turn marker."""
    seats, bb = frame["seats"], frame["bb"]
    if seats[order[0]]["bet"] != bb // 2 or seats[order[1]]["bet"] != bb:
        return False
    pending = None
    for seat in order[2:]:
        row = seats[seat]
        if row.get("cards") is True and row["bet"] == 0:
            if row.get("badge") is not None:
                return False
            if pending is None:
                pending = seat
        elif pending is not None or row["bet"] != (bb if row.get("cards") else 0):
            return False
    return frame.get("actor") in (None, pending or order[0])


def _opening_bets(before, current, order, bb, source):
    """From SB clockwise, only forced blinds, folds and completed limps are possible."""
    old, seats = before["seats"], current["seats"]
    hero = order.index("ME")
    if hero == 1 or not _opening_turn_matches(before, order):
        return None
    for i, seat in enumerate(order):
        row, prior = seats[seat], old[seat]
        acted = i >= 2 and (hero == 0 or i < hero)
        expected = bb if i == 1 or (acted and row.get("cards")) else 0
        if i == 0:
            expected = bb // 2
        if (
            row["bet"] != expected
            or prior["bet"] not in ((0, bb) if acted and expected else (expected,))
            or row.get("cards") is not (not acted or expected > 0)
            or prior.get("cards") is not row["cards"]
            or (row.get("badge") == "fold") != (not row["cards"])
            or (row.get("badge") == "check_call" and not acted)
            or (
                row["cards"]
                and not _stack_covers_opening(
                    prior,
                    row,
                    bb - expected if seat == "ME" else 0,
                    source.get(seat, {}),
                )
            )
        ):
            return None
    return sum(row["bet"] for row in seats.values())


def preflop_pot(hand, hole, observed_at, bb, position):
    """Prove a first-round five-handed pot from raw bets and a reconciled preceding frame."""
    frames = _adjacent_frames(hand, hole, [], observed_at)
    if not frames or hand.pending_pot_snapshot is not None or hand.covered:
        return None
    before, current = frames
    order, dealer = current.get("seat_order"), current.get("dealer")
    if (
        current.get("interrupted_before")
        or not isinstance(order, list)
        or len(order) != 5
        or len(set(order)) != 5
        or "ME" not in order
        or dealer not in order
        or current.get("pot") is not None
        or current.get("pot_step") != 0
        or not limits.valid_amount(bb, positive=True)
        or bb % 2
        or not all(_clean_preflop_frame(frame, order, dealer, bb) for frame in frames)
        or any(
            e["type"] in ("input_sent", "uncalled_return", "player_changed")
            or (e["type"] == "action" and e.get("action") in ("raise", "bet"))
            for e in hand.events
        )
    ):
        return None
    start = order.index(dealer) + 1
    clockwise = order[start:] + order[:start]
    if position != (("SB", "BB", "MP", "CO", "BTN")[clockwise.index("ME")], 5, 5):
        return None
    ids = players.identities(current["seats"], hand.ambiguous_labels)
    if len(ids) != 4 or ids != players.identities(
        before["seats"], hand.ambiguous_labels
    ):
        return None
    if not _matches_posted_pot(before):
        return None
    source = _opening_source(hand, before, ids, clockwise)
    return _opening_bets(before, current, clockwise, bb, source)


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
    if not board:
        return None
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


def _street_snapshots(hand, current, seat):
    """This street's earlier snapshots, newest first, up to a break or a change of the seat's player."""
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
        yield event


def _street_totals(hand, current, seat, identity, excluded):
    """Stack+bet intervals of one seat on this street's earlier frames, newest first."""
    totals = []
    for event in _street_snapshots(hand, current, seat):
        if event.get("amount_recovery", {}).get("conflicts"):
            continue
        if players.identities(event.get("seats", {}), excluded).get(seat) != identity:
            continue
        total = _total_interval(event, seat)
        if total is not None:
            totals.append(total)
    return totals


def _no_chips_read(record, bb):
    """No stack, a zero one, or a disputed read (step 0) under a big blind: the All-in label over the
    stack is read as 11 in every tenth such frame (review 2026-12-26)."""
    stack = record.get("stack")
    if stack in (None, 0):
        return True
    return (
        record.get("stack_step") == 0
        and limits.valid_amount(stack)
        and limits.valid_amount(bb, positive=True)
        and stack < bb
    )


def _all_in_before_street(hand, current, seat, excluded):
    """The seat was all-in before this street: on every frame of it, at least ALLIN_PROOF_MIN_READS,
    the same player has the All-in badge, a bet of exactly zero and no chips read (2026-12-26)."""
    identity = players.identities(current["seats"], excluded).get(seat)
    frames = [current, *_street_snapshots(hand, current, seat)]
    if not identity or len(frames) < ALLIN_PROOF_MIN_READS:
        return False
    for event in frames:
        seats = event.get("seats", {})
        record = seats.get(seat) or {}
        if (
            players.identities(seats, excluded).get(seat) != identity
            or record.get("badge") != "allin"
            or record.get("bet") != 0
            or not _no_chips_read(record, event.get("bb"))
        ):
            return False
    return True


def _chips_behind(hand, current, seat, excluded, bb):
    """Upper bound of the seat's chips behind its current bet, or None when unproven.

    Within a street stack plus posted bet cannot increase, so every earlier read of the same player
    on this street bounds the current total; the reads must agree (a stack-first animation frame
    disagrees) and there must be at least ALLIN_PROOF_MIN_READS of them, or one beside the All-in
    badge (agreed with the user 2026-12-26). A visible stack under a BB
    proves it alone only with the All-in badge: one OCR read of '4' for a deep stack must not, nor
    may it shrink what the earlier reads leave behind (review 2026-11-26)."""
    record = current["seats"].get(seat, {})
    recoveries = current.get("amount_recovery", {}).get("recoveries", [])
    bet = interval(record, "bet", recoveries, seat)
    if bet is None:
        return None
    stack = interval(record, "stack", recoveries, seat)
    badge = record.get("badge") == "allin"
    if stack is None and not (badge and _no_chips_read(record, bb)):
        if limits.valid_amount(record.get("stack"), positive=True):
            return None
    if stack is not None and (stack[1] >= bb or badge):
        return stack[1]
    identity = players.identities(current["seats"], excluded).get(seat)
    totals = _street_totals(hand, current, seat, identity, excluded)
    if len(totals) < (1 if badge else ALLIN_PROOF_MIN_READS):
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
    facing_bet.committed_raise_allin only, never an observed stack or All-in.

    A player all-in since an earlier street (`bystanders`) has no depth to bound. Without an unbet
    frame on our turn the opponent led, and the unbet frame of his turn stands in for it:
    small_bet_raise raises a bet made before our turn (agreed with the user 2026-12-26)."""
    current = _decision_snapshot(hand, observed_at)
    excluded = getattr(hand, "ambiguous_labels", set())
    bystanders = [
        seat
        for seat in opponents
        if current is not None and _all_in_before_street(hand, current, seat, excluded)
    ]
    if not _depth_frame_ready(
        hand, current, hole, board, opponents, observed_at, bystanders
    ):
        return None
    live = [seat for seat in opponents if seat not in bystanders]
    seats = ("ME", *live)
    reference = _unbet_turn_frame(hand, current, seats) or _unbet_turn_frame(
        hand, current, seats, live
    )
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
    villain = [totals[seat] for seat in live]
    villain_upper = max(t[1] for t in villain) if None not in villain else None
    hero_upper = totals["ME"][1] if totals["ME"] is not None else None
    known = [upper for upper in (villain_upper, hero_upper) if upper is not None]
    if not known:
        return None
    lower = None
    if None not in totals.values():
        lower = min(totals["ME"][0], max(t[0] for t in villain))
    top = max((bounds_by_seat[seat][0] for seat in live), key=lambda b: b[1])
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
        "bystanders": sorted(bystanders),
        "hero_bet": list(bounds_by_seat["ME"][0]),
        "top_bet": list(top),
        "through_seq": current["seq"],
    }


def _depth_frame_ready(hand, current, hole, board, opponents, observed_at, bystanders):
    """The decision frame shows exactly us and these opponents, no all-in except the proven bystanders
    beside a live opponent and no money conflict."""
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
        or not set(current.get("all_in") or ()) <= set(bystanders)
        or not set(opponents) - set(bystanders)
        or "ME" in opponents
        or len(set(opponents)) != len(opponents)
    ):
        return False
    seats = current.get("seats", {})
    expected = {"ME", *opponents}
    return not (
        any(type(record.get("cards")) is not bool for record in seats.values())
        or {n for n, r in seats.items() if r.get("cards") is True} != expected
        or any(
            seats[n].get("badge") in ("fold", "allin")
            for n in expected - set(bystanders)
        )
    )


def _unbet_turn_frame(hand, current, seats, turns=("ME",)):
    """The latest earlier frame of this street on the turn of one of `turns`, ours by default, where
    none of these seats has bet yet."""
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
            event.get("actor") in turns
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
FRACTION_LOST_STEP = 10
FRACTION_LABEL_SLACK = 1


def fractional_call(hand, label, pot, pot_step, observed_at):
    """The Call total a two-decimal label without K or M stands for, or None.

    RST prints fractional chips with two decimals ('Call 52.90': a 52.9-chip river all-in on
    2026-12-04, folded as unknown), while OCR may drop the K of '5.29K'. The pot rules the lost unit
    out: the Pot label now minus the last Pot label read on the previous street, each widened by a
    chip for fractions, must stay below the least amount the label shows in thousands ('2.10K' is
    2 095 chips and up). No wager of this street can be in that reference, while any frame of this
    street, its first one included, may already count chips in flight (reviews 2026-12-04). The
    decision frame is the latest journal snapshot of this screen (observed_at) and carries no money
    conflict, no seat's bet reading disagrees with itself, an opponent's chips show the same whole
    amount at step 0, and no bet read with a known step exceeds the label. Returns the label rounded
    up, a conservative price, and the pot bound; any doubt returns None and the label stays unknown."""
    value = _label_fraction(label)
    now = bounds(pot, pot_step)
    latest = _decision_snapshot(hand, observed_at)
    if value is None or now is None or latest is None or _money_conflict(latest):
        return None
    current = hand.previous
    board = current.get("board")
    if not isinstance(board, list) or len(board) not in (3, 4, 5):
        return None
    start = _previous_street_pot(hand, board)
    if start is None:
        return None
    bound = now[1] - start[0] + 2 * FRACTION_LABEL_SLACK
    lost = bounds(int(value * FRACTION_LOST_UNIT), FRACTION_LOST_STEP)
    total = math.ceil(value)
    if not value <= bound < lost[0]:
        return None
    if not _chips_show_fraction(current.get("seats"), value, total):
        return None
    return {"call": total, "bound": bound}


def _label_fraction(label):
    if type(label) is not str or not FRACTION_LABEL.fullmatch(label):
        return None
    value = Decimal(label)
    return value if value != value.to_integral_value() else None


def _money_conflict(frame):
    return bool(
        frame.get("pot_conflict") or frame.get("amount_recovery", {}).get("conflicts")
    )


def _previous_street_pot(hand, board):
    """The Pot interval of the last frame of the street before this board that read it without a money
    conflict; None past an observation break, a second street start or the hand start."""
    opened = False
    for event in reversed(getattr(hand, "events", [])):
        kind = event.get("type")
        if kind == "hand_start" or kind in ALLIN_PROOF_BREAKS:
            return None
        if kind == "street":
            if opened or event.get("board") != board:
                return None
            opened = True
        elif (
            opened
            and kind == "snapshot"
            and event.get("source") != "raw_deferred_frame"
            and not _money_conflict(event)
        ):
            recoveries = event.get("amount_recovery", {}).get("recoveries", ())
            pot = interval(event, "pot", recoveries)
            if pot is not None:
                return pot
    return None


def _chips_show_fraction(seats, value, total):
    """No seat's bet reading disagrees with itself, an opponent's bet reads the label's whole amount
    at step 0, the reading of a fraction (it compares the rounding, not the digits), and no bet read
    with a known step exceeds the label."""
    if not isinstance(seats, dict) or any(
        rec.get("bet_conflict") is True for rec in seats.values()
    ):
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
    behind, bystanders, needed = {}, [], False
    for seat in opponents:
        identity = identities.get(seat)
        if not identity or getattr(hand, "profile_ids", {}).get(seat) != identity:
            return None
        early = _all_in_before_street(hand, current, seat, excluded)
        if early:
            bystanders.append(seat)
        chips = _chips_behind(hand, current, seat, excluded, bb)
        if chips is None and early:
            chips, needed = 0, True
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
        "bystanders": sorted(bystanders),
        "needs_bystanders": needed,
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
