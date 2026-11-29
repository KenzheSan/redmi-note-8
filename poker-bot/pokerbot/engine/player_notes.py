"""A bounded note queue; no game input while a modal may be open."""

import time

from pokerbot.adapters import android, storage
from pokerbot.adapters import logging as logger
from pokerbot.adapters.vision import cards, image, layout, table
from pokerbot.adapters.vision import player_notes as note_vision
from pokerbot.engine import actions, events
from pokerbot.poker import amounts, players, strategy
from pokerbot.settings import IO_TIMEOUT

# One look at the phone costs ~1.5 s (grab 0.97 + png 0.09 + OCR 0.42, live 2026-11-13); the
# old 6 + 2 s left a closed profile unverified (9 Nov: three stops with the window still open).
BUDGET_SECONDS = 10.0
CLEANUP_SECONDS = 4.0
# Shortest cut table nickname accepted as the start of the profile name (players.MATCH_MIN_LEN).
NAME_PREFIX_MIN = 4
# The dealer chip 'Ⓓ' drawn before a nickname, as OCR reads it (skeleton letters).
DEALER_CHIP_LETTERS = ("d", "д")
# Closes of a note window nobody is working on before waiting for a person.
STRAY_CLOSE_LIMIT = 3
# Consecutive frames showing that window before a close: one frame may be a closing animation.
STRAY_SEEN_FRAMES = 2
# The profile closes within one frame after its cross (live 2026-11-13).
STRAY_CLOSE_SETTLE = 0.8
# After an unverified window, game input waits for a clear table frame at most this long.
SUSPECT_SECONDS = 20.0
# Time each remaining path needs at ~1.5 s per frame: add + editor frame + fill + check + OK,
# and fill + check frame + OK.
PROFILE_RESERVE_SECONDS = 4.5
EDITOR_RESERVE_SECONDS = 3.0
# An adb tap takes ~0.55 s (live 2026-11-13). 13.11 20:02 OK was sent with ~0.01 s left of the
# budget as its timeout: it was delivered (bot006 saved) but timed out and stopped the bot.
MIN_INPUT_SECONDS = 1.5
# Failed note frames tolerated per attempt before giving up; the deadlines still bound it.
CAPTURE_RETRIES = 1


class _Expired(Exception):
    """The note budget ran out before an input; nothing was sent."""


def active(session):
    return bool(session.player_notes.get("attempt"))


def _pending(session, snapshot):
    state = session.player_notes
    visits = state.setdefault("visits", {})
    pending = state.setdefault("pending", {})
    current = {}
    for seat, _, _ in layout.SEATS_5:
        rec = snapshot.get("seats", {}).get(seat)
        if seat == "ME" or not rec:
            continue
        if rec.get("name"):
            current[seat] = players.skeleton(rec["name"])
        elif _positive_stack(rec):
            # A nickname of symbols ('.' is shorter than any read name): seat known, no letters.
            current[seat] = ""
    pictures = state.setdefault("visited_pictures", {})
    for records in (visits, pending):
        for seat in list(records):
            if records[seat] != current.get(seat):
                records.pop(seat)
    for seat in list(pictures):
        if seat not in visits:
            pictures.pop(seat)
    for seat, name in current.items():
        # Seats without letters all share the name '': _candidate compares the visited picture.
        if snapshot["seats"][seat].get("label") or (name and visits.get(seat) == name):
            pending.pop(seat, None)
        else:
            pending.setdefault(seat, name)
    return pending


def _positive_stack(rec):
    """Only a valid display interval can prove chips remain behind."""
    interval = amounts.bounds(rec.get("stack"), rec.get("stack_step"))
    return interval is not None and interval[0] > 0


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
    ):
        return None
    pending = _pending(session, snapshot)
    # Early multiway hands provide an opportunity, not a guaranteed time window.
    excluded = hand.folded | hand.pot_ledger.folded | hand.pot_ledger.all_in
    can_act = sum(
        seat != "ME"
        and rec.get("cards") is True
        and rec.get("badge") not in ("allin", "fold")
        and _positive_stack(rec)
        and seat not in excluded
        for seat, rec in snapshot.get("seats", {}).items()
    )
    if len(board) not in (0, 3) or can_act < 2 or not pending:
        return None
    for seat, name in pending.items():
        picture = seat_picture = None
        if name:
            # A garbled nickname may still be the profile's player by the seat's own picture
            # (29.11 'Апека!' for 'Алексей Бог...'); a plain silhouette stays None.
            seat_picture = note_vision.seat_avatar(s, seat)
        else:
            # No letters or digits to compare with the profile: only the seat's own picture
            # can identify it. A plain picture (default silhouette) is skipped, not waited on.
            picture = note_vision.seat_avatar(s, seat)
            visited = session.player_notes.get("visited_pictures", {}).get(seat)
            if picture is None or note_vision.same_avatar(picture, visited):
                continue
        _, x, y = next(row for row in layout.SEATS_5 if row[0] == seat)
        return {
            "seat": seat,
            "name": name,
            "picture": picture,
            "seat_picture": seat_picture,
            # The dealer chip before the nickname reads as a letter ('DArslan®', 29.11).
            "dealer": seat == snapshot.get("dealer"),
            "avatar": (round(x * layout.K), round(y * layout.K)),
            "visible_labels": [
                r["label"] for r in snapshot["seats"].values() if r.get("label")
            ],
        }
    return None


def _same_player(profile_name, table_name):
    """The seat shows a cut nickname ('Loc P...'), the profile the longer one ('Loc Pham').

    Only the table name may be the shorter one: a longer table name never matches a shorter
    profile, so a neighbour 'Alex' is not taken for the seat's 'Alexandr...'."""
    profile = players.skeleton(profile_name)
    if not profile:
        return False
    # 13.11 'бродяга' read as 'бродята' on the table: one misread letter, as players.same_player.
    # 13.11 20:20 the dealer chip hid the first letter of the cut 'Комму...' ('DOMMY.*'): a cut
    # name may also differ from the start of the profile name by one letter.
    start = profile[: len(table_name)]
    return (
        profile == table_name
        or players.same_player(profile, table_name)
        or (len(table_name) >= NAME_PREFIX_MIN and start == table_name)
        or (
            len(table_name) >= NAME_PREFIX_MIN + 1
            and players.same_player(start, table_name)
        )
    )


def _identified_note(attempt, view, s):
    """The profile's note fields once it is proven to be the attempt's player.

    False: another player's profile. None: not proven yet (loading). A table name with
    letters is compared by name; a seat without one ('.', '...') only by its picture."""
    if attempt.get("picture") is None:
        if view["kind"] != "profile":
            return None
        return view if _named_match(attempt, view, s) else False
    unnamed = view.get("unnamed") or {}
    loaded = view["kind"] == "profile" or bool(unnamed)
    shown = note_vision.profile_avatar(s)
    if shown is None:
        return None  # a plain placeholder: the picture has not loaded yet
    if not note_vision.same_avatar(attempt["picture"], shown):
        return False if loaded else None
    if view["kind"] == "profile":
        return view
    return dict(unnamed, close=view["close"]) if unnamed else None


def _named_match(attempt, view, s):
    """A named seat's profile: by name, at the dealer seat also without the chip's letter, or by
    the seat's own picture taken before the tap (the agreed 13.11 avatar proof; 29.11: 105 of 135
    cancels were the right player under a misread nickname)."""
    name = attempt["name"]
    names = [name]
    if attempt.get("dealer") and name[:1] in DEALER_CHIP_LETTERS:
        names.append(name[1:])
    if any(_same_player(view.get("name"), candidate) for candidate in names):
        return True
    return note_vision.same_avatar(
        attempt.get("seat_picture"), note_vision.profile_avatar(s)
    )


def _close_control(view):
    """(point, action) closing a recognised note window, or None."""
    if view["kind"] == "editor" and view.get("cancel"):
        return view["cancel"], "note_cancel"
    if view["kind"] in ("profile", "profile_loading") and view.get("close"):
        return view["close"], "note_close"
    return None


def _remaining(attempt, until=None):
    end = until or attempt.get("cleanup_deadline", attempt["deadline"])
    return min(IO_TIMEOUT, max(0.0, end - time.monotonic()))


def _absolute(attempt):
    return attempt["started"] + BUDGET_SECONDS + CLEANUP_SECONDS


def _verification_deadline(attempt):
    """Read back a delivered close/save without exceeding the absolute UI budget."""
    absolute = _absolute(attempt)
    return min(
        absolute,
        time.monotonic() + CLEANUP_SECONDS,
        attempt.get("cleanup_deadline", absolute),
    )


def _measure(attempt, phase, call, *args, **kwargs):
    started = time.monotonic()
    try:
        return call(*args, **kwargs)
    finally:
        timings = attempt.setdefault("timings", {})
        timings[phase] = timings.get(phase, 0.0) + time.monotonic() - started


def _tap(session, attempt, point, action, next_stage, *, until=None):
    """One input with a timeout it can meet; too little time ends the attempt without input."""
    timeout = _remaining(attempt, until)
    if timeout < MIN_INPUT_SECONDS:
        raise _Expired(action)
    attempt["stage"] = "uncertain"
    result = _measure(
        attempt, "input", actions.tap_at, session, *point, action, timeout=timeout
    )
    if result.returncode != 0:
        raise actions.InputUncertain(f"{action} failed; stopping without retry")
    attempt["stage"] = next_stage
    if next_stage in ("saving", "closing", "cancelled"):
        attempt["cleanup_deadline"] = _verification_deadline(attempt)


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
        or session.balance_pending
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
        frames=0,
        timings={
            phase: 0.0
            for phase in ("capture", "encode", "ocr", "vision", "input", "reserve")
        },
    )
    state["attempted_hand"], state["attempt"] = session.hand.history_id, attempt
    events.emit_history(session, "gap", reason="player_note_ui", certainty="unknown")
    events.emit_history(session, "player_note", status="started", seat=target["seat"])
    _tap(session, attempt, target["avatar"], "note_open", "opening")
    return True


# Refusals decided on the profile itself: keep that frame (13.11 'бродяга' twice, no shot).
SHOT_REASONS = ("profile_identity_changed", "profile_note_unconfirmed")


def _abort(session, attempt, reason):
    if "cleanup_deadline" not in attempt:
        attempt["cleanup_deadline"] = _verification_deadline(attempt)
        attempt["reason"] = reason
        shot = {}
        if reason in SHOT_REASONS:
            # _frame encoded the frame this refusal was read from to SHOT_PNG.
            shot = {"shot": storage.keep_debug(f"note-{reason}")}
        events.emit_history(
            session, "player_note", status="aborting", reason=reason, **shot
        )


def _finish(session, attempt, status):
    pending = session.player_notes.setdefault("pending", {})
    name = pending.pop(attempt["seat"], None)
    if status in ("saved", "existing_preserved"):
        session.player_notes.setdefault("visits", {})[attempt["seat"]] = attempt["name"]
        if attempt.get("picture") is not None:
            session.player_notes.setdefault("visited_pictures", {})[attempt["seat"]] = (
                attempt["picture"]
            )
    elif name == attempt["name"]:
        pending[attempt["seat"]] = name
    elapsed = round(time.monotonic() - attempt["started"], 3)
    timings = {
        key: round(value, 3) for key, value in attempt.get("timings", {}).items()
    }
    events.emit_history(
        session,
        "player_note",
        status=status,
        seat=attempt["seat"],
        label=attempt.get("label"),
        reason=attempt.get("reason"),
        elapsed=elapsed,
        frames=attempt.get("frames", 0),
        timings=timings,
    )
    detail = " ".join(f"{key}={value:.3f}s" for key, value in timings.items())
    logger.safe_log(
        f"player note: {status} seat={attempt['seat']} label={attempt.get('label')} "
        f"elapsed={elapsed:.3f}s frames={attempt.get('frames', 0)} {detail}"
    )
    session.player_notes.pop("attempt", None)


def _frame(attempt):
    timeout = _remaining(attempt)
    if timeout <= 0:
        raise _Expired("capture")
    attempt["frames"] = attempt.get("frames", 0) + 1
    s = _measure(attempt, "capture", android.grab_once, timeout=timeout)
    png = _measure(attempt, "encode", image.png_from, s)
    timeout = _remaining(attempt)
    if timeout <= 0:
        raise _Expired("ocr")
    return s, _measure(attempt, "ocr", android.ocr, png, timeout=timeout)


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


STAGE_AFTER = {"note_cancel": "cancelled", "note_close": "closing"}


def _cleanup(session, attempt, view):
    if attempt["stage"] in ("closing", "cancelled", "saving"):
        # Cancel may return to a profile, which is closed exactly once below.
        if attempt["stage"] != "cancelled" or view["kind"] not in (
            "profile",
            "profile_loading",
        ):
            return
    control = _close_control(view)
    if control is not None:
        point, action = control
        _tap(session, attempt, point, action, STAGE_AFTER[action])


def _edit(session, attempt, view):
    stage = attempt["stage"]
    if stage == "editing" and view.get("text") == "":
        if not all(view.get(control) for control in ("yellow", "confirm", "cancel")):
            _abort(session, attempt, "editor_controls_unconfirmed")
            return
        if attempt["deadline"] - time.monotonic() < EDITOR_RESERVE_SECONDS:
            _abort(session, attempt, "not_enough_time_to_type")
            return
        try:
            attempt["label"] = _measure(
                attempt,
                "reserve",
                storage.reserve_player_note,
                session.players,
                attempt["visible_labels"],
            )
        except (OSError, ValueError) as exc:
            session.player_notes["disabled"] = True
            _abort(session, attempt, "counter_unavailable")
            logger.safe_log(f"player note counter refused: {exc}")
            return
        if attempt["deadline"] - time.monotonic() < EDITOR_RESERVE_SECONDS:
            _abort(session, attempt, "not_enough_time_to_type")
            return
        timeout = _remaining(attempt)
        if timeout <= 0:
            _abort(session, attempt, "deadline")
            return
        attempt["stage"] = "uncertain"
        result = _measure(
            attempt,
            "input",
            actions.fill_note,
            session,
            attempt["label"],
            timeout=timeout,
        )
        if result.returncode != 0:
            raise actions.InputUncertain("note fill failed; stopping without retry")
        attempt["stage"] = "filled"
    elif stage == "filled":
        if view.get("text") is not None and view["text"] != attempt["label"]:
            _abort(session, attempt, "note_text_mismatch")
        elif view.get("text") == attempt["label"]:
            if view.get("yellow_selected") and view.get("confirm"):
                # OK ends the work like a close: it may use the cleanup budget, while the
                # readback after it keeps its own bounded verification time.
                _tap(
                    session,
                    attempt,
                    view["confirm"],
                    "note_save",
                    "saving",
                    until=_absolute(attempt) - CLEANUP_SECONDS / 2,
                )
            elif view.get("yellow_selected") is False:
                _abort(session, attempt, "note_color_unconfirmed")
    elif stage == "editing" and view.get("text"):
        _abort(session, attempt, "editor_not_empty")


def step(session, args, templates):
    """Read one bounded frame; only text+color may form a composite modal input.

    A spent budget ends the attempt without input: the bot no longer stops behind the window
    (9 Nov), and game input waits for a clear table frame (close_stray)."""
    attempt = session.player_notes["attempt"]
    try:
        return _step(session, attempt, templates)
    except _Expired:
        attempt.setdefault("reason", "deadline")
        _finish(session, attempt, "window_unverified")
        session.player_notes["window_suspect"] = time.monotonic()
        return True


def _step(session, attempt, templates):
    if attempt["stage"] == "uncertain":
        raise actions.InputUncertain(
            "previous note input is uncertain; refusing a retry"
        )
    if session.hand.history_id != attempt["hand"]:
        _abort(session, attempt, "hand_changed")
    if time.monotonic() >= attempt["deadline"]:
        _abort(session, attempt, "deadline")
    if _remaining(attempt) <= 0:
        raise _Expired("step")
    try:
        s, items = _frame(attempt)
    except IOError:
        # 13.11 ALEX 20:12 and Салимхан 19:57: one slow or failed screencap (~2 s) ended the
        # attempt; the same player was saved on the next try. One failure is retried.
        attempt["capture_failures"] = attempt.get("capture_failures", 0) + 1
        if attempt["capture_failures"] > CAPTURE_RETRIES:
            _abort(session, attempt, "note_capture_failed")
        return True
    view = _measure(attempt, "vision", note_vision.read, items, s)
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
    elif (
        view["kind"] in ("profile", "profile_loading") and attempt["stage"] == "opening"
    ):
        note = _identified_note(attempt, view, s)
        if note is False:
            _abort(session, attempt, "profile_identity_changed")
            _cleanup(session, attempt, view)
        elif note is None:
            pass  # still loading: the deadline bounds the wait
        elif note.get("empty") is True and note.get("add"):
            if attempt["deadline"] - time.monotonic() < PROFILE_RESERVE_SECONDS:
                _abort(session, attempt, "not_enough_time_to_open_editor")
                _cleanup(session, attempt, view)
                return True
            _tap(session, attempt, note["add"], "note_add", "editing")
        elif note.get("close"):
            if note.get("label"):
                attempt["result"] = "existing_preserved"
            else:
                _abort(session, attempt, "profile_note_unconfirmed")
            _tap(session, attempt, note["close"], "note_close", "closing")
    elif view["kind"] == "editor":
        _edit(session, attempt, view)
        if "cleanup_deadline" in attempt:
            _cleanup(session, attempt, view)
    return True


def close_stray(session, args, s, items):
    """Close a profile or note editor that no attempt owns; True blocks game input this frame.

    13.11: with a profile open the frame still classified as "table" and the bot sat behind the
    window. A close needs the window on STRAY_SEEN_FRAMES consecutive frames; after an
    unverified window, an occluded but unrecognised frame also blocks input until a clear one."""
    state = session.player_notes
    view = note_vision.read(items, s)
    control = _close_control(view)
    if control is None:
        state.pop("stray_seen", None)
        if view.get("occluded") is False:
            for key in ("stray_closes", "stray_reported", "window_suspect"):
                state.pop(key, None)
            return False
        return _suspect_blocks(state)
    state["stray_seen"] = state.get("stray_seen", 0) + 1
    closes = state.get("stray_closes", 0)
    if args.dry_run or closes >= STRAY_CLOSE_LIMIT:
        if not state.get("stray_reported"):
            state["stray_reported"] = True
            _report_stuck(view, closes)
        return True
    if state["stray_seen"] < STRAY_SEEN_FRAMES:
        return True
    point, action = control
    state["stray_closes"], state["stray_seen"] = closes + 1, 0
    state["window_suspect"] = time.monotonic()
    events.emit_history(session, "gap", reason="player_note_ui", certainty="unknown")
    logger.safe_log(f"note window {view['kind']} open; {action} at {point}")
    result = actions.tap_at(session, *point, action, timeout=IO_TIMEOUT)
    if result.returncode != 0:
        raise actions.InputUncertain(f"{action} failed; stopping without retry")
    time.sleep(STRAY_CLOSE_SETTLE)
    return True


def recover_timeout(session):
    """A timed-out note tap: end the attempt without retry and no more notes this session.

    The window may stay open: game input waits for a clear table frame (close_stray)."""
    state = session.player_notes
    attempt = state.get("attempt")
    if attempt is not None:
        attempt["reason"] = "input_timeout"
        _finish(session, attempt, "window_unverified")
    state["disabled"] = True
    state["window_suspect"] = time.monotonic()


def _suspect_blocks(state):
    """Hold game input while a window we could not verify closed may still cover the table."""
    since = state.get("window_suspect")
    if since is None:
        return False
    if time.monotonic() - since < SUSPECT_SECONDS:
        return True
    state.pop("window_suspect", None)
    logger.safe_log("note window unverified; no clear table frame, resuming play")
    return False


def _report_stuck(view, closes):
    """One line Monitor filters ('still open') and the frame, already encoded to SHOT_PNG."""
    shot = storage.keep_debug("note-window-stuck")
    logger.safe_log(
        f"note window {view['kind']} still open after {closes} closes; "
        f"waiting without input; shot {shot}"
    )
