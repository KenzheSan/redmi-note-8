"""Optional conservative postflop lines, with no I/O or random mutable state."""

import hashlib
import json

from pokerbot.poker import hand_codes, strategy

VERSION = "varied-lines-v1"
CHECK_FREQUENCY = 0.2
STAB_CHECK_FREQUENCY = 0.5
STAB_MIN_OPPORTUNITIES = 5
# Agreed 2026-11-18: a set or two own pairs checks one flop in three on an unpaired board without
# three of a suit when we act first, so a check stops meaning a weak hand; the bet that follows meets the existing value
# raise. The pool bets 59% after our check (251/426), so no per-player proof is required.
CHECK_RAISE_FREQUENCY = 1 / 3
TRAP_MIN_BB = 40
# Agreed 2026-11-18: a good one pair checks half of its free turns/rivers heads-up against an
# aggressive player so that he bets into it. 13-18.11 we bet all 47 such spots; players aggressive
# after the flop bet 8 of 9 times after our check. The existing pair_top answer calls up to the pot.
INDUCE_CHECK_FREQUENCY = 0.5
INDUCE_AGGRESSION_MIN = 0.45
INDUCE_MIN_ACTIONS = 8
INDUCE_EXCLUDED = ("station", "nit", "reg")
# A strong hand checks a quarter of its free rivers heads-up when it acts first, so our river checks
# are not all weak (agreed with the user 2026-11-29, backlog item 14 variant 2b): 24-28.11 only 4% of
# 95 river checks held a strong hand. A station pays and keeps the bet.
RIVER_STRONG_CHECK_FREQUENCY = 0.25
RIVER_STRONG_CHECK_EXCLUDED = ("station",)
# The strategy's three-way flop draw bet (strategy.MULTIWAY_DRAW) plays every other hand, and never
# with a maniac in, who raises and folds the draw out (agreed with the user 2026-11-29).
MULTIWAY_DRAW_FREQUENCY = 0.5


def _lower(bounds):
    if (
        isinstance(bounds, list)
        and len(bounds) == 2
        and all(strategy.valid_amount(n, positive=True) for n in bounds)
        and bounds[0] <= bounds[1]
    ):
        return bounds[0]
    return None


def _check(result, reason):
    result.update(action="check", amount=0, max_amount=None)
    result["reasons"].append(reason)


def _proof_reasons(context):
    reasons = []
    if context.get("call_known") is not True:
        reasons.append("free_bets_unproven")
    for field in ("history_complete", "participation_known"):
        if context.get(field) is not True:
            reasons.append(field + "_unproven")
    if context.get("possible_all_in") is not False:
        reasons.append("possible_all_in")
    if context.get("attempted") is not False:
        reasons.append("already_attempted")
    if context.get("money_conflicts") != []:
        reasons.append("money_conflict")
    return reasons


def _below_minimum(context, result, amount):
    """Refuse a bounded sub-minimum bet or retain its proven value baseline."""
    minimum = context.get("bb")
    if not strategy.valid_amount(minimum, positive=True) or amount >= minimum:
        return False
    original = result["baseline"]
    effective, reason = context.get("eff"), original.get("reason")
    original_amount, original_cap = original["amount"], original.get("max_amount")
    if (
        original["action"] == "allin"
        and isinstance(reason, str)
        and "value" in reason.split()
        and strategy.valid_amount(effective, positive=True)
        and effective < minimum
        and strategy.valid_amount(original_amount, positive=True)
        and abs(original_amount - effective) <= effective * 0.01
        and (
            original_cap is None
            or strategy.valid_amount(original_cap)
            and original_amount <= original_cap
        )
    ):
        result.update(
            action=original["action"], amount=original_amount, max_amount=original_cap
        )
        result["reasons"].append("below_minimum_value_allin")
    else:
        _check(result, "below_minimum_bet")
    return True


def _careful(context):
    """A nit or regular in the pot, as the villain or among the opponents' confirmed profiles
    (review 2026-11-17: a free multiway turn has no single villain)."""
    kinds = context.get("opponent_kinds")
    kinds = kinds.values() if isinstance(kinds, dict) else ()
    return strategy.careful_villain(context.get("villain")) or any(
        isinstance(kind, dict) and strategy.careful_villain(kind.get("kind"))
        for kind in kinds
    )


def _keep_two_pair_value_allin(context, result):
    """Removing the one-pair SPR exception must preserve the prior two-own-pair value shove."""
    original = result["baseline"]
    eff, pot, bb = context.get("eff"), context.get("pot_low"), context.get("bb")
    opponents = context.get("opponents")
    amount, cap = original["amount"], original.get("max_amount")
    if not (
        not strategy.own_one_pair(context["hole"], context["board"])
        and original["action"] == "allin"
        and isinstance(original.get("reason"), str)
        and "value" in original["reason"].split()
        and isinstance(opponents, list)
        and len(opponents) == 1
        and not _careful(context)
        and strategy.valid_amount(eff, positive=True)
        and strategy.valid_amount(pot, positive=True)
        and strategy.valid_amount(bb, positive=True)
        and bb <= eff <= pot
        and not (
            strategy.valid_amount(context.get("eff_low"), positive=True)
            and context["eff_low"] < bb
        )
        and strategy.valid_amount(amount, positive=True)
        and abs(amount - eff) <= eff * 0.01
        and (cap is None or strategy.valid_amount(cap) and amount <= cap)
    ):
        return False
    result["reasons"].append("two_pair_value_allin")
    return True


def _spr_commit(context, result):
    """Keep strategy.spr_commit_allin (agreed 2026-11-18): the one-pair shove at a read SPR <= 1
    heads-up is not cut back to a bounded bet. The same proofs as the strategy rule."""
    original = result["baseline"]
    opponents = context.get("opponents")
    effective, pot, bb = context.get("eff"), context.get("pot_low"), context.get("bb")
    amount, cap = original["amount"], original.get("max_amount")
    if not (
        original["action"] == "allin"
        and isinstance(original.get("reason"), str)
        and strategy.SPR_COMMIT in original["reason"]
        and isinstance(opponents, list)
        and len(opponents) == 1
        and not _careful(context)
        and strategy.valid_amount(effective, positive=True)
        and strategy.valid_amount(pot, positive=True)
        and strategy.valid_amount(bb, positive=True)
        and bb <= effective <= pot
        and not (
            strategy.valid_amount(context.get("eff_low"), positive=True)
            and context["eff_low"] < bb
        )
        and strategy.valid_amount(amount, positive=True)
        and abs(amount - effective) <= effective * 0.01
        and (cap is None or strategy.valid_amount(cap) and amount <= cap)
    ):
        return False
    result.update(action="allin", amount=amount, max_amount=cap)
    result["reasons"].append("spr_commit")
    return True


def _pot_control(context, result):
    result.update(handled=True, line="pot_control")
    hole, board = context["hole"], context["board"]
    opponents = context.get("opponents")
    if context.get("attempted") is not False:
        _check(result, "already_attempted")
        return
    if (
        len(board) == 4
        and isinstance(opponents, list)
        and len(opponents) > 1
        and strategy.weak_top_pair(hole, board)
    ):
        _check(result, "weak_top_pair_multiway_turn")
        return
    if _keep_two_pair_value_allin(context, result):
        return
    eff, eff_low = context.get("eff"), context.get("eff_low")
    bb, own = context.get("bb"), context.get("hero_stack_low")
    read, lower = strategy.valid_amount(eff, positive=True), None
    if read:
        depth = min(
            n for n in (eff, eff_low) if strategy.valid_amount(n, positive=True)
        )
    else:
        # An unread depth stands in the absolute one-pair limit, min(40 BB, our stack); eff_low
        # only says "at least" and may raise it, never lower it (2026-11-18: 1385 into 112500).
        lower = strategy.limit_depth(None, eff_low, bb, own)
        if not strategy.valid_amount(lower, positive=True):
            lower = None
        depth = lower if lower is not None else strategy.one_pair_depth_limit(bb, own)
    # Unknown depth may only fall back to the absolute cap when our own stack bounds it.
    if depth is None:
        _check(result, "effective_lower_unknown")
        return
    pot = context.get("pot_low")
    if not strategy.valid_amount(pot, positive=True):
        _check(result, "pot_lower_unknown")
        return
    villain, careful = context.get("villain"), _careful(context)
    cap = depth // strategy.UNKNOWN_DEPTH_SHARE
    if not careful and (not read or depth > pot):
        # A third of the depth shrank bets to 7-30% of a big pot (2026-11-17): half the pot stays
        # allowed up to half the depth. At a read SPR <= 1 one pair keeps a third unless
        # Ordinary low-SPR one-pair bets retain the stricter third-of-depth control.
        cap = max(cap, min(depth // 2, pot // 2))
    previous_cap = result["max_amount"]
    if strategy.valid_amount(previous_cap):
        cap = min(cap, previous_cap)
    amount = result["amount"]
    if not strategy.valid_amount(amount, positive=True):
        _check(result, "amount_unknown")
        return
    share = (
        strategy.POT_CONTROL_SHARE_CAREFUL
        if careful
        else strategy.pot_control_share(board, villain)
    )
    # Presets/slider may round up: leave room while binding the executor itself.
    amount = min(amount, int(pot * share), cap * 95 // 100)
    if amount <= 0:
        _check(result, "amount_zero")
        return
    if _below_minimum(context, result, amount):
        return
    result.update(action="raise", amount=amount, max_amount=cap)
    result["reasons"].append("one_pair_bounded")
    if not read and lower is None:
        result["reasons"].append("depth_unknown_absolute_cap")
    elif not read:
        result["reasons"].append("depth_lower_bound")


def _delayed(context, result):
    result.update(handled=True, line="delayed_value")
    reasons = _proof_reasons(context)
    for field in ("flop_checked", "opponent_checked", "last_to_act"):
        if context.get(field) is not True:
            reasons.append(field + "_unproven")
    pot, effective = (
        _lower(context.get("pot_bounds")),
        _lower(context.get("effective_bounds")),
    )
    if pot is None or effective is None:
        reasons.append("money_bounds_unknown")
    if reasons:
        result["reasons"].extend(reasons)
        _check(result, "delayed_value_refused")
        return
    amount, cap = pot // 3, effective // 3
    if strategy.valid_amount(result["max_amount"]):
        cap = min(cap, result["max_amount"])
    if amount <= 0 or amount > cap:
        _check(result, "amount_exceeds_cap")
        return
    result.update(action="raise", amount=min(amount, cap * 95 // 100), max_amount=cap)
    result["reasons"].append("checked_flop_turn_value")


def _mix(context, result, window, frequency=CHECK_FREQUENCY):
    seed = json.dumps(
        [
            VERSION,
            context["hand_id"],
            sorted(context["hole"]),
            context["board"],
            window,
        ],
        separators=(",", ":"),
    )
    sample = int(hashlib.sha256(seed.encode()).hexdigest()[:8], 16) / 2**32
    result.update(
        handled=True,
        line=window,
        mix=dict(window=window, check_frequency=frequency, sample=sample),
    )
    if sample < frequency:
        _check(result, "mixed_check")
    else:
        result["reasons"].append("mixed_keep_bet")


def _mixed_window(context, result, category, kind):
    if (
        result["action"] != "raise"
        or result["baseline"]["action"] != "raise"
        or not isinstance(context.get("hand_id"), str)
        or not context["hand_id"]
        or _proof_reasons(context)
    ):
        return
    hole, board = context["hole"], context["board"]
    if not _dry_flop_turn(board):
        return
    if (
        category >= 3
        and category > strategy.board_category(board)
        and context.get("hero_first") is True
        and context.get("villain") == "maniac"
        and context.get("identity_confirmed") is True
    ):
        effective = _lower(context.get("effective_bounds"))
        amount = result["amount"]
        if effective is None or not strategy.valid_amount(amount, positive=True):
            return
        # Keep the unchanged target below the existing automatic-shove threshold,
        # and bind rounding as well when the 80% branch retains the value bet.
        cap = effective // 2
        if strategy.valid_amount(result["max_amount"]):
            cap = min(cap, result["max_amount"])
        if amount > cap:
            return
        result["max_amount"] = cap
        _mix(context, result, "check_trap")
    elif (
        len(board) == 3
        and kind == "pair_top"
        and not strategy.paired(board)
        and max(hand_codes.RV[c[0]] for c in board)
        in [hand_codes.RV[c[0]] for c in hole]
        and not strategy.weak_top_pair(hole, board)
        and context.get("last_to_act") is True
        and context.get("opponent_checked") is True
    ):
        _mix(context, result, "top_pair_mix")


def stab_ready(counts):
    """One threshold for a confirmed player's known first responses, HU or multiway."""
    if not isinstance(counts, dict):
        return False
    bet, check = counts.get("bet", 0), counts.get("check", 0)
    return (
        all(strategy.valid_amount(n) for n in (bet, check))
        and bet + check >= STAB_MIN_OPPORTUNITIES
        and 5 * bet >= 3 * (bet + check)
    )


def _stab_opponents(context, opponents):
    """Return the eligibility reasons, or None; a station needs its own proof."""
    data = context.get("opponent_kinds", {})
    profiles = {
        n: data[n] if isinstance(data.get(n), dict) else {"kind": data.get(n)}
        for n in opponents
    }
    if context.get("villain") == "nit" or any(
        p.get("kind") == "nit" for p in profiles.values()
    ):
        return None
    reasons = []
    for n, p in profiles.items():
        station = p.get("kind") == "station" or (
            len(opponents) == 1 and context.get("villain") == "station"
        )
        if station:
            counts = p.get("after_check")
            if p.get("identity_confirmed") is not True or not stab_ready(counts):
                return None
            reasons.append(
                f"station_stab_override stab={counts['bet']}/{counts['bet'] + counts['check']}"
            )
    if len(opponents) == 1:
        p = profiles[opponents[0]]
        counts = (
            p.get("after_check")
            if p.get("identity_confirmed") is True
            else context.get("after_check")
        )
        confirmed = (
            p.get("identity_confirmed") is True
            or context.get("stab_identity_confirmed") is True
        )
        if not confirmed or not stab_ready(counts):
            return None
        reasons.append(f"stab={counts['bet']}/{counts['bet'] + counts['check']}")
    else:
        reasons.append("multiway")
    return reasons


def _stab_trap(context, result, category, kind):
    """A check-only relaxation of proof requirements, separate from all other windows."""
    hole, board = context["hole"], context["board"]
    if (
        result["handled"]
        or result["action"] != "raise"
        or result["baseline"]["action"] != "raise"
        or context.get("rule_action", result["baseline"]["action"]) != "raise"
        or not isinstance(context.get("hand_id"), str)
        or not context["hand_id"]
        or kind != "strong"
        or category < 3
        or category <= strategy.board_category(board)
        or strategy.one_card_straight(hole, board) is not None
        or strategy.suits_on(board) > 2
        or strategy.straighty(board, 4)
        or strategy.paired(board)
        or context.get("hero_first") is not True
        or context.get("trap_possible_all_in", context.get("possible_all_in"))
        is not False
        or context.get("money_conflicts") != []
        or context.get("trap_money_conflicts", []) != []
        or context.get("attempted") is not False
    ):
        return
    depths = [
        n
        for n in (context.get("eff"), context.get("eff_low"))
        if strategy.valid_amount(n, positive=True)
    ]
    bb = context.get("bb")
    if (
        not depths
        or not strategy.valid_amount(bb, positive=True)
        or min(depths) < TRAP_MIN_BB * bb
    ):
        return
    opponents = context.get("opponents")
    if (
        not isinstance(opponents, list)
        or not opponents
        or len(set(opponents)) != len(opponents)
    ):
        return
    reasons = _stab_opponents(context, opponents)
    if reasons is None:
        return
    result["reasons"].extend(reasons)
    _mix(context, result, "check_trap_stab", STAB_CHECK_FREQUENCY)


def _check_raise_trap(context, result, category, kind):
    """Check a flop set/two pair one time in three when we act first (agreed 2026-11-18)."""
    board = context["board"]
    if (
        result["handled"]
        or result["action"] != "raise"
        or result["baseline"]["action"] != "raise"
        or context.get("rule_action", result["baseline"]["action"]) != "raise"
        or not isinstance(context.get("hand_id"), str)
        or not context["hand_id"]
        or len(board) != 3
        or kind != "strong"
        or category not in (2, 3)
        or category <= strategy.board_category(board)
        or strategy.paired(board)
        # Widened 2026-11-18 to two-tone and connected flops: 8 of 9 first-to-act sets/two pair
        # 13-18.11 were there and all were bet. A flush on the board stays out.
        or strategy.suits_on(board) >= 3
        or context.get("hero_first") is not True
        or context.get("trap_possible_all_in", context.get("possible_all_in"))
        is not False
        or context.get("money_conflicts") != []
        or context.get("trap_money_conflicts", []) != []
        or context.get("attempted") is not False
    ):
        return
    opponents = context.get("opponents")
    if not isinstance(opponents, list) or not opponents:
        return
    # A station or a nit rarely bets after a check: the bet itself is worth more there.
    data = context.get("opponent_kinds")
    data = data if isinstance(data, dict) else {}
    kinds = {context.get("villain")} | {
        data[n].get("kind") if isinstance(data.get(n), dict) else data.get(n)
        for n in opponents
    }
    if kinds & {"station", "nit"}:
        return
    _mix(context, result, "check_raise_trap", CHECK_RAISE_FREQUENCY)


def aggressive_postflop(observed):
    """Bets/raises are at least 45% of 8+ known flop-turn-river actions (players.postflop_counts)."""
    if not isinstance(observed, dict):
        return False
    counts = [observed.get(k, 0) for k in ("bet", "raise", "check", "call")]
    if not all(strategy.valid_amount(n) for n in counts):
        return False
    known = sum(counts)
    return known >= INDUCE_MIN_ACTIONS and (
        counts[0] + counts[1] >= INDUCE_AGGRESSION_MIN * known
    )


def _dry_flop_turn(board):
    """No flush draw (fewer than two cards of a suit) and no three cards to a straight."""
    return strategy.suits_on(board) < 2 and not strategy.straighty(board, 3)


def _induce_dry(board):
    """The turn has no flush or straight draw; the river is not scary (3+ of a suit, four to a
    straight, a paired river). Missed river draws are the bluffs this check wants; five cards
    almost always hold three ranks inside one straight window, so that is not a river test."""
    if strategy.scary(board):
        return False
    if len(board) == 5:
        return True
    return _dry_flop_turn(board)


def _induce_check(context, result, category, kind):
    """Check a good one pair half the time on a dry turn/river against an aggressive player."""
    hole, board = context["hole"], context["board"]
    opponents = context.get("opponents")
    if (
        result["action"] != "raise"
        or result["baseline"]["action"] not in ("raise", "allin")
        or not isinstance(context.get("hand_id"), str)
        or not context["hand_id"]
        or len(board) not in (4, 5)
        or kind != "pair_top"
        or category >= 3
        or not strategy.own_one_pair(hole, board)
        or strategy.weak_top_pair(hole, board)
        or not _induce_dry(board)
        or not isinstance(opponents, list)
        or len(opponents) != 1
        # Last to act a check ends the street (on the river: showdown) and induces nothing.
        or context.get("hero_first") is not True
        or context.get("attempted") is not False
        or context.get("trap_possible_all_in", context.get("possible_all_in"))
        is not False
    ):
        return
    data = context.get("opponent_kinds")
    data = data if isinstance(data, dict) else {}
    record = data.get(opponents[0])
    kinds = {
        context.get("villain"),
        record.get("kind") if isinstance(record, dict) else record,
    }
    if kinds & set(INDUCE_EXCLUDED):
        return
    if context.get("villain") != "maniac" and not aggressive_postflop(
        context.get("villain_postflop")
    ):
        return
    _mix(context, result, "induce_check", INDUCE_CHECK_FREQUENCY)


def _multiway_draw(context, result):
    """Check the strategy's three-way draw bet every other hand, and always with a maniac in."""
    if (
        result["action"] != "raise"
        or strategy.MULTIWAY_DRAW not in (result["baseline"].get("reason") or "")
        or not isinstance(context.get("hand_id"), str)
        or not context["hand_id"]
    ):
        return
    data = context.get("opponent_kinds")
    data = data if isinstance(data, dict) else {}
    kinds = {context.get("villain")} | {
        record.get("kind") if isinstance(record, dict) else record
        for record in data.values()
    }
    # A maniac raises the draw out; a regular reads it (pool notes; review 2026-11-29).
    excluded = kinds & {"maniac", "reg"}
    if excluded or context.get("trap_possible_all_in") is True:
        result.update(handled=True, line="multiway_draw")
        _check(
            result, f"{sorted(excluded)[0]}_in_pot" if excluded else "possible_all_in"
        )
        return
    _mix(context, result, "multiway_draw", MULTIWAY_DRAW_FREQUENCY)


def _river_strong_check(context, result, kind):
    """Check a strong river value bet a quarter of the time heads-up when we act first."""
    opponents = context.get("opponents")
    if (
        result["action"] != "raise"
        # An All-in (a short stack, a read SPR) keeps its shove; only an ordinary value bet mixes.
        or result["baseline"]["action"] != "raise"
        or not isinstance(context.get("hand_id"), str)
        or not context["hand_id"]
        or kind != "strong"
        or not isinstance(opponents, list)
        or len(opponents) != 1
        # Last to act a check ends the hand at showdown and only loses the bet.
        or context.get("hero_first") is not True
        or context.get("attempted") is not False
        or context.get("trap_possible_all_in", context.get("possible_all_in"))
        is not False
    ):
        return
    data = context.get("opponent_kinds")
    data = data if isinstance(data, dict) else {}
    record = data.get(opponents[0])
    kinds = {
        context.get("villain"),
        record.get("kind") if isinstance(record, dict) else record,
    }
    if kinds & set(RIVER_STRONG_CHECK_EXCLUDED):
        return
    _mix(context, result, "river_strong_check", RIVER_STRONG_CHECK_FREQUENCY)


def evaluate(context, baseline):
    """Return an explicit override or preserve the existing decision."""
    result = dict(
        version=VERSION,
        handled=False,
        baseline=dict(baseline),
        action=baseline["action"],
        amount=baseline["amount"],
        max_amount=baseline.get("max_amount"),
        line=None,
        reasons=[],
        mix=None,
    )
    hole, board = context.get("hole"), context.get("board")
    if (
        not isinstance(hole, list)
        or not isinstance(board, list)
        or not strategy.valid_cards(hole, board)
        or len(board) not in (3, 4, 5)
        or context.get("free_action_known", context.get("call_known")) is not True
        or type(context.get("call")) is not int
        or context["call"] != 0
        or context.get("blocked") is not False
        or baseline["action"] not in ("check", "raise", "allin")
    ):
        result["reasons"].append("outside_window_or_prior_refusal")
        return result
    if len(board) == 5:
        # The river has only the induce and strong-check windows; the rest stays flop/turn.
        if context.get("checked_this_street") is not True:
            kind = strategy.classify(hole, board)
            _induce_check(context, result, strategy.best(hole + board)[0], kind)
            if not result["handled"]:
                _river_strong_check(context, result, kind)
        if not result["handled"]:
            result["reasons"].append("outside_varied_windows")
        return result
    if context.get("checked_this_street") is True:
        result.update(handled=True, line="check_guard")
        _check(result, "already_checked")
        return result
    if context.get("attempted") is True and baseline["action"] in ("raise", "allin"):
        result.update(handled=True, line="attempt_guard")
        _check(result, "already_attempted")
        return result
    _multiway_draw(context, result)
    if result["handled"]:
        return result
    category = strategy.best(hole + board)[0]
    kind = strategy.classify(hole, board)
    opponents = context.get("opponents")
    heads_up = (
        isinstance(opponents, list)
        and len(opponents) == 1
        and isinstance(opponents[0], str)
    )
    # The agreed one-pair shove at a read SPR <= 1 precedes the delayed and pot-control windows,
    # which would otherwise check or bound it (review 2026-11-18).
    if baseline["action"] == "allin" and _spr_commit(context, result):
        result.update(handled=True, line="spr_commit")
        return result
    delayed = (
        len(board) == 4
        and context.get("aggressor") is True
        and context.get("prev_street_action") == "check"
        and kind in ("pair_top", "pair_mid")
        and category < 3
        and not strategy.scary(board)
        and heads_up
    )
    if delayed:
        _delayed(context, result)
    elif (
        kind == "pair_top" and category < 3 and baseline["action"] in ("raise", "allin")
    ):
        _pot_control(context, result)
    if heads_up:
        _mixed_window(context, result, category, kind)
        if result["mix"] is None:
            _induce_check(context, result, category, kind)
    _stab_trap(context, result, category, kind)
    _check_raise_trap(context, result, category, kind)
    if not result["handled"]:
        result["reasons"].append("outside_varied_windows")
    return result
