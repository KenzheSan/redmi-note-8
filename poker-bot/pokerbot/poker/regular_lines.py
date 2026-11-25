"""Apply three postflop adjustments using confirmed observations of the hand."""

from pokerbot.poker import (
    call_bounds,
    cbet_context,
    history_events,
    opponent_responses,
    players,
    strategy,
)
from pokerbot.poker import postflop_history as betting

STREET_CARDS = {"flop": 3, "turn": 4, "river": 5}
# Thresholds agreed 2026-11-25. An overpair folds to a second barrel costing more than this share of the
# pot after its call; the thin value bet is a third of the pot within half of the shorter stack.
OVERPAIR_FOLD_MIN_PRICE_PERCENT = 25
THIN_VALUE_POT_DIVISOR = 3
THIN_VALUE_STACK_DIVISOR = 2
# The ordinary action each line replaces, and the action it plays instead.
REPLACES = {
    "overpair_turn": ("call", "fold"),
    "river_bluff": ("raise", "check"),
    "thin_value": ("check", "raise"),
}


def applied_why(line, why):
    """The recorded reason of a decision the line changed; it keeps the replaced reason."""
    return f"{line} was[{why}]"


def applied_line(decision):
    """Return the line that already changed this recorded decision and the decision it replaced."""
    why = decision.get("why") or ""
    for line, (before, after) in REPLACES.items():
        start = applied_why(line, "")[:-1]
        if (
            why.startswith(start)
            and why.endswith("]")
            and decision.get("action") == after
        ):
            return line, dict(decision, action=before, why=why[len(start) : -1])
    return None, None


def _new_straights(board):
    """Does the last card create a new way to make a straight with at most two hole cards?"""
    ranks = {strategy.hand_codes.RV[card[0]] for card in board[:-1]}
    if 14 in ranks:
        ranks.add(1)
    new_rank = strategy.hand_codes.RV[board[-1][0]]
    added = {1, 14} if new_rank == 14 else {new_rank}
    for high in range(5, 15):
        window = set(range(high - 4, high + 1))
        old = ranks & window
        new = (ranks | added) & window
        if len(new) >= 3 and new != old:
            return True
    return False


def _second_pair(hole, board):
    made = strategy.best(hole + board)
    if made[0] != 1 or not strategy.own_one_pair(hole, board):
        return False
    pair = made[1][0]
    return sum(strategy.hand_codes.RV[card[0]] > pair for card in board) == 1


def select_line(decision, hole, board):
    action = decision.get("action")
    if len(board) == 4:
        if (
            action == "call"
            and strategy.is_overpair(hole, board)
            and strategy.own_one_pair(hole, board)
        ):
            return "overpair_turn"
    elif len(board) == 5 and decision.get("call") == 0:
        if action == "raise" and strategy.RIVER_BLUFF in (decision.get("why") or ""):
            return "river_bluff"
        if action == "check" and _second_pair(hole, board):
            return "thin_value"
    return None


def _current(prefix, decision, board, line):
    snap = next((e for e in reversed(prefix) if e.get("type") == "snapshot"), {})
    if (
        snap.get("board") != board
        or snap.get("actor") != "ME"
        or snap.get("frame") != decision.get("frame")
    ):
        return None, None, None, "нет текущего принятого кадра"
    labels = players.unique_labels(snap.get("seats", {}))
    recorded_id = (decision.get("villain_info") or {}).get("profile_id")
    for opponent, label in labels.items():
        if (
            recorded_id == players.profile_id(label)
            and betting._heads_up(snap, opponent, label)
            and betting._identity_known(prefix, opponent, label)
        ):
            first = 4 if line == "river_bluff" else 3
            lengths = set(range(first, len(board) + 1))
            local = [e for e in prefix if STREET_CARDS.get(e.get("street")) in lengths]
            snapshots = [e for e in local if e.get("type") == "snapshot"]
            if (
                {STREET_CARDS[e["street"]] for e in snapshots} != lengths
                or any(
                    e.get("board") != board[: STREET_CARDS[e["street"]]]
                    for e in snapshots
                )
                or not betting._continuous(local, opponent, label)
                or any(history_events.is_observation_gap(e) for e in local)
            ):
                return None, None, None, "разрыв наблюдений или смена состава"
            return snap, opponent, label, None
    return None, None, None, "личность соперника не подтверждена"


def _latest_on_frame(prefix, snap, kind):
    return next(
        (
            e
            for e in reversed(prefix)
            if e.get("type") == kind and e.get("frame") == snap["frame"]
        ),
        {},
    )


def _stacks(snap, opponent):
    return [
        call_bounds.interval(record, "stack")
        for record in (snap["seats"]["ME"], snap["seats"][opponent])
    ]


def _profitable_call(equity, snap, hole, call):
    margin, ev = equity.get("stderr_return"), equity.get("call_ev")
    return (
        equity.get("known") is True
        and equity.get("required") is True
        and equity.get("board") == snap["board"]
        and equity.get("hole") == hole
        and equity.get("call_cost") == call
        and strategy._finite(margin)
        and strategy._finite(ev)
        and margin >= 0
        and ev > 2 * margin
    )


def _overpair(prefix, decision, hole, board, snap, opponent, label, stacks, equity):
    if decision.get("villain") == "maniac":
        return "против maniac"
    if not (
        strategy.suits_on(board) >= 3 > strategy.suits_on(board[:-1])
        or _new_straights(board)
    ):
        return "тёрн не закрыл угрозу"
    call, pot = decision["call"], decision["pot"]
    if not strategy.valid_amount(call, positive=True):
        return "доплата не прочитана"
    bettor = betting.facing_bettor(prefix, board, call, pot)
    if not bettor or not betting.matched_wager(
        prefix, board[:3], board, opponent, label, opponent, "bet"
    ):
        return "вторая ставка с оплаченным флопом не доказана"
    _, _, (call_low, call_high), (_, pot_high) = bettor
    if call_low * 100 <= OVERPAIR_FOLD_MIN_PRICE_PERCENT * (pot_high + call_low):
        return "цена не доказана выше 25%"
    if (
        stacks[0][0] <= call_high
        or min(stacks[0][0], stacks[1][0] + call_low) <= pot_high - call_low
        or (decision.get("why") or "").startswith("equity EV=")
        or _profitable_call(equity, snap, hole, call)
    ):
        return "короткий стек или доказанный выгодный колл"
    if (
        strategy.straight_flush_draw_outs(hole, board)
        >= strategy.SECOND_BARREL_DRAW_OUTS
    ):
        return "сильное дро"
    return None


def _river_bluff(prefix, hole, board, opponent, label):
    suit = hole[0][1]
    if (
        hole[1][1] != suit
        or sum(card[1] == suit for card in board[:-1]) != 2
        or board[-1][1] == suit
        or strategy.suits_on(board) >= 3
        or board[-1][0] in {card[0] for card in board[:-1]}
        or _new_straights(board)
    ):
        return "нет промахнувшегося флеш-дро на бланке"
    if not any(
        e.get("type") == "input_sent"
        and e.get("street") == "turn"
        and e.get("action") == "raise"
        and strategy.valid_amount(e.get("actual_to"), positive=True)
        for e in prefix
    ) or not betting.matched_wager(
        prefix, board[:4], board, opponent, label, "ME", "opening"
    ):
        return "доставка и оплата ставки тёрна не доказаны"
    return None


def _checked_through(prefix, street, opponent):
    actions = [
        e for e in prefix if e.get("street") == street and e.get("type") == "action"
    ]
    inputs = [
        e for e in prefix if e.get("street") == street and e.get("type") == "input_sent"
    ]
    return (
        any(e.get("seat") == opponent for e in actions)
        and all(
            e.get("action") == "check"
            and e.get("certainty") == "observed"
            and e.get("to") == 0
            for e in actions
        )
        and all(e.get("action") == "check" for e in inputs)
        and (bool(inputs) or any(e.get("seat") == "ME" for e in actions))
    )


def _thin_value(prefix, decision, snap, board, opponent):
    if decision.get("villain") not in (None, "station"):
        return "профиль вне окна тонкого добора"
    if strategy.scary(board) or _new_straights(board):
        return "опасный ривер"
    if (
        opponent_responses.after_hero(
            snap.get("seat_order"),
            decision.get("dealer", snap.get("dealer")),
            {"ME", opponent},
            "ME",
        )
        != []
        or not cbet_context._checked(prefix, snap, opponent)
        or not all(
            _checked_through(prefix, street, opponent) for street in ("flop", "turn")
        )
        or any(
            betting._bet(e["seats"][seat]) != (0, 0)
            for e in prefix
            if e.get("type") == "snapshot"
            and e.get("street") in ("flop", "turn", "river")
            for seat in ("ME", opponent)
        )
    ):
        return "позиция или чеки не доказаны"
    return None


def evaluate(prefix, decision, hole, board, line, *, ledger=None, equity=None):
    """Return the permitted action and cap, or the reason to preserve the decision."""
    snap, opponent, label, refusal = _current(prefix, decision, board, line)
    if refusal:
        return None, None, refusal, None
    if ledger is None:
        ledger = _latest_on_frame(prefix, snap, "pot_context")
    if not isinstance(ledger, dict) or "required" not in ledger:
        # Without the pot ledger side pots are unknown: no line may change the decision.
        return None, None, "учёт банка не прочитан", None
    pot = betting._pot(snap)
    displayed_pot = decision.get("pot")
    stacks = _stacks(snap, opponent)
    if (
        not pot
        or not pot[0]
        or not strategy.valid_amount(displayed_pot, positive=True)
        or not pot[0] <= displayed_pot <= pot[1]
        or not strategy.valid_amount(decision.get("bb"), positive=True)
        or any(not stack or not stack[0] for stack in stacks)
        or decision.get("all_in_signal")
        or decision.get("villain_allin")
        or ledger.get("required")
        or cbet_context.MONEY_CONFLICTS & set(ledger.get("reasons", ()))
    ):
        return None, None, "суммы не подтверждены или возможен олл-ин", None
    if line == "overpair_turn":
        if equity is None:
            equity = _latest_on_frame(prefix, snap, "equity_context")
        refusal = _overpair(
            prefix, decision, hole, board, snap, opponent, label, stacks, equity
        )
        return "fold" if not refusal else None, None, refusal, snap
    if any(betting._bet(snap["seats"][seat]) != (0, 0) for seat in ("ME", opponent)):
        return None, None, "бесплатный ход не доказан", None
    if line == "river_bluff":
        refusal = _river_bluff(prefix, hole, board, opponent, label)
        return "check" if not refusal else None, None, refusal, snap
    refusal = _thin_value(prefix, decision, snap, board, opponent)
    amount = pot[0] // THIN_VALUE_POT_DIVISOR
    limit = min(stack[0] for stack in stacks) // THIN_VALUE_STACK_DIVISOR
    if not refusal and not decision["bb"] <= amount <= limit:
        refusal = "⅓ банка не помещается в лимит"
    return ("raise", amount, None, snap) if not refusal else (None, None, refusal, snap)
