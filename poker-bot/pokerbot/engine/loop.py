"""Orchestrate observation, decisions and checked game actions."""

import time

from pokerbot.adapters import android, storage
from pokerbot.adapters import logging as logger
from pokerbot.adapters.vision import cards, table
from pokerbot.engine import actions, events, observations, range_diagnostics, tracking
from pokerbot.poker import analysis as hand_analysis
from pokerbot.poker import players, strategy


def collect_step(templates):
    try:
        s = android.grab()
    except IOError as e:
        logger.log(f"capture error: {e}; retrying")
        time.sleep(2)
        return
    _, _, unknown = cards.read_cards(s, templates)
    if unknown:
        n = storage.save_unknown(unknown)
        logger.log(f"collect: {n} unknown glyphs stored")


def pre_step(session, s, args, templates):
    """Before our turn: select Check/Fold for hands that only check or fold, once per street."""
    if not table.pre_buttons(s):
        return
    hole, board, unknown = cards.read_cards(s, templates)
    if not strategy.valid_cards(hole, board):
        return  # flop still being dealt card by card: wait, or the toggle would be pressed twice per street
    sig = (tuple(hole), tuple(board))
    pos, _, size = table.position(s)
    if tracking.track_hand(session, hole, board) or session.hand.start_pending:
        items = observations.read_frame_table(s)["items"]
        _, info, _, eff = tracking.table_context(session, s, items)
        bb = table.read_table_bb(items) or args.bb
        session.hand.eff, session.hand.eff_bb = (
            eff,
            bb,
        )  # depth at the start of the hand, for the pre-action
        if session.hand.start_pending:
            tracking.record_hand_start(
                session, info, bb, pos, board=board, persist=not args.dry_run
            )
    if sig == session.pre_sig:
        return
    opp = table.opponents_in_hand(s)
    pre_ctx = (
        {"eff": session.hand.eff, "bb": session.hand.eff_bb} if not board else None
    )
    if strategy.pre_check_fold(
        hole, board, pos, size, session.hand.aggressor, opp, pre_ctx
    ):
        # The analysis above takes a while; re-check on a fresh frame that the pre-action bar is still
        # up, otherwise the left button may already be a real Fold (e.g. a free check in the BB).
        fresh = android.grab()
        if table.our_turn(fresh) or not table.pre_buttons(fresh):
            session.pre_sig = None
            return
        # Only while the check is free; a pending bet waits for our turn and the normal decision path.
        fresh_info = observations.read_frame_table(fresh)
        if table.button_state(fresh_info) != "pre" or not actions.can_check(fresh_info):
            session.pre_sig = None
            return
        # The OCR above takes a while: confirm the pre-action bar once more right before the tap.
        last = android.grab()
        if table.our_turn(last) or not table.pre_buttons(last):
            session.pre_sig = None
            return
        logger.log(
            f"pre: hole={hole} board={board} pos={pos} -> Check/Fold"
            + (" [dry-run]" if args.dry_run else "")
        )
        session.pre_sig = sig
        events.emit_history(
            session,
            "decision",
            action="pre_check",
            preselection=True,
            why="pre_check_fold",
            board=board,
        )
        if not args.dry_run:
            # The left Check/Fold, never the middle one: a bet arriving during the analysis turns the
            # middle "Check" into "Call X", and 17:12:50 K8s BB got auto-called for 27.8K that way.
            # Check/Fold folds instead, which is what these hands do anyway (agreed with the user).
            actions.tap(session, "left", action="pre_check_fold")


def decision_still_current(templates, hole, board):
    """Equity adds computation time; confirm our turn and cards before sending input."""
    fresh = android.grab()
    if not table.our_turn(fresh):
        return False
    new_hole, new_board, unknown = cards.read_cards(fresh, templates)
    return (
        not unknown
        and strategy.valid_cards(new_hole, new_board)
        and new_hole == hole
        and new_board == board
    )


def turn_step(session, args, templates):
    s = android.grab()
    try:
        s._history_time = events.timestamp()
    except (AttributeError, TypeError):
        pass
    cooldown = (
        session.history is not None and time.monotonic() < session.action_ready_at
    )
    hole, board, unknown = cards.read_cards(s, templates)
    dealer = (
        table.dealer_seat(s, table.table_layout(s))
        if len(hole) == 2 and not board
        else None
    )
    tracking.track_hand(session, hole, board, dealer)
    if not cooldown and not args.dry_run and actions.handle_open_panel(session, s):
        time.sleep(1.0)
        return True
    if cooldown:
        observations.observe_history(session, s, args, hole, board)
        return False
    if not table.our_turn(s):
        observations.observe_history(session, s, args, hole, board)
        pre_step(session, s, args, templates)
        return False
    if not hole:
        observations.observe_history(session, s, args, hole, board)
        return False  # no cards of ours on screen: folding animation or between hands, not a decision
    fixed = tracking.hand_position(session, s, board)
    if fixed is None:
        return False  # the button chip is still moving to this hand's dealer
    pos, n_players, size = fixed
    info = observations.read_frame_table(s)
    observations.observe_history(session, s, args, hole, board, info=info, force=True)
    state = table.button_state(info)
    if state != "active":
        return False
    info = observations.decision_table(session, s, info)
    bb = info["bb"] or args.bb
    seats, seat_info, in_hand, eff = tracking.table_context(session, s, info["items"])
    if not board and not session.hand.observed and not args.dry_run:
        tracking.check_stop_loss(session, seat_info)
    opp = len(in_hand)
    if session.hand.start_pending:
        tracking.record_hand_start(
            session, seat_info, bb, pos, board=board, persist=not args.dry_run
        )
    if not board and not session.hand.observed and bb:
        if not args.dry_run:
            tracking.observe_opponents(session, s, seats, seat_info, in_hand, bb)
        session.hand.observed = True
    ctx = {
        "eff": eff,
        "villain": tracking.villain_kind(session, board, seat_info, in_hand),
        "raised_this_street": bool(board) and session.hand.raised_board == tuple(board),
        "pusher": tracking.villain_pusher(session, board, seat_info, in_hand),
    }
    call = info["call"]
    money_note = ""
    equity_result = None
    profiles = {}
    if (
        session.history is not None
        and session.history.hand is not None
        and session.history.key == session.hand.history_id
    ):
        money = session.history.hand.pot_ledger.context(call)
        ctx["pots"] = money
        events.emit_history(session, "pot_context", **money)
        if money["required"]:
            money_note = (
                f" eligible={money['eligible_pot_after_call']} cost={money['call_cost']}"
                if money["known"]
                else f" sidepots=unknown[{','.join(money['reasons'])}]"
            )
        profiles = {
            n: players.kind(session.players, session.history.hand.names.get(n))
            for n in money["obligations"]
        }
        equity_result = hand_analysis.context(
            session.history.hand, hole, board, call, profiles, [n for n, _, _ in seats]
        )
        if equity_result is not None:
            ctx["equity"] = equity_result
            events.emit_history(session, "equity_context", **equity_result)
            if equity_result["known"]:
                money_note += (
                    f" equity={equity_result['equity']:.1%} price={equity_result['pot_odds']:.1%}"
                    f" EV={equity_result['call_ev']:.1f} n={equity_result['samples']}"
                    + (" [closing]" if equity_result["required"] else " [estimate]")
                )
            else:
                money_note += f" equity=unknown[{','.join(equity_result['reasons'])}]"
    if unknown:
        storage.save_unknown(unknown)
    call_unread = (
        not info.get("call_known", True)
        or not strategy.valid_amount(call)
        or (call == 0 and not actions.can_check(info))
    )
    preflop_pot_unknown = not board and info["pot"] is None
    pot_unread = not strategy.valid_amount(info["pot"]) and not preflop_pot_unknown
    if (
        not strategy.valid_cards(hole, board)
        or not strategy.valid_amount(bb, positive=True)
        or call_unread
        or pot_unread
    ):
        action, why, raise_to = (
            ("check" if actions.can_check(info) else "fold"),
            "unsure",
            0,
        )
        logger.log(
            f"UNSURE hole={hole} board={board} bb={bb} call={call} pot={info['pot']} -> safe {action}; shot {storage.keep_debug('unsure')}"
        )
    else:
        action, why, raise_to = strategy.decide(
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
    if (
        not args.dry_run
        and equity_result is not None
        and not decision_still_current(templates, hole, board)
    ):
        events.emit_history(session, "gap", reason="decision_stale_after_equity")
        logger.log(
            "equity: turn/cards changed before input; waiting for a fresh decision"
        )
        return False
    range_request = range_diagnostics.prepare(
        session, hole, board, profiles, [n for n, _, _ in seats]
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
    )
    # No Raise/Bet/All-in button (e.g. facing an all-in): go straight to the fallback check/call.
    aggressive = action in ("raise", "allin") and raise_to and table.can_raise(info)
    target = "ALL-IN" if action == "allin" else f"raise to ~{raise_to}"
    if aggressive and not args.dry_run:
        final = target
    wanted = f" wanted {target}" if aggressive and args.dry_run else ""
    logger.log(
        f"hole={hole} board={board} pos={pos}/{n_players}of{size} opp={opp} aggr={session.hand.aggressor} eff={eff} vs={ctx['villain']} pot={info['pot']} call={call} bb={bb}{money_note} -> {final} ({why}){wanted}"
        + (" [dry-run]" if args.dry_run else "")
    )
    if aggressive and board:
        # Marked on the attempt, even if cancelled: facing a re-raise afterwards we only call, never re-raise.
        session.hand.raised_board = tuple(board)
    if not board and final == "call":
        session.hand.aggressor = False  # we called someone's (re)raise: they are the last preflop aggressor now
    if args.dry_run:
        if aggressive and not board:
            session.hand.aggressor = (
                True  # so c-bet logic can be checked in dry-run too
            )
    elif aggressive:
        if not board:
            session.hand.raise_aggressor_before = session.hand.aggressor
        result = actions.do_raise(
            session,
            raise_to,
            allin=action == "allin",
            expected_cards=(tuple(hole), tuple(board)),
            templates=templates,
        )
        logger.safe_log(f"  {result}")
        if not board and result.startswith("raised"):
            session.hand.aggressor = True
        # Cancellation or an uncertain input requires a fresh decision, never the old fallback button.
    else:
        actions.tap(session, button, action=fallback)
    if session.history is not None:
        session.action_ready_at = (
            time.monotonic() + 2.5
        )  # keep observing, with no game inputs during the old pause
    else:
        time.sleep(2.5)
    range_diagnostics.record(session, range_request)
    return True
