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
from pokerbot.poker import amounts, strategy

# The panel has no 3/4-pot preset: a regular raise may round up to this multiple of the target
# (3/4 pot -> Pot 100%, a 1/3-pot c-bet -> Pot 50%) rather than always rounding down (agreed with the user).
PRESET_OVERSHOOT = 1.5
# The All-in preset is the whole remaining depth; on K tables both it and our depth estimate are
# three-significant-digit labels, so they may differ by under 1% (agreed with the user).
ALLIN_DISPLAY_ERROR = 0.01
# A preset this close to the target is pressed; otherwise the slider selects the exact size.
SLIDER_PRESET_TOLERANCE = 0.05
# The slider may only overshoot the target by the same share, including every known error.
SLIDER_MAX_ERROR = 0.05
# Live slider bets missed the model by up to 1.3% (2026-10-26).
SLIDER_DRIFT = 0.015
# A regular size never slides within this share of the top preset (the whole stack or Max).
SLIDER_TOP_SHARE = 0.9
# A push while we are deeper bets the effective stack plus this margin: the depth is the lowest
# value of a rounded label and the slider lands up to ~1.3% short (agreed 2026-10-26).
COVER_MARGIN = 0.03
# Protected value raises may use a nearby preset, never a tiny fallback (AJ, 17.11).
VALUE_RAISE_MIN_PERCENT = 90
# Any other regular bet sends at least this share of its target, else the panel is cancelled:
# six live panels 25-28.11 sent +2BB for targets of 1.4-53x that (AA 28.11 00:52: 53250 -> 1000).
REGULAR_RAISE_MIN_PERCENT = 75
# The raise panel slides in from the right in ~0.13 s (screen recording 2026-11-14). After this
# wait a frame is checked for settled preset columns; a moving one gets one more frame.
PANEL_SLIDE_WAIT = 0.2
PANEL_SETTLE_RETRIES = 1


class InputUncertain(RuntimeError):
    """An input may already have reached the phone and must never be retried."""


class InputTimedOut(InputUncertain):
    """The adb input command outlived its timeout: the input may still reach the phone late."""

    def __init__(self, message, action=None):
        # `action` stays out of args: copy/pickle rebuild the exception from the message alone.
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
            # Even a failed journal/log must not turn this into a retryable I/O error.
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


def cancel_raise_panel(
    session, s: image.Screen, reason: str = "command rejected", *, presets=None
) -> str:
    """Only a labelled panel authorizes Cancel; never use fallback coordinates."""
    if presets is None:
        png = timings.call(session, "png", image.png_from, s)
        presets = timings.call(session, "ocr", table.read_panel, png)
    state = table.panel_ready(presets)
    if state != "ready":
        # Cancel read on a panel still sliding in lands right of the button once it stops,
        # towards the confirm arrow (review 2026-11-14): wait for a settled frame instead.
        return f"panel {'still moving' if state == 'moving' else 'not confirmed'}; waiting without input"
    cancel = presets["cancel"]
    result = tap_at(session, cancel[1], cancel[2], "cancel_raise")
    if getattr(result, "returncode", None) != 0:
        return "cancel input failed; waiting"
    if session.hand.raise_aggressor_before is not None:
        session.hand.aggressor = session.hand.raise_aggressor_before
        session.hand.raise_aggressor_before = None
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
) -> str:
    """Select a proven size; an optional hard cap includes all amount uncertainty.

    lower_bound_push: an All-in whose target is only the remembered eff_low (no read eff); only
    then may "Max" be pressed above the target (agreed 2026-11-18, review: a read eff keeps the
    1% tolerance and the cover raise).
    A block bet needs a fresh free Check and a pot compatible with its accepted proof."""
    if (
        not strategy.valid_amount(raise_to, positive=True)
        or (
            minimum_amount is not None
            and not strategy.valid_amount(minimum_amount, positive=True)
        )
        or (
            max_amount is not None
            and (
                not strategy.valid_amount(max_amount, positive=True)
                or allin
                or raise_to > max_amount
            )
        )
        or expected_cards is None
        or not strategy.valid_cards(*expected_cards)
    ):
        return "invalid raise target; cancelled"
    before = timings.capture(session)
    hole, board, unknown = timings.call(
        session, "cards", cards.read_cards, before, templates
    )
    info = None
    turn_current = on_table = table.our_turn(before)
    if not turn_current:
        info = observations.read_frame_table(before)
        on_table = table.screen_kind(info) == "table"
        turn_current = on_table and table.button_state(info) == "active"
    # A verified table under a cover, its controls perhaps unreadable too: a wait (review
    # 2026-11-22); a frame that is no table stays a changed state.
    if on_table and observations.felt_covered(before):
        # No input on a covered frame (agreed 2026-11-22); the open panel's own frames come later.
        # A distinct result: the loop keeps the street unattempted and sets no cooldown.
        return FELT_COVERED
    state_changed = (
        not turn_current
        or unknown
        or not strategy.valid_cards(hole, board)
        or (tuple(hole), tuple(board)) != expected_cards
    )
    if not state_changed:
        info = observations.read_frame_table(before) if info is None else info
        # An open panel hides the right button: its unread label must not redirect to Fold
        # (live AA 2026-11-18 00:01:23). The loop cancels the panel on a later frame.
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
        # Keep the frame: a lost turn ring after a fresh decision needs evidence, not a guess.
        timings.call(session, "png", image.png_from, before)
        return (
            f"raise state changed; waiting; shot {storage.keep_debug('raise-changed')}"
        )
    label = table.right_button_label(info)
    minimum = info.get("bb") if minimum_amount is None else minimum_amount
    below_minimum = (
        not allin
        and strategy.valid_amount(minimum, positive=True)
        and raise_to < minimum
    )
    if label in ("raise", "bet") and _call_covers_stack(session, before, info):
        # 19.11 09:14 AsAh: Call 85950 against our 85.8K, the bar still showed Raise, the panel
        # never opened and the timer folded AA. The Call is our all-in: press it instead.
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
        # Nothing is tapped from this frame: mid-slide labels are cut at the screen edge or
        # stand right of their column.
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
        # The turn may already be over (29.11 AhTh: a manual check, then our tap selected Call
        # Any). Report it; the bar is never tapped again.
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
            # turn_execution logs the result; notices shows it in the bot's window.
            return (
                f"pre-action {table.PRE_BUTTON_NAMES[selected]} selected after our right tap;"
                f" turn already over (manual action?); no input, clear it on the phone;"
                f" shot {shot}"
            )
        status = "still moving" if state == "moving" else "not confirmed"
        # 31 of 45 such taps 13-29.11 were delivered calls of an all-in (no Raise was possible).
        return (
            f"panel {status} (the tap may have acted: a call, an all-in or a pre-action);"
            f" waiting without input; shot {shot}"
        )
    hole, board, unknown = timings.call(
        session, "cards", cards.read_cards, opened, templates
    )
    read_same = (
        not unknown
        and strategy.valid_cards(hole, board)
        and (tuple(hole), tuple(board)) == expected_cards
    )
    # A wide right-card rank (K) loses its edge under the panel shadow: the board still reads,
    # and the hole cards are proven by the uncovered pixels of the frame verified above.
    if not read_same and not (
        tuple(board) == expected_cards[1] and cards.hole_unchanged(before, opened)
    ):
        # Keep both frames and the pixel difference: false cancels (13.11 KQs, AJs with the cards
        # unchanged on the shot) need the frame before the panel to find what moved.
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
    minimum_preset = presets.get("min")
    if (
        minimum_amount is not None
        and not allin
        and minimum_preset is not None
        and strategy.valid_amount(minimum_preset[0], positive=True)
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
    # A shorter opponent's "Max" caps the panel like All-in: neither is a regular size. An unread
    # top amount leaves that cap unknown, so no regular size is proven below it.
    tops = [presets[k] for k in ("allin", "max") if k in presets]
    top_unread = any(not strategy.valid_amount(v[0], positive=True) for v in tops)
    shove = None if top_unread or not tops else tops[0]
    sizes = {
        k: v
        for k, v in presets.items()
        # A push may press "Max": it puts the shorter opponent all-in (agreed 2026-10-26).
        if (
            k in ("allin", "max")
            if allin
            else k not in ("cancel", "allin", "max", "slider")
        )
        and strategy.valid_amount(v[0], positive=True)
        and strategy.valid_amount(getattr(v, "max_amount", v[0]), positive=True)
        # A push compares two rounded labels within the agreed 1% tolerance.
        # Its preset must itself have <=1% display uncertainty; adding that
        # uncertainty to the already lowered effective stack rejects 113K/112.5K.
        # Regular raises still include every chip of uncertainty in their cap.
        and (
            # "Max" is the shorter villain's whole stack, never ours: pressing it is the push
            # itself above a lower-bound target (eff_low). Live AA 2026-11-18 00:01: target
            # 46646, Max 48.2K was rejected, the panel cancelled and the hand folded. A target
            # from a read eff keeps the tolerance: a misread short stack must not push 10x.
            (v[0] <= limit or (k == "max" and lower_bound_push and not preset_only))
            and getattr(v, "max_amount", v[0]) <= v[0] * (1 + ALLIN_DISPLAY_ERROR)
            if allin
            else getattr(v, "max_amount", v[0]) <= limit
        )
        # Rounding up must never reach our whole stack: that preset is an All-in in disguise.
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
        and (allin or minimum_amount is None or v[0] >= minimum_amount)
        # The upper bound plus one chip: 2/3 pot truncated to whole chips still takes Pot 50%.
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
    ):
        # A bet of at least the shorter villain's whole stack: "Max" puts exactly that in
        # (agreed 2026-10-26), also under a cap it fits (KK 27.11 11:47 sent +2BB instead).
        # Our own All-in stays out of regular raises except under _allin_covers_target.
        return press_preset(session, "max", top_max, raise_to)
    hero_total = (
        None
        if allin or top_unread
        else _allin_covers_target(presets, raise_to, before, info, max_amount)
    )
    if hero_total is not None:
        # Agreed 28.11 (the 10.11 direct All-in rule inside the panel): a regular target of at
        # least our whole proven stack is an All-in. "All-in" (not "Max") on top proves the
        # villain covers us. AA 28.11 00:52 sent +2BB, then checked.
        _keep_panel_allin(
            session, before, opened, raise_to, presets["allin"], hero_total
        )
        return press_preset(
            session, "allin", presets["allin"], raise_to, action="allin"
        )
    if allin and not sizes and shove is not None and shove[0] > limit:
        # We are deeper: the All-in button would risk our whole stack for a shorter villain.
        return cover_raise(
            session, opened, raise_to, presets, shove, preset_only=preset_only
        )
    plan = (
        None if allin or near or preset_only else slider_plan(raise_to, presets, shove)
    )
    if plan is not None and max_amount is not None and plan.upper > max_amount:
        # Releasing the slider sends the bet: even its error bound must fit the cap.
        plan = None
    if plan is not None and minimum_amount is not None and plan.lower < minimum_amount:
        # A protected value raise may not silently shrink into a cheap preset or swipe.
        plan = None
    if plan is not None:
        return slide_raise(session, raise_to, plan)
    lowered = (
        None
        if allin or near or preset_only
        else _lowered_slider(raise_to, presets, shove, max_amount, minimum_amount)
    )
    if lowered is not None and not any(
        abs(math.log(v[0] / raise_to)) < abs(math.log(lowered[0] / raise_to))
        for v in sizes.values()
    ):
        aim, lowered_plan = lowered
        return slide_raise(session, raise_to, lowered_plan, actual_to=aim)
    if not allin and not near:
        # A size between presets that still takes a preset: journal what the slider scale read as.
        labels = slider_labels(presets, shove)
        if labels["top"] is None and session.history is not None:
            # No All-in/Max label: keep the panel frame to learn how the top preset reads.
            try:
                labels["shot"] = storage.keep_debug("panel-no-top")
            except OSError:
                pass  # a missing diagnostic frame never affects the raise
        events.emit_history(session, "slider_skipped", **labels)
    if not sizes:
        return cancel_raise_panel(session, opened, "no safe preset", presets=presets)
    # Nearest by ratio, so 3/4 pot is nearer Pot (x1.33) than Pot 50% (x0.67); a tie goes to the
    # larger size (value bets against callers).
    key, selected = min(
        sizes.items(),
        key=lambda kv: (abs(math.log(kv[1][0] / raise_to)), -kv[1][0]),
    )
    amount, x, y = selected[:3]
    upper = getattr(selected, "max_amount", amount)
    result = tap_at(
        session,
        x,
        y,
        "allin" if allin else "raise",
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


def _hero_seat(before, info) -> dict:
    """Our seat read with amount precision from the frame authorizing input."""
    seats = table.read_seats(
        info.get("items", []), table.table_layout(before), before, precision=True
    )
    return seats.get("ME", {})


def _current_stack(before, info):
    """Only the hero's readable stack in the very frame authorizing input."""
    me = _hero_seat(before, info)
    interval = amounts.bounds(me.get("stack"), me.get("stack_step", 0))
    return interval if interval is not None and interval[0] > 0 else None


def _matching_direct_allin(info, target, stack):
    """A preset-only short-stack push must prove the direct button covers this target."""
    readings = []
    for text, x, _ in info.get("buttons", []):
        if x <= layout.MID_BUTTON_X[1]:
            continue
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
        and strategy.valid_amount(value, positive=True)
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
):
    """Diagnose a changed control before exactly one separately authorized input."""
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
        if direct:
            action, reason = "allin", "direct_allin_authorized"
        else:
            reason = "direct_allin_not_authorized"
    if action != "allin" and not free and label in ("call", "allin", None):
        if _proven_middle_call(session, before, info):
            action = "call"
        elif label is not None:
            reason = "middle_call_unproven"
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
    session.hand.raise_aggressor_before = None
    return (
        "raised via direct allin"
        if action == "allin"
        else f"raise unavailable -> {action}"
    )


def _span(preset) -> Optional[Tuple[int, int]]:
    """A read amount label as (value, upper bound), or None when unread."""
    if preset is None or not strategy.valid_amount(preset[0], positive=True):
        return None
    upper = getattr(preset, "max_amount", preset[0])
    return (preset[0], upper) if strategy.valid_amount(upper, positive=True) else None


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
    # The amount grows with both ends of the scale: aim with the lowest values, bound with the
    # highest ones.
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
        strategy.valid_amount(low, positive=True)
        and strategy.valid_amount(high, positive=True)
        and _coherent_top(shove, presets)
        and high <= raise_to
        # Defensive: do_raise already refuses a target above its cap.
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
        if small is not None and strategy.valid_amount(small[0], positive=True):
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
    if shove is not None and strategy.valid_amount(shove[0], positive=True):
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
        and strategy.valid_amount(v[0], positive=True)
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
    info = info if info is not None else observations.read_frame_table(s)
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
        session.hand.raise_aggressor_before = None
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
            session.hand.raise_aggressor_before = None
            return False
        return partial_panel or session.hand.raise_panel_pending
    session.panel_status = None
    session.hand.raise_panel_pending = False
    session.hand.raise_aggressor_before = None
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
    if action in ("raise", "allin"):  # fallback button if the raise panel can't be used
        action = "check" if free else "call"
    return {"fold": "left", "check": "mid", "call": "mid"}[action], action
