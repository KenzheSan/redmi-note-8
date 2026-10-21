"""Assemble bounded equity analysis from one hand; no screen, game actions or file I/O."""

import hashlib
import json
import time
from copy import deepcopy

from pokerbot.poker import equity, history_events, opponent_ranges, pots, strategy

SEED_VERSION = "semantic-state-v1"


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


def _positions(hand, seat_order):
    start = next((e for e in hand.events if e["type"] == "hand_start"), {})
    occupied = [n for n in seat_order if n in start.get("players", {})]
    dealer = start.get("dealer")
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
        elif start.get("table_size") == 9 and len(order) >= 7:
            labels.append("MP" if from_end <= 2 else "EP")
        else:
            labels.append("MP" if from_end == 1 else "UTG")
    return dict(zip(order, labels))


def context(hand, hole, board, call, profiles=None, seat_order=()):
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
    }
    if (
        len(hole) != 2
        or len(board) not in (3, 4, 5)
        or len(set(hole + board)) != len(hole + board)
        or any(c not in strategy.DECK for c in hole + board)
        or hole != hand.hole
        or board != hand.pot_ledger.board
    ):
        result["reasons"] = ["cards_mismatch"]
        return result
    if not money["known"]:
        result["reasons"] = list(money["reasons"])
        return result
    events = decision_events(hand.events)
    opponents = sorted(money["obligations"])
    positions = _positions(hand, seat_order)
    start = next((e for e in hand.events if e["type"] == "hand_start"), {})
    table_size = start.get("table_size") or (9 if len(seat_order) == 9 else 5)
    state = json.dumps(
        {
            "hole": hole,
            "board": board,
            "money": money,
            "events": events,
            "stacks": hand.pot_ledger.stacks,
            "profiles": profiles or {},
            "positions": positions,
            "table_size": table_size,
            "version": opponent_ranges.VERSION,
            "seed_version": SEED_VERSION,
        },
        sort_keys=True,
    )
    cached = getattr(hand, "equity_cache", None)
    if cached is not None and cached[0] == state:
        hand.decision_ranges = cached[2]
        return deepcopy(cached[1])
    model = opponent_ranges.build(
        hole, board, opponents, events, profiles, positions, table_size=table_size
    )
    seed = int.from_bytes(hashlib.sha256(state.encode()).digest()[:8], "big")
    estimated = equity.estimate(
        hole,
        board,
        model["ranges"],
        money["pots"],
        call_cost=money["call_cost"],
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
        if money["eligible_pot_after_call"]
        else None,
    )
    # The model is read-only after construction; diagnostics can retain this same object.
    hand.decision_ranges = {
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
