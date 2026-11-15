"""A flop bluff c-bet that survives a refused selective c-bet window, with no I/O.

In position on a dry unpaired Q+ flop the selective c-bet window checked all 21 times on 13-15 Nov:
it never proved the all-in status and the effective depth, and it bluffs only with an overcard plus a
backdoor flush draw. Out of position the strategy already bluffs 3/4 pot there within bluff_limit,
and the pool folded about 70% to heads-up flop bets (78-94% on dry Q+ boards). Agreed with the user
2026-11-15: the strategy's own bluff c-bet is restored after such a refusal, bounded the same way.

Review 2026-11-15 narrowed it: only a refusal made with the full hand history (never the table-only
scope check) and only for the proofs listed below; any other refusal, such as a bet over the
window's own stack cap or unproven participation, keeps the check.
"""

from pokerbot.poker import strategy

VERSION = "bluff-fallback-v1"
# Window refusals that leave the strategy's bluff to decide: missing all-in/depth proofs, an unproven
# check (our turn with nothing to call), and the window's own overcard-plus-backdoor hand filter.
RESTORABLE = frozenset(
    (
        "hand_ineligible",
        "opponent_check_unproven",
        "all_in_unknown",
        "effective_bounds_unknown",
        "money_conflict",
    )
)


def evaluate(
    rule,
    *,
    hole,
    board,
    refusal,
    table_only,
    opponents,
    attempted,
    checked,
    all_in,
    limit,
    bb,
    conflict_cap,
):
    """Restore the strategy's bluff c-bet at its own size under `limit`, or explain the refusal.

    `rule` is the strategy's (action, why, bet_to) before the window replaced it and `refusal` the
    window's reasons. `limit` is strategy.bluff_limit for the current depths. A money conflict also
    needs the whole bet inside `conflict_cap` (a third of min(40 BB, our stack)): the pot it was
    sized from is in doubt, and a cut bluff is called by this pool (agreed 2026-11-14).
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
    if action != "raise" or not isinstance(why, str) or strategy.BLUFF_CBET not in why:
        reasons.append("not_bluff")
    if table_only:
        reasons.append("table_only_refusal")
    refusal = list(refusal or ())
    if not refusal or any(reason not in RESTORABLE for reason in refusal):
        reasons.append("refusal_not_restorable")
    if not (
        isinstance(hole, list)
        and isinstance(board, list)
        and len(hole) == 2
        and strategy.valid_cards(hole, board)
    ):
        reasons.append("cards_invalid")
    elif strategy.paired_hole(hole, board):
        # A pocket pair or a paired hole card has showdown value: the window never bluffs it either.
        reasons.append("showdown_value")
    if not isinstance(board, list) or len(board) != 3:
        reasons.append("street_outside")
    if opponents != 1:
        reasons.append("not_heads_up")
    if attempted:
        reasons.append("already_attempted")
    if checked:
        # A check already sent on this street may have passed the turn: never act on top of it.
        reasons.append("already_checked")
    if all_in:
        reasons.append("opponent_all_in")
    if not strategy.valid_amount(amount, positive=True):
        reasons.append("amount_unknown")
    if not strategy.valid_amount(limit, positive=True):
        reasons.append("stack_limit_unknown")
    if reasons:
        return result
    size = min(amount, limit)
    if "money_conflict" in refusal:
        if not strategy.fits_unknown_depth(size, conflict_cap):
            reasons.append("conflict_over_cap")
            return result
        limit = min(limit, conflict_cap)
    if not strategy.valid_amount(bb, positive=True) or size < bb:
        reasons.append("below_minimum_bet")
        return result
    result.update(action="raise", amount=size, max_amount=limit)
    reasons.append("money_unproven_bluff")
    return result
