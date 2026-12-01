"""Confirm the current turn and deliver one decision through the input guards."""

import time
from types import SimpleNamespace

from pokerbot.adapters import logging as logger
from pokerbot.adapters.vision import cards, table
from pokerbot.engine import actions, events, input_recovery, observations, timings
from pokerbot.poker import hand_codes, strategy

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


# Panels cancelled because no amount fits the target: reopening them on the same street repeats it.
SIZE_CANCELS = ("panel no safe preset; cancelled", "panel below minimum; cancelled")


def raise_minimum(action, raise_to, bb, why, capped_pair_bet):
    """The smallest amount the executor may send: 90% of the target for protected raises (a capped
    one-pair bet, a strong value raise to the pot floor, the 27.11 air c-bet, the 02.12 scare-turn
    bluff), else one big blind."""
    protected = capped_pair_bet or any(
        marker in why
        for marker in (
            strategy.STRONG_VALUE_RAISE_FLOOR,
            strategy.AIR_CBET_FLOOR,
            strategy.MULTIWAY_DRAW,
            strategy.TURN_SCARE_BLUFF,
        )
    )
    if action == "raise" and protected:
        return max(bb or 0, raise_to * actions.VALUE_RAISE_MIN_PERCENT // 100)
    return bb


def _timed_out_raise_result(action):
    """The existing do_raise result a timed-out input inside it amounts to."""
    if action in ("raise", "allin"):
        return "raise input unconfirmed; amount input timed out"
    if action in ("call", "check", "fold"):
        return f"raise unavailable -> {action}"
    # The panel opening or its cancel: no amount was sent.
    return f"{action} input timed out; waiting"


def _restore_unattempted_raise(session, board, raised_board, street_action):
    """A failed pre-input freshness check must not consume a street attempt."""
    session.hand.raised_board = raised_board
    if street_action is None:
        session.hand.street_actions.pop(len(board), None)
    else:
        session.hand.street_actions[len(board)] = street_action


def check_freshness(
    session, args, templates, hole, board, info, decision, equity_result
):
    """Return whether input may continue and whether the raise will check its own frame."""
    action, why, raise_to = decision.action, decision.why, decision.amount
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
        if aggressive and decision.capped_pair_bet:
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
                    {"max_amount": decision.max_amount}
                    if decision.max_amount is not None
                    else {}
                ),
                minimum_amount=raise_minimum(
                    action, raise_to, bb, why, decision.capped_pair_bet
                ),
                **({"preset_only": True} if decision.preset_only else {}),
                **(
                    {"block_bet_pot_bounds": decision.block_bet_pot_bounds}
                    if decision.block_bet_pot_bounds is not None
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
            input_recovery.recover_input_timeout(session, exc, board)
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
        if result in SIZE_CANCELS:
            # The same panel would be cancelled again: the street's raise is used up.
            session.hand.size_cancel_board = tuple(board)
        # Only these results follow the amount's own input; every other result, "raise state changed"
        # included, stops before the amount is pressed.
        delivered = result.startswith(("raised via", "raise input unconfirmed"))
        # Cancellation or an uncertain input requires a fresh decision, never the old fallback button.
    else:
        try:
            result = actions.tap(session, button, action=final)
        except actions.InputTimedOut as exc:
            input_recovery.recover_input_timeout(session, exc, board)
            # Undelivered, the turn timer ends our turn; delivered, the state must already hold.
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
                hand_codes.hand_code(*hole) in strategy.EXCLUDED_SMALL_PAIRS
            )
        elif preflop_call and why.endswith(strategy.BB_SET_MINE):
            # A paid BB set-mine is no limp, but it takes the same no-set guard postflop (2026-12-02).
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
    if session.history is not None:
        session.action_ready_at = (
            time.monotonic() + 2.5
        )  # keep observing, with no game inputs during the old pause
    else:
        time.sleep(2.5)
    return True
