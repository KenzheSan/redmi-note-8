"""Orchestrate observation, decisions and checked game actions."""

import time

from pokerbot.adapters import android, storage
from pokerbot.adapters import logging as logger
from pokerbot.adapters.vision import cards, table
from pokerbot.engine import (
    actions,
    decision_context,
    events,
    input_recovery,
    observations,
    player_notes,
    range_diagnostics,
    timings,
    tracking,
    turn_execution,
    turn_policies,
    turn_reporting,
)
from pokerbot.poker import analysis as hand_analysis
from pokerbot.poker import (
    call_bounds,
    hand_eval,
    limits,
)
from pokerbot.settings import SCREEN_LOST_AFTER, SCREEN_LOST_REPEAT

TABLE_SIZE_MISMATCH_FRAMES = 5


class WrongTableSize(Exception):
    """The table on the phone has another seat count than the launch option: stop before any input."""

    def __init__(self, seen, launched):
        super().__init__(
            f"Стол на {seen} мест, а бот запущен для {launched} — остановлен"
        )
        self.seen, self.launched = seen, launched


def check_table_size(session, s):
    """True when the game step may go on. Nothing is read, journaled or sent until a frame confirms
    the launched table size after the start or after leaving the table (review 2026-12-02: a first
    unclear frame of a 5-max table must not run with the 9-max layout). A frame that shows the
    other size makes every following frame wait until a frame matches the launch again; an unclear
    or covered frame changes nothing. The TABLE_SIZE_MISMATCH_FRAMES-th such frame without a
    matching one between them stops the bot."""
    seen = observations.seats_seen(s, session.table_size)
    if seen == session.table_size:
        session.table_size_mismatch = 0
        session.table_size_confirmed = True
    elif seen is not None:
        session.table_size_mismatch += 1
        if session.table_size_mismatch == 1:
            logger.safe_log(
                f"table size: frame shows {seen} seats, launched for "
                f"{session.table_size}; waiting without input"
            )
    if session.table_size_mismatch < TABLE_SIZE_MISMATCH_FRAMES:
        return session.table_size_confirmed and session.table_size_mismatch == 0
    raise WrongTableSize(seen, session.table_size)


def report_screen_loss(session, screen):
    """Keep the already encoded current frame, with bounded diagnostics while waiting.

    Each report reaches the bot window through `notices`; after an unverified note window the
    line says 'still open' for Monitor (02.12 and 03.12: 4–6 minutes behind the window)."""
    now = time.monotonic()
    if session.screen_lost_at is None:
        session.screen_lost_at = now
    elapsed = now - session.screen_lost_at
    if elapsed < SCREEN_LOST_AFTER or (
        session.screen_lost_report_at is not None
        and now - session.screen_lost_report_at < SCREEN_LOST_REPEAT
    ):
        return
    session.screen_lost_report_at = now
    shot = storage.keep_debug("screen-lost")
    note_window = player_notes.window_unresolved(session)
    cause = " after an unverified note window (still open)" if note_window else ""
    logger.safe_log(
        f"screen={screen}: no verified poker table{cause}; duration={elapsed:.0f}s; "
        f"waiting without input; shot {shot}"
    )


def report_unverified_balance(balance):
    """Keep the already encoded frame whose hero stack the label crop did not confirm.

    06.12: full-frame OCR read 71.2K as 2000 or 7000 on our turn; the wait outlived the turn."""
    if balance.get("_balance_verified") is not False:
        return
    me = balance.get("ME", {})
    stack = me.get("shown_stack", me.get("stack"))
    shot = storage.keep_debug("balance-mismatch")
    logger.safe_log(
        f"balance unverified: stack={stack} step={me.get('stack_step')}; shot {shot}"
    )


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


def pre_step(session, s, args, templates, *, hole=None, board=None, info=None):
    """Observe a pending hand start while waiting; all inputs wait for our actual turn."""
    if hole is None or board is None:
        hole, board, _ = cards.read_cards(s, templates)
    if not hand_eval.valid_cards(hole, board):
        return
    pos, _, _ = table.position(
        s,
        table.table_layout(session.table_size),
        dealt=tracking.dealt_seats(session),
    )
    if (
        tracking.track_hand(session, hole, board, observation=s)
        or session.hand.start_pending
    ):
        info = (
            info
            if info is not None
            else observations.read_frame_table(s, session.table_size)
        )
        items = info["items"]
        _, info, _, eff = tracking.table_context(session, s, items)
        bb = table.read_table_bb(items) or args.bb
        session.hand.eff, session.hand.eff_bb = (
            eff,
            bb,
        )
        if session.hand.start_pending and not observations.felt_covered(s):
            tracking.record_hand_start(
                session,
                observations.balance_info(s, info) if not board else info,
                bb,
                pos,
                board=board,
                persist=not args.dry_run,
                observation=s,
            )


def turn_step(session, args, templates):
    if getattr(args, "timings", False) is not True or player_notes.active(session):
        return _turn_step(session, args, templates)
    try:
        recorder = timings.StepTimings()
    except Exception:
        return _turn_step(session, args, templates)
    previous, session.timings = session.timings, recorder
    recorder.context["dry_run"] = args.dry_run
    status = "error"
    try:
        acted = _turn_step(session, args, templates)
        status = "acted" if acted else "waiting"
        return acted
    except BaseException as exc:
        status = "error:" + type(exc).__name__
        raise
    finally:
        session.timings = previous
        if (
            recorder.context.get("action")
            or recorder.counts.get("input")
            or status.startswith("error")
        ):
            timings.report(session, recorder, status)


def _turn_step(session, args, templates):
    if player_notes.active(session):
        return player_notes.step(session, args, templates)
    s = timings.capture(session)
    try:
        s._history_time = events.timestamp()
    except (AttributeError, TypeError):
        pass
    cooldown = (
        session.history is not None and time.monotonic() < session.action_ready_at
    )
    hole, board, unknown = timings.call(
        session, "cards", cards.read_cards, s, templates
    )
    displayed = observations.read_frame_table(s, session.table_size)
    info = displayed
    screen = table.screen_kind(info)
    covered = screen == "table" and observations.felt_covered(s)
    if covered:
        turn_execution.mark_covered(session)
    if screen == "table":
        session.screen_lost_at = None
        session.screen_lost_report_at = None
    else:
        report_screen_loss(session, screen)
    settling = input_recovery.input_settling(session)
    if not settling and player_notes.close_stray(
        session, args, s, info.get("items", []), screen=screen
    ):
        return True
    if screen != "table":
        session.table_size_confirmed = False
        if session.screen_kind != screen:
            events.emit_history(
                session, "gap", reason="screen_not_table", certainty="unknown"
            )
            logger.safe_log(
                f"screen={screen}: no verified poker table; waiting without input"
            )
        if screen == "other" and session.screen_kind != "other":
            tracking.finish_results(session, "table_left")
            player_notes.forget_table(session)
            session.hand.between_hands = True
            session.hand.aggressor = False
            session.hand.stacks.clear()
            session.opponent_seats.clear()
            session.opponent_visits.clear()
            session.finished_history = None
            session.hand.depth_reads.clear()
            session.hand.depth_low = None
            session.hand.hero_stack_floor = None
            session.balance_bb = None
            session.balance_pending = False
        session.screen_kind = screen
        session.chips_candidate = None
        session.hand.empty_frames = 0
        return False
    session.screen_kind = screen
    if not check_table_size(session, s):
        return False
    if (
        not cooldown
        and not settling
        and not args.dry_run
        and not session.balance_pending
        and actions.handle_open_panel(session, s, info)
    ):
        time.sleep(1.0)
        return True
    dealer = (
        table.dealer_seat(s, table.table_layout(session.table_size))
        if len(hole) == 2 and not board
        else None
    )
    tracking.track_hand(
        session,
        hole,
        board,
        dealer,
        observation=s,
        occupied=tracking.occupied_reader(session, s),
    )
    observations.observe_history(
        session,
        s,
        args,
        hole,
        board,
        info=info,
        force=table.button_state(info) == "active",
    )
    player_notes.release_vacated(session, s)
    player_notes.remember_names(session, s)
    if not covered:
        tracking.observe_depth(session, s)
    observations.observe_shown(session, s, templates, board)
    if not covered:
        pre_step(session, s, args, templates, hole=hole, board=board, info=info)
    if input_recovery.input_blocked(session, info, board):
        return False
    if cooldown:
        return False
    if not covered and player_notes.maybe_start(session, args, s, hole, board, info):
        return True
    if table.button_state(info) != "active":
        return False
    if not hole:
        return False
    if covered:
        turn_execution.felt_wait(session)
        return False
    history_hand = (
        session.history.hand
        if session.history is not None
        and getattr(session.history, "key", None) == session.hand.history_id
        else None
    )
    accepted = history_hand.previous if history_hand is not None else None
    if (
        accepted is not None
        and hand_eval.valid_cards(hole, board)
        and (
            history_hand.hole != hole
            or board[: len(accepted["board"])] != accepted["board"]
        )
    ):
        if session.start_wait_reason != "cards_mismatch":
            events.emit_history(
                session,
                "decision_wait",
                reason="cards_mismatch",
                board=board,
                accepted_board=accepted["board"],
            )
            logger.safe_log(
                "cards conflict with accepted hand; waiting without game input"
            )
        session.start_wait_reason = "cards_mismatch"
        return False
    fixed = tracking.hand_position(session, s, board, observation=s)
    if fixed is None:
        return False
    pos, _, size = fixed
    info = observations.decision_table(session, s, info)
    bb = info["bb"] or args.bb
    table_context = tracking.table_context(session, s, info["items"])
    seats, seat_info, in_hand, eff = table_context
    if session.hand.start_pending:
        tracking.record_hand_start(
            session,
            observations.balance_info(s, seat_info) if not board else seat_info,
            bb,
            pos,
            board=board,
            persist=not args.dry_run,
            observation=s,
        )
    if not args.dry_run and (
        (not board and not session.hand.observed) or session.balance_pending
    ):
        balance = observations.balance_info(s, seat_info)
        if not tracking.check_balance(
            session, balance, bb=bb, pos=pos, observation=s, board=board
        ):
            reason = "balance_confirmation"
            if session.start_wait_reason != reason:
                session.start_wait_reason = reason
                events.emit_history(session, "decision_wait", reason=reason)
                logger.safe_log(f"waiting: {reason}; no game input")
                report_unverified_balance(balance)
            return False
    session.start_wait_reason = None
    opp = len(in_hand)
    if not board and not session.hand.observed:
        if not args.dry_run:
            tracking.observe_opponents(session, s, seats, seat_info, in_hand, bb)
        tracking.commit_start(session)
        session.hand.observed = True
    elif session.hand.start_pending and not hand_eval.valid_cards(hole, board):
        tracking.commit_start(session)
    ctx, villain_info, call = decision_context.build(
        session,
        s,
        board,
        info,
        history_hand=history_hand,
        seat_info=seat_info,
        in_hand=in_hand,
        eff=eff,
        bb=bb,
    )
    equity_result, profiles, money_note = decision_context.record_equity(
        session, s, hole, board, call, seats, displayed, ctx, in_hand=in_hand
    )
    if unknown:
        storage.save_unknown(unknown)
    call_unread = (
        not info.get("call_known", True)
        or not limits.valid_amount(call)
        or (call == 0 and not actions.can_check(info))
    )
    preflop_pot_unknown = not board and info["pot"] is None
    pot_unread = not limits.valid_amount(info["pot"]) and not preflop_pot_unknown
    ctx["stack_bound"] = None
    if board and eff is None and not call_unread and call > 0 and not pot_unread:
        ctx["stack_bound"] = call_bounds.effective_stack_upper(
            history_hand,
            hole,
            board,
            in_hand,
            observed_at=getattr(s, "__dict__", {}).get("_history_time"),
        )
        if ctx["stack_bound"] is not None:
            money_note += f" eff_upper={ctx['stack_bound']['upper']}"
    ctx["raise_allin_proof"] = None
    if board and not call_unread and call > 0 and not pot_unread:
        ctx["raise_allin_proof"] = call_bounds.raise_allin_proof(
            history_hand,
            hole,
            board,
            in_hand,
            observed_at=getattr(s, "__dict__", {}).get("_history_time"),
            bb=bb,
        )
        if ctx["raise_allin_proof"] is not None:
            money_note += " allin_proven"
    ctx["depth_upper"] = None
    if len(board) == 3 and not call_unread and call > 0 and not pot_unread:
        ctx["depth_upper"] = call_bounds.street_depth_upper(
            history_hand,
            hole,
            board,
            in_hand,
            observed_at=getattr(s, "__dict__", {}).get("_history_time"),
        )
        if ctx["depth_upper"] is not None:
            money_note += f" depth_upper={ctx['depth_upper']['upper']}"
    ctx["raise_allin_kinds"] = (
        tracking.seat_kinds(session, seat_info, in_hand) if call > 0 else None
    )
    decision = turn_policies.decide(
        session,
        args,
        s,
        hole,
        board,
        call,
        bb,
        info,
        displayed=displayed,
        pos=pos,
        size=size,
        table_context=table_context,
        history_hand=history_hand,
        ctx=ctx,
        villain_info=villain_info,
        call_unread=call_unread,
        pot_unread=pot_unread,
    )
    timings.decision(session, decision.action, hole, board)
    fresh, raise_checks_freshness = turn_execution.check_freshness(
        session,
        args,
        templates,
        hole,
        board,
        info,
        decision,
        equity_result,
        bb=bb,
    )
    if not fresh:
        return False
    shadow = (
        hand_analysis.range_advice(equity_result, hole, board, call, info["pot"])
        if board and equity_result is not None
        else None
    )
    if shadow is not None:
        money_note += (
            f" range={shadow['action']}"
            f"[eq{shadow['equity']:.0%} price{shadow['price']:.0%}]"
        )
        events.emit_history(
            session, "range_shadow", rule_action=decision.action, **shadow
        )
    range_request = range_diagnostics.prepare(
        session, hole, board, profiles, [n for n, _, _ in seats]
    )
    button, final, float_applied = turn_reporting.record(
        session,
        args,
        hole,
        board,
        call,
        bb,
        info,
        decision,
        position=fixed,
        eff=eff,
        opp=opp,
        ctx=ctx,
        villain_info=villain_info,
        equity_result=equity_result,
        money_note=money_note,
    )
    if not turn_execution.execute(
        session,
        args,
        templates,
        hole,
        board,
        info,
        decision,
        button=button,
        final=final,
        call=call,
        bb=bb,
        eff=eff,
        raise_checks_freshness=raise_checks_freshness,
        float_applied=float_applied,
    ):
        return False
    range_diagnostics.record(session, range_request)
    return True
