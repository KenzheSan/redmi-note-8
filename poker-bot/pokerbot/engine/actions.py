"""Validate and execute inputs without retrying an uncertain action."""

import math
import re
import subprocess
import time
from typing import NamedTuple, Optional, Sequence, Tuple

from pokerbot.adapters import android, storage
from pokerbot.adapters import logging as logger
from pokerbot.adapters.vision import cards, image, layout, table
from pokerbot.engine import events, observations, raise_watch, timings
from pokerbot.poker import amounts, hand_eval, limits

PRESET_OVERSHOOT = 1.5
ALLIN_DISPLAY_ERROR = 0.01
SLIDER_PRESET_TOLERANCE = 0.05
SLIDER_MAX_ERROR = 0.05
SLIDER_DRIFT = 0.015
SLIDER_TOP_SHARE = 0.9
COVER_MARGIN = 0.03
VALUE_RAISE_MIN_PERCENT = 90
REGULAR_RAISE_MIN_PERCENT = 75
PANEL_SLIDE_WAIT = 0.2
PANEL_SETTLE_RETRIES = 1


class InputUncertain(RuntimeError):
    """An input may already have reached the phone and must never be retried."""


class InputTimedOut(InputUncertain):
    """The adb input command outlived its timeout: the input may still reach the phone late."""

    def __init__(self, message, action=None):
        super().__init__(message)
        self.action = action


def tap_at(
    session, x: int, y: int, action: str, *, timeout=None, **details: object
) -> subprocess.CompletedProcess:
    send = (
        (lambda: android.tap(x, y))
        if timeout is None
        else (lambda: android.tap(x, y, timeout=timeout))
    )
    return _send(session, send, [x, y], action, details)


def type_note(session, text, *, timeout):
    """Use the same uncertain-delivery barrier as game taps for note typing."""
    return _send(
        session,
        lambda: android.type_text(text, timeout=timeout),
        [],
        "note_text",
        {"label": text},
    )


def fill_note(session, text, *, timeout):
    """Keep the combined text and color input behind the uncertain-delivery barrier."""
    return _send(
        session,
        lambda: android.fill_note(text, timeout=timeout),
        list(layout.NOTE_EDITOR_YELLOW),
        "note_fill",
        {"label": text},
    )


def swipe_at(
    session, start, end, ms: int, action: str, **details: object
) -> subprocess.CompletedProcess:
    """A swipe is one input like a tap: the slider sends the bet when the thumb is released."""
    return _send(
        session,
        lambda: android.swipe(*start, *end, ms),
        [*start, *end],
        action,
        details,
    )


def _send(session, send, coordinates, action, details) -> subprocess.CompletedProcess:
    try:
        result = timings.call(session, "input", send)
    except subprocess.TimeoutExpired as exc:
        try:
            events.emit_history(
                session,
                "gap",
                reason="input_unconfirmed",
                action=action,
                certainty="unknown",
                coordinates=coordinates,
                **details,
            )
        finally:
            raise InputTimedOut(
                f"{action} input timed out; delivery unknown", action=action
            ) from exc
    if session.history is not None:
        try:
            if getattr(result, "returncode", None) == 0:
                events.emit_history(
                    session,
                    "input_sent",
                    action=action,
                    coordinates=coordinates,
                    **details,
                )
            else:
                events.emit_history(
                    session,
                    "gap",
                    reason="input_failed",
                    action=action,
                    certainty="unknown",
                    **details,
                )
        except OSError as exc:
            raise InputUncertain(
                f"{action} input sent but history failed; stopping without retry"
            ) from exc
    return result


def tap(session, name, action=None):
    return tap_at(session, *layout.BUTTONS[name], action=action or name, button=name)


RAISE_FLAGS = (
    "reraised_preflop",
    "bet_delivered_board",
    "flop_air_cbet_board",
    "multiway_draw_board",
    "second_pair_board",
)


def remember_raise_before(session):
    """Keep what a raise is about to record: cancel_raise_panel restores it, as the raise was not made."""
    hand = session.hand
    hand.raise_flags_before = {name: getattr(hand, name) for name in RAISE_FLAGS}


def forget_raise_before(session):
    session.hand.raise_aggressor_before = None
    session.hand.raise_flags_before = None


def cancel_raise_panel(
    session, s: image.Screen, reason: str = "command rejected", *, presets=None
) -> str:
    """Only a labelled panel authorizes Cancel; never use fallback coordinates."""
    if presets is None:
        png = timings.call(session, "png", image.png_from, s)
        presets = timings.call(session, "ocr", table.read_panel, png)
    state = table.panel_ready(presets)
    if state != "ready":
        return f"panel {'still moving' if state == 'moving' else 'not confirmed'}; waiting without input"
    cancel = presets["cancel"]
    result = tap_at(session, cancel[1], cancel[2], "cancel_raise")
    if getattr(result, "returncode", None) != 0:
        return "cancel input failed; waiting"
    if session.hand.raise_aggressor_before is not None:
        session.hand.aggressor = session.hand.raise_aggressor_before
        session.hand.called_preflop_to = session.hand.raise_called_before
    for name, value in (session.hand.raise_flags_before or {}).items():
        setattr(session.hand, name, value)
    forget_raise_before(session)
    session.hand.raise_panel_pending = False
    session.panel_status = "cancelled"
    return f"panel {reason}; cancelled"


FELT_COVERED = "felt sample covered; waiting"


def do_raise(
    session,
    raise_to: int,
    allin: bool = False,
    *,
    max_amount: Optional[int] = None,
    expected_cards: Optional[Tuple[Tuple[str, ...], Tuple[str, ...]]] = None,
    templates: Sequence[dict] = (),
    preset_only: bool = False,
    minimum_amount: Optional[int] = None,
    lower_bound_push: bool = False,
    block_bet_pot_bounds: Optional[Tuple[int, int]] = None,
    call_fallback: bool = False,
    fallback_to: Optional[int] = None,
) -> str:
    """Select a proven size; an optional hard cap includes all amount uncertainty.

    lower_bound_push: an All-in whose target is only the remembered eff_low (no read eff); only
    then may "Max" be pressed above the target (agreed 2026-11-18, review: a read eff keeps the
    1% tolerance and the cover raise).
    A block bet needs a fresh free Check and a pot compatible with its accepted proof.
    call_fallback: the decision's own alternative is a Call (river nuts after a raise of our bet,
    agreed 2026-12-05): a redirect never folds; it taps the middle Call, as that Call decision would.
    fallback_to: the previous raise target and floor of the increase. If the confirmed panel cannot
    prove an amount within both limits, select the previous raise on that same panel."""
    if (
        not limits.valid_amount(raise_to, positive=True)
        or (
            minimum_amount is not None
            and not limits.valid_amount(minimum_amount, positive=True)
        )
        or (
            max_amount is not None
            and (
                not limits.valid_amount(max_amount, positive=True)
                or allin
                or raise_to > max_amount
            )
        )
        or (
            fallback_to is not None
            and (
                allin
                or not limits.valid_amount(fallback_to, positive=True)
                or fallback_to != minimum_amount
                or fallback_to >= raise_to
            )
        )
        or expected_cards is None
        or not hand_eval.valid_cards(*expected_cards)
    ):
        return "invalid raise target; cancelled"
    before = timings.capture(session)
    hole, board, unknown = timings.call(
        session, "cards", cards.read_cards, before, templates
    )
    info = None
    turn_current = on_table = table.our_turn(before)
    if not turn_current:
        info = observations.read_frame_table(before, session.table_size)
        on_table = table.screen_kind(info) == "table"
        turn_current = on_table and table.button_state(info) == "active"
    if on_table and observations.felt_covered(before):
        return FELT_COVERED
    state_changed = (
        not turn_current
        or unknown
        or not hand_eval.valid_cards(hole, board)
        or (tuple(hole), tuple(board)) != expected_cards
    )
    if not state_changed:
        info = (
            observations.read_frame_table(before, session.table_size)
            if info is None
            else info
        )
        state_changed = table.button_state(info) != "active" or _panel_covers_controls(
            info
        )
        if block_bet_pot_bounds is not None and not state_changed:
            state_changed = not (
                info.get("call_known") is True
                and type(info.get("call")) is int
                and info["call"] == 0
                and can_check(info)
            )
            if not state_changed:
                label = table.right_button_label(info)
                reason = _block_bet_refusal(
                    info, label, block_bet_pot_bounds, max_amount
                )
                if reason:
                    _diagnose_raise_redirect(
                        session, before, label, raise_to, allin, "check", reason
                    )
                    return _raise_fallback_input(session, "mid", "check")
    if state_changed:
        timings.call(session, "png", image.png_from, before)
        return (
            f"raise state changed; waiting; shot {storage.keep_debug('raise-changed')}"
        )
    if fallback_to is not None:
        stack = _current_stack(before, info)
        fresh_cap = stack[0] // 2 if stack is not None else None
        if (
            fresh_cap is None
            and max_amount is None
            or fresh_cap is not None
            and fresh_cap <= fallback_to
        ):
            _note_raise_fallback(session, raise_to, fallback_to)
            raise_to, minimum_amount, fallback_to = (
                fallback_to,
                info.get("bb") or 0,
                None,
            )
        elif fresh_cap is not None:
            max_amount = fresh_cap if max_amount is None else min(max_amount, fresh_cap)
            raise_to = min(raise_to, max_amount)
    label = table.right_button_label(info)
    minimum = info.get("bb") if minimum_amount is None else minimum_amount
    below_minimum = (
        not allin and limits.valid_amount(minimum, positive=True) and raise_to < minimum
    )
    if label in ("raise", "bet") and _call_covers_stack(session, before, info):
        _diagnose_raise_redirect(
            session, before, label, raise_to, allin, "call", "call_covers_stack"
        )
        return _raise_fallback_input(session, "mid", "call")
    if label not in ("raise", "bet") or below_minimum:
        return redirect_raise(
            session,
            before,
            info,
            label,
            raise_to,
            allin,
            max_amount=max_amount,
            preset_only=preset_only,
            below_minimum=below_minimum,
            call_fallback=call_fallback,
            minimum_amount=fallback_to,
        )
    opened_input = tap(session, "right", action="open_raise_panel")
    if getattr(opened_input, "returncode", None) != 0:
        return "open panel input unconfirmed; waiting"
    try:
        result = _raise_from_open_panel(
            session,
            before,
            label,
            raise_to,
            allin,
            max_amount,
            expected_cards,
            templates,
            preset_only,
            minimum_amount,
            lower_bound_push,
            info=info,
            fallback_to=fallback_to,
        )
        raise_watch.start(session, result, raise_to, expected_cards[1])
        return result
    except OSError as exc:
        raise InputUncertain(
            "raise panel input sent but follow-up failed; stopping without retry"
        ) from exc


def _panel_covers_controls(info) -> bool:
    """Read panel labels in the frame: the same partial-panel test as handle_open_panel."""
    presets = table.panel_from_items(info.get("items", []))
    return "cancel" in presets or len(presets) >= 2


def _settled_panel(session):
    """The open panel's frame, presets and table.panel_ready state, retried while not ready.

    It slides in from the right in ~0.13 s; the fixed 0.5 s wait (never measured) became a short
    wait plus a column check, and one more frame while the panel is unread or still moving."""
    timings.call(session, "panel_wait", time.sleep, PANEL_SLIDE_WAIT)
    for attempt in range(1 + PANEL_SETTLE_RETRIES):
        opened = timings.capture(session)
        raise_watch.panel_opened(session, opened)
        png = timings.call(session, "png", image.png_from, opened)
        presets = timings.call(session, "ocr", table.read_panel, png)
        state = table.panel_ready(presets)
        if state == "ready":
            break
        logger.safe_log(
            f"  panel {state} after attempt {attempt + 1}: {table.panel_positions(presets)}"
        )
    return opened, presets, state


def _raise_from_open_panel(
    session,
    before,
    label,
    raise_to,
    allin,
    max_amount,
    expected_cards,
    templates,
    preset_only,
    minimum_amount,
    lower_bound_push=False,
    info=None,
    fallback_to=None,
):
    """After the opening input, every I/O failure is an uncertain delivered action.

    info: the table read of `before`, the frame that authorized the panel (seats before cover)."""
    logger.safe_log(
        f"  open_raise_panel input sent at {layout.BUTTONS['right']}; "
        f"requested_to={raise_to} allin={allin} max_amount={max_amount}; "
        "panel/action outcome unconfirmed"
    )
    session.hand.raise_panel_pending = True
    opened, presets, state = _settled_panel(session)
    if state != "ready":
        shot = storage.keep_debug("panel-not-opened")
        selected = table.pre_button_selected(opened)
        extra = {"pre_selected": selected} if selected else {}
        try:
            events.emit_history(
                session,
                "panel_ignored",
                reason=(
                    "raise_panel_unsettled"
                    if state == "moving"
                    else "raise_panel_unconfirmed"
                ),
                requested_to=raise_to,
                allin=allin,
                max_amount=max_amount,
                shot=shot,
                opening_input_sent=True,
                outcome="unknown",
                **extra,
            )
        except OSError as exc:
            raise InputUncertain(
                "open_raise_panel input sent but diagnostic history failed; stopping without retry"
            ) from exc
        if selected:
            return (
                f"pre-action {table.PRE_BUTTON_NAMES[selected]} selected after our right tap;"
                f" turn already over (manual action?); no input, clear it on the phone;"
                f" shot {shot}"
            )
        status = "still moving" if state == "moving" else "not confirmed"
        return (
            f"panel {status} (the tap may have acted: a call, an all-in or a pre-action);"
            f" waiting without input; shot {shot}"
        )
    hole, board, unknown = timings.call(
        session, "cards", cards.read_cards, opened, templates
    )
    read_same = (
        not unknown
        and hand_eval.valid_cards(hole, board)
        and (tuple(hole), tuple(board)) == expected_cards
    )
    if not read_same and not (
        tuple(board) == expected_cards[1] and cards.hole_unchanged(before, opened)
    ):
        changed, compared, largest = cards.hole_difference(before, opened)
        timings.call(session, "png", image.png_from, before)
        before_shot = storage.keep_debug("panel-cards-before")
        timings.call(session, "png", image.png_from, opened)
        shot = storage.keep_debug("panel-cards")
        return (
            cancel_raise_panel(session, opened, "cards changed", presets=presets)
            + f"; read={hole}{board} differ={changed}/{compared} max={largest}"
            + f"; shot {shot}; before {before_shot}"
        )
    return _send_from_panel(
        session,
        before,
        opened,
        label,
        info,
        presets,
        raise_to,
        allin,
        max_amount,
        minimum_amount,
        preset_only,
        lower_bound_push,
        fallback_to,
    )


def _send_from_panel(
    session,
    before,
    opened,
    label,
    info,
    presets,
    raise_to,
    allin,
    max_amount,
    minimum_amount,
    preset_only,
    lower_bound_push,
    fallback_to=None,
):
    """Select one input on an already confirmed panel."""
    minimum_preset = presets.get("min")
    if (
        minimum_amount is not None
        and not allin
        and minimum_preset is not None
        and limits.valid_amount(minimum_preset[0], positive=True)
        and raise_to < minimum_preset[0]
    ):
        try:
            _diagnose_raise_redirect(
                session, opened, label, raise_to, allin, "wait", "below_panel_minimum"
            )
            return cancel_raise_panel(session, opened, "below minimum", presets=presets)
        except OSError as exc:
            raise InputUncertain(
                "raise panel input sent but minimum diagnostic failed; stopping without retry"
            ) from exc
    limit = int(
        raise_to * (1 + ALLIN_DISPLAY_ERROR) if allin else raise_to * PRESET_OVERSHOOT
    )
    if max_amount is not None:
        limit = min(limit, max_amount)
    tops = [presets[k] for k in ("allin", "max") if k in presets]
    top_unread = any(not limits.valid_amount(v[0], positive=True) for v in tops)
    shove = None if top_unread or not tops else tops[0]
    sizes = {
        k: v
        for k, v in presets.items()
        if (
            k in ("allin", "max")
            if allin
            else k not in ("cancel", "allin", "max", "slider")
        )
        and limits.valid_amount(v[0], positive=True)
        and limits.valid_amount(getattr(v, "max_amount", v[0]), positive=True)
        and (
            (v[0] <= limit or (k == "max" and lower_bound_push and not preset_only))
            and getattr(v, "max_amount", v[0]) <= v[0] * (1 + ALLIN_DISPLAY_ERROR)
            if allin
            else getattr(v, "max_amount", v[0]) <= limit
        )
        and (
            allin
            or (
                not top_unread
                and (shove is None or getattr(v, "max_amount", v[0]) < shove[0])
            )
        )
        and (
            not (preset_only and allin)
            or (
                v[0] >= raise_to / (1 + ALLIN_DISPLAY_ERROR)
                and getattr(v, "max_amount", v[0]) <= limit
            )
        )
        and (
            allin
            or minimum_amount is None
            or (_preset_minimum(v) if fallback_to is not None else v[0])
            >= minimum_amount
        )
        and (
            allin
            or (getattr(v, "max_amount", v[0]) + 1) * 100
            > raise_to * REGULAR_RAISE_MIN_PERCENT
        )
    }
    near = any(
        abs(math.log(v[0] / raise_to)) <= math.log(1 + SLIDER_PRESET_TOLERANCE)
        for v in sizes.values()
    )
    top_max = presets.get("max")
    if (
        not allin
        and not top_unread
        and top_max is not None
        and _coherent_top(top_max, presets)
        and raise_to >= top_max[0]
        and (
            max_amount is None
            or getattr(top_max, "max_amount", top_max[0]) <= max_amount
        )
        and (fallback_to is None or _preset_minimum(top_max) >= fallback_to)
    ):
        return press_preset(session, "max", top_max, raise_to)
    hero_total = (
        None
        if allin or top_unread
        else _allin_covers_target(presets, raise_to, before, info, max_amount)
    )
    if hero_total is not None and (
        fallback_to is None or _preset_minimum(presets["allin"]) >= fallback_to
    ):
        _keep_panel_allin(
            session, before, opened, raise_to, presets["allin"], hero_total
        )
        return press_preset(
            session, "allin", presets["allin"], raise_to, action="allin"
        )
    if allin and not sizes and shove is not None and shove[0] > limit:
        return cover_raise(
            session, opened, raise_to, presets, shove, preset_only=preset_only
        )
    plan = (
        None if allin or near or preset_only else slider_plan(raise_to, presets, shove)
    )
    if plan is not None and max_amount is not None and plan.upper > max_amount:
        plan = None
    if plan is not None and minimum_amount is not None and plan.lower < minimum_amount:
        plan = None
    if plan is not None:
        return slide_raise(session, raise_to, plan)
    lowered = (
        None
        if allin or near or preset_only
        else _lowered_slider(raise_to, presets, shove, max_amount, minimum_amount)
    )
    if lowered is None and fallback_to is not None and not near and not preset_only:
        lowered = _slider_in_range(raise_to, presets, shove, max_amount, minimum_amount)
    if lowered is not None and not any(
        abs(math.log(v[0] / raise_to)) < abs(math.log(lowered[0] / raise_to))
        for v in sizes.values()
    ):
        aim, lowered_plan = lowered
        return slide_raise(session, raise_to, lowered_plan, actual_to=aim)
    if not allin and not near:
        labels = slider_labels(presets, shove)
        if labels["top"] is None and session.history is not None:
            try:
                labels["shot"] = storage.keep_debug("panel-no-top")
            except OSError:
                pass
        events.emit_history(session, "slider_skipped", **labels)
    if not sizes:
        if fallback_to is not None:
            _note_raise_fallback(session, raise_to, fallback_to)
            return _send_from_panel(
                session,
                before,
                opened,
                label,
                info,
                presets,
                fallback_to,
                False,
                max_amount,
                info.get("bb") or 0,
                False,
                False,
            )
        return cancel_raise_panel(session, opened, "no safe preset", presets=presets)
    key, selected = min(
        sizes.items(),
        key=lambda kv: (abs(math.log(kv[1][0] / raise_to)), -kv[1][0]),
    )
    return press_preset(
        session, key, selected, raise_to, action="allin" if allin else "raise"
    )


def _hero_seat(before, info) -> dict:
    """Our seat read with amount precision from the frame authorizing input."""
    seats = table.read_seats(
        info.get("items", []), table.hero_layout(), before, precision=True
    )
    return seats.get("ME", {})


def _note_raise_fallback(session, requested_to, fallback_to):
    logger.safe_log(f"  raise size fallback: {requested_to} -> {fallback_to}")
    events.emit_history(
        session,
        "raise_size_fallback",
        requested_to=requested_to,
        fallback_to=fallback_to,
    )


def _current_stack(before, info):
    """Only the hero's readable stack in the very frame authorizing input."""
    me = _hero_seat(before, info)
    interval = amounts.bounds(me.get("stack"), me.get("stack_step", 0))
    return interval if interval is not None and interval[0] > 0 else None


def _matching_direct_allin(info, target, stack):
    """A preset-only short-stack push must prove the direct button covers this target."""
    readings = []
    for text, _, _ in table.right_tokens(info):
        text = re.sub(r"(?i)^all[- ]?in\s*", "", text.strip())
        if not text:
            continue
        interval = amounts.bounds(table.parse_amount(text), table.amount_step(text))
        if interval is None:
            return False
        readings.append(interval)
    if readings and len(set(readings)) != 1:
        return False
    interval = readings[0] if readings else stack
    return (
        interval is not None
        and interval[0] >= target / (1 + ALLIN_DISPLAY_ERROR)
        and interval[1] <= target * (1 + ALLIN_DISPLAY_ERROR)
    )


def _proven_middle_call(session, before, info):
    """Use the same current-frame precision rules as the ordinary decision path."""
    middle = table.mid_button_text(info).strip()
    if not re.fullmatch(r"call(?:\s*[\d.,KkMmOo ]+)?", middle, re.IGNORECASE):
        return False
    view = observations.decision_table(session, before, info)
    step, value = view.get("call_step", 0), view.get("call")
    return (
        view.get("call_known") is True
        and limits.valid_amount(value, positive=True)
        and type(step) is int
        and (step == 1 or observations._precise_enough(value, step))
    )


def _call_covers_stack(session, before, info) -> bool:
    """A proven middle Call at least our whole readable stack: no raise is possible, the Call is
    the all-in. A stack that may exceed the call keeps the panel path."""
    if not _proven_middle_call(session, before, info):
        return False
    stack = _current_stack(before, info)
    view = observations.decision_table(session, before, info)
    call = amounts.bounds(view.get("call"), view.get("call_step", 0))
    return stack is not None and call is not None and stack[1] <= call[0]


def _block_bet_refusal(info, label, pot_bounds, max_amount):
    if label is None:
        return "right_button_unreadable"
    if label not in ("raise", "bet"):
        return "right_button_unavailable"
    pot = amounts.bounds(info.get("pot"), info.get("pot_step", 1))
    if info.get("pot_conflict") or pot is None:
        return "block_bet_pot_unproven"
    if max(pot[0], pot_bounds[0]) > min(pot[1], pot_bounds[1]):
        return "block_bet_pot_mismatch"
    if max_amount is None or max_amount > pot[0] // 4:
        return "block_bet_cap_unproven"
    return None


def _diagnose_raise_redirect(session, frame, label, raise_to, allin, action, reason):
    """Persist the exact frame and intent before any redirect input."""
    timings.call(session, "png", image.png_from, frame)
    shot = storage.keep_debug("raise-redirected")
    logger.log(
        f"  raise redirected: label={label} requested_to={raise_to} allin={allin} "
        f"action={action} reason={reason}; shot {shot}"
    )
    events.emit_history(
        session,
        "raise_redirected",
        label=label,
        requested_to=raise_to,
        allin=allin,
        action=action,
        reason=reason,
        shot=shot,
    )


def redirect_raise(
    session,
    before,
    info,
    label,
    raise_to,
    allin,
    *,
    max_amount,
    preset_only,
    below_minimum,
    call_fallback=False,
    minimum_amount=None,
):
    """Diagnose a changed control before exactly one separately authorized input.

    With call_fallback an unproven middle Call is still tapped instead of Fold."""
    free = (
        info.get("call_known") is True
        and type(info.get("call")) is int
        and info["call"] == 0
        and can_check(info)
    )
    action = "check" if free else "fold"
    reason = "below_minimum" if below_minimum else "right_button_unavailable"
    if label is None:
        reason = "right_button_unreadable"
    if label == "allin" and not below_minimum:
        stack = _current_stack(before, info) if preset_only or not allin else None
        direct = allin or (stack is not None and raise_to * 2 > stack[1])
        if preset_only:
            direct = direct and _matching_direct_allin(info, raise_to, stack)
        if max_amount is not None:
            direct = direct and stack is not None and stack[1] <= max_amount
        if minimum_amount is not None:
            direct = direct and stack is not None and stack[0] >= minimum_amount
        if direct:
            action, reason = "allin", "direct_allin_authorized"
        else:
            reason = "direct_allin_not_authorized"
    if action != "allin" and not free and label in ("call", "allin", None):
        if _proven_middle_call(session, before, info):
            action = "call"
        else:
            if label is not None:
                reason = "middle_call_unproven"
            if call_fallback:
                action = "call"
    fallback_info = info if free else dict(info, call_known=False)
    button, action = (
        ("right", "allin") if action == "allin" else button_for(action, fallback_info)
    )
    _diagnose_raise_redirect(session, before, label, raise_to, allin, action, reason)
    return _raise_fallback_input(session, button, action)


def _raise_fallback_input(session, button, action):
    try:
        result = tap(session, button, action=action)
    except OSError as exc:
        raise InputUncertain(
            "redirected raise input attempted; stopping without retry"
        ) from exc
    if getattr(result, "returncode", None) != 0:
        raise InputUncertain(
            "redirected raise input unconfirmed; stopping without retry"
        )
    session.hand.raise_panel_pending = False
    forget_raise_before(session)
    return (
        "raised via direct allin"
        if action == "allin"
        else f"raise unavailable -> {action}"
    )


def _span(preset) -> Optional[Tuple[int, int]]:
    """A read amount label as (value, upper bound), or None when unread."""
    if preset is None or not limits.valid_amount(preset[0], positive=True):
        return None
    upper = getattr(preset, "max_amount", preset[0])
    return (preset[0], upper) if limits.valid_amount(upper, positive=True) else None


class SliderPlan(NamedTuple):
    finger_y: int
    lower: int
    upper: int


def slider_plan(raise_to: int, presets, shove) -> Optional[SliderPlan]:
    """The slider position and modeled chip bounds, or None to keep the presets.

    Releasing the thumb sends the bet, so everything is proven before the swipe: a read Min and
    the thumb's own label showing that same Min, a read top preset, a real upward drag, and an
    upper bound (rounded Min and top labels, pixel rounding and measured drift) within
    SLIDER_MAX_ERROR. K tables print Min rounded ('10.0K' = 10000..10099, live 2026-10-26)."""
    low, mark, top = (
        _span(presets.get("min")),
        _span(presets.get("slider")),
        _span(shove),
    )
    if low is None or top is None or mark != low:
        return None
    (lo, lo_high), (top_low, top_high) = low, top
    if top_low <= lo_high:
        return None
    if not lo_high < raise_to <= SLIDER_TOP_SHARE * top_low:
        return None
    finger_y = table.slider_finger_y(raise_to, lo, top_low)
    if finger_y > layout.PANEL_CONFIRM[1] - layout.SLIDER_MIN_TRAVEL:
        return None
    upper = table.slider_amount(finger_y - 0.5, lo_high, top_high) * (1 + SLIDER_DRIFT)
    if upper > raise_to * (1 + SLIDER_MAX_ERROR):
        return None
    lower = table.slider_amount(finger_y + 0.5, lo, top_low) * (1 - SLIDER_DRIFT)
    return SliderPlan(finger_y, math.floor(lower), math.ceil(upper))


def _hero_total(before, info) -> Optional[Tuple[int, int]]:
    """Our stack plus our bet on this frame as (low, high) chips, or None when either is unread."""
    me = _hero_seat(before, info)
    stack = amounts.bounds(me.get("stack"), me.get("stack_step", 0))
    bet = amounts.bounds(me.get("bet"), me.get("bet_step", 0))
    if stack is None or stack[0] <= 0 or bet is None:
        return None
    return stack[0] + bet[0], stack[1] + bet[1]


def _allin_covers_target(presets, raise_to, before, info, max_amount):
    """Our proven stack plus bet when the panel's All-in is exactly that and lies below the target.

    Our seats are read from the frame before the panel only when the target reaches the All-in.
    A protected raise's 90% floor does not apply: the All-in is the most we can send (review
    28.11); _coherent_top keeps it above Min and +2BB."""
    shove = presets.get("allin")
    if info is None or shove is None:
        return None
    low, high = shove[0], getattr(shove, "max_amount", shove[0])
    if not (
        limits.valid_amount(low, positive=True)
        and limits.valid_amount(high, positive=True)
        and _coherent_top(shove, presets)
        and high <= raise_to
        and (max_amount is None or high <= max_amount)
    ):
        return None
    hero_total = _hero_total(before, info)
    if hero_total is None or not (hero_total[0] <= low and high <= hero_total[1]):
        return None
    return hero_total


def _keep_panel_allin(session, before, opened, raise_to, shove, hero_total):
    """Keep both frames and the proof before an executor-chosen All-in (review 28.11)."""
    timings.call(session, "png", image.png_from, before)
    before_shot = storage.keep_debug("panel-allin-before")
    timings.call(session, "png", image.png_from, opened)
    shot = storage.keep_debug("panel-allin")
    upper = getattr(shove, "max_amount", shove[0])
    logger.log(
        f"  panel all-in: requested_to={raise_to} allin={shove[0]}..{upper} "
        f"hero={hero_total[0]}..{hero_total[1]}; shot {shot}; before {before_shot}"
    )
    events.emit_history(
        session,
        "panel_allin",
        requested_to=raise_to,
        allin_bounds=[shove[0], upper],
        hero_bounds=list(hero_total),
        shot=shot,
        before_shot=before_shot,
    )


def _coherent_top(top, presets) -> bool:
    """A Max label above every small preset: '40.0K' read as '40' must not pass a cap (review 28.11)."""
    for key in ("min", "plus2"):
        small = presets.get(key)
        if small is not None and limits.valid_amount(small[0], positive=True):
            if top[0] <= getattr(small, "max_amount", small[0]):
                return False
    return True


def _lowered_slider(
    raise_to: int, presets, shove, max_amount, minimum_amount
) -> Optional[Tuple[int, SliderPlan]]:
    """A slightly smaller slider bet when the target itself cannot slide.

    The swipe may overshoot by SLIDER_MAX_ERROR, so a cap equal to the target blocks it, and a
    target above SLIDER_TOP_SHARE of the top preset is never slid (25-26.11: both sent +2BB).
    Aim lower, under the cap and the top share, and keep it only if even its lowest outcome is
    VALUE_RAISE_MIN_PERCENT of the target and meets the executor's minimum."""
    aim = raise_to
    if shove is not None and limits.valid_amount(shove[0], positive=True):
        aim = min(aim, math.floor(SLIDER_TOP_SHARE * shove[0]))
    if max_amount is not None:
        aim = min(aim, math.floor(max_amount / (1 + SLIDER_MAX_ERROR)))
    if aim >= raise_to:
        return None
    plan = slider_plan(aim, presets, shove)
    if plan is None or (max_amount is not None and plan.upper > max_amount):
        return None
    if plan.lower * 100 < raise_to * VALUE_RAISE_MIN_PERCENT:
        return None
    if minimum_amount is not None and plan.lower < minimum_amount:
        return None
    return aim, plan


def _slider_in_range(raise_to, presets, shove, max_amount, minimum_amount):
    """Search the remaining panel pixels for a proven increase before reverting."""
    low, top = _span(presets.get("min")), _span(shove)
    if low is None or top is None or _span(presets.get("slider")) != low:
        return None
    ceiling = min(raise_to, math.floor(SLIDER_TOP_SHARE * top[0]))
    if ceiling <= low[1]:
        return None
    start = table.slider_finger_y(ceiling, low[0], top[0])
    last = layout.PANEL_CONFIRM[1] - layout.SLIDER_MIN_TRAVEL
    floor = max(minimum_amount, math.ceil(raise_to * VALUE_RAISE_MIN_PERCENT / 100))
    for y in range(start, last + 1):
        aim = min(ceiling, round(table.slider_amount(y, low[0], top[0])))
        if aim < floor or aim <= low[1]:
            break
        plan = slider_plan(aim, presets, shove)
        if plan is None:
            continue
        if plan.lower < floor:
            break
        if max_amount is None or plan.upper <= max_amount:
            return aim, plan
    return None


def slider_labels(presets, shove) -> dict:
    """The labels behind a skipped slider bet, as read: [value, upper bound] or None."""

    def span(preset):
        if preset is None:
            return None
        return [preset[0], getattr(preset, "max_amount", preset[0])]

    return {
        "min": span(presets.get("min")),
        "thumb": span(presets.get("slider")),
        "top": span(shove),
    }


def cover_raise(
    session, opened, raise_to: int, presets, shove, *, preset_only=False
) -> str:
    """Push against shorter stacks: cover the effective stack, never our own All-in.

    Anything above the deepest villain's stack is returned uncalled, so the chips at risk match an
    All-in. The slider is preferred; otherwise the smallest preset at least as large as the target."""
    cover = math.ceil(raise_to * (1 + COVER_MARGIN))
    plan = None if preset_only else slider_plan(cover, presets, shove)
    if plan is not None:
        return slide_raise(session, cover, plan)
    floor = raise_to if preset_only else raise_to * (1 + ALLIN_DISPLAY_ERROR)
    covering = {
        k: v
        for k, v in presets.items()
        if k in ("pot", "half", "plus2", "min")
        and limits.valid_amount(v[0], positive=True)
        and v[0] >= floor
        and getattr(v, "max_amount", v[0]) < shove[0]
    }
    if not covering:
        return cancel_raise_panel(session, opened, "no safe preset", presets=presets)
    key, selected = min(covering.items(), key=lambda kv: kv[1][0])
    amount, x, y = selected[:3]
    upper = getattr(selected, "max_amount", amount)
    result = tap_at(
        session,
        x,
        y,
        "raise",
        requested_to=raise_to,
        actual_to=amount,
        actual_to_exact=upper == amount,
        max_actual_to=upper,
        preset=key,
    )
    if getattr(result, "returncode", None) != 0:
        return "raise input unconfirmed; waiting"
    session.hand.raise_panel_pending = False
    return f"raised via {key}={amount}"


def _preset_minimum(preset):
    amount = preset[0]
    return max(1, 2 * amount - getattr(preset, "max_amount", amount))


def press_preset(
    session, key: str, selected, raise_to: int, action: str = "raise"
) -> str:
    """Tap one labelled preset as the raise (or as our All-in)."""
    amount, x, y = selected[:3]
    upper = getattr(selected, "max_amount", amount)
    result = tap_at(
        session,
        x,
        y,
        action,
        requested_to=raise_to,
        actual_to=amount,
        actual_to_exact=upper == amount,
        min_actual_to=_preset_minimum(selected),
        max_actual_to=upper,
        preset=key,
    )
    if getattr(result, "returncode", None) != 0:
        return "raise input unconfirmed; waiting"
    session.hand.raise_panel_pending = False
    return f"raised via {key}={amount}"


def slide_raise(
    session, raise_to: int, plan: SliderPlan, actual_to: Optional[int] = None
) -> str:
    """Drag the thumb from Min to the computed size; releasing it sends the bet.

    actual_to: the aimed size when it is below the strategy's raise_to (a lowered slide)."""
    aim = raise_to if actual_to is None else actual_to
    x, y = layout.PANEL_CONFIRM
    result = swipe_at(
        session,
        (x, y),
        (x, plan.finger_y),
        layout.SLIDER_SWIPE_MS,
        "raise",
        requested_to=raise_to,
        actual_to=aim,
        actual_to_exact=False,
        min_actual_to=plan.lower,
        max_actual_to=plan.upper,
        preset="slider",
    )
    if getattr(result, "returncode", None) != 0:
        return "raise input unconfirmed; waiting"
    session.hand.raise_panel_pending = False
    return f"raised via slider={aim}"


def handle_open_panel(session, s: image.Screen, info=None) -> bool:
    """Cancel a labelled panel, or observe an ambiguous overlay without blind input."""
    info = (
        info
        if info is not None
        else observations.read_frame_table(s, session.table_size)
    )
    if table.screen_kind(info) != "table":
        return False
    presets = table.panel_from_items(info.get("items", []))
    if table.confirmed_panel(presets):
        result = cancel_raise_panel(
            session, s, "selected amount unverified", presets=presets
        )
        logger.safe_log(f"  {result}")
        return True
    white_hint = table.panel_open(s)
    partial_panel = "cancel" in presets or len(presets) >= 2
    state = table.button_state(info)
    ordinary_controls = (
        state == "pre"
        or table.can_raise(info)
        or (state == "active" and not white_hint)
    )
    if session.hand.raise_panel_pending and not partial_panel and ordinary_controls:
        session.hand.raise_panel_pending = False
        forget_raise_before(session)
    if white_hint or presets or session.hand.raise_panel_pending:
        if session.panel_status != "unconfirmed":
            timings.call(session, "png", image.png_from, s)
            shot = storage.keep_debug("panel-unconfirmed")
            events.emit_history(
                session, "panel_ignored", reason="panel_labels_unconfirmed", shot=shot
            )
            logger.safe_log(
                f"  panel pixels without confirmed labels; no panel input; shot {shot}"
            )
        session.panel_status = "unconfirmed"
        normal = table.button_state(info) in ("active", "pre")
        if normal and not partial_panel and not session.hand.raise_panel_pending:
            session.hand.raise_panel_pending = False
            forget_raise_before(session)
            return False
        return partial_panel or session.hand.raise_panel_pending
    session.panel_status = None
    session.hand.raise_panel_pending = False
    forget_raise_before(session)
    return False


def can_check(info):
    return (
        info.get("call_known", True)
        and table.mid_button_text(info).strip().lower() == "check"
    )


def button_for(action, info):
    """Map a decision to a button: never fold when checking is free, never 'check' into a Call button."""
    free = can_check(info)
    if action == "fold" and free:
        action = "check"
    if action == "check" and not free:
        action = "fold"
    if action in ("raise", "allin"):
        action = "check" if free else "call"
    return {"fold": "left", "check": "mid", "call": "mid"}[action], action
