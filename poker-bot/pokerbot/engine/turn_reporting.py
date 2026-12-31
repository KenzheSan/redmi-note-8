"""Record the decision and its policy diagnostics after the freshness check."""

from pokerbot.adapters import logging as logger
from pokerbot.engine import actions, events
from pokerbot.poker import limits, preflop


def record(
    session,
    args,
    hole,
    board,
    call,
    bb,
    info,
    decision,
    *,
    position,
    eff,
    opp,
    ctx,
    villain_info,
    equity_result,
    money_note,
):
    """Publish the pending diagnostics and resolve the logged button action."""
    pos, n_players, size = position
    action, why, raise_to = decision.action, decision.why, decision.amount
    for kind, fields in decision.policy_events:
        events.emit_history(session, kind, **fields)
    float_policy = decision.float_policy
    float_applied = bool(float_policy and why.startswith(float_policy["version"]))
    if float_policy is not None:
        events.emit_history(
            session, "flop_float_policy", **float_policy, applied=float_applied
        )
    button, final = actions.button_for(action, info)
    fallback = final
    events.emit_history(
        session,
        "decision",
        action=action,
        requested_to=raise_to or None,
        base_to=decision.base_amount,
        fallback_raise_to=decision.fallback_raise_to,
        why=why,
        call=call,
        pot=info["pot"],
        **(
            {"pot_read_issue": info["pot_read_issue"]}
            if "pot_read_issue" in info
            else {}
        ),
        bb=bb,
        board=board,
        fallback=fallback,
        eff=eff,
        eff_low=session.hand.depth_low,
        limped_preflop=ctx["limped_preflop"],
        small_pair_limp=ctx["small_pair_limp"],
        reraised_preflop=ctx.get("reraised_preflop"),
        stack_bound=ctx["stack_bound"],
        raise_allin_proof=ctx["raise_allin_proof"],
        depth_upper=ctx.get("depth_upper"),
        raise_allin_kinds=ctx["raise_allin_kinds"],
        live_opponents=ctx.get("live_opponents"),
        hero_stack_low=ctx.get("hero_stack_low"),
        owed_high=ctx.get("owed_high"),
        owed_low=ctx.get("owed_low"),
        hero_bet_low=ctx.get("hero_bet_low"),
        bettors=ctx.get("bettors"),
        owed_by_seat=ctx.get("owed_by_seat"),
        calls_this_street=ctx.get("calls_this_street"),
        called_preflop=ctx.get("called_preflop"),
        top_bet_allin=ctx.get("top_bet_allin"),
        opponent_seats=ctx.get("opponent_seats"),
        hero_covers=ctx.get("hero_covers"),
        behind_unpaid=ctx.get("behind_unpaid"),
        closing_raiser=ctx.get("closing_raiser"),
        pot_floor=ctx.get("pot_floor"),
        amount_conflict=ctx.get("amount_conflict"),
        table_read=ctx["table_read"],
        tilting_seats=ctx.get("tilting_seats"),
        villain=ctx["villain"],
        villain_info=villain_info,
        dealer=decision.dealer,
        money_known=bool((ctx.get("pots") or {}).get("known")),
        money_reasons=list((ctx.get("pots") or {}).get("reasons", [])),
        range_model=(equity_result or {}).get("range_version"),
        range_model_reasons=list(
            ((equity_result or {}).get("range_selection") or {}).get("reasons", [])
        ),
        aggressor=session.hand.aggressor,
        opponents=opp,
        shown_call=ctx.get("shown_call"),
        live_behind=ctx.get("live_behind"),
        villain_allin=ctx.get("villain_allin"),
        all_in_signal=ctx.get("all_in_signal"),
        single_raise=ctx.get("single_raise"),
        single_raise_bounds=ctx.get("single_raise_bounds"),
        allin_badge_max=ctx.get("allin_badge_max"),
        hero_stack_conflict=ctx.get("hero_stack_conflict"),
        reraise_gate=(
            preflop.cheap_reraise_diagnosis(
                hole, call, info["pot"], bb, dict(ctx, aggressor=True, opponents=opp)
            )
            if not board and action == "fold" and session.hand.aggressor and call > 0
            else None
        ),
    )
    aggressive = decision.aggressive
    target = "ALL-IN" if action == "allin" else f"raise to ~{raise_to}"
    if aggressive and not args.dry_run:
        final = target
    wanted = f" wanted {target}" if aggressive and args.dry_run else ""
    wanted += over_stack_note(action, raise_to, ctx.get("hero_stack_low"))
    logger.log(
        f"hole={hole} board={board} pos={pos}/{n_players}of{size} opp={opp} aggr={session.hand.aggressor} eff={eff} eff_low={session.hand.depth_low} vs={ctx['villain']} vs_reason={villain_info['reason']} pot={info['pot']} call={call} bb={bb}{money_note} -> {final} ({why}){wanted}"
        + (" [dry-run]" if args.dry_run else "")
    )
    return button, final, float_applied


def over_stack_note(action, raise_to, hero_stack_low) -> str:
    """Mark a raise target of at least our read stack: the panel may press our All-in there
    (actions._allin_covers_target, agreed 28.11), which --dry-run never reaches."""
    if (
        action != "raise"
        or not limits.valid_amount(raise_to, positive=True)
        or not limits.valid_amount(hero_stack_low, positive=True)
        or raise_to < hero_stack_low
    ):
        return ""
    return f" [target>=stack {hero_stack_low}: panel All-in if proven]"
