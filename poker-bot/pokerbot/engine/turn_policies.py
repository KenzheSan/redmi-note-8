"""Apply the game policies in priority order and collect their effects on the decision."""

from dataclasses import dataclass
from typing import Optional, Tuple

from pokerbot.adapters import logging as logger
from pokerbot.adapters import storage
from pokerbot.adapters.vision import table
from pokerbot.engine import actions, cbet_runtime, decision_context, timings, tracking
from pokerbot.poker import (
    bluff_fallback,
    cbet_context,
    facing_bet,
    flop_float,
    hand_eval,
    history_events,
    limits,
    opponent_responses,
    preflop,
    regular_lines,
    river_block_bet,
    strategy,
    turn_value_policy,
    value_fallback,
    varied_context,
    varied_lines,
)

BLUFF_LIMIT_MARKERS = (
    strategy.BLUFF_CBET,
    strategy.TURN_BARREL,
    strategy.TURN_PROBE,
    strategy.TURN_SCARE_BLUFF,
    strategy.RIVER_BLUFF,
    strategy.MULTIWAY_DRAW,
    facing_bet.SEMI_BLUFF_CHECK_RAISE,
)


@dataclass(frozen=True)
class TurnDecision:
    action: str
    why: str
    amount: Optional[int]
    max_amount: Optional[int] = None
    capped_pair_bet: bool = False
    dealer: Optional[str] = None
    policy_events: tuple = ()
    float_policy: Optional[dict] = None
    preset_only: bool = False
    block_bet_pot_bounds: Optional[Tuple[int, int]] = None
    fallback_raise_to: Optional[int] = None
    base_amount: Optional[int] = None

    @property
    def aggressive(self):
        return bool(self.action in ("raise", "allin") and self.amount)


def after_size_cancel(hand, board, info, action, why, amount):
    """No second raise on a street whose panel was cancelled for its size (review 2026-11-28).

    The same target would open and cancel the same panel every frame until the turn timer acts.
    The street falls back like do_raise's own redirect: a free Check, else a Call of the proven
    price on the middle button, else Fold."""
    if action not in ("raise", "allin") or hand.size_cancel_board != tuple(board):
        return action, why, amount
    if actions.can_check(info):
        fallback = "check"
    elif info.get("call_known") and (
        table.mid_button_text(info).strip().lower().startswith("call")
    ):
        fallback = "call"
    else:
        fallback = "fold"
    return fallback, f"{why} after size cancel", 0


def _raiser_to_act(session, history_hand, board, order, dealer, in_hand):
    """On the flop, after we called a preflop raise, that raiser is still in and acts after us
    (strategy.CHECK_TO_RAISER, agreed with the user 2026-11-17). Unknown order proves nothing."""
    if len(board) != 3 or session.hand.aggressor or history_hand is None:
        return False
    raiser = history_events.last_preflop_raiser(history_hand.events)
    if raiser is None or raiser not in in_hand:
        return False
    if raiser in history_hand.pot_ledger.all_in:
        return False
    after = opponent_responses.after_hero(order, dealer, {"ME", *in_hand}, "ME")
    return bool(after) and raiser in after


def _turn_value_result(session, history_hand, hole, board, call, action, in_hand):
    """Evaluate the turn value guard with the accepted flop action and money evidence."""
    ledger = history_hand.pot_ledger
    return timings.call(
        session,
        "policies",
        turn_value_policy.evaluate,
        hole,
        board,
        call,
        action,
        session.hand.bet_delivered_board == tuple(board[:3]),
        getattr(history_hand, "decision_ranges", None),
        in_hand,
        bool(
            ledger.all_in
            or getattr(getattr(ledger, "all_in_status", None), "seen_hint", False)
        ),
        history_hand.events,
        {
            seat: record.get("stack")
            for seat, record in (history_hand.previous or {}).get("seats", {}).items()
        },
    )


def _regular_line_choice(session, history_hand, hole, board, current, ctx):
    line = regular_lines.select_line(current, hole, board)
    if not line or (line == "river_bluff" and not ctx["turn_bet_delivered"]):
        return None
    adjusted, cap, _, _ = timings.call(
        session,
        "policies",
        regular_lines.evaluate,
        history_hand.events,
        current,
        hole,
        board,
        line,
        ledger=ctx.get("pots", {}),
        equity=ctx.get("equity", {}),
    )
    if not adjusted:
        return None
    why = regular_lines.applied_why(line, current["why"])
    size = (
        max(current["bb"], int(cap * limits.UNKNOWN_DEPTH_HEADROOM))
        if cap is not None
        else 0
    )
    return adjusted, why, size, cap


def _limit_bet(session, hole, board, call, bb, info, table_context, ctx, selection):
    """Apply the short-stack check and hard raise limits after policy selection."""
    _, seat_info, in_hand, eff = table_context
    opp = len(in_hand)
    action, why, raise_to, policy_max_amount, capped_pair_bet = selection
    if not board and action == "raise" and why.endswith(preflop.BIG_THREE_BET):
        policy_max_amount = preflop.bigger_three_bet_limit(ctx)
    short_check = strategy.sub_bb_check(action, call, eff, bb) if board else None
    if short_check is not None:
        action, why, raise_to = short_check
    if call > 0 and action == "raise" and facing_bet.SMALL_BET_RAISE in why:
        cap = facing_bet.small_bet_raise_limit(
            hole, board, call, info["pot"], dict(ctx, bb=bb)
        )
        if cap is not None:
            policy_max_amount = (
                cap if policy_max_amount is None else min(policy_max_amount, cap)
            )
    if (
        board
        and call == 0
        and action in ("raise", "allin")
        and session.hand.capped_pair_bet_board == tuple(board)
    ):
        action, why, raise_to = "check", "one-pair cap already attempted", 0
    elif (
        board
        and call == 0
        and action == "raise"
        and strategy.SEMI_BLUFF not in why
        and hand_eval.own_one_pair(hole, board)
    ):
        cap = strategy.own_pair_bet_cap(
            eff, session.hand.depth_low, bb, ctx["hero_stack_low"]
        )
        if cap is not None:
            policy_max_amount = (
                cap if policy_max_amount is None else min(policy_max_amount, cap)
            )
            raise_to = min(raise_to, policy_max_amount)
        stack_behind = (
            tracking.heads_up_stack_behind(seat_info, in_hand[0])
            if len(board) == 3 and opp == 1
            else None
        )
        size_cap = strategy.postflop_pair_size_cap(
            hole,
            board,
            info["pot"],
            bb,
            stack_behind,
            session.hand.aggressor,
            opp,
            pot_upper=info.get("pot_upper"),
        )
        if size_cap is not None and (
            policy_max_amount is None or size_cap < policy_max_amount
        ):
            if ctx["raised_this_street"]:
                action, why, raise_to = "check", "one-pair cap already attempted", 0
            else:
                capped_pair_bet = True
                policy_max_amount = size_cap
                raise_to = min(raise_to, size_cap * 95 // 100)
                why += " one-pair pot-size cap"
    return action, why, raise_to, policy_max_amount, capped_pair_bet


def _varied_base(
    frame, history_hand, bet_evidence, hole, board, call, seat_info, in_hand
):
    """Add table and money evidence only from the accepted snapshot for this frame."""
    varied_base = dict(bet_evidence)
    if varied_base.get("opponents") != list(in_hand):
        varied_base["participation_known"] = False
    snapshot = history_hand.previous if history_hand is not None else None
    if (
        snapshot
        and snapshot.get("time") == getattr(frame, "_history_time", None)
        and snapshot.get("board") == board
        and history_hand.hole == hole
    ):
        varied_base.update(
            snapshot_time=snapshot["time"],
            opponents=list(in_hand),
            trap_possible_all_in=decision_context.all_in_signal(
                history_hand, seat_info, in_hand
            ),
            trap_money_conflicts=sorted(
                cbet_context.MONEY_CONFLICTS
                & set(history_hand.pot_ledger.context(call).get("reasons", []))
            ),
        )
    return varied_base


def decide(
    session,
    args,
    s,
    hole,
    board,
    call,
    bb,
    info,
    *,
    displayed,
    pos,
    size,
    table_context,
    history_hand,
    ctx,
    villain_info,
    call_unread,
    pot_unread,
):
    """Return the executable decision and diagnostics once every policy has had its turn."""
    seats, seat_info, in_hand, eff = table_context
    opp = len(in_hand)
    current_history = ctx["four_bet_current"]
    if (
        not hand_eval.valid_cards(hole, board)
        or not limits.valid_amount(bb, positive=True)
        or call_unread
        or pot_unread
    ):
        action = "check" if actions.can_check(info) else "fold"
        logger.log(
            f"UNSURE hole={hole} board={board} bb={bb} call={call} pot={info['pot']} -> safe {action}; shot {storage.keep_debug('unsure')}"
        )
        return TurnDecision(action, "unsure", 0)

    bet_policy = None
    bet_evidence = None
    policy_max_amount = None
    capped_pair_bet = False
    turn_policy = None
    varied_policy = None
    value_policy = None
    bluff_policy = None
    float_policy = None
    block_bet = None
    policy_dealer = tracking.blind_button(session)
    if policy_dealer is None and session.hand.dealer_confirmed:
        policy_dealer = session.hand.dealer
    history_available = (
        session.history is not None
        and not getattr(session.history, "disabled", True)
        and history_hand is not None
    )
    if board:
        float_policy = timings.call(
            session,
            "policies",
            flop_float.evaluate,
            history_hand if history_available else None,
            hole,
            board,
            call,
            info["pot"],
            bb,
            observed_at=getattr(s, "__dict__", {}).get("_history_time"),
            dealer=policy_dealer,
            opponents=list(in_hand),
            aggressor=session.hand.aggressor,
            villain=ctx["villain"],
            displayed=displayed,
            call_known=not call_unread,
            prior=session.hand.flop_float,
            attempted=session.hand.street_actions.get(3) is not None
            or ctx["raised_this_street"],
        )
        ctx["flop_float"] = float_policy
    ctx["raiser_to_act"] = _raiser_to_act(
        session,
        history_hand if history_available else None,
        board,
        [n for n, _, _ in seats],
        policy_dealer,
        in_hand,
    )
    action, why, raise_to = timings.call(
        session,
        "strategy",
        strategy.decide,
        hole,
        board,
        call,
        info["pot"],
        bb,
        pos,
        size,
        session.hand.aggressor,
        opp,
        ctx,
    )
    limp_veto = strategy.small_pair_limp_no_set(hole, board, call, ctx)
    if limp_veto is not None:
        action, why, raise_to = limp_veto
    rule = (action, why, raise_to)
    float_guard = (
        bool(float_policy and float_policy["action"] == "check")
        or limp_veto is not None
        or why.startswith(("sub_bb_opponent check", "4bet flop commit"))
        or strategy.SPR_COMMIT in why
    )
    if board and call == 0 and not float_guard:
        bet_evidence, bet_policy, bet_override = cbet_runtime.evaluate(
            session,
            session.history.hand if history_available else None,
            hole,
            board,
            call,
            observed_at=getattr(s, "__dict__", {}).get("_history_time"),
            dealer=policy_dealer,
            seats=seats,
            in_hand=in_hand,
            villain=ctx["villain"],
            attempted=ctx["raised_this_street"],
            call_known=info.get("call_known", True),
        )
        if bet_override is not None:
            action, why, raise_to, policy_max_amount = bet_override
    depth_unknown = limits.depth_unknown(
        ctx["eff"], ctx["eff_low"], bb, ctx["hero_stack_low"]
    )
    if action == "raise" and (
        any(marker in why for marker in BLUFF_LIMIT_MARKERS)
        or (depth_unknown and strategy.SEMI_BLUFF in why)
    ):
        policy_max_amount = limits.bluff_limit(
            ctx["eff"], ctx["eff_low"], bb, ctx["hero_stack_low"]
        )
    if (
        history_hand is not None
        and not getattr(session.history, "disabled", True)
        and not (bet_policy and bet_policy["handled"])
        and (not float_guard or strategy.SHORT_STACK_COMMIT in why)
    ):
        turn_policy = _turn_value_result(
            session, history_hand, hole, board, call, action, in_hand
        )
        if turn_policy is not None:
            turn_policy.update(rule_action=action, rule_to=raise_to)
            action, raise_to = "check", 0
            why = f"{turn_policy['version']} check hs{turn_policy['hs']:.1%} was[{why}]"
    if board and call == 0 and not float_guard and getattr(args, "varied_lines", False):
        varied_base = _varied_base(
            s, history_hand, bet_evidence, hole, board, call, seat_info, in_hand
        )
        varied_evidence = timings.call(
            session,
            "policies",
            varied_context.extend,
            varied_base,
            session.history.hand if history_available else None,
            identity_confirmed=bool(villain_info.get("profile_id"))
            and villain_info["reason"] == "classified",
        )
        if varied_evidence.get("opponents") != list(in_hand):
            varied_evidence["participation_known"] = False
        varied_evidence.update(
            opponents=list(in_hand),
            rule_action=rule[0],
            opponent_kinds=tracking.trap_opponents(session, seat_info, in_hand),
            after_check=villain_info.get("after_check", {}),
            villain_postflop=villain_info.get("postflop_observed"),
            stab_identity_confirmed=bool(villain_info.get("profile_id")),
            free_action_known=not call_unread,
            pot_low=info["pot"],
            eff=eff,
            eff_low=session.hand.depth_low,
            hero_stack_low=ctx["hero_stack_low"],
            bb=bb,
            prev_street_action=ctx["prev_street_action"],
            checked_this_street=session.hand.street_actions.get(len(board)) == "check",
            blocked=bool(
                bet_policy
                and bet_policy["handled"]
                and action == "check"
                or turn_policy is not None
            ),
        )
        varied_policy = timings.call(
            session,
            "policies",
            varied_lines.evaluate,
            varied_evidence,
            dict(
                action=action,
                amount=raise_to,
                max_amount=policy_max_amount,
                reason=why,
            ),
        )
        if varied_policy["handled"]:
            action, raise_to = varied_policy["action"], varied_policy["amount"]
            policy_max_amount = varied_policy["max_amount"]
            why = (
                f"{varied_policy['version']} {varied_policy['line']} "
                f"{','.join(varied_policy['reasons'])} was[{why}]"
            )
    refused = bool(
        bet_policy and bet_policy["handled"] and bet_policy["action"] == "check"
    ) or bool(
        varied_policy
        and varied_policy["handled"]
        and "delayed_value_refused" in varied_policy["reasons"]
    )
    if refused and action == "check" and turn_policy is None and not float_guard:
        value_policy = timings.call(
            session,
            "policies",
            value_fallback.evaluate,
            rule,
            board=list(board),
            call=call,
            opponents=len(in_hand),
            pot_low=info["pot"],
            depths=(
                eff,
                session.hand.depth_low
                if limits.valid_amount(eff, positive=True)
                else strategy.limit_depth(
                    None, session.hand.depth_low, bb, ctx["hero_stack_low"]
                ),
            ),
            bb=bb,
            attempted=ctx["raised_this_street"],
            checked=session.hand.street_actions.get(len(board)) == "check",
            all_in=decision_context.all_in_signal(history_hand, seat_info, in_hand),
            second_pair=strategy.second_pair_opponents(len(in_hand), ctx),
        )
        if value_policy["action"] == "raise":
            action, raise_to = "raise", value_policy["amount"]
            policy_max_amount = value_policy["max_amount"]
            why = f"{value_policy['version']} {rule[1]} was[{why}]"
    if (
        bet_policy
        and bet_policy["handled"]
        and bet_policy["action"] == "check"
        and bet_evidence.get("aggressor") is True
        and action == "check"
        and strategy.BLUFF_CBET in rule[1]
        and not float_guard
    ):
        bluff_policy = timings.call(
            session,
            "policies",
            bluff_fallback.evaluate,
            rule,
            hole=list(hole),
            board=list(board),
            refusal=bet_policy["reasons"],
            table_only=bool(bet_evidence.get("scope_only")),
            opponents=len(in_hand),
            attempted=ctx["raised_this_street"],
            checked=session.hand.street_actions.get(len(board)) == "check",
            all_in=decision_context.all_in_signal(history_hand, seat_info, in_hand),
            limit=limits.bluff_limit(
                ctx["eff"], ctx["eff_low"], bb, ctx["hero_stack_low"]
            ),
            bb=bb,
            conflict_cap=limits.unknown_depth_cap(bb, ctx["hero_stack_low"]),
        )
        if bluff_policy["action"] == "raise":
            action, raise_to = "raise", bluff_policy["amount"]
            policy_max_amount = bluff_policy["max_amount"]
            why = f"{bluff_policy['version']} {rule[1]} was[{why}]"
    if (
        len(board) in (4, 5)
        and opp == 1
        and history_available
        and current_history
        and villain_info.get("profile_id")
        and villain_info.get("seat") == in_hand[0]
        and history_hand.profile_ids.get(in_hand[0]) == villain_info["profile_id"]
        and not float_guard
        and not (bet_policy and bet_policy["handled"])
        and not (varied_policy and varied_policy["handled"])
        and (action != "check" or rule[0] == "check")
        and (
            call > 0
            or (
                not ctx["raised_this_street"]
                and session.hand.street_actions.get(len(board)) is None
            )
        )
    ):
        current = dict(
            action=action,
            why=why,
            frame=history_hand.frame,
            bb=bb,
            pot=info["pot"],
            call=call,
            dealer=policy_dealer,
            villain=ctx["villain"],
            villain_info=villain_info,
            all_in_signal=ctx["all_in_signal"],
            villain_allin=ctx.get("villain_allin"),
        )
        regular = _regular_line_choice(session, history_hand, hole, board, current, ctx)
        if regular is not None:
            action, why, raise_to, policy_max_amount = regular
            capped_pair_bet = policy_max_amount is not None
    if (
        getattr(args, "river_block_bet", True)
        and len(board) == 5
        and action == rule[0] == "check"
        and call == 0
        and info.get("call_known") is True
        and opp == 1
        and history_available
        and current_history
        and not float_guard
        and not ctx["raised_this_street"]
        and session.hand.street_actions.get(5) is None
        and ctx.get("all_in_signal") is False
        and ctx.get("amount_conflict") is False
        and river_block_bet.opponent_allowed(
            ctx["villain"], villain_info, in_hand[0], history_hand.profile_ids
        )
    ):
        block_bet = river_block_bet.sizing(
            history_hand,
            hole,
            board,
            dealer=policy_dealer,
            opponent=in_hand[0],
            pot=info["pot"],
            displayed=displayed,
            bb=bb,
            pair_cap=strategy.own_pair_bet_cap(
                eff, session.hand.depth_low, bb, ctx["hero_stack_low"]
            ),
        )
        if block_bet is not None:
            raise_to, policy_max_amount = block_bet.amount, block_bet.max_amount
            action, why = "raise", f"{why} {river_block_bet.REASON}"
            capped_pair_bet = True
    action, why, raise_to, policy_max_amount, capped_pair_bet = _limit_bet(
        session,
        hole,
        board,
        call,
        bb,
        info,
        table_context,
        ctx,
        (action, why, raise_to, policy_max_amount, capped_pair_bet),
    )
    if session.hand.size_cancel_board is not None:
        limited = (action, why, raise_to)
        action, why, raise_to = after_size_cancel(
            session.hand, board, info, action, why, raise_to
        )
        if (action, why, raise_to) != limited:
            policy_max_amount, capped_pair_bet = None, False
    fallback_raise_to = None
    if not board and action == "raise" and why.endswith(preflop.BIG_THREE_BET):
        _, _, fallback_raise_to = strategy.decide(
            hole,
            board,
            call,
            info["pot"],
            bb,
            pos,
            size,
            session.hand.aggressor,
            opp,
            dict(ctx, allow_bigger_three_bet=False),
        )
    policy_events = []
    if bet_policy is not None:
        policy_events.append(("bet_policy", dict(bet_policy, evidence=bet_evidence)))
    if turn_policy is not None:
        policy_events.append(("turn_value_policy", turn_policy))
    if varied_policy is not None:
        policy_events.append(
            ("varied_policy", dict(varied_policy, evidence=varied_evidence))
        )
    if value_policy is not None:
        policy_events.append(("value_fallback", value_policy))
    if bluff_policy is not None:
        policy_events.append(("bluff_fallback", bluff_policy))
    preset_only = (
        varied_policy is not None
        and "below_minimum_value_allin" in varied_policy["reasons"]
    )
    planned = raise_to
    if (
        not board
        and action == "raise"
        and session.size_rng is not None
        and policy_max_amount is None
        and fallback_raise_to is None
        and not preset_only
    ):
        ledger = ctx.get("pots") or {}
        raise_to = preflop.varied_open_to(
            planned,
            session.size_rng.random(),
            bb,
            info.get("call"),
            ctx.get("hero_stack_low"),
            eff if limits.valid_amount(eff, positive=True) else session.hand.depth_low,
            why=why,
            street_call=ledger.get("street_call") if ledger.get("known") else None,
        )
    return TurnDecision(
        action=action,
        why=why,
        amount=raise_to,
        max_amount=policy_max_amount,
        capped_pair_bet=capped_pair_bet,
        dealer=policy_dealer,
        policy_events=tuple(policy_events),
        float_policy=float_policy,
        preset_only=preset_only,
        block_bet_pot_bounds=block_bet.pot_bounds
        if block_bet is not None and action == "raise"
        else None,
        fallback_raise_to=fallback_raise_to,
        base_amount=planned if raise_to != planned else None,
    )
