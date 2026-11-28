"""A made-hand value bet that survives a refused bounded line, with no I/O.

The selective c-bet and delayed-value lines check whenever a money proof is missing. Those proofs
bind a bet's size, not the hand's strength: the cards are read, only amounts are imprecise. 15:57 AhAc
on 3c-8c-Qd-Td checked flop and turn heads-up into a 32450 pot because the flop check, the pot and the
stack were unproven, and five such top-pair hands won only the preflop pot (agreed 2026-11-10).
"""

from pokerbot.poker import strategy

VERSION = "value-fallback-v1"
# This pool calls bets up to half the pot and folds to bigger ones (pots we were out of, heads-up:
# 4 of 20 folds to at most half pot, 11 of 17 above it), so worse hands keep paying half (2026-11-10).
POT_SHARE = 0.5
VALUE_KINDS = ("strong", "pair_top")


def evaluate(
    rule, *, board, call, opponents, pot_low, depths, bb, attempted, checked, all_in
):
    """Restore the strategy's own value bet at a bounded size, or explain the refusal.

    `rule` is the strategy's (action, why, bet_to) before any policy replaced it. `pot_low` is the
    pot's lower bound and `depths` the read or proven effective stacks. An unknown stack leaves the
    cap empty: the ordinary raise path picks our All-in only for a target of at least our whole
    stack proven on the frame (agreed 2026-11-28), and a shorter opponent's "Max" preset may
    still cover a target at least its size (agreed 2026-10-26). `all_in` is an explicit
    sign only (badge, tracker, hint, side pots); an unread stack is the case this line handles.
    """
    action, why, amount = rule
    result = {
        "version": VERSION,
        "action": "check",
        "amount": 0,
        "max_amount": None,
        "rule_amount": amount,
        "reasons": [],
    }
    reasons = result["reasons"]
    words = why.split() if isinstance(why, str) else []
    if action != "raise" or not words or words[0] not in VALUE_KINDS:
        reasons.append("not_value")
    elif "value" not in words:
        reasons.append("not_value")
    if not isinstance(board, list) or len(board) not in (3, 4):
        reasons.append("street_outside")
    if call != 0:
        reasons.append("facing_bet")
    if opponents != 1:
        reasons.append("not_heads_up")
    if attempted:
        reasons.append("already_attempted")
    if checked:
        # A check already sent on this street may have passed the turn: never act on top of it.
        reasons.append("already_checked")
    if all_in:
        reasons.append("opponent_all_in")
    if not strategy.valid_amount(pot_low, positive=True):
        reasons.append("pot_lower_unknown")
    if not strategy.valid_amount(amount, positive=True):
        reasons.append("amount_unknown")
    if reasons:
        return result
    size = min(amount, int(pot_low * POT_SHARE))
    known = [n for n in depths if strategy.valid_amount(n, positive=True)]
    if known:
        cap = min(known) // 3
        # Presets/slider may round up: leave room while binding the executor itself.
        size = min(size, cap * 95 // 100)
        result["max_amount"] = cap
    if not strategy.valid_amount(bb, positive=True) or size < bb:
        reasons.append("below_minimum_bet")
        result["max_amount"] = None
        return result
    result.update(action="raise", amount=size)
    reasons.append("money_unproven_value")
    return result
