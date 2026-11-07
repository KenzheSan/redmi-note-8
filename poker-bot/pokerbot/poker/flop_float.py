"""One bounded backdoor call, followed by ordinary rules only after improvement."""

from pokerbot.poker import (
    analysis,
    call_bounds,
    hand_codes,
    history_events,
    opponent_responses,
    strategy,
)

VERSION = "bounded-flop-float-v1"


def _pattern(hole, board):
    if (
        len(board) != 3
        or strategy.best(hole + board)[0] != 0
        or strategy.texture(board) != "dry"
    ):
        return None
    ranks = {hand_codes.RV[c[0]] for c in hole}
    all_ranks = {hand_codes.RV[c[0]] for c in hole + board}
    suits = {c[1] for c in hole if sum(x[1] == c[1] for x in hole + board) == 3}
    if not suits:
        return None
    ace = next((c for c in hole if c[0] == "A"), None)
    if ace and ace[1] in suits:
        # Both hole ranks must contribute; a board-only runner-runner straight is insufficient.
        if 14 in all_ranks:
            all_ranks.add(1)
        for low in range(1, 11):
            window = set(range(low, low + 5))
            used = {1 if r == 14 and low == 1 else r for r in ranks}
            if used <= window and len(all_ranks & window) == 3:
                return "ace_backdoors"
    if min(ranks) > max(hand_codes.RV[c[0]] for c in board):
        return "overcards_backdoor"
    return None


def _accepted(record, field, recoveries=(), seat=None):
    sources = [
        r for r in recoveries if r.get("field") == field and r.get("seat") == seat
    ]
    if len(sources) > 1:
        return None
    source = sources[0] if sources else record
    value = source.get("before") if sources else source.get(field)
    step = source.get("step") if sources else source.get(field + "_step", 1)
    if not strategy.valid_amount(value) or not strategy.valid_amount(
        step, positive=True
    ):
        return None
    if step > 1 and step * 100 > value:
        return None
    return call_bounds.interval(record, field, recoveries, seat)


def _recoveries(snapshot):
    recovery = snapshot.get("amount_recovery", {})
    if not isinstance(recovery, dict):
        return None
    conflicts = recovery.get("conflicts", [])
    if not isinstance(conflicts, list) or conflicts:
        return None
    records = recovery.get("recoveries", [])
    return (
        records
        if isinstance(records, list) and all(isinstance(r, dict) for r in records)
        else None
    )


def _improved(hole, board, prior):
    if {c[0] for c in hole} & {c[0] for c in board}:
        return True
    made = strategy.best(hole + board)
    if made[0] >= 4 and (len(board) < 5 or made > strategy.best(board)):
        return True
    initial = strategy.outs(hole, prior["board"])
    return len(board) == 4 and strategy.outs(hole, board) > initial


def _evidence(hand, hole, board, call, pot, displayed, observed_at, dealer, opponents):
    snapshot = hand.previous if hand is not None else None
    if (
        not isinstance(snapshot, dict)
        or observed_at is None
        or snapshot.get("time") != observed_at
        or snapshot.get("board") != board
        or hand.hole != hole
        or snapshot.get("actor") != "ME"
    ):
        return "unaccepted_frame"
    roster = analysis.showdown_opponents(hand)
    if roster is None or len(roster) != 1 or roster != list(opponents):
        return "participation_unknown"
    active = {"ME", roster[0]}
    if (
        opponent_responses.after_hero(snapshot.get("seat_order"), dealer, active, "ME")
        != []
    ):
        return "position_unproven"
    if any(
        e.get("type") == "gap"
        and e.get("reason")
        in {"player_changed", "seat_left", "seat_joined", "cards_disappeared"}
        and (e.get("seat") in active or e.get("seat") is None)
        for e in hand.events
    ):
        return "participation_gap"
    ledger = hand.pot_ledger
    seats = snapshot.get("seats", {})
    if (
        ledger.all_in
        or getattr(ledger, "required", False)
        or getattr(getattr(ledger, "all_in_status", None), "seen_hint", False)
        or snapshot.get("side_pots")
        or any(
            seats[n].get("badge") == "allin" or seats[n].get("stack") == 0
            for n in active
        )
    ):
        return "possible_all_in"
    recovery = _recoveries(snapshot)
    if (
        recovery is None
        or not isinstance(displayed, dict)
        or displayed.get("call_known", True) is not True
    ):
        return "amounts_unknown"
    price = _accepted(displayed, "call")
    bank = _accepted(displayed, "pot")
    target = _accepted(seats[roster[0]], "bet", recovery, roster[0])
    if (
        price is None
        or bank is None
        or target is None
        or _accepted(seats["ME"], "bet", recovery, "ME") != (0, 0)
        or bank != _accepted(snapshot, "pot", recovery)
        or not bank[0] <= pot <= bank[1]
        or not max(price[0], target[0]) <= call <= min(price[1], target[1])
    ):
        return "amounts_unmatched"
    starts = [
        i
        for i, e in enumerate(hand.events)
        if e.get("type") == "street" and e.get("street") == "flop"
    ]
    if len(starts) != 1 or hand.events[starts[0]].get("board") != board:
        return "flop_start_unknown"
    current = hand.events[starts[0] + 1 :]
    if any(e.get("type") == "snapshot" and _recoveries(e) is None for e in current):
        return "flop_amount_conflict"
    if any(
        history_events.is_observation_gap(e) or e.get("type", "").startswith("input_")
        for e in current
    ):
        return "flop_observation_gap_or_input"
    actions = [e for e in current if e.get("type") == "action"]
    if len(actions) != 1:
        return "not_first_bet"
    bet = actions[0]
    if (
        bet.get("seat") != roster[0]
        or bet.get("action") != "bet"
        or bet.get("certainty") not in ("observed", "inferred")
        or bet.get("source") != "bet_delta"
        or bet.get("allin") is not False
        or bet.get("to") != seats[roster[0]].get("bet")
    ):
        return "bet_unproven"
    before_bet = current[: current.index(bet)]
    anchors = [
        e
        for e in before_bet
        if e.get("type") == "snapshot" and e.get("actor") == roster[0]
    ]
    if not anchors:
        return "zero_bets_unproven"
    anchor = anchors[-1]
    old_seats = anchor.get("seats", {})
    original = _recoveries(anchor)
    if (
        original is None
        or anchor.get("board") != board
        or {n for n, rec in old_seats.items() if rec.get("cards") is True} != active
        or any(
            _accepted(old_seats.get(n, {}), "bet", original, n) != (0, 0)
            for n in active
        )
    ):
        return "zero_bets_unproven"
    old_pot = _accepted(anchor, "pot", original)
    if (
        old_pot is None
        or bank[1] < old_pot[0] + target[0]
        or bank[0] > old_pot[1] + target[1]
    ):
        return "flop_pot_conflict"
    return None


def evaluate(
    hand,
    hole,
    board,
    call,
    pot,
    bb,
    *,
    observed_at,
    dealer,
    opponents,
    aggressor=False,
    villain=None,
    displayed=None,
    call_known=True,
    prior=None,
    attempted=False,
):
    """Return a frame-bound proposal; only the strategy may grant a paid action."""
    if not strategy.valid_cards(hole, board) or not board:
        return None
    result = dict(
        version=VERSION,
        action=None,
        reason=None,
        hole=list(hole),
        board=list(board),
        call=call,
        pot=pot,
        bb=bb,
    )
    if prior and prior.get("hole") == hole and prior.get("board") == board[:3]:
        result["line"] = "guard"
        if len(board) == 3 or not _improved(hole, board, prior):
            result.update(
                action="check" if call == 0 else "fold",
                reason="float_already_attempted"
                if len(board) == 3
                else "float_unimproved",
            )
        else:
            result["reason"] = "improved_use_hand_rules"
        return result
    pattern = _pattern(hole, board)
    if pattern is None:
        return None
    result.update(line="entry", pattern=pattern)
    if not all(
        (
            strategy.valid_amount(call, positive=True),
            strategy.valid_amount(pot, positive=True),
            strategy.valid_amount(bb, positive=True),
        )
    ):
        reason = "amounts_unknown"
    elif call > 2 * bb or 4 * call > pot:
        reason = "price_limit"
    elif not aggressor or attempted:
        reason = "not_first_hero_response"
    elif villain not in (None, "maniac"):
        reason = "opponent_rule"
    elif call_known is not True:
        reason = "call_unknown"
    else:
        reason = _evidence(
            hand, hole, board, call, pot, displayed, observed_at, dealer, opponents
        )
    result["reason"] = reason or "first_small_bet_with_backdoors"
    if reason is None:
        result.update(action="call", opponent=opponents[0])
    return result
