"""Validate and execute inputs without retrying an uncertain action."""

import math
import subprocess
import time
from typing import Optional, Sequence, Tuple

from pokerbot.adapters import android, storage
from pokerbot.adapters import logging as logger
from pokerbot.adapters.vision import cards, image, layout, table
from pokerbot.engine import events, observations
from pokerbot.poker import strategy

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


class InputUncertain(RuntimeError):
    """An input may already have reached the phone and must never be retried."""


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
        result = send()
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
            raise InputUncertain(
                f"{action} input timed out; delivery unknown, stopping"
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
        presets = table.read_panel(image.png_from(s))
    if not table.confirmed_panel(presets):
        return "panel not confirmed; waiting without input"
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


def do_raise(
    session,
    raise_to: int,
    allin: bool = False,
    *,
    max_amount: Optional[int] = None,
    expected_cards: Optional[Tuple[Tuple[str, ...], Tuple[str, ...]]] = None,
    templates: Sequence[dict] = (),
) -> str:
    """Select a proven size; an optional hard cap includes all amount uncertainty."""
    if (
        not strategy.valid_amount(raise_to, positive=True)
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
    before = android.grab()
    hole, board, unknown = cards.read_cards(before, templates)
    turn_current = table.our_turn(before)
    if not turn_current:
        info = observations.read_frame_table(before)
        turn_current = (
            table.screen_kind(info) == "table" and table.button_state(info) == "active"
        )
    if (
        not turn_current
        or unknown
        or not strategy.valid_cards(hole, board)
        or (tuple(hole), tuple(board)) != expected_cards
    ):
        # Keep the frame: a lost turn ring after a fresh decision needs evidence, not a guess.
        image.png_from(before)
        return (
            f"raise state changed; waiting; shot {storage.keep_debug('raise-changed')}"
        )
    opened_input = tap(session, "right", action="open_raise_panel")
    if getattr(opened_input, "returncode", None) != 0:
        return "open panel input unconfirmed; waiting"
    logger.safe_log(
        f"  open_raise_panel input sent at {layout.BUTTONS['right']}; "
        f"requested_to={raise_to} allin={allin} max_amount={max_amount}; "
        "panel/action outcome unconfirmed"
    )
    session.hand.raise_panel_pending = True
    time.sleep(0.5)
    opened = android.grab()
    png = image.png_from(opened)
    presets = table.read_panel(png)
    if not table.confirmed_panel(presets):
        shot = storage.keep_debug("panel-not-opened")
        try:
            events.emit_history(
                session,
                "panel_ignored",
                reason="raise_panel_unconfirmed",
                requested_to=raise_to,
                allin=allin,
                max_amount=max_amount,
                shot=shot,
                opening_input_sent=True,
                outcome="unknown",
            )
        except OSError as exc:
            raise InputUncertain(
                "open_raise_panel input sent but diagnostic history failed; stopping without retry"
            ) from exc
        return f"panel not confirmed; waiting without input; shot {shot}"
    hole, board, unknown = cards.read_cards(opened, templates)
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
        # Keep the frame: the open panel may cover our cards, and Cancel is pressed blind here.
        image.png_from(opened)
        shot = storage.keep_debug("panel-cards")
        return (
            cancel_raise_panel(session, opened, "cards changed", presets=presets)
            + f"; shot {shot}"
        )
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
            v[0] <= limit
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
    }
    near = any(
        abs(math.log(v[0] / raise_to)) <= math.log(1 + SLIDER_PRESET_TOLERANCE)
        for v in sizes.values()
    )
    top_max = presets.get("max")
    if (
        max_amount is None
        and not allin
        and not top_unread
        and top_max is not None
        and raise_to >= top_max[0]
    ):
        # A bet of at least the shorter villain's whole stack: "Max" puts exactly that in
        # (agreed 2026-10-26). Our own All-in button stays out of regular raises.
        return press_preset(session, "max", top_max, raise_to)
    if allin and not sizes and shove is not None and shove[0] > limit:
        # We are deeper: the All-in button would risk our whole stack for a shorter villain.
        return cover_raise(session, opened, raise_to, presets, shove)
    plan = None if allin or near else slider_plan(raise_to, presets, shove)
    if plan is not None and max_amount is not None and plan[1] > max_amount:
        # Releasing the slider sends the bet: even its error bound must fit the cap.
        plan = None
    if plan is not None:
        return slide_raise(session, raise_to, *plan)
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


def _span(preset) -> Optional[Tuple[int, int]]:
    """A read amount label as (value, upper bound), or None when unread."""
    if preset is None or not strategy.valid_amount(preset[0], positive=True):
        return None
    upper = getattr(preset, "max_amount", preset[0])
    return (preset[0], upper) if strategy.valid_amount(upper, positive=True) else None


def slider_plan(raise_to: int, presets, shove) -> Optional[Tuple[int, int]]:
    """(finger y, proven upper amount) for a slider bet, or None to keep the presets.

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
    return finger_y, math.ceil(upper)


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


def cover_raise(session, opened, raise_to: int, presets, shove) -> str:
    """Push against shorter stacks: cover the effective stack, never our own All-in.

    Anything above the deepest villain's stack is returned uncalled, so the chips at risk match an
    All-in. The slider is preferred; otherwise the smallest preset at least as large as the target."""
    cover = math.ceil(raise_to * (1 + COVER_MARGIN))
    plan = slider_plan(cover, presets, shove)
    if plan is not None:
        return slide_raise(session, cover, *plan)
    floor = raise_to * (1 + ALLIN_DISPLAY_ERROR)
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


def press_preset(session, key: str, selected, raise_to: int) -> str:
    """Tap one labelled preset as the raise."""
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


def slide_raise(session, raise_to: int, finger_y: int, upper: int) -> str:
    """Drag the thumb from Min to the computed size; releasing it sends the bet."""
    x, y = layout.PANEL_CONFIRM
    result = swipe_at(
        session,
        (x, y),
        (x, finger_y),
        layout.SLIDER_SWIPE_MS,
        "raise",
        requested_to=raise_to,
        actual_to=raise_to,
        actual_to_exact=False,
        max_actual_to=upper,
        preset="slider",
    )
    if getattr(result, "returncode", None) != 0:
        return "raise input unconfirmed; waiting"
    session.hand.raise_panel_pending = False
    return f"raised via slider={raise_to}"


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
            image.png_from(s)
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
