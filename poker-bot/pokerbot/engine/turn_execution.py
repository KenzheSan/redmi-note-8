"""Confirm the current turn and deliver one decision through the input guards."""

import time
from types import SimpleNamespace

from pokerbot.adapters import logging as logger
from pokerbot.adapters.vision import cards, table
from pokerbot.engine import actions, events, input_recovery, observations, timings
from pokerbot.poker import facing_bet, hand_codes, hand_eval, limits, preflop, strategy

THINK_PAUSE_MIN = 0.0
THINK_PAUSE_MAX = 1.0
THINK_PAUSE_ACTIONS = ("check", "call")
SENT_BOUNDS_SKIPPED = ("open_raise_panel", "cancel_raise_panel")


def think_pause_seconds(rng) -> float:
    return rng.uniform(THINK_PAUSE_MIN, THINK_PAUSE_MAX)


def limped_preflop_tap(board, action, planned, why, shown, bb) -> bool:
    """A preflop tap in an unraised pot skips the random wait, not the fresh frame (user 2026-12-11).

    A free preflop check exists only for the big blind after limps; a call counts only when the
    strategy named it a limp call (strategy.LIMP_CALL_REASONS) and the Call label, which shows the
    whole bet to match, is at most one big blind. The debt alone proves nothing: the small blind
    owes one big blind against a short all-in of 1.5 BB as well, and a rounded own blind (1K read
    at its lowest chips) overstates the debt at a big blind of 2000. Only the wait depends on it,
    so the label's own value is enough. Calls of a raise and every postflop check or call keep the
    wait. The fresh frame stays: a turn that ended meanwhile leaves a pre-action Check on the
    middle button, which turns into Call (K8s BB 2026-10-22, reviews 2026-12-11)."""
    if board:
        return False
    if planned == "check":
        return True
    reason = why or ""
    return (
        planned == "call"
        and action == "call"
        and reason.endswith(strategy.LIMP_CALL_REASONS)
        and limits.valid_amount(shown, positive=True)
        and limits.valid_amount(bb, positive=True)
        and shown <= bb
    )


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


def think_pause(session, templates, hole, board, info, *, wait=True):
    """Wait a random time unless wait is false, then confirm on a fresh frame our turn, cards and
    the same middle button: a turn that timed out and came back after a bet shows the same cards
    but turns Check into Call or raises the price (review 2026-11-18). The panel must be active on
    that frame even with the ring seen: a pre-action Check has the same label (review
    2026-12-11). COVERED: the fresh frame is covered."""
    if wait:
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
    buttons = observations.read_frame_buttons(fresh)
    return table.button_state(buttons) == "active" and table.mid_button_text(
        buttons
    ) == table.mid_button_text(info)


def _fresh_decision_frame(session, templates, hole, board):
    """A new frame with our turn and the same proven cards, None, or COVERED."""
    fresh = timings.capture(session)
    ring = table.our_turn(fresh)
    info = None if ring else observations.read_frame_buttons(fresh)
    if not ring and table.screen_kind(info) != "table":
        return None
    if observations.felt_covered(fresh):
        return COVERED
    if not ring and table.button_state(info) != "active":
        return None
    new_hole, new_board, unknown = timings.call(
        session, "cards", cards.read_cards, fresh, templates
    )
    if (
        not unknown
        and hand_eval.valid_cards(new_hole, new_board)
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


SIZE_CANCELS = ("panel no safe preset; cancelled", "panel below minimum; cancelled")


def raise_minimum(action, raise_to, bb, why, capped_pair_bet):
    """The smallest amount the executor may send: 90% of the target for protected raises (a capped
    one-pair bet, a strong value raise to the pot floor, the 27.11 air c-bet, the 02.12 scare-turn
    bluff), else one big blind."""
    protected = capped_pair_bet or any(
        marker in why
        for marker in (
            facing_bet.STRONG_VALUE_RAISE_FLOOR,
            strategy.AIR_CBET_FLOOR,
            strategy.MULTIWAY_DRAW,
            strategy.TURN_SCARE_BLUFF,
        )
    )
    if action == "raise" and protected:
        return max(bb or 0, raise_to * actions.VALUE_RAISE_MIN_PERCENT // 100)
    return bb


def _sent_bounds(session, sent):
    """(low, high) chips of our last sent raise in this hand's journal, else the sent target; None
    when the panel fell back to the planned size after the decision (raise_size_fallback)."""
    history = session.history
    hand = (
        history.hand
        if history is not None and history.key == session.hand.history_id
        else None
    )
    bounds = None
    for event in reversed(hand.events if hand is not None else ()):
        kind, action = event.get("type"), event.get("action") or ""
        if kind == "decision":
            break
        if kind == "raise_size_fallback":
            return None
        if kind != "input_sent" or action in SENT_BOUNDS_SKIPPED:
            continue
        if bounds is not None or action.startswith("note_"):
            continue
        low = event.get("min_actual_to") or event.get("actual_to")
        high = event.get("max_actual_to") or event.get("actual_to")
        valid = action == "raise" and all(
            limits.valid_amount(v, positive=True) for v in (low, high)
        )
        bounds = (low, high) if valid else (sent, sent)
    return bounds or (sent, sent)


def _timed_out_raise_result(action):
    """The existing do_raise result a timed-out input inside it amounts to."""
    if action in ("raise", "allin"):
        return "raise input unconfirmed; amount input timed out"
    if action in ("call", "check", "fold"):
        return f"raise unavailable -> {action}"
    return f"{action} input timed out; waiting"


def _remember_call(session, board, info):
    """The Call label we paid: only a higher one later proves a raise after our call."""
    paid = info["call"], info.get("call_step", 1)
    if board:
        session.hand.called_to = (tuple(board), *paid)
    else:
        session.hand.called_preflop_to = paid


def _restore_unattempted_raise(session, board, raised_board, street_action):
    """A failed pre-input freshness check must not consume a street attempt."""
    session.hand.raised_board = raised_board
    if street_action is None:
        session.hand.street_actions.pop(len(board), None)
    else:
        session.hand.street_actions[len(board)] = street_action


def check_freshness(
    session, args, templates, hole, board, info, decision, equity_result, *, bb
):
    """Return whether input may continue and whether the raise will check its own frame."""
    action, why, raise_to = decision.action, decision.why, decision.amount
    raise_checks_freshness = (
        bool(board)
        and not args.dry_run
        and equity_result is not None
        and action in ("raise", "allin")
        and limits.valid_amount(raise_to, positive=True)
    )
    _, planned = actions.button_for(action, info)
    pause = (
        not args.dry_run
        and session.pause_rng is not None
        and why != "unsure"
        and planned in THINK_PAUSE_ACTIONS
        and not (action in ("raise", "allin") and raise_to)
    )
    wait = not limped_preflop_tap(board, action, planned, why, info.get("call"), bb)
    paused = (
        think_pause(session, templates, hole, board, info, wait=wait) if pause else True
    )
    if paused is COVERED:
        felt_wait(session)
        return False, raise_checks_freshness
    if not paused:
        events.emit_history(session, "gap", reason="decision_stale_after_pause")
        logger.log(
            "pause: turn/cards/button changed before input; waiting for a fresh decision"
        )
        return False, raise_checks_freshness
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
        return False, raise_checks_freshness
    if not current:
        events.emit_history(session, "gap", reason="decision_stale_after_equity")
        logger.log(
            "equity: turn/cards changed before input; waiting for a fresh decision"
        )
        return False, raise_checks_freshness
    return True, raise_checks_freshness


def execute(
    session,
    args,
    templates,
    hole,
    board,
    info,
    decision,
    *,
    button,
    final,
    call,
    bb,
    eff,
    raise_checks_freshness,
    float_applied,
):
    """Apply one reported decision and update hand state from the attempted input."""
    action, why, raise_to = decision.action, decision.why, decision.amount
    aggressive = decision.aggressive
    float_policy = decision.float_policy
    raised_board_before = session.hand.raised_board
    street_action_before = session.hand.street_actions.get(len(board))
    if aggressive and board:
        session.hand.raised_board = tuple(board)
    session.hand.street_actions[len(board)] = action if aggressive else final
    if final == "call":
        _remember_call(session, board, info)
    if float_applied and float_policy["line"] == "entry" and final == "call":
        session.hand.flop_float = {
            key: float_policy[key]
            for key in ("hole", "board", "opponent", "pattern", "call")
        }
    if not board and final == "call":
        session.hand.aggressor = False
    delivered = False
    if args.dry_run:
        delivered = aggressive
        if aggressive and decision.capped_pair_bet:
            session.hand.capped_pair_bet_board = tuple(board)
        if aggressive and not board:
            session.hand.aggressor = True
            session.hand.reraised_preflop |= preflop.is_reraise(why)
    elif aggressive:
        actions.remember_raise_before(session)
        if not board:
            session.hand.raise_aggressor_before = session.hand.aggressor
            session.hand.raise_called_before = session.hand.called_preflop_to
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
                lower_bound_push=action == "allin"
                and not limits.valid_amount(eff, positive=True)
                and raise_to == session.hand.depth_low
                and facing_bet.COMMITTED_RAISE_ALLIN not in why
                and facing_bet.RIVER_NUTS_RERAISE_ALLIN not in why,
                **(
                    {"max_amount": decision.max_amount}
                    if decision.max_amount is not None
                    else {}
                ),
                minimum_amount=decision.fallback_raise_to
                or decision.base_amount
                or raise_minimum(action, raise_to, bb, why, decision.capped_pair_bet),
                **(
                    {"fallback_to": decision.fallback_raise_to or decision.base_amount}
                    if decision.fallback_raise_to is not None
                    or decision.base_amount is not None
                    else {}
                ),
                **({"preset_only": True} if decision.preset_only else {}),
                **(
                    {"call_fallback": True}
                    if facing_bet.RIVER_NUTS_RERAISE_ALLIN in why
                    else {}
                ),
                **(
                    {"block_bet_pot_bounds": decision.block_bet_pot_bounds}
                    if decision.block_bet_pot_bounds is not None
                    else {}
                ),
            )
        except OSError:
            if raise_checks_freshness:
                _restore_unattempted_raise(
                    session, board, raised_board_before, street_action_before
                )
            raise
        except actions.InputTimedOut as exc:
            input_recovery.recover_input_timeout(session, exc, board)
            result = _timed_out_raise_result(exc.action)
        logger.safe_log(f"  {result}")
        if result == actions.FELT_COVERED:
            _restore_unattempted_raise(
                session, board, raised_board_before, street_action_before
            )
            felt_wait(session)
            return False
        if raise_checks_freshness and result.startswith(
            "raise state changed; waiting;"
        ):
            _restore_unattempted_raise(
                session, board, raised_board_before, street_action_before
            )
            events.emit_history(session, "gap", reason="decision_stale_after_equity")
            return False
        block_bet_checked = (
            decision.block_bet_pot_bounds is not None
            and result == "raise unavailable -> check"
        )
        if block_bet_checked:
            session.hand.raised_board = raised_board_before
        elif decision.capped_pair_bet and not result.startswith(
            ("raise state changed;", "invalid raise target;")
        ):
            session.hand.capped_pair_bet_board = tuple(board)
        if not board and result.startswith(("raised", "raise input unconfirmed")):
            session.hand.called_preflop_to = None
        for redirected in ("call", "check", "fold"):
            if result == f"raise unavailable -> {redirected}":
                session.hand.street_actions[len(board)] = redirected
                if redirected == "call":
                    _remember_call(session, board, info)
                if redirected == "call" and not board:
                    session.hand.aggressor = False
        if not board and result.startswith("raised"):
            planned = decision.base_amount or raise_to
            session.hand.aggressor = True
            session.hand.reraised_preflop |= preflop.is_reraise(why)
            session.hand.open_to = (
                planned
                if call <= (bb or 0) and strategy.sized_open(why, planned, bb)
                else None
            )
            bounds = _sent_bounds(session, raise_to) if decision.base_amount else None
            session.hand.open_varied = (
                (planned, *bounds) if bounds is not None else None
            )
        if result in SIZE_CANCELS:
            session.hand.size_cancel_board = tuple(board)
        delivered = result.startswith(("raised via", "raise input unconfirmed"))
    else:
        try:
            result = actions.tap(session, button, action=final)
        except actions.InputTimedOut as exc:
            input_recovery.recover_input_timeout(session, exc, board)
            result = SimpleNamespace(returncode=0)
        preflop_call = (
            getattr(result, "returncode", None) == 0
            and not board
            and final == "call"
            and action == "call"
        )
        if preflop_call and why.endswith(strategy.LIMP_CALL_REASONS):
            session.hand.preflop_limp = True
            session.hand.small_pair_limp = (
                hand_codes.hand_code(*hole) in preflop.EXCLUDED_SMALL_PAIRS
            )
        elif preflop_call and why.endswith(preflop.BB_SET_MINE):
            session.hand.small_pair_limp = True
    if delivered and board:
        session.hand.bet_delivered_board = tuple(board)
        if len(board) == 3:
            session.hand.flop_air_cbet_board = (
                tuple(board)
                if call == 0 and strategy.BLUFF_CBET + strategy.AIR_CBET_FLOOR in why
                else None
            )
            session.hand.multiway_draw_board = (
                tuple(board) if call == 0 and strategy.MULTIWAY_DRAW in why else None
            )
            session.hand.second_pair_board = (
                tuple(board) if call == 0 and strategy.SECOND_PAIR_BET in why else None
            )
    if session.history is not None:
        session.action_ready_at = time.monotonic() + 2.5
    else:
        time.sleep(2.5)
    return True
