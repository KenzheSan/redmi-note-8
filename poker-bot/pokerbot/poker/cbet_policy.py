"""Pure, selective small c-bets and conservative non-aggressor draw probes."""

from pokerbot.poker import bluff_candidates, hand_codes, strategy

VERSION = "selective-cbet-v1"


def _bounds(value):
    if (
        isinstance(value, list)
        and len(value) == 2
        and all(strategy.valid_amount(item, positive=True) for item in value)
        and value[0] <= value[1]
    ):
        return value
    return None


# Lines with no made hand to show down bet big: this pool folds to big bets and calls small ones.
BLUFF_LINES = ("cbet_bluff", "semi_bluff")


def _proof_reasons(context, result):
    reasons = result["reasons"]
    if context.get("call_known") is not True or not strategy.valid_amount(
        context.get("call")
    ):
        reasons.append("call_unknown")
    elif context["call"] != 0:
        reasons.append("facing_bet")
    if context.get("opponent_checked") is not True:
        reasons.append("opponent_check_unproven")
    if context.get("participation_known") is not True:
        reasons.append("participation_unknown")
    if type(context.get("possible_all_in")) is not bool:
        reasons.append("all_in_unknown")
    elif context["possible_all_in"]:
        reasons.append("possible_all_in")
    if type(context.get("attempted")) is not bool:
        reasons.append("attempt_unknown")
    elif context["attempted"]:
        reasons.append("already_attempted")
    conflicts = context.get("money_conflicts")
    if not isinstance(conflicts, list) or conflicts:
        reasons.append("money_conflict")
    pot = _bounds(context.get("pot_bounds"))
    effective = _bounds(context.get("effective_bounds"))
    if pot is None:
        reasons.append("pot_bounds_unknown")
    else:
        # Bluffs bet one size per board like value outside the window (agreed 2026-11-18: 2/3 on
        # a dry board, 3/4 on a draw board); value lines keep their third (not agreed to change).
        result["amount"] = (
            int(pot[0] * strategy.hu_bet_share(context["board"]))
            if result["line"] in BLUFF_LINES
            else pot[0] // 3
        )
        if result["amount"] <= 0:
            reasons.append("amount_zero")
    if effective is None:
        reasons.append("effective_bounds_unknown")
    else:
        result["max_amount"] = effective[0] // 3
        if result["amount"] is not None and result["amount"] > result["max_amount"]:
            reasons.append("amount_exceeds_cap")


def _cbet_line(hole, board, kind):
    if kind in ("strong", "pair_top", "pair_mid"):
        return "cbet_value"
    if kind == "draw":
        return "semi_bluff"
    # A low pair or a pocket pair is never an air bluff, even if classify()
    # calls it weak. Backdoors require exactly three suited cards in total.
    paired_hand = strategy.paired_hole(hole, board)
    overcard = max(hand_codes.RV[card[0]] for card in hole) > max(
        hand_codes.RV[card[0]] for card in board
    )
    backdoor = any(
        sum(card[1] == suit for card in hole + board) == 3
        and any(card[1] == suit for card in hole)
        for suit in "hdcs"
    )
    if kind == "weak" and not paired_hand and overcard and backdoor:
        return "cbet_bluff"
    return None


def _probe(context, result, villain):
    # This adapter supplies a representative position only after last-to-act
    # was proven. Monetary lower bounds are conservative inputs, not a claim
    # that the original OCR was exact; VERSION keeps this runtime path distinct.
    candidate = bluff_candidates.evaluate(
        {
            "hole": context["hole"],
            "board": context["board"],
            "action": "check",
            "call": context.get("call"),
            "opponents": context["opponents"],
            "position": "BTN",
            "last_to_act": True,
            "opponent_checked": context.get("opponent_checked"),
            "pot": (_bounds(context.get("pot_bounds")) or [None])[0],
            "pot_step": 1,
            "effective_stack": (_bounds(context.get("effective_bounds")) or [None])[0],
            "possible_all_in": context.get("possible_all_in"),
            "identity_known": context.get("participation_known"),
            "villain": villain,
            "aggressor": False,
        }
    )
    result["outs"] = candidate["outs"]
    result["clean_outs"] = candidate["clean_outs"]
    if candidate["candidate"]:
        result["line"] = "semi_bluff"
    else:
        result["reasons"].extend(candidate["reasons"])


def evaluate(context):
    """Return a deterministic decision; handled refusals must block fallback.

    Outside these narrow windows the caller retains its existing decision.
    Amounts on a refusal describe the proposed target/cap, never permission.
    """
    result = {
        "version": VERSION,
        "handled": False,
        "action": "check",
        "amount": None,
        "max_amount": None,
        "line": None,
        "reasons": [],
        "outs": 0,
        "clean_outs": None,
    }
    if not isinstance(context, dict):
        result["reasons"].append("context_invalid")
        return result
    hole, board = context.get("hole"), context.get("board")
    if not (
        isinstance(hole, list)
        and isinstance(board, list)
        and strategy.valid_cards(hole, board)
        and len(board) in (3, 4)
    ):
        result["reasons"].append("cards_invalid")
        return result
    opponents = context.get("opponents")
    villain = context.get("villain")
    if villain is not None and not isinstance(villain, str):
        result["reasons"].append("villain_invalid")
        return result
    if villain not in ("reg", "nit", "station", "maniac"):
        villain = None
    heads_up = (
        isinstance(opponents, list)
        and len(opponents) == 1
        and isinstance(opponents[0], str)
        and bool(opponents[0])
    )
    if not heads_up or context.get("last_to_act") is not True:
        result["reasons"].append("outside_window")
        return result
    kind = strategy.classify(hole, board)
    if strategy.scary(board):
        kind = {"pair_top": "pair_scary", "pair_mid": "weak"}.get(kind, kind)
    cbet = (
        context.get("aggressor") is True
        and len(board) == 3
        and not strategy.paired(board)
        and strategy.texture(board) == "dry"
        and max(hand_codes.RV[card[0]] for card in board) >= hand_codes.RV["Q"]
        and villain in (None, "reg")
    )
    probe = (
        context.get("aggressor") is False
        and villain not in ("station", "maniac")
        and kind in ("weak", "draw")
    )
    if not cbet and not probe:
        result["reasons"].append("outside_window")
        return result
    result["handled"] = True
    if cbet:
        result["outs"] = strategy.outs(hole, board)
        result["line"] = _cbet_line(hole, board, kind)
        if result["line"] is None:
            result["reasons"].append("hand_ineligible")
    else:
        _probe(context, result, villain)
    _proof_reasons(context, result)
    result["reasons"] = list(dict.fromkeys(result["reasons"]))
    if not result["reasons"]:
        result["action"] = "raise"
        result["reasons"] = ["small_bet_lower_bounds", result["line"]]
    return result
