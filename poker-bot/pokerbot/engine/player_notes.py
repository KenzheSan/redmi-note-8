"""A bounded, opt-in note workflow; no game input while a modal may be open."""

import time

from pokerbot.adapters import android, storage
from pokerbot.adapters import logging as logger
from pokerbot.adapters.vision import cards, image, layout, table
from pokerbot.adapters.vision import player_notes as note_vision
from pokerbot.engine import actions, events
from pokerbot.poker import players, strategy
from pokerbot.settings import IO_TIMEOUT

BUDGET_SECONDS = 12.0
CLEANUP_SECONDS = 4.0
EDITOR_RESERVE_SECONDS = 5.0


def active(session):
    return bool(session.player_notes.get("attempt"))


def _candidate(session, s, board, info):
    journal = session.history
    hand = journal.hand if journal is not None else None
    if (
        hand is None
        or journal.disabled
        or journal.key != session.hand.history_id
        or table.button_state(info) == "active"
        or (s.w, s.h) != layout.SCREEN_SIZE
    ):
        return None
    snapshot = hand.previous or {}
    hero = snapshot.get("seats", {}).get("ME", {})
    if (
        not getattr(s, "_history_time", None)
        or snapshot.get("time") != s._history_time
        or snapshot.get("board") != board
        or snapshot.get("table_size") != len(layout.SEATS_5)
        or hero.get("cards") is not False
        or hero.get("badge") != "fold"
        or not any(
            e.get("type") == "input_sent" and e.get("action") == "fold"
            for e in hand.events
        )
        or not any(
            n != "ME" and r.get("cards") is True
            for n, r in snapshot.get("seats", {}).items()
        )
    ):
        return None
    visits = session.player_notes.setdefault("visits", {})
    current = {
        n: players.skeleton(r.get("name"))
        for n, r in snapshot.get("seats", {}).items()
        if n != "ME" and r.get("name")
    }
    for seat in list(visits):
        if visits[seat] != current.get(seat):
            visits.pop(seat)
    for seat, x, y in layout.SEATS_5:
        rec = snapshot.get("seats", {}).get(seat, {})
        if (
            seat in current
            and not rec.get("label")
            and visits.get(seat) != current[seat]
        ):
            return {
                "seat": seat,
                "name": current[seat],
                "avatar": (round(x * layout.K), round(y * layout.K)),
                "visible_labels": [
                    r["label"] for r in snapshot["seats"].values() if r.get("label")
                ],
            }
    return None


def _remaining(attempt):
    end = attempt.get("cleanup_deadline", attempt["deadline"])
    return min(IO_TIMEOUT, max(0.0, end - time.monotonic()))


def _tap(session, attempt, point, action, next_stage):
    timeout = _remaining(attempt)
    if timeout <= 0:
        raise actions.InputUncertain("note deadline expired before input; stopping")
    attempt["stage"] = "uncertain"
    result = actions.tap_at(session, *point, action, timeout=timeout)
    if result.returncode != 0:
        raise actions.InputUncertain(f"{action} failed; stopping without retry")
    attempt["stage"] = next_stage


def maybe_start(session, args, s, hole, board, info):
    """Only the current confirmed fold can open one profile in this hand."""
    state = session.player_notes
    if (
        not getattr(args, "auto_notes", False)
        or args.dry_run
        or hole
        or state.get("disabled")
        or active(session)
        or state.get("attempted_hand") == session.hand.history_id
        or session.stop_loss_pending
    ):
        return False
    target = _candidate(session, s, board, info)
    if target is None:
        return False
    now = time.monotonic()
    attempt = dict(
        target,
        hand=session.hand.history_id,
        started=now,
        deadline=now + BUDGET_SECONDS,
        stage="opening",
    )
    state["attempted_hand"], state["attempt"] = session.hand.history_id, attempt
    events.emit_history(session, "gap", reason="player_note_ui", certainty="unknown")
    events.emit_history(session, "player_note", status="started", seat=target["seat"])
    _tap(session, attempt, target["avatar"], "note_open", "opening")
    return True


def _abort(session, attempt, reason):
    if "cleanup_deadline" not in attempt:
        attempt["cleanup_deadline"] = time.monotonic() + CLEANUP_SECONDS
        attempt["reason"] = reason
        events.emit_history(session, "player_note", status="aborting", reason=reason)


def _finish(session, attempt, status):
    session.player_notes.setdefault("visits", {})[attempt["seat"]] = attempt["name"]
    events.emit_history(
        session,
        "player_note",
        status=status,
        seat=attempt["seat"],
        label=attempt.get("label"),
        reason=attempt.get("reason"),
        elapsed=round(time.monotonic() - attempt["started"], 3),
    )
    logger.safe_log(
        f"player note: {status} seat={attempt['seat']} label={attempt.get('label')}"
    )
    session.player_notes.pop("attempt", None)


def _frame(attempt):
    timeout = _remaining(attempt)
    if timeout <= 0:
        raise actions.InputUncertain(
            "note window could not be closed before its deadline"
        )
    s = android.grab_once(timeout=timeout)
    png = image.png_from(s)
    timeout = _remaining(attempt)
    if timeout <= 0:
        raise IOError("note frame deadline expired")
    return s, android.ocr(png, timeout=timeout)


def _on_table(session, attempt, s, items, view):
    info = {
        "items": items,
        "buttons": [
            (it["t"], it["x"], it["y"]) for it in items if it["y"] > layout.BUTTONS_Y
        ],
    }
    if view.get("occluded") is not False or table.screen_kind(info) != "table":
        return False
    if attempt["stage"] == "opening" and "cleanup_deadline" not in attempt:
        return False  # the profile may not have appeared yet
    if attempt["stage"] == "saving":
        seats = table.read_seats(items, table.table_layout(s), s)
        saved = any(rec.get("label") == attempt.get("label") for rec in seats.values())
        _finish(session, attempt, "saved" if saved else "save_unconfirmed")
    else:
        _finish(session, attempt, attempt.get("result", "cancelled"))
    return True


def _cleanup(session, attempt, view):
    if attempt["stage"] in ("closing", "cancelled", "saving"):
        # Cancel may return to a profile, which is closed exactly once below.
        if attempt["stage"] != "cancelled" or view["kind"] not in (
            "profile",
            "profile_loading",
        ):
            return
    if view["kind"] == "editor" and view.get("cancel"):
        _tap(session, attempt, view["cancel"], "note_cancel", "cancelled")
    elif view["kind"] in ("profile", "profile_loading") and view.get("close"):
        _tap(session, attempt, view["close"], "note_close", "closing")


def _edit(session, attempt, view):
    stage = attempt["stage"]
    if stage == "editing" and view.get("text") == "":
        if attempt["deadline"] - time.monotonic() < EDITOR_RESERVE_SECONDS:
            _abort(session, attempt, "not_enough_time_to_type")
            return
        try:
            attempt["label"] = storage.reserve_player_note(
                session.players, attempt["visible_labels"]
            )
        except (OSError, ValueError) as exc:
            session.player_notes["disabled"] = True
            _abort(session, attempt, "counter_unavailable")
            logger.safe_log(f"player note counter refused: {exc}")
            return
        timeout = _remaining(attempt)
        if timeout <= 0:
            _abort(session, attempt, "deadline")
            return
        attempt["stage"] = "uncertain"
        result = actions.type_note(session, attempt["label"], timeout=timeout)
        if result.returncode != 0:
            raise actions.InputUncertain("note typing failed; stopping without retry")
        attempt["stage"] = "typed"
    elif stage in ("typed", "colored"):
        if view.get("text") is not None and view["text"] != attempt["label"]:
            _abort(session, attempt, "note_text_mismatch")
        elif view.get("text") == attempt["label"]:
            if stage == "typed" and view.get("yellow"):
                _tap(session, attempt, view["yellow"], "note_yellow", "colored")
            elif (
                stage == "colored"
                and view.get("yellow_selected")
                and view.get("confirm")
            ):
                _tap(session, attempt, view["confirm"], "note_save", "saving")
    elif stage == "editing" and view.get("text"):
        _abort(session, attempt, "editor_not_empty")


def step(session, args, templates):
    """Read one bounded UI frame and perform at most one verified modal input."""
    attempt = session.player_notes["attempt"]
    if attempt["stage"] == "uncertain":
        raise actions.InputUncertain(
            "previous note input is uncertain; refusing a retry"
        )
    if session.hand.history_id != attempt["hand"]:
        _abort(session, attempt, "hand_changed")
    if time.monotonic() >= attempt["deadline"]:
        _abort(session, attempt, "deadline")
    try:
        s, items = _frame(attempt)
    except IOError:
        _abort(session, attempt, "note_capture_failed")
        return True
    view = note_vision.read(items, s)
    if time.monotonic() >= attempt["deadline"]:
        _abort(session, attempt, "deadline")
    if _on_table(session, attempt, s, items, view):
        return True
    if view["kind"] != "editor":
        hole, _, _ = cards.read_cards(s, templates)
        if strategy.valid_cards(hole, []):
            _abort(session, attempt, "new_hand_visible")
    if "cleanup_deadline" in attempt:
        _cleanup(session, attempt, view)
    elif view["kind"] == "profile" and attempt["stage"] == "opening":
        if view.get("empty") is True and view.get("add"):
            _tap(session, attempt, view["add"], "note_add", "editing")
        elif view.get("close"):
            attempt["result"] = "existing_preserved"
            _tap(session, attempt, view["close"], "note_close", "closing")
    elif view["kind"] == "editor":
        _edit(session, attempt, view)
    return True
