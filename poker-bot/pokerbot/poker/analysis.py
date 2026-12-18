"""Assemble bounded equity analysis from one hand; no screen, game actions or file I/O."""

import hashlib
import json
import time
from copy import deepcopy

from pokerbot.poker import (
    call_bounds,
    equity,
    facing_bet,
    forced_bets,
    hand_eval,
    history_events,
    limits,
    opponent_ranges,
    pots,
    range_lines,
    range_policy,
)

SEED_VERSION = "semantic-state-v1"

SHOWDOWN_MONEY_REASONS = {
    pots.LATE_CARD_READ,
    "amount_conflict",
    "bet_regressed",
    "call_mismatch",
    "card_state_unknown",
    "contributions_unknown",
    "hero_stack_unknown",
    "imprecise_contribution",
    "initial_pot_rounded",
    "late_start",
    "missing_street_action",
    "missing_street_data",
    "pot_mismatch",
    "pot_unread",
    "round_end_unconfirmed",
    "unread_bet",
    "all_in_closure_invalidated",
}


def showdown_opponents(hand):
    """A complete current roster; a missing card back alone never proves a fold."""
    if hand.previous is None:
        return None
    seats = hand.previous.get("seats", {})
    held = history_events.held_seats(hand.events)
    folded = hand.folded | hand.pot_ledger.folded
    if held - folded - seats.keys():
        return None
    for e in hand.events:
        reason = e.get("reason") if e.get("type") == "gap" else None
        if reason not in {"player_changed", "seat_joined", "seat_left"}:
            continue
        seat = e.get("seat")
        if seat is not None and (seat not in held or seat in folded):
            continue
        back = seats.get(seat, {}).get("cards") is True
        if seat is not None and reason != "player_changed" and back:
            continue
        return None
    late = {
        e.get("seat")
        for e in hand.events
        if e.get("type") == "gap" and e.get("reason") == "seat_joined"
    } - held
    all_in = hand.pot_ledger.all_in
    if seats.get("ME", {}).get("cards") is not True or "ME" in folded:
        return None
    opponents = []
    for seat, rec in seats.items():
        if seat == "ME" or seat in late:
            continue
        if rec.get("cards") is True:
            if seat in folded or rec.get("badge") == "fold":
                return None
            opponents.append(seat)
        elif seat in all_in and seat not in folded:
            opponents.append(seat)
        elif _sitting_out(seat, rec, held):
            continue
        elif seat not in folded:
            return None
    return sorted(opponents) if opponents else None


def _sitting_out(seat, rec, held):
    """Occupied but never dealt in: chips behind, no cards and no bet the whole hand.

    15:55 KhTh 4of5 lost three streets of equity to such a seat. A zero or unread stack may be an
    unconfirmed all-in, so it still blocks the roster."""
    return (
        seat not in held
        and rec.get("cards") is False
        and isinstance(rec.get("stack"), (int, float))
        and rec["stack"] > 0
        and not rec.get("bet")
    )


def decision_events(events):
    """Keep only explicit game evidence in the baseline model and seed."""
    return history_events.decision_observations(events)


def closed_call(board, money, stacks, hero="ME"):
    """Prove that our call needs no future contribution to the projected eligible pots."""
    if (
        len(board) not in (3, 4, 5)
        or not money.get("known")
        or not money.get("call_cost")
    ):
        return False
    opponents = set(money.get("obligations", {}))
    if not opponents:
        return False
    all_in = set(money.get("all_in", []))
    if opponents <= all_in:
        return True
    if len(opponents) == 1 and stacks.get(hero) == money["call_cost"]:
        return True
    bets = money.get("street_bets", {})
    if len(board) != 5 or any(not pots.amount(bets.get(n)) for n in opponents | {hero}):
        return False
    target = max(bets[n] for n in opponents | {hero})
    return all(n in all_in or bets[n] == target for n in opponents)


def journal_positions(hand, seat_order):
    """Keep the opening journal map independent of the position used for play."""
    start = next((e for e in hand.events if e["type"] == "hand_start"), {})
    seats = set(start.get("players", {})) - history_events.sitting_out_seats(
        hand.events
    )
    return _position_labels(
        seat_order, seats, start.get("dealer"), start.get("table_size")
    )


def _positions(hand, seat_order, confirmed_dealer=None):
    """Use the same blind proof and dealt seats as play when the button is established."""
    dealt = history_events.dealt_seats(hand.events)
    if dealt:
        dealer = forced_bets.first_blind_button(
            hand.events, dealt, fallback=confirmed_dealer
        )
        if dealer is not None:
            return _position_labels(
                seat_order, dealt | {dealer}, dealer, len(seat_order)
            )
    if forced_bets.unresolved_sit_out(hand.events, dealt or set()):
        return {}
    positions = journal_positions(hand, seat_order)
    return positions if set(positions) == dealt else {}


def _position_labels(seat_order, dealt, dealer, table_size):
    occupied = [n for n in seat_order if n in dealt]
    if dealer not in occupied or len(occupied) < 2:
        return {}
    order = occupied[occupied.index(dealer) :] + occupied[: occupied.index(dealer)]
    if len(order) == 2:
        return dict(zip(order, ("BTN", "BB")))
    labels = ["BTN", "SB", "BB"]
    for k in range(3, len(order)):
        from_end = len(order) - 1 - k
        if from_end == 0:
            labels.append("CO")
        elif table_size == 9 and len(order) >= 7:
            labels.append("MP" if from_end <= 2 else "EP")
        else:
            labels.append("MP" if from_end == 1 else "UTG")
    return dict(zip(order, labels))


def context(
    hand,
    hole,
    board,
    call,
    profiles=None,
    seat_order=(),
    displayed=None,
    observed_at=None,
    positions=None,
):
    """Analyze the current decision, caching only an identical state of this hand."""
    hand.decision_ranges = None
    if not board:
        return None
    started = time.monotonic()
    money = hand.pot_ledger.context(call)
    result = {
        "known": False,
        "required": closed_call(board, money, hand.pot_ledger.stacks),
        "reasons": [],
        "hole": list(hole),
        "board": list(board),
        "call_cost": money.get("call_cost"),
        "assumptions": {},
        "seed_version": SEED_VERSION,
        "money_known": bool(money["known"]),
        "money_reasons": list(money["reasons"]),
        "scope": "pot",
        "range_version": None,
        "range_selection": None,
    }
    if (
        len(hole) != 2
        or len(board) not in (3, 4, 5)
        or len(set(hole + board)) != len(hole + board)
        or any(c not in hand_eval.DECK for c in hole + board)
        or hole != hand.hole
        or board != hand.pot_ledger.board
    ):
        result["reasons"] = ["cards_mismatch"]
        return result
    showdown = not money["known"]
    bounded_money = None
    if showdown:
        opponents = showdown_opponents(hand)
        if set(money["reasons"]) - SHOWDOWN_MONEY_REASONS or opponents is None:
            result["reasons"] = list(money["reasons"])
            if opponents is None:
                result["reasons"].append("participants_unknown")
            return result
        result.update(scope="showdown", required=False)
        if pots.LATE_CARD_READ not in money["reasons"]:
            bounded_money = call_bounds.closing_river(hand, opponents, displayed, call)
        layers, cost = [{"amount": 1, "eligible": ["ME"] + opponents}], 0
    else:
        opponents = sorted(money["obligations"])
        layers, cost = money["pots"], money["call_cost"]
    events = decision_events(hand.events)
    if positions is None:
        positions = _positions(hand, seat_order)
    start = next((e for e in hand.events if e["type"] == "hand_start"), {})
    table_size = start.get("table_size") or (9 if len(seat_order) == 9 else 5)
    selection = range_policy.evaluate(
        hand, hole, board, opponents, positions, observed_at
    )
    version = selection["selected_version"]
    result.update(range_version=version, range_selection=selection)
    semantic_state = {
        "hole": hole,
        "board": board,
        "money": money,
        "events": events,
        "stacks": hand.pot_ledger.stacks,
        "profiles": profiles or {},
        "positions": positions,
        "table_size": table_size,
        "version": version,
        "seed_version": SEED_VERSION,
    }
    if showdown:
        semantic_state.update(scope="showdown", opponents=opponents)
        if bounded_money is not None:
            semantic_state["money_bounds"] = bounded_money
            semantic_state["nominal_call"] = call
    state = json.dumps(semantic_state, sort_keys=True)
    cached = getattr(hand, "equity_cache", None)
    if cached is not None and cached[0] == state:
        hand.decision_ranges = cached[2]
        result = deepcopy(cached[1])
        result.update(range_version=version, range_selection=selection)
        return result
    builder = (
        range_lines.build if version == range_lines.VERSION else opponent_ranges.build
    )
    model = builder(
        hole,
        board,
        opponents,
        hand.events if version == range_lines.VERSION else events,
        profiles,
        positions,
        table_size=table_size,
    )
    seed = int.from_bytes(hashlib.sha256(state.encode()).digest()[:8], "big")
    estimated = equity.estimate(
        hole,
        board,
        model["ranges"],
        layers,
        call_cost=cost,
        seed=seed,
        time_budget=max(0.0, min(0.35, 0.5 - (time.monotonic() - started))),
    )
    result.update(
        estimated,
        required=result["required"],
        assumptions=deepcopy(model["assumptions"]),
        hole=list(hole),
        board=list(board),
        pot_odds=money["call_cost"] / money["eligible_pot_after_call"]
        if not showdown and money.get("eligible_pot_after_call")
        else None,
    )
    if showdown:
        result["stderr_equity"] = result.get("stderr_return")
        result["per_pot"] = []
        for field in (
            "call_cost",
            "call_ev",
            "expected_return",
            "eligible_pot_after_call",
            "stderr_return",
        ):
            result[field] = None
        call_bounds.apply(result, bounded_money, call)
    hand.decision_ranges = {
        "version": version,
        "hole": list(hole),
        "board": list(board),
        "opponents": opponents,
        "profiles": dict(profiles or {}),
        "positions": positions,
        "table_size": table_size,
        "model": model,
        "analysis_known": bool(result["known"]),
        "analysis_required": bool(result["required"]),
    }
    hand.equity_cache = state, deepcopy(result), hand.decision_ranges
    return result


def range_advice(result, hole, board, call, pot):
    """Shadow advice against a bet: call when our equity against the range model, less two standard
    errors, covers the price. Only when every opponent's range already applied a bet or call on this
    street - without it the range is near-random hands. Logged beside the rule decision, never used
    to act (agreed with the user 2026-10-26)."""
    if not result or not result.get("known") or len(board) not in (3, 4, 5):
        return None
    if pots.LATE_CARD_READ in (result.get("money_reasons") or ()):
        return None
    if result.get("hole") != list(hole) or result.get("board") != list(board):
        return None
    if not limits.valid_amount(call, positive=True) or not limits.valid_amount(
        pot, positive=True
    ):
        return None
    low = facing_bet.range_equity(result, hole, board)
    if low is None:
        return None
    price = round(call / (pot + call), 4)
    return {
        "action": "call" if low >= price else "fold",
        "equity": result["equity"],
        "price": price,
    }
