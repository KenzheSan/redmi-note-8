"""Pure offline screening of selective semi-bluffs, never a live betting rule.

Clean outs here mean conservative next-card nut completions on an unpaired
board. They do not measure showdown equity, future redraws or monetary EV.
"""

from pokerbot.poker import hand_codes, strategy


def _straight_high(cards):
    values = {hand_codes.RV[card[0]] for card in cards}
    if 14 in values:
        values.add(1)
    return max(
        (low + 4 for low in range(1, 11) if set(range(low, low + 5)) <= values),
        default=0,
    )


def _nut_straight(hole, board):
    high = _straight_high(hole + board)
    if not high or any(_straight_high(board + [card]) >= high for card in hole):
        return False  # Both private cards must contribute, not just the board.
    values = {hand_codes.RV[card[0]] for card in board}
    if 14 in values:
        values.add(1)
    # A higher five-rank window with at most two absent ranks is available
    # to an opponent. Aces can also be low in the wheel.
    return not any(
        low + 4 > high and len(set(range(low, low + 5)) - values) <= 2
        for low in range(1, 11)
    )


def _opponent_straight_flush(hole, board, suit, above=0):
    values = {hand_codes.RV[card[0]] for card in board if card[1] == suit}
    unseen = {
        hand_codes.RV[rank]
        for rank in hand_codes.RANKS
        if rank + suit not in hole + board
    }
    if 14 in values:
        values.add(1)
    if 14 in unseen:
        unseen.add(1)
    for low in range(1, 11):
        missing = set(range(low, low + 5)) - values
        if low + 4 > above and len(missing) <= 2 and missing <= unseen:
            return True
    return False


def _clean_outs(hole, board):
    seen = set(hole + board)
    clean = 0
    for card in strategy.DECK:
        if card in seen or card[0] in {item[0] for item in board}:
            continue  # Pairing the board can give a full house to an opponent.
        after = board + [card]
        suit = card[1]
        suited = [item for item in hole + after if item[1] == suit]
        highest_private = max(
            (hand_codes.RV[item[0]] for item in hole if item[1] == suit),
            default=0,
        )
        highest_off_board = max(
            hand_codes.RV[rank] for rank in hand_codes.RANKS if rank + suit not in board
        )
        nut_flush = (
            len(suited) >= 5
            and highest_private == highest_off_board
            and not _opponent_straight_flush(hole, after, suit)
        )
        straight_flush_high = _straight_high(suited)
        nut_straight_flush = straight_flush_high > 0 and not _opponent_straight_flush(
            hole, after, suit, above=straight_flush_high
        )
        nut_straight = strategy.suits_on(after) < 3 and _nut_straight(hole, after)
        if nut_flush or nut_straight or nut_straight_flush:
            clean += 1
    return clean


def _proof_reasons(context):
    reasons = []
    action = context.get("action")
    if not isinstance(action, str) or not action:
        reasons.append("action_unknown")
    elif action != "check":
        reasons.append("existing_action")
    call = context.get("call")
    if not strategy.valid_amount(call):
        reasons.append("call_unknown")
    elif call != 0:
        reasons.append("facing_bet")
    opponents = context.get("opponents")
    if not isinstance(opponents, list) or any(
        not isinstance(seat, str) or not seat for seat in opponents
    ):
        reasons.append("opponents_unknown")
    elif len(opponents) != 1:
        reasons.append("not_heads_up")
    if context.get("position") not in (
        "EP",
        "UTG",
        "UTG1",
        "UTG2",
        "MP",
        "MP1",
        "MP2",
        "HJ",
        "CO",
        "BTN",
        "SB",
        "BB",
    ):
        reasons.append("position_unknown")
    if context.get("last_to_act") is not True:
        reasons.append("not_last_to_act")
    if context.get("opponent_checked") is not True:
        reasons.append("opponent_check_unproven")
    if not strategy.valid_amount(context.get("pot"), positive=True):
        reasons.append("pot_unknown")
    if type(context.get("pot_step")) is not int or context["pot_step"] != 1:
        reasons.append("pot_inexact")
    if not strategy.valid_amount(context.get("effective_stack"), positive=True):
        reasons.append("effective_stack_unknown")
    if type(context.get("possible_all_in")) is not bool:
        reasons.append("all_in_unknown")
    elif context["possible_all_in"]:
        reasons.append("possible_all_in")
    if context.get("identity_known") is not True:
        reasons.append("identity_unknown")
    if "villain" not in context or (
        context["villain"] is not None and not isinstance(context["villain"], str)
    ):
        reasons.append("villain_unknown")
    elif context["villain"] in ("station", "maniac"):
        reasons.append("excluded_villain")
    if type(context.get("aggressor")) is not bool:
        reasons.append("aggressor_unknown")
    elif context["aggressor"]:
        reasons.append("existing_aggressor_rules")
    return reasons


def evaluate(context):
    """Return a fail-closed offline candidate and explicit missing-proof reasons.

    ``zero_equity_fold_threshold`` is only B/(P+B), a reference break-even
    threshold with zero equity. It is never an observed fold probability.
    """
    reasons = _proof_reasons(context)
    result = {
        "candidate": False,
        "category": "rejected",
        "reasons": reasons,
        "outs": 0,
        "clean_outs": None,
        "amount": None,
        "max_amount": None,
        "ev_known": False,
        "zero_equity_fold_threshold": None,
    }
    hole, board = context.get("hole"), context.get("board")
    valid_cards = (
        isinstance(hole, list)
        and isinstance(board, list)
        and strategy.valid_cards(hole, board)
    )
    if not valid_cards:
        reasons.append("cards_invalid")
    elif len(board) not in (3, 4):
        reasons.append("unsupported_street")
    else:
        result["outs"] = strategy.outs(hole, board)
        dangerous = (
            strategy.suits_on(board) >= 3
            or strategy.straighty(board, 3)
            or strategy.paired(board)
        )
        made = (
            strategy.classify(hole, board)
            in ("strong", "pair_top", "pair_scary", "pair_mid")
            or hole[0][0] == hole[1][0]
            or any(card[0] in {item[0] for item in board} for card in hole)
        )
        if dangerous:
            reasons.append("dangerous_board")
        if made:
            reasons.append("made_hand")
        result["clean_outs"] = 0 if dangerous or made else _clean_outs(hole, board)
        if result["outs"] < 8:
            reasons.append("draw_too_weak")
        if result["clean_outs"] < 8:
            reasons.append("clean_outs_insufficient")
    if "pot_unknown" not in reasons and "pot_inexact" not in reasons:
        result["amount"] = context["pot"] // 3
        if result["amount"] <= 0:
            reasons.append("amount_zero")
        else:
            result["zero_equity_fold_threshold"] = result["amount"] / (
                context["pot"] + result["amount"]
            )
    if "effective_stack_unknown" not in reasons:
        result["max_amount"] = context["effective_stack"] // 3
        if result["amount"] is not None and result["amount"] > result["max_amount"]:
            reasons.append("amount_exceeds_cap")
    if not reasons:
        result.update(candidate=True, category="semi_bluff")
        reasons.extend(["strong_draw", "conservative_clean_outs"])
    return result
