"""Audit captured decisions offline without game input or future observations."""

from pokerbot.poker import (
    amounts,
    analysis,
    bluff_candidates,
    hand_eval,
    history,
    history_events,
    limits,
    opponent_responses,
    players,
)


def _recovered(recoveries, field, seat=None):
    return any(
        item.get("seat") == seat and item.get("field") == field for item in recoveries
    )


def _exact(record, field, recoveries=(), seat=None):
    value = record.get(field)
    return (
        value
        if type(value) is int
        and value >= 0
        and record.get(field + "_step", 1) == 1
        and record.get(field + "_exact", True) is True
        and not _recovered(recoveries, field, seat)
        else None
    )


def _valid_money(record, fields):
    for field in fields:
        value = record.get(field)
        if value is not None and not limits.valid_amount(value):
            return False
        if not limits.valid_amount(record.get(field + "_step", 1)):
            return False
        if type(record.get(field + "_exact", True)) is not bool:
            return False
    return True


def _valid_frame(event, start_seq):
    frame = event.get("frame")
    return type(frame) is int and (
        frame > 0
        or frame == 0
        and event["seq"] < start_seq
        and event.get("type") == "gap"
        and event.get("reason") in {"unread_board", "capture_error"}
        and event.get("certainty") == "unknown"
    )


def _valid_boards(prefix, hole, board):
    previous = []
    for event in prefix:
        if event.get("type") not in ("street", "snapshot"):
            continue
        observed = event.get("board")
        if (
            not isinstance(observed, list)
            or not hand_eval.valid_cards(hole, observed)
            or observed[: len(previous)] != previous
            or board[: len(observed)] != observed
        ):
            return False
        previous = observed
    return previous == board


def _valid_order(order):
    return (
        isinstance(order, list)
        and all(isinstance(seat, str) for seat in order)
        and len(set(order)) == len(order)
    )


def _position(prefix, snapshot):
    order, dealer = snapshot.get("seat_order"), snapshot.get("dealer")
    if not _valid_order(order) or dealer not in order or "ME" not in order:
        return None
    dealt = {"ME", dealer} | history_events.held_seats(prefix)
    for event in prefix:
        if event.get("type") not in ("hand_start", "snapshot"):
            continue
        if event.get("dealer") != dealer:
            return None
        for seat, record in (event.get("seats") or event.get("players") or {}).items():
            if record.get("badge") == "fold" or (
                type(record.get("bet")) is int and record["bet"] > 0
            ):
                dealt.add(seat)
    seats = [seat for seat in order if seat in dealt]
    offset = (seats.index("ME") - seats.index(dealer)) % len(seats)
    if offset == 0:
        return "BTN"
    if len(seats) == 2:
        return "BB"
    if offset <= 2:
        return ("SB", "BB")[offset - 1]
    return "CO" if offset == len(seats) - 1 else "MP"


def _checked(prefix, snapshot, opponent):
    street = {3: "flop", 4: "turn", 5: "river"}.get(len(snapshot["board"]))
    actions = [
        e for e in prefix if e.get("type") == "action" and e.get("street") == street
    ]
    if not actions or snapshot.get("actor") != "ME":
        return False
    last = actions[-1]
    return (
        last.get("seat") == opponent
        and last.get("action") == "check"
        and last.get("certainty") == "observed"
        and last.get("to") == 0
        and not any(
            history_events.is_observation_gap(e) or e.get("type") == "input_sent"
            for e in prefix
            if e["seq"] > last["seq"]
        )
    )


def _aggressor(prefix):
    inputs = [
        e
        for e in prefix
        if e.get("type") == "input_sent"
        and e.get("street") == "preflop"
        and e.get("action") in {"call", "check", "raise", "allin"}
    ]
    if not inputs:
        return None
    last = inputs[-1]
    if any(
        e.get("type") == "action"
        and e.get("street") == "preflop"
        and e.get("seat") != "ME"
        and e.get("action") == "raise"
        and e["seq"] > last["seq"]
        for e in prefix
    ):
        return None
    return last["action"] in {"raise", "allin"}


def _deferred_cards(event):
    """Replay only explicit card backs, never the animated amounts or badges."""
    seats = event.get("seats")
    if not isinstance(seats, dict) or not seats:
        return None
    for seat, record in seats.items():
        if not isinstance(seat, str) or not seat:
            return None
        if not isinstance(record, dict) or record.get("cards") is not True:
            return None
    return {seat: {"cards": True} for seat in seats}


def _context(prefix, decision):
    starts = [e for e in prefix if e.get("type") == "hand_start"]
    snapshots = [e for e in prefix if e.get("type") == "snapshot"]
    if len(starts) != 1 or not snapshots:
        return {}, ["missing_prefix"]
    if snapshots[0].get("frame") != starts[0].get("frame") or snapshots[0].get(
        "seats"
    ) != starts[0].get("players"):
        return {}, ["invalid_prefix"]
    snapshot = snapshots[-1]
    hole, board = starts[0].get("hole"), decision.get("board")
    if (
        not isinstance(hole, list)
        or not isinstance(board, list)
        or not hand_eval.valid_cards(hole, board)
    ):
        return {}, ["cards_invalid"]
    if decision.get("street") != {3: "flop", 4: "turn", 5: "river"}.get(len(board)):
        return {}, ["invalid_prefix"]
    if not _valid_boards(prefix, hole, board):
        return {}, ["invalid_prefix"]
    for event in starts + snapshots:
        seats = (
            event.get("seats")
            if event.get("type") == "snapshot"
            else event.get("players")
        )
        if not isinstance(seats, dict) or any(
            not isinstance(seat, str) or not isinstance(record, dict)
            for seat, record in seats.items()
        ):
            return {}, ["invalid_prefix"]
        if not _valid_money(event, ("pot", "bb")) or any(
            not _valid_money(record, ("stack", "bet")) for record in seats.values()
        ):
            return {}, ["invalid_prefix"]
        if any(
            any(
                record.get(field) is not None and not isinstance(record[field], str)
                for field in ("name", "label", "badge")
            )
            or record.get("cards") is not None
            and type(record["cards"]) is not bool
            for record in seats.values()
        ):
            return {}, ["invalid_prefix"]
        if event.get("type") == "snapshot" and (
            not isinstance(event.get("time"), str)
            or event.get("actor") is not None
            and not isinstance(event["actor"], str)
        ):
            return {}, ["invalid_prefix"]
        if event.get("type") == "snapshot":
            if "seat_order" in event and not _valid_order(event["seat_order"]):
                return {}, ["invalid_prefix"]
            recovery = event.get("amount_recovery", {})
            if not isinstance(recovery, dict):
                return {}, ["invalid_prefix"]
            recoveries = recovery.get("recoveries", [])
            if not isinstance(recoveries, list) or any(
                not isinstance(item, dict) for item in recoveries
            ):
                return {}, ["invalid_prefix"]
    if (
        type(snapshot.get("frame")) is not int
        or snapshot["frame"] != decision.get("frame")
        or snapshot.get("board") != board
    ):
        return {}, ["stale_snapshot"]
    hand = history.HandHistory(decision["hand_id"], hole)
    if not _valid_order(snapshot.get("seat_order")):
        return {}, ["invalid_prefix"]
    for event in prefix:
        if event.get("type") == "snapshot":
            hand.observe(event)
        elif event.get("type") == "deferred_cards":
            cards = _deferred_cards(event)
            if cards is None:
                return {}, ["invalid_prefix"]
            hand.record("deferred_cards", event.get("time", ""), seats=cards)
        elif event.get("type") == "action":
            folded = history_events.observed_fold_seat(event)
            if folded is not None and folded in history_events.held_seats(hand.events):
                hand.folded.add(folded)
        elif event.get("type") == "gap" and event.get("reason") in {
            "screen_not_table",
            "capture_error",
            "unread_board",
        }:
            hand.record("gap", event.get("time", ""), reason=event["reason"])
    opponents = analysis.showdown_opponents(hand)
    seats = snapshot.get("seats", {})
    recoveries = snapshot.get("amount_recovery", {}).get("recoveries", [])
    opponent = opponents[0] if opponents and len(opponents) == 1 else None
    active = {"ME", *(opponents or [])}
    after = opponent_responses.after_hero(
        snapshot.get("seat_order"), snapshot.get("dealer"), active, "ME"
    )
    totals = []
    for seat in active:
        record = seats.get(seat, {})
        stack = _exact(record, "stack", recoveries, seat)
        bet = _exact(record, "bet", recoveries, seat)
        if stack is None or bet is None:
            totals = []
            break
        totals.append(stack + bet)
    effective = min(totals) if len(totals) == 2 else None
    all_in_evidence = any(
        seats.get(seat, {}).get("badge") == "allin"
        or _exact(seats.get(seat, {}), "stack", recoveries, seat) == 0
        or seat in hand.pot_ledger.all_in
        for seat in active
    )
    positive_stacks = all(
        type(seats.get(seat, {}).get("stack")) is int
        and seats[seat]["stack"] > 0
        and amounts.bounds(seats[seat]["stack"], seats[seat].get("stack_step", 1))
        is not None
        for seat in active
    )
    possible_all_in = (
        True if all_in_evidence else False if opponents and positive_stacks else None
    )
    call = decision.get("call")
    if call == 0 and any(
        _exact(seats.get(seat, {}), "bet", recoveries, seat) != 0 for seat in active
    ):
        call = None
    money_conflicts = set(hand.pot_ledger.context(call)["reasons"]) & {
        "amount_conflict",
        "bet_regressed",
        "pot_mismatch",
        "all_in_closure_invalidated",
    }
    villain = None
    for event in prefix:
        if event.get("type") == "range_request":
            profiles = event.get("profiles", {})
            if not isinstance(profiles, dict):
                return {}, ["invalid_prefix"]
            current = profiles.get(opponent)
        elif event.get("type") == "equity_context":
            assumptions = event.get("assumptions", {})
            if not isinstance(assumptions, dict):
                return {}, ["invalid_prefix"]
            profile = assumptions.get(opponent, {})
            if not isinstance(profile, dict):
                return {}, ["invalid_prefix"]
            current = profile.get("profile")
        else:
            continue
        if current is not None and not isinstance(current, str):
            return {}, ["invalid_prefix"]
        if current in {"station", "maniac", "nit", "reg"}:
            villain = current
    if opponent:
        note = players.note_kind(seats[opponent].get("label"))
        if note in {"station", "maniac"} or villain is None:
            villain = note
    pot_inexact = (
        bool(money_conflicts)
        or _recovered(recoveries, "pot")
        or snapshot.get("pot_exact", True) is not True
    )
    return {
        "hole": hole,
        "board": board,
        "call": call,
        "pot": snapshot.get("pot"),
        "pot_step": 0 if pot_inexact else snapshot.get("pot_step", 0),
        "opponents": opponents,
        "position": _position(prefix, snapshot),
        "last_to_act": after == [],
        "opponent_checked": _checked(prefix, snapshot, opponent),
        "effective_stack": effective,
        "possible_all_in": possible_all_in,
        "identity_known": bool(opponent and hand.profile_ids.get(opponent)),
        "villain": villain,
        "action": decision.get("action"),
        "aggressor": _aggressor(prefix),
    }, sorted(money_conflicts)


def audit(rows):
    """Return one diagnostic for each recorded postflop decision."""
    hands, results = {}, []
    for row in rows:
        prefix = hands.setdefault(row.get("hand_id"), [])
        board = row.get("board")
        postflop = (
            isinstance(row.get("street"), str)
            and row["street"] in {"flop", "turn", "river"}
        ) or (isinstance(board, list) and len(board) in (3, 4, 5))
        if row.get("type") == "decision" and postflop:
            events = prefix + [row]
            sequence = [e.get("seq") for e in events]
            frames = [e.get("frame") for e in events]
            start_seq = next(
                (e.get("seq") for e in prefix if e.get("type") == "hand_start"), 0
            )
            valid = (
                isinstance(row.get("session_id"), str)
                and bool(row["session_id"])
                and isinstance(row.get("hand_id"), str)
                and bool(row["hand_id"])
                and all(
                    type(seq) is int and seq == expected
                    for expected, seq in enumerate(sequence, 1)
                )
                and all(_valid_frame(e, start_seq) for e in events)
                and all(a <= b for a, b in zip(frames, frames[1:]))
                and all(e.get("session_id") == row.get("session_id") for e in prefix)
            )
            context, reasons = (
                _context(prefix, row) if valid else ({}, ["invalid_prefix"])
            )
            result = bluff_candidates.evaluate(context)
            if reasons:
                result.update(candidate=False, reasons=reasons, amount=None)
            results.append(
                {
                    **context,
                    **result,
                    "hand_id": row.get("hand_id"),
                    "seq": row.get("seq"),
                    "time": row.get("time"),
                    "board": row.get("board"),
                }
            )
        prefix.append(row)
    return results
