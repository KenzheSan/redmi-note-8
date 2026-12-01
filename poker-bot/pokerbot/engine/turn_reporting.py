"""Record the decision and its policy diagnostics after the freshness check."""

from pokerbot.adapters import logging as logger
from pokerbot.engine import actions, events
from pokerbot.poker import strategy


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
        why=why,
        call=call,
        pot=info["pot"],
        bb=bb,
        board=board,
        fallback=fallback,
        eff=eff,
        eff_low=session.hand.depth_low,
        limped_preflop=ctx["limped_preflop"],
        small_pair_limp=ctx["small_pair_limp"],
        stack_bound=ctx["stack_bound"],
        raise_allin_proof=ctx["raise_allin_proof"],
        # Inputs of strategy.allin_raise_pair_call, so an audit can tell why it called or folded.
        raise_allin_kinds=ctx["raise_allin_kinds"],
        hero_stack_low=ctx.get("hero_stack_low"),
        owed_high=ctx.get("owed_high"),
        hero_covers=ctx.get("hero_covers"),
        amount_conflict=ctx.get("amount_conflict"),
        table_read=ctx["table_read"],
        villain=ctx["villain"],
        villain_info=villain_info,
        # The audit of the regular lines proves position from the dealer the policies used.
        dealer=decision.dealer,
        money_known=bool((ctx.get("pots") or {}).get("known")),
        money_reasons=list((ctx.get("pots") or {}).get("reasons", [])),
        range_model=(equity_result or {}).get("range_version"),
        range_model_reasons=list(
            ((equity_result or {}).get("range_selection") or {}).get("reasons", [])
        ),
        # Inputs of the preflop re-raise and all-in rules, so a later audit needs no reconstruction.
        aggressor=session.hand.aggressor,
        opponents=opp,
        shown_call=ctx.get("shown_call"),
        live_behind=ctx.get("live_behind"),
        villain_allin=ctx.get("villain_allin"),
        all_in_signal=ctx.get("all_in_signal"),
        # The rest of the wider BB defence guard (strategy.bb_wide_blocked, 2026-12-02).
        single_raise=ctx.get("single_raise"),
        allin_badge_max=ctx.get("allin_badge_max"),
        hero_stack_conflict=ctx.get("hero_stack_conflict"),
        reraise_gate=(
            strategy.cheap_reraise_diagnosis(
                hole, call, info["pot"], bb, dict(ctx, aggressor=True, opponents=opp)
            )
            if not board and action == "fold" and session.hand.aggressor and call > 0
            else None
        ),
    )
    # Every raise intent goes through the same fresh-frame label and money guard.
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
        or not strategy.valid_amount(raise_to, positive=True)
        or not strategy.valid_amount(hero_stack_low, positive=True)
        or raise_to < hero_stack_low
    ):
        return ""
    return f" [target>=stack {hero_stack_low}: panel All-in if proven]"
