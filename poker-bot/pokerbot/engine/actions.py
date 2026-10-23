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


class InputUncertain(RuntimeError):
    """An input may already have reached the phone and must never be retried."""


def tap_at(
    session, x: int, y: int, action: str, **details: object
) -> subprocess.CompletedProcess:
    try:
        result = android.tap(x, y)
    except subprocess.TimeoutExpired as exc:
        try:
            events.emit_history(
                session,
                "gap",
                reason="input_unconfirmed",
                action=action,
                certainty="unknown",
                coordinates=[x, y],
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
                    session, "input_sent", action=action, coordinates=[x, y], **details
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
    expected_cards: Optional[Tuple[Tuple[str, ...], Tuple[str, ...]]] = None,
    templates: Sequence[dict] = (),
) -> str:
    """Select a known preset within the approved target; never confirm an unread selected amount."""
    if (
        not strategy.valid_amount(raise_to, positive=True)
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
    session.hand.raise_panel_pending = True
    time.sleep(0.5)
    opened = android.grab()
    png = image.png_from(opened)
    presets = table.read_panel(png)
    if not table.confirmed_panel(presets):
        return f"panel not confirmed; waiting without input; shot {storage.keep_debug('panel-not-opened')}"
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
    shove = presets.get("allin")
    sizes = {
        k: v
        for k, v in presets.items()
        if (k == "allin" if allin else k not in ("cancel", "allin"))
        and strategy.valid_amount(v[0], positive=True)
        and strategy.valid_amount(getattr(v, "max_amount", v[0]), positive=True)
        and getattr(v, "max_amount", v[0]) <= limit
        # Rounding up must never reach our whole stack: that preset is an All-in in disguise.
        and (allin or shove is None or getattr(v, "max_amount", v[0]) < shove[0])
    }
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
