"""Orchestrate observation, decisions and checked game actions."""

import time
from types import SimpleNamespace

from pokerbot.adapters import android, storage
from pokerbot.adapters import logging as logger
from pokerbot.adapters.vision import cards, table
from pokerbot.engine import (
    actions,
    events,
    observations,
    player_notes,
    range_diagnostics,
    timings,
    tracking,
)
from pokerbot.poker import analysis as hand_analysis
from pokerbot.poker import (
    bluff_fallback,
    call_bounds,
    cbet_context,
    cbet_policy,
    flop_float,
    hand_codes,
    history_events,
    opponent_responses,
    players,
    regular_lines,
    strategy,
    turn_value_policy,
    value_fallback,
    varied_context,
    varied_lines,
)
from pokerbot.settings import SCREEN_LOST_AFTER, SCREEN_LOST_REPEAT

# 13.11 two of 1397 game taps outlived the 5 s adb timeout and stopped the bot (median 0.56 s).
# Agreed with the user: no retry, wait for the turn to pass; repeated timeouts still stop.
INPUT_TIMEOUT_LIMIT = 2
INPUT_TIMEOUT_WINDOW = 600.0
# A late delivery lands within this time after the timeout; only later frames may clear the block.
INPUT_TIMEOUT_SETTLE = 3.0
# The game's turn timer ends our turn well before this; a still-active turn means stop.
INPUT_BLOCK_MAX = 60.0


def recover_input_timeout(session, exc, board=None):
    """Keep running after one timed-out input; re-raise when the bot must stop.

    A note tap is not a game action: 18.11 four note timeouts in 20 min stopped the bot. It
    ends the note attempt and auto notes for the session; the same settle and limit apply."""
    if exc.action is None:
        raise exc
    note = exc.action.startswith("note_")
    now = time.monotonic()
    recent = [t for t in session.input_timeouts if now - t < INPUT_TIMEOUT_WINDOW]
    session.input_timeouts = recent + [now]
    if len(session.input_timeouts) >= INPUT_TIMEOUT_LIMIT:
        raise actions.InputUncertain(
            f"{exc}; {len(session.input_timeouts)} input timeouts within "
            f"{INPUT_TIMEOUT_WINDOW:.0f}s, stopping"
        ) from exc
    session.input_block = {
        "since": now,
        "action": exc.action,
        "hand": session.hand.history_id,
        "board": None if board is None else len(board),
        "note": note,
    }
    if note:
        player_notes.recover_timeout(session)
        events.emit_history(
            session, "decision_wait", reason="input_timeout", action=exc.action
        )
        logger.safe_log(
            f"{exc}; no retry, auto notes off for this session, play continues"
        )
        return
    if exc.action == "open_raise_panel":
        # A late-opened panel must be handled as ours, never as an unknown overlay.
        session.hand.raise_panel_pending = True
    events.emit_history(
        session, "decision_wait", reason="input_timeout", action=exc.action
    )
    logger.safe_log(f"{exc}; no retry, game input waits until our turn passes")


def _input_settling(session):
    """A late delivery may still land: no input of any kind, panel cancels included."""
    block = session.input_block
    return (
        block is not None and time.monotonic() - block["since"] < INPUT_TIMEOUT_SETTLE
    )


def _input_blocked(session, info, board):
    """True while a timed-out input may still be pending on our current turn.

    Only positive evidence clears it: a new hand, a new street or the pre-action bar.
    Unread buttons (None) are no proof that the turn passed."""
    block = session.input_block
    if block is None:
        return False
    if _input_settling(session):
        return True
    if block.get("note"):
        # A note tap is not our game action: after the settle, close_stray and window_suspect
        # keep game input away from a window that may still cover the table.
        session.input_block = None
        events.emit_history(
            session,
            "decision_wait",
            reason="input_timeout_cleared",
            action=block["action"],
        )
        logger.safe_log(f"{block['action']} timeout cleared: note input settled")
        return False
    passed = (
        session.hand.history_id != block["hand"]
        or (block["board"] is not None and len(board) != block["board"])
        or table.button_state(info) == "pre"
    )
    if passed:
        session.input_block = None
        events.emit_history(
            session,
            "decision_wait",
            reason="input_timeout_cleared",
            action=block["action"],
        )
        logger.safe_log(f"{block['action']} timeout cleared: our turn passed")
        return False
    if time.monotonic() - block["since"] > INPUT_BLOCK_MAX:
        raise actions.InputUncertain(
            f"{block['action']} timed out and the same turn is still current after "
            f"{INPUT_BLOCK_MAX:.0f}s; stopping"
        )
    return True


def report_screen_loss(session, screen):
    """Keep the already encoded current frame, with bounded diagnostics while waiting."""
    now = time.monotonic()
    if session.screen_lost_at is None:
        session.screen_lost_at = now
    elapsed = now - session.screen_lost_at
    if elapsed < SCREEN_LOST_AFTER or (
        session.screen_lost_report_at is not None
        and now - session.screen_lost_report_at < SCREEN_LOST_REPEAT
    ):
        return
    # Throttle failed writes too: a full disk must not cause a log on every frame.
    session.screen_lost_report_at = now
    shot = storage.keep_debug("screen-lost")
    logger.safe_log(
        f"screen={screen}: no verified poker table; duration={elapsed:.0f}s; "
        f"waiting without input; shot {shot}"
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
    if not strategy.valid_cards(hole, board):
        return  # wait for a complete card state before measuring the deal
    pos, _, _ = table.position(s, dealt=tracking.dealt_seats(session))
    if (
        tracking.track_hand(session, hole, board, observation=s)
        or session.hand.start_pending
    ):
        info = info if info is not None else observations.read_frame_table(s)
        items = info["items"]
        _, info, _, eff = tracking.table_context(session, s, items)
        bb = table.read_table_bb(items) or args.bb
        session.hand.eff, session.hand.eff_bb = (
            eff,
            bb,
        )  # depth observed at the start of the hand
        # A covered frame measures no start: history skipped it (review 2026-11-22).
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
    # The left Check/Fold becomes Fold when our turn arrives. A frame check cannot make that tap
    # atomic with the game's transition (TT, 2026-10-23 11:03:45). The ordinary turn path checks for free.


# Pause before a one-tap Check/Call (agreed 2026-11-18). Measured bot.log --timings: frame to
# last input fold 1.72 s, check 2.24 s, call 2.13 s, raise 4.75 s (p10-p90 4.36-5.13). A fast
# passive tap against a slow bet told opponents our strength; with the pause and the fresh
# frame after it a check/call lands at about 3-4 s, a bit faster than a bet. The user set 1-2 s
# the same day (was 1-3 s), then 0-1 s: 2 s felt too long.
THINK_PAUSE_MIN = 0.0
THINK_PAUSE_MAX = 1.0
THINK_PAUSE_ACTIONS = ("check", "call")


def think_pause_seconds(rng) -> float:
    return rng.uniform(THINK_PAUSE_MIN, THINK_PAUSE_MAX)


# _fresh_decision_frame: the fresh frame's felt sample is covered. No input, no stale-decision gap.
COVERED = object()


def mark_covered(session):
    """The current hand's journal skipped a covered frame (HandHistory.skip_covered)."""
    if (
        session.history is not None
        and session.history.key == session.hand.history_id
        and session.history.hand is not None
    ):
        session.history.hand.skip_covered()


def felt_wait(session):
    """Wait without input on a covered frame (agreed 2026-11-22). The hand's journal marks the skip
    (it may end under the cover); decision_wait reaches it only after hand_start, as a wait before
    it would make the prefix unreadable (reviews 2026-11-22). The text log names it once per wait."""
    hand = (
        session.history.hand
        if session.history is not None
        and session.history.key == session.hand.history_id
        else None
    )
    if session.start_wait_reason != "felt_covered":
        if hand is not None and any(e.get("type") == "hand_start" for e in hand.events):
            events.emit_history(session, "decision_wait", reason="felt_covered")
        logger.safe_log("felt sample covered on our turn; waiting without game input")
    session.start_wait_reason = "felt_covered"
    mark_covered(session)


def think_pause(session, templates, hole, board, info):
    """Wait a random time, then confirm on a fresh frame our turn, cards and the same middle
    button: a turn that timed out and came back after a bet shows the same cards but turns
    Check into Call or raises the price (review 2026-11-18). COVERED: the fresh frame is covered."""
    seconds = think_pause_seconds(session.pause_rng)
    timings.call(session, "think_pause", time.sleep, seconds)
    fresh = timings.call(
        session,
        "freshness_total",
        _fresh_decision_frame,
        session,
        templates,
        hole,
        board,
    )
    if fresh is COVERED:
        return COVERED
    if fresh is None:
        return False
    return table.mid_button_text(
        observations.read_frame_table(fresh)
    ) == table.mid_button_text(info)


def _fresh_decision_frame(session, templates, hole, board):
    """A new frame with our turn and the same proven cards, None, or COVERED."""
    fresh = timings.capture(session)
    ring = table.our_turn(fresh)
    info = None if ring else observations.read_frame_table(fresh)
    if not ring and table.screen_kind(info) != "table":
        return None  # a lost screen stays a stale decision with its gap
    if observations.felt_covered(fresh):
        # A verified table under a cover, its controls perhaps unreadable too: a wait, not a stale
        # decision (agreed 2026-11-22; review 2026-11-22).
        return COVERED
    if not ring and table.button_state(info) != "active":
        return None
    new_hole, new_board, unknown = timings.call(
        session, "cards", cards.read_cards, fresh, templates
    )
    if (
        not unknown
        and strategy.valid_cards(new_hole, new_board)
        and new_hole == hole
        and new_board == board
    ):
        return fresh
    return None


def decision_still_current(session, templates, hole, board):
    """Equity adds computation time; confirm our turn and cards before sending input. COVERED: the
    fresh frame is covered."""
    fresh = _fresh_decision_frame(session, templates, hole, board)
    return COVERED if fresh is COVERED else fresh is not None


def _all_in_signal(history_hand, seat_info, in_hand):
    """Any explicit sign that someone in the hand is all-in; an unread stack alone is not one."""
    if any(
        (seat_info.get(name) or {}).get("badge") == "allin" for name in ("ME", *in_hand)
    ):
        return True
    if history_hand is None:
        return False
    ledger = history_hand.pot_ledger
    tracker = getattr(ledger, "all_in_status", None)
    return bool(
        getattr(ledger, "all_in", False)
        or getattr(ledger, "required", False)
        or getattr(tracker, "seen_hint", False)
        or (getattr(history_hand, "previous", None) or {}).get("side_pots")
    )


def raise_minimum(action, raise_to, bb, why, capped_pair_bet):
    """The smallest amount the executor may send: 90% of the target for protected raises (a capped
    one-pair bet, a strong value raise to the pot floor, the 27.11 air c-bet), else one big blind."""
    protected = capped_pair_bet or any(
        marker in why
        for marker in (strategy.STRONG_VALUE_RAISE_FLOOR, strategy.AIR_CBET_FLOOR)
    )
    if action == "raise" and protected:
        return max(bb or 0, raise_to * actions.VALUE_RAISE_MIN_PERCENT // 100)
    return bb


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


def _timed_out_raise_result(action):
    """The existing do_raise result a timed-out input inside it amounts to."""
    if action in ("raise", "allin"):
        return "raise input unconfirmed; amount input timed out"
    if action in ("call", "check", "fold"):
        return f"raise unavailable -> {action}"
    # The panel opening or its cancel: no amount was sent.
    return f"{action} input timed out; waiting"


def _table_read(session, board, info, seat_info, in_hand):
    """The table read only where our open or isolation may follow: preflop, at most a big blind due."""
    call, bb = info.get("call"), info.get("bb")
    if board or not strategy.valid_amount(bb, positive=True):
        return None
    if not strategy.valid_amount(call) or call > bb:
        return None
    return tracking.table_read(session, seat_info, in_hand)


def _raiser_to_act(session, history_hand, board, order, dealer, in_hand):
    """On the flop, after we called a preflop raise, that raiser is still in and acts after us
    (strategy.CHECK_TO_RAISER, agreed with the user 2026-11-17). Unknown order proves nothing."""
    if len(board) != 3 or session.hand.aggressor or history_hand is None:
        return False
    raiser = history_events.last_preflop_raiser(history_hand.events)
    if raiser is None or raiser not in in_hand:
        return False
    # An All-in confirmed after the raise frame cannot bet either (review 2026-11-17).
    if raiser in history_hand.pot_ledger.all_in:
        return False
    after = opponent_responses.after_hero(order, dealer, {"ME", *in_hand}, "ME")
    return bool(after) and raiser in after


def _earlier_bet_delivered(delivered_board, board, street_actions):
    """True when our last delivered bet was on an earlier street of this board and stood: that
    street ended on our bet, not on a call of a raise over it (review 2026-11-16)."""
    return bool(
        delivered_board
        and len(delivered_board) < len(board)
        and tuple(board[: len(delivered_board)]) == tuple(delivered_board)
        and street_actions.get(len(delivered_board)) in ("raise", "allin")
    )


def _restore_unattempted_raise(session, board, raised_board, street_action):
    """A failed pre-input freshness check must not consume a street attempt."""
    session.hand.raised_board = raised_board
    if street_action is None:
        session.hand.street_actions.pop(len(board), None)
    else:
        session.hand.street_actions[len(board)] = street_action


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
    displayed = observations.read_frame_table(s)
    info = displayed
    screen = table.screen_kind(info)
    # A covered felt sample on a verified table (bet panel, emoji menu, profile card, showdown
    # chips): seats and card backs misread. The hand's journal marks the skip before any early
    # return (stray-window and panel cleanup included); only those cleanups, hand boundaries,
    # history (which skips the frame) and face-up cards (no felt in them) read this frame; no
    # depth cache, hand-start measure, note or game input (reviews 2026-11-22).
    covered = screen == "table" and observations.felt_covered(s)
    if covered:
        mark_covered(session)
    settling = _input_settling(session)
    if not settling and player_notes.close_stray(
        session, args, s, info.get("items", [])
    ):
        return True
    if screen != "table":
        # read_frame_table encoded this exact frame to SHOT_PNG before any other capture.
        report_screen_loss(session, screen)
        if session.screen_kind != screen:
            events.emit_history(
                session, "gap", reason="screen_not_table", certainty="unknown"
            )
            logger.safe_log(
                f"screen={screen}: no verified poker table; waiting without input"
            )
        if screen == "other" and session.screen_kind != "other":
            # Entering a lobby ends the table context, including an unmeasured buy-in.
            tracking.finish_results(session, "table_left")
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
    session.screen_lost_at = None
    session.screen_lost_report_at = None
    session.screen_kind = screen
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
        table.dealer_seat(s, table.table_layout(s))
        if len(hole) == 2 and not board
        else None
    )
    tracking.track_hand(
        session,
        hole,
        board,
        dealer,
        observation=s,
        occupied=tracking.occupied_reader(s),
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
    if not covered:
        tracking.observe_depth(session, s)
    observations.observe_shown(session, s, templates, board)
    if not covered:
        pre_step(session, s, args, templates, hole=hole, board=board, info=info)
    if _input_blocked(session, info, board):
        return False
    if cooldown:
        return False
    if not covered and player_notes.maybe_start(session, args, s, hole, board, info):
        return True
    if table.button_state(info) != "active":
        return False
    if not hole:
        return False  # no cards of ours on screen: folding animation or between hands, not a decision
    if covered:
        # History skipped the frame, its money is the last clean frame's. No input until a clean
        # frame (agreed with the user 2026-11-22).
        felt_wait(session)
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
        and strategy.valid_cards(hole, board)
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
        return False  # the button chip is still moving to this hand's dealer
    pos, n_players, size = fixed
    info = observations.decision_table(session, s, info)
    bb = info["bb"] or args.bb
    seats, seat_info, in_hand, eff = tracking.table_context(session, s, info["items"])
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
        if not tracking.check_balance(
            session,
            observations.balance_info(s, seat_info),
            bb=bb,
            pos=pos,
            observation=s,
            board=board,
        ):
            reason = "balance_confirmation"
            if session.start_wait_reason != reason:
                session.start_wait_reason = reason
                events.emit_history(session, "decision_wait", reason=reason)
                logger.safe_log(f"waiting: {reason}; no game input")
            return False
    session.start_wait_reason = None
    opp = len(in_hand)
    if not board and not session.hand.observed:
        if not args.dry_run:
            tracking.observe_opponents(session, s, seats, seat_info, in_hand, bb)
        # A single initial read cannot be accepted after our input.
        tracking.commit_start(session)
        session.hand.observed = True
    elif session.hand.start_pending and not strategy.valid_cards(hole, board):
        # An unsure check/fold also closes the window for measuring the initial stack.
        tracking.commit_start(session)
    current_history = (
        history_hand is not None
        and history_hand.previous is not None
        and history_hand.previous.get("time") == getattr(s, "_history_time", None)
        and history_hand.previous.get("board") == board
        and getattr(history_hand, "pending_pot_snapshot", None) is None
    )
    ctx = {
        "eff": eff,
        "eff_low": session.hand.depth_low,
        "limped_preflop": session.hand.preflop_limp,
        "small_pair_limp": session.hand.small_pair_limp,
        "villain": tracking.villain_kind(session, board, seat_info, in_hand),
        "raised_this_street": bool(board) and session.hand.raised_board == tuple(board),
        "checked_this_street": session.hand.street_actions.get(len(board)) == "check",
        "bet_delivered_this_street": bool(board)
        and session.hand.bet_delivered_board == tuple(board),
        "history_events": history_hand.events if history_hand is not None else (),
        "history_profile_ids": (
            history_hand.profile_ids if history_hand is not None else None
        ),
        "four_bet_current": current_history,
        "prev_street_action": session.hand.street_actions.get(
            {4: 3, 5: 4}.get(len(board))
        ),
        "pusher": tracking.villain_pusher(session, board, seat_info, in_hand),
        "villain_raised_preflop": history_hand is not None
        and history_events.preflop_raiser_in_hand(history_hand.events, in_hand),
        "flop_bet_delivered": bool(board)
        and session.hand.bet_delivered_board == tuple(board[:3]),
        # Our turn bet left the panel and the turn ended on it (strategy.spr_commit_allin river).
        "turn_bet_delivered": len(board) == 5
        and _earlier_bet_delivered(
            session.hand.bet_delivered_board, board, session.hand.street_actions
        )
        and session.hand.bet_delivered_board == tuple(board[:4]),
        # One of our bets on an earlier postflop street was delivered (strategy.river_bluff).
        "earlier_bet_delivered": _earlier_bet_delivered(
            session.hand.bet_delivered_board, board, session.hand.street_actions
        ),
        "hero_stack_low": tracking.hero_stack_low(seat_info),
        # Preflop with an open/isolation possible: the table read sizes it (table_raise_size).
        "table_read": _table_read(session, board, info, seat_info, in_hand),
    }
    villain_info = tracking.villain_diagnostics(
        session, board, seat_info, in_hand, ctx["villain"]
    )
    # Why the villain is unknown: only a confirmed unclassified player gets the 27.11 air c-bet.
    ctx["villain_reason"] = villain_info.get("reason")
    # A station that raises preflop like a maniac gets no 27.11 air c-bet.
    ctx["villain_aggressive_preflop"] = players.aggressive_preflop(
        session.players, villain_info.get("profile_id")
    )
    call = tracking.call_increment(info["call"], seat_info.get("ME"))
    label = (
        (info["call"], info.get("call_step", 1))
        if info.get("call_known", True)
        else None
    )
    if len(board) == 3 and label is not None:
        interval = call_bounds.interval(info, "call")
        # Carry the label's rounding error into the increment, which already deducts our bet.
        ctx["call_upper"] = call + interval[1] - label[0] if interval else None
    pot_label = (
        (info["pot"], info.get("pot_step", 1))
        if strategy.valid_amount(info.get("pot"), positive=True)
        else None
    )
    ctx.update(
        tracking.allin_call_context(
            session, s, call, bb, shown=label, pot=pot_label, preflop=not board
        )
    )
    # villain_allin needs every bet read; a badge or ledger hint alone still blocks the unproven
    # cheap re-raise call (review 2026-11-18: an unread all-in bet is not counted in live_behind).
    ctx["all_in_signal"] = _all_in_signal(history_hand, seat_info, in_hand)
    ctx["shown_call"] = info["call"]
    ctx["hero_open_to"] = session.hand.open_to
    ctx["called_this_street"] = tracking.called_this_street(
        session.hand.called_to, board, call, info["call"]
    )
    money_note = f" shown_call={info['call']}" if call != info["call"] else ""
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
            n: players.kind(session.players, session.history.hand.profile_ids.get(n))
            for n in (
                hand_analysis.showdown_opponents(session.history.hand)
                or money["obligations"]
            )
        }
        equity_result = timings.call(
            session,
            "analysis",
            hand_analysis.context,
            session.history.hand,
            hole,
            board,
            call,
            profiles,
            [n for n, _, _ in seats],
            displayed=displayed,
            observed_at=getattr(s, "__dict__", {}).get("_history_time"),
        )
        if equity_result is not None:
            ctx["equity"] = equity_result
            events.emit_history(session, "equity_context", **equity_result)
            if equity_result.get("range_version"):
                reasons = (equity_result.get("range_selection") or {}).get(
                    "reasons", []
                )
                money_note += f" model={equity_result['range_version']} model_reason={','.join(reasons)}"
            if equity_result["known"] and equity_result.get("scope") == "bounded_call":
                money_note += (
                    f" equity={equity_result['equity']:.1%} price<={equity_result['pot_odds']:.1%}"
                    f" EV>={equity_result['call_ev']:.1f} n={equity_result['samples']} [closing,bounds]"
                )
            elif equity_result["known"] and equity_result.get("scope") == "showdown":
                money_note += (
                    f" equity={equity_result['equity']:.1%} n={equity_result['samples']}"
                    f" [showdown; EV=unknown:{','.join(equity_result['money_reasons'])}]"
                )
            elif equity_result["known"]:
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
    # Every opponent shoved his last chips (strategy.allin_raise_pair_call, _closes_betting).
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
    # Every in-hand opponent's own kind: multiway the villain is only the bet leader (review 2026-11-26).
    ctx["raise_allin_kinds"] = (
        tracking.seat_kinds(session, seat_info, in_hand) if board and call > 0 else None
    )
    bet_policy = None
    bet_evidence = None
    policy_max_amount = None
    capped_pair_bet = False
    turn_policy = None
    varied_policy = None
    value_policy = None
    bluff_policy = None
    float_policy = None
    policy_dealer = None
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
            # The agreed one-pair SPR <= 1 shove is not replaced by the c-bet window (18.11 review).
            or strategy.SPR_COMMIT in why
        )
        if board and call == 0 and not float_guard:
            bet_evidence = timings.call(
                session,
                "policies",
                cbet_context.build,
                session.history.hand if history_available else None,
                hole,
                board,
                call,
                observed_at=getattr(s, "__dict__", {}).get("_history_time"),
                dealer=policy_dealer,
                aggressor=session.hand.aggressor,
                villain=ctx["villain"],
                attempted=ctx["raised_this_street"],
                call_known=info.get("call_known", True),
            )
            bet_policy = timings.call(
                session, "policies", cbet_policy.evaluate, bet_evidence
            )
            if not bet_policy["handled"]:
                # Current geometry can forbid legacy fallback, never grant a bet
                # without the accepted history frame and its independent proofs.
                order = [n for n, _, _ in seats]
                after_hero = opponent_responses.after_hero(
                    order, policy_dealer, {"ME", *in_hand}, "ME"
                )
                scope = dict(
                    bet_evidence,
                    opponents=list(in_hand),
                    # Unknown position may only select a refusal, never permit
                    # fallback to an unrestricted bet in a potential new window.
                    last_to_act=after_hero is None or after_hero == [],
                    participation_known=False,
                    scope_only=True,
                )
                refusal = timings.call(session, "policies", cbet_policy.evaluate, scope)
                if refusal["handled"]:
                    bet_evidence, bet_policy = scope, refusal
            if bet_policy["handled"]:
                action = bet_policy["action"]
                raise_to = bet_policy["amount"] if action == "raise" else 0
                policy_max_amount = (
                    bet_policy["max_amount"] if action == "raise" else None
                )
                why = f"{bet_policy['version']} {','.join(bet_policy['reasons'])}"
                if action == "raise" and len(board) == 3 and session.hand.aggressor:
                    # Existing opponent statistics recognize flop c-bets by this marker.
                    why += " c-bet"
        depth_unknown = strategy.depth_unknown(
            ctx["eff"], ctx["eff_low"], bb, ctx["hero_stack_low"]
        )
        if action == "raise" and (
            strategy.BLUFF_CBET in why
            or strategy.TURN_BARREL in why
            or strategy.TURN_PROBE in why
            or strategy.RIVER_BLUFF in why
            or strategy.SEMI_BLUFF_CHECK_RAISE in why
            or (depth_unknown and strategy.SEMI_BLUFF in why)
        ):
            # A preset may round up by half: the bluff's stack limit must bind the executor as well.
            policy_max_amount = strategy.bluff_limit(
                ctx["eff"], ctx["eff_low"], bb, ctx["hero_stack_low"]
            )
        if (
            history_hand is not None
            and not getattr(session.history, "disabled", True)
            and not (bet_policy and bet_policy["handled"])
            and not float_guard
        ):
            ledger = history_hand.pot_ledger
            turn_policy = timings.call(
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
                    or getattr(
                        getattr(ledger, "all_in_status", None), "seen_hint", False
                    )
                ),
                history_hand.events,
                {
                    seat: record.get("stack")
                    for seat, record in (history_hand.previous or {})
                    .get("seats", {})
                    .items()
                },
            )
            if turn_policy is not None:
                turn_policy.update(rule_action=action, rule_to=raise_to)
                action, raise_to = "check", 0
                why = (
                    f"{turn_policy['version']} check hs{turn_policy['hs']:.1%} "
                    f"was[{why}]"
                )
        if (
            board
            and call == 0
            and not float_guard
            and getattr(args, "varied_lines", False)
        ):
            varied_base = dict(bet_evidence)
            if varied_base.get("opponents") != list(in_hand):
                varied_base["participation_known"] = False
            snapshot = history_hand.previous if history_hand is not None else None
            if (
                snapshot
                and snapshot.get("time") == getattr(s, "_history_time", None)
                and snapshot.get("board") == board
                and history_hand.hole == hole
            ):
                varied_base.update(
                    snapshot_time=snapshot["time"],
                    opponents=list(in_hand),
                    trap_possible_all_in=_all_in_signal(
                        history_hand, seat_info, in_hand
                    ),
                    trap_money_conflicts=sorted(
                        cbet_context.MONEY_CONFLICTS
                        & set(history_hand.pot_ledger.context(call).get("reasons", []))
                    ),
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
                # Known postflop actions of the profile (varied_lines.aggressive_postflop).
                villain_postflop=villain_info.get("postflop_observed"),
                stab_identity_confirmed=bool(villain_info.get("profile_id")),
                free_action_known=not call_unread,
                pot_low=info["pot"],
                eff=eff,
                eff_low=session.hand.depth_low,
                hero_stack_low=ctx["hero_stack_low"],
                bb=bb,
                prev_street_action=ctx["prev_street_action"],
                checked_this_street=session.hand.street_actions.get(len(board))
                == "check",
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
        # A money-proof refusal sizes a value bet instead of cancelling it (agreed 2026-11-10).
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
                    if strategy.valid_amount(eff, positive=True)
                    else strategy.limit_depth(
                        None, session.hand.depth_low, bb, ctx["hero_stack_low"]
                    ),
                ),
                bb=bb,
                attempted=ctx["raised_this_street"],
                checked=session.hand.street_actions.get(len(board)) == "check",
                all_in=_all_in_signal(history_hand, seat_info, in_hand),
            )
            if value_policy["action"] == "raise":
                action, raise_to = "raise", value_policy["amount"]
                policy_max_amount = value_policy["max_amount"]
                why = f"{value_policy['version']} {rule[1]} was[{why}]"
        # A refused c-bet window restores the strategy's bounded bluff c-bet (agreed 2026-11-15).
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
                all_in=_all_in_signal(history_hand, seat_info, in_hand),
                limit=strategy.bluff_limit(
                    ctx["eff"], ctx["eff_low"], bb, ctx["hero_stack_low"]
                ),
                bb=bb,
                conflict_cap=strategy.unknown_depth_cap(bb, ctx["hero_stack_low"]),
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
            line = regular_lines.select_line(current, hole, board)
            if line and (line != "river_bluff" or ctx["turn_bet_delivered"]):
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
                if adjusted:
                    action, why = adjusted, regular_lines.applied_why(line, why)
                    raise_to, policy_max_amount = 0, cap
                    if cap is not None:
                        # Room under the cap for the preset or slider to round up.
                        raise_to = max(bb, int(cap * strategy.UNKNOWN_DEPTH_HEADROOM))
                        capped_pair_bet = True
    short_check = strategy.sub_bb_check(action, call, eff, bb) if board else None
    if short_check is not None:
        action, why, raise_to = short_check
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
        and strategy.own_one_pair(hole, board)
    ):
        cap = strategy.own_pair_bet_cap(
            eff, session.hand.depth_low, bb, ctx["hero_stack_low"]
        )
        if cap is not None:
            policy_max_amount = (
                cap if policy_max_amount is None else min(policy_max_amount, cap)
            )
            # Policies can also choose a size; the final target and preset uncertainty must fit.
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
                # Leave room for the panel scale's uncertainty under the hard cap.
                raise_to = min(raise_to, size_cap * 95 // 100)
                why += " one-pair pot-size cap"
    timings.decision(session, action, hole, board)
    # do_raise performs the same turn/cards check plus active-bar/label checks on
    # its own newer frame immediately before input. Do not capture twice for it.
    raise_checks_freshness = (
        bool(board)
        and not args.dry_run
        and equity_result is not None
        and action in ("raise", "allin")
        and strategy.valid_amount(raise_to, positive=True)
    )
    # A one-tap Check/Call waits, then its fresh frame replaces the post-equity check (review
    # 2026-11-18): one capture, and a stale pause leaves no policy events behind.
    _, planned = actions.button_for(action, info)
    # The unsure safe check needs no pause and cannot pass its card check (review 2026-11-18).
    pause = (
        not args.dry_run
        and session.pause_rng is not None
        and why != "unsure"
        and planned in THINK_PAUSE_ACTIONS
        and not (action in ("raise", "allin") and raise_to)
    )
    paused = think_pause(session, templates, hole, board, info) if pause else True
    if paused is COVERED:
        felt_wait(session)
        return False
    if not paused:
        events.emit_history(session, "gap", reason="decision_stale_after_pause")
        logger.log(
            "pause: turn/cards/button changed before input; waiting for a fresh decision"
        )
        return False
    current = (
        timings.call(
            session,
            "freshness_total",
            decision_still_current,
            session,
            templates,
            hole,
            board,
        )
        if not pause
        and not args.dry_run
        and equity_result is not None
        and not raise_checks_freshness
        else True
    )
    if current is COVERED:
        felt_wait(session)
        return False
    if not current:
        events.emit_history(session, "gap", reason="decision_stale_after_equity")
        logger.log(
            "equity: turn/cards changed before input; waiting for a fresh decision"
        )
        return False
    # Shadow mode: what the range model would do against this bet, logged only (agreed 2026-10-26).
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
        events.emit_history(session, "range_shadow", rule_action=action, **shadow)
    range_request = range_diagnostics.prepare(
        session, hole, board, profiles, [n for n, _, _ in seats]
    )
    if bet_policy is not None:
        events.emit_history(session, "bet_policy", **bet_policy, evidence=bet_evidence)
    if turn_policy is not None:
        events.emit_history(session, "turn_value_policy", **turn_policy)
    if varied_policy is not None:
        events.emit_history(
            session, "varied_policy", **varied_policy, evidence=varied_evidence
        )
    if value_policy is not None:
        events.emit_history(session, "value_fallback", **value_policy)
    if bluff_policy is not None:
        events.emit_history(session, "bluff_fallback", **bluff_policy)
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
        dealer=policy_dealer,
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
        reraise_gate=(
            strategy.cheap_reraise_diagnosis(
                hole, call, info["pot"], bb, dict(ctx, aggressor=True, opponents=opp)
            )
            if not board and action == "fold" and session.hand.aggressor and call > 0
            else None
        ),
    )
    # Every raise intent goes through the same fresh-frame label and money guard.
    aggressive = bool(action in ("raise", "allin") and raise_to)
    target = "ALL-IN" if action == "allin" else f"raise to ~{raise_to}"
    if aggressive and not args.dry_run:
        final = target
    wanted = f" wanted {target}" if aggressive and args.dry_run else ""
    logger.log(
        f"hole={hole} board={board} pos={pos}/{n_players}of{size} opp={opp} aggr={session.hand.aggressor} eff={eff} eff_low={session.hand.depth_low} vs={ctx['villain']} vs_reason={villain_info['reason']} pot={info['pot']} call={call} bb={bb}{money_note} -> {final} ({why}){wanted}"
        + (" [dry-run]" if args.dry_run else "")
    )
    raised_board_before = session.hand.raised_board
    street_action_before = session.hand.street_actions.get(len(board))
    if aggressive and board:
        # Marked on the attempt, even if cancelled: facing a re-raise afterwards we only call, never re-raise.
        session.hand.raised_board = tuple(board)
    session.hand.street_actions[len(board)] = action if aggressive else final
    if board and final == "call":
        session.hand.called_to = (tuple(board), info["call"])
    if float_applied and float_policy["line"] == "entry" and final == "call":
        # Consume the opportunity on attempt, including a rejected/uncertain input and dry-run.
        session.hand.flop_float = {
            key: float_policy[key]
            for key in ("hole", "board", "opponent", "pattern", "call")
        }
    if not board and final == "call":
        session.hand.aggressor = False  # we called someone's (re)raise: they are the last preflop aggressor now
    delivered = False
    if args.dry_run:
        delivered = aggressive
        if aggressive and capped_pair_bet:
            session.hand.capped_pair_bet_board = tuple(board)
        if aggressive and not board:
            session.hand.aggressor = (
                True  # so c-bet logic can be checked in dry-run too
            )
    elif aggressive:
        if not board:
            session.hand.raise_aggressor_before = session.hand.aggressor
        try:
            result = timings.call(
                session,
                "raise_total",
                actions.do_raise,
                session,
                raise_to,
                allin=action == "allin",
                expected_cards=(tuple(hole), tuple(board)),
                templates=templates,
                # Only a push sized from the remembered eff_low may press "Max" above it.
                lower_bound_push=action == "allin"
                and not strategy.valid_amount(eff, positive=True)
                and raise_to == session.hand.depth_low,
                **(
                    {"max_amount": policy_max_amount}
                    if policy_max_amount is not None
                    else {}
                ),
                minimum_amount=raise_minimum(
                    action, raise_to, bb, why, capped_pair_bet
                ),
                **(
                    {"preset_only": True}
                    if varied_policy is not None
                    and "below_minimum_value_allin" in varied_policy["reasons"]
                    else {}
                ),
            )
        except OSError:
            # do_raise converts post-input OSError to InputUncertain. Pre-input
            # capture/diagnostic or process-start failures retain the old state.
            if raise_checks_freshness:
                _restore_unattempted_raise(
                    session, board, raised_board_before, street_action_before
                )
            raise
        except actions.InputTimedOut as exc:
            recover_input_timeout(session, exc, board)
            result = _timed_out_raise_result(exc.action)
        logger.safe_log(f"  {result}")
        if result == actions.FELT_COVERED:
            # Nothing was pressed: the street stays unattempted, no cooldown, the next clean
            # frame decides again (review 2026-11-22).
            _restore_unattempted_raise(
                session, board, raised_board_before, street_action_before
            )
            felt_wait(session)
            return False
        if raise_checks_freshness and result.startswith(
            "raise state changed; waiting;"
        ):
            # The delegated check stopped before any input: retain the old
            # post-equity refusal semantics, not an attempted street bet.
            _restore_unattempted_raise(
                session, board, raised_board_before, street_action_before
            )
            events.emit_history(session, "gap", reason="decision_stale_after_equity")
            return False
        if capped_pair_bet and not result.startswith(
            ("raise state changed;", "invalid raise target;")
        ):
            session.hand.capped_pair_bet_board = tuple(board)
        for redirected in ("call", "check", "fold"):
            if result == f"raise unavailable -> {redirected}":
                session.hand.street_actions[len(board)] = redirected
                if redirected == "call" and not board:
                    session.hand.aggressor = False
        if not board and result.startswith("raised"):
            session.hand.aggressor = True
            session.hand.open_to = (
                raise_to
                if call <= (bb or 0) and strategy.sized_open(why, raise_to, bb)
                else None
            )
        # Only these results follow the amount's own input; every other result, "raise state changed"
        # included, stops before the amount is pressed.
        delivered = result.startswith(("raised via", "raise input unconfirmed"))
        # Cancellation or an uncertain input requires a fresh decision, never the old fallback button.
    else:
        try:
            result = actions.tap(session, button, action=fallback)
        except actions.InputTimedOut as exc:
            recover_input_timeout(session, exc, board)
            # Undelivered, the turn timer ends our turn; delivered, the state must already hold.
            result = SimpleNamespace(returncode=0)
        if (
            getattr(result, "returncode", None) == 0
            and not board
            and final == "call"
            and action == "call"
            and why.endswith(strategy.LIMP_CALL_REASONS)
        ):
            session.hand.preflop_limp = True
            session.hand.small_pair_limp = (
                hand_codes.hand_code(*hole) in strategy.EXCLUDED_SMALL_PAIRS
            )
    if delivered and board:
        session.hand.bet_delivered_board = tuple(board)
    if session.history is not None:
        session.action_ready_at = (
            time.monotonic() + 2.5
        )  # keep observing, with no game inputs during the old pause
    else:
        time.sleep(2.5)
    range_diagnostics.record(session, range_request)
    return True
