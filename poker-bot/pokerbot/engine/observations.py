"""Read each frame once and feed raw observations to hand history."""

import time

from pokerbot.adapters import logging as logger
from pokerbot.adapters import storage
from pokerbot.adapters.vision import cards, image, table
from pokerbot.engine import events, game_log, raise_watch, timings
from pokerbot.poker import (
    amounts,
    bet_responses,
    call_bounds,
    hand_eval,
    limits,
    opponent_actions,
    opponent_responses,
    opponent_samples,
    players,
    tilt,
)
from pokerbot.settings import HISTORY_INTERVAL


def read_frame_table(s, size):
    """Share full-screen OCR between history and decisions, only within this exact frame.

    `size` is the launched table's: a 9-max frame re-reads the T2 note from its own crop."""
    cached = getattr(s, "__dict__", {}).get("_bot_table")
    if isinstance(cached, dict):
        return cached
    recorder = getattr(s, "_bot_timings", None)
    png, info = _read_full_frame(s)
    crop = timings.measure(
        recorder, "stack_check", table.repair_hero_stack, info["items"], png, s
    )
    label = None
    if crop is None:
        label, crop = timings.measure(
            recorder,
            "cut_check",
            table.restore_hero_label,
            info["items"],
            png,
            hero_turn(s),
        )
    timings.measure(
        recorder, "label_check", table.repair_crowded_labels, info["items"], png, size
    )
    try:
        if crop is not None:
            s._bot_balance_stack = table.balance_reading(crop)
        s._bot_hero_label = label
        s._bot_table = info
    except (AttributeError, TypeError):
        pass
    return info


def read_frame_buttons(s):
    """Full-screen OCR alone, for a fresh frame that only confirms our turn and its buttons: no
    stack or note is used there, so their crops could only delay or cancel the chosen input."""
    attributes = getattr(s, "__dict__", {})
    for name in ("_bot_table", "_bot_buttons"):
        if isinstance(attributes.get(name), dict):
            return attributes[name]
    _, info = _read_full_frame(s)
    try:
        s._bot_buttons = info
    except (AttributeError, TypeError):
        pass
    return info


def _read_full_frame(s):
    recorder = getattr(s, "_bot_timings", None)
    png = timings.measure(recorder, "png", image.png_from, s)
    return png, timings.measure(recorder, "ocr", table.read_table, png)


def balance_info(s, seat_info):
    """A separate balance-only copy: full-frame and stack-crop OCR must agree on this frame."""
    me = seat_info.get("ME", {})
    shown = me.get("shown_stack", me.get("stack"))
    step = me.get("stack_step", 1)
    comparable = amounts.bounds(shown, step) is not None
    attributes = getattr(s, "__dict__", {})
    if "_bot_balance_stack" not in attributes:
        try:
            recorder = getattr(s, "_bot_timings", None)
            png = timings.measure(recorder, "png", image.png_from, s)
            reading = timings.measure(
                recorder,
                "balance_ocr",
                table.read_balance_stack,
                png,
                s,
                comparable,
                attributes.get("_bot_hero_label"),
            )
        except IOError:
            reading = None
        try:
            s._bot_balance_stack = reading
        except (AttributeError, TypeError):
            pass
    else:
        reading = attributes["_bot_balance_stack"]
    verified = bool(
        reading is not None
        and reading[0] == shown
        and comparable
        and reading[1] == step
        and me.get("stack_exact", step == 1) == (step == 1)
    )
    return dict(seat_info, ME=dict(me), _balance_verified=verified)


def felt_covered(s):
    """table.felt_covered for a real screen; a stand-in frame without pixels is not covered."""
    return isinstance(s, image.Screen) and table.felt_covered(s)


def hero_turn(s):
    """table.our_turn for a real screen; a stand-in frame without pixels is not our turn."""
    return isinstance(s, image.Screen) and table.our_turn(s)


def seats_seen(s, launched):
    """table.seats_seen for a real screen; a stand-in frame without pixels is taken as the launched
    table, as felt_covered takes it as uncovered."""
    return table.seats_seen(s) if isinstance(s, image.Screen) else launched


def _log_felt(session, covered):
    """Name only a change: a grey or very dark theme would otherwise silence history unseen."""
    if covered != session.vision.felt_covered:
        session.vision.felt_covered = covered
        logger.safe_log(
            "history: felt sample covered, frames skipped"
            if covered
            else "history: felt sample clear again"
        )


def observe_history(session, s, args, hole, board, info=None, force=False):
    """Observe raw values without strategy caches; keep watching after our cards disappear."""
    if session.history is None or not session.hand.hole or not session.hand.history_id:
        return
    now = time.monotonic()
    current = session.history.key == session.hand.history_id
    if not force and current and now - session.history_last_at < HISTORY_INTERVAL:
        if current and session.history.hand is not None and felt_covered(s):
            session.history.hand.skip_covered()
            session.history_last_at = 0.0
        return
    info = info if info is not None else read_frame_table(s, session.table_size)
    seats = table.table_layout(session.table_size)
    hero_cards = (
        False if not hole else True if hand_eval.valid_cards(hole, []) else None
    )
    raw = table.read_history_seats(
        info["items"], seats, s, hero_cards, cache=session.vision
    )
    s._bot_call_seats = raw
    bb = info.get("bb") or args.bb
    dealer = table.dealer_seat(s, seats)
    covered = felt_covered(s)
    _log_felt(session, covered)
    at_start = (
        not board
        and bb
        and dealer in raw
        and len(raw) >= 2
        and all(
            rec["bet"] is not None
            and rec.get("bet_exact", True)
            and rec.get("cards") is True
            for rec in raw.values()
        )
        and sum(rec["bet"] for rec in raw.values()) == bb * 1.5
    )
    finished = (
        session.history.hand if session.history.key != session.hand.history_id else None
    )
    session.history.observe(
        session.hand.history_id,
        session.hand.hole,
        {
            "time": getattr(s, "__dict__", {}).get("_history_time", events.timestamp()),
            "board": board,
            "pot": info.get("pot"),
            "pot_step": info.get("pot_step", 1),
            "bb": bb,
            "dealer": dealer,
            "table_size": len(seats),
            "seat_order": [name for name, _, _ in seats],
            "actor": table.acting_seat(s, seats),
            "seats": raw,
            "at_start": bool(at_start),
            "felt_covered": covered,
        },
    )
    if not covered:
        raise_watch.check(session, s, board, raw)
    if finished is not None:
        session.finished_history = finished
        tilt.record(
            session.recent_raises,
            finished.events,
            opponent_responses.dealt_identities(
                finished.events, tilt.preflop_identities(finished.events)
            ),
        )
        if args.dry_run:
            game_log.dry_run_hand(session)
    if finished is not None and not args.dry_run:
        if opponent_responses.complete(finished.events):
            players.observe_hand(
                session.players,
                finished.events,
                opponent_responses.dealt_identities(
                    finished.events, finished.profile_ids
                ),
            )
        for identity, sample in bet_responses.collect(finished.events).items():
            record = players._record(session.players, identity)
            record["bet_responses"] = bet_responses.merge(
                record.get("bet_responses", {}), sample
            )
        for identity, sample in opponent_actions.collect(finished.events).items():
            record = players._record(session.players, identity)
            record["observed_actions"] = opponent_actions.merge(
                record.get("observed_actions", {}), sample
            )
        for identity, sample in opponent_actions.collect_after_check(
            finished.events
        ).items():
            record = players._record(session.players, identity)
            record["after_hero_check"] = opponent_actions.merge_after_check(
                record.get("after_hero_check", {}), sample
            )
        observe_deferred(session, finished)
        samples = opponent_responses.collect(finished.events)["profiles"]
        for identity, sample in samples.items():
            record = players._record(session.players, identity)
            previous = record.get("response_profile", {})
            record["response_profile"] = opponent_responses.merge(
                {identity: previous} if previous else {}, {identity: sample}
            )[identity]
        storage.save_players(session.players)
    hand = session.history.hand
    s._bot_call_conflicts = (
        ["felt_covered"]
        if covered
        else hand.pot_ledger.amount_recovery.get("conflicts", [])
        if hand is not None
        else []
    )
    s._bot_pot_conflict = bool(
        hand is not None
        and not covered
        and (hand.pot_ledger.resolved or {}).get("pot_conflict")
    )
    if hand is not None:
        current = hand.profile_ids
        changed = {
            seat
            for seat in session.opponent_seats.keys() | current.keys()
            if session.opponent_seats.get(seat) != current.get(seat)
        }
        for seat in changed:
            session.hand.stacks.pop(seat, None)
            session.hand.depth_reads.pop(seat, None)
            session.hand.depth_low = None
            before = session.opponent_seats.get(seat)
            if before:
                session.opponent_visits.pop(before, None)
        for seat in changed:
            after = current.get(seat)
            if after:
                session.opponent_visits[after] = {"seat": seat, "hands": 0}
        session.opponent_seats = dict(current)
        try:
            if not covered:
                s._bot_amounts = {
                    "hand": hand,
                    "history_id": session.hand.history_id,
                    "snapshot": hand.pot_ledger.resolved,
                }
        except (AttributeError, TypeError):
            pass
    session.history_last_at = 0.0 if covered else time.monotonic()


def observe_shown(session, s, templates, board):
    """Journal face-up opponent cards once per seat and hand: who showed what at showdown."""
    if (
        len(board) != 5
        or session.history is None
        or session.history.key != session.hand.history_id
        or session.history.hand is None
    ):
        return
    seats = table.table_layout(session.table_size)
    for seat, shown in cards.read_shown(s, templates, board, seats).items():
        if session.hand.shown.get(seat) == shown:
            continue
        session.hand.shown[seat] = shown
        events.emit_history(
            session,
            "shown_cards",
            seat=seat,
            cards=shown,
            name=session.history.hand.names.get(seat),
            board=list(board),
        )


def current_amounts(session, s):
    """Return only the observation belonging to this exact frame and current hand."""
    captured = getattr(s, "__dict__", {}).get("_bot_amounts")
    if (
        not isinstance(captured, dict)
        or not {"hand", "history_id", "snapshot"} <= captured.keys()
        or not isinstance(captured["snapshot"], dict)
        or session.history is None
        or session.history.hand is not captured["hand"]
        or session.history.key != session.hand.history_id
        or captured["history_id"] != session.hand.history_id
        or captured["snapshot"] is not captured["hand"].pot_ledger.resolved
    ):
        return None
    return captured


def _fits_display(value, step, exact):
    interval = amounts.bounds(value, step)
    return interval is not None and interval[0] <= exact <= interval[1]


CALL_MAX_ERROR = 0.01


def _precise_enough(value, step):
    return (
        type(step) is int
        and step > 0
        and type(value) is int
        and value > 0
        and step <= value * CALL_MAX_ERROR
    )


def _exact_displayed_call(ledger, money, info):
    """The exact total the Call button stands for. RST prints the total to call, our street bet plus
    the debt (12:59 2026-10-26: 'Call 120K' with 57.3K in front); both the full debt and the
    stack-capped payment are accepted. The loop turns the total into the increment."""
    if ledger is None or not info.get("call_known", True):
        return None
    obligations = money.get("obligations", {})
    costs = [row.get("call_cost") for row in obligations.values()]
    ours = money.get("street_bets", {}).get("ME")
    if (
        not costs
        or not all(limits.valid_amount(v) for v in costs)
        or not limits.valid_amount(ours)
    ):
        return None
    cost = max(costs)
    owed = max(max(0, row["street_bet"] - ours) for row in obligations.values())
    candidates = {
        value
        for value in (cost, owed)
        if cost > 0
        and _fits_display(info.get("call"), info.get("call_step"), ours + value)
    }
    if len(candidates) != 1:
        return None
    value = candidates.pop()
    return ours + value if ledger.context(value)["known"] else None


def _proven_fraction(captured, s, info):
    """The two-decimal Call label the pot proves on this captured frame (2026-12-04), else None. The
    journal snapshot must be this screen's own: a repeat the journal skipped proves nothing."""
    label = info.get("call_fraction")
    if captured is None or label is None or info.get("call_known") is not False:
        return None
    return call_bounds.fractional_call(
        captured["hand"],
        label,
        info.get("pot"),
        info.get("pot_step"),
        getattr(s, "__dict__", {}).get("_history_time"),
    )


def _missing_preflop_pot(session, s, info, captured):
    """Use only an absent pot label and an exact live Call for one big blind."""
    bb = info.get("bb")
    if (
        captured is None
        or session.table_size != 5
        or info.get("pot_read_issue") != "missing"
        or info.get("pot") is not None
        or info.get("pot_step") != 0
        or not limits.valid_amount(bb, positive=True)
        or info.get("call_known") is not True
        or info.get("call_step") != 1
        or info.get("call") != bb
        or getattr(s, "_bot_table", None) is not info
        or table.button_state(info) != "active"
        or not table.has_middle_call_label(info)
        or session.hand.aggressor
        or session.hand.street_actions
    ):
        return None
    hand = captured["hand"]
    if (
        hand.pot_ledger.permanent
        or hand.pot_ledger.errors != {"pot_unread"}
        or not hand.previous
        or hand.previous.get("seats") != getattr(s, "_bot_call_seats", None)
        or session.hand.dealer != hand.previous.get("dealer")
        or not session.hand.dealer_confirmed
    ):
        return None
    return call_bounds.preflop_pot(
        hand,
        session.hand.hole or (),
        getattr(s, "_history_time", None),
        bb,
        session.hand.position,
    )


def decision_table(session, s, info):
    """Use proven current amounts; unread labels never become inferred permission to call."""
    view, recoveries = dict(info), []
    captured = current_amounts(session, s)
    ledger = captured["hand"].pot_ledger if captured is not None else None
    ours = ledger.bets.get("ME") if ledger is not None else None

    def owed(total):
        """The ledger prices the increment; the button shows our street bet plus it."""
        if limits.valid_amount(ours) and limits.valid_amount(total) and total >= ours:
            return total - ours
        return total

    money = ledger.context(owed(info.get("call"))) if ledger is not None else {}
    call_step = info.get("call_step", 1)
    fraction = _proven_fraction(captured, s, info)
    if fraction is not None:
        recoveries.append(
            dict(
                seat=None,
                field="call",
                before=info["call_fraction"],
                value=fraction["call"],
                step=0,
                reason="fractional_call_pot_growth",
                bound=fraction["bound"],
            )
        )
        view.update(call=fraction["call"], call_step=1, call_known=True)
        money = ledger.context(owed(fraction["call"]))
    elif type(call_step) is not int or call_step != 1:
        expected = _exact_displayed_call(ledger, money, info)
        if expected is not None:
            recoveries.append(
                dict(
                    seat=None,
                    field="call",
                    before=info["call"],
                    value=expected,
                    step=call_step,
                    reason="exact_opponent_obligations",
                )
            )
            view.update(call=expected, call_step=1)
            money = ledger.context(owed(expected))
        elif not _precise_enough(info.get("call"), call_step):
            view["call_known"] = False
    pot_step = info.get("pot_step", 1)
    view["pot_upper"] = info.get("pot")
    if type(pot_step) is not int or pot_step != 1:
        exact_pot = (
            sum(money.get("contributions", {}).values()) if money.get("known") else None
        )
        reason = "exact_contribution_sum"
        if info.get("pot") is None:
            exact_pot = _missing_preflop_pot(session, s, info, captured)
            reason = "preflop_exact_bets"
        elif exact_pot is not None and not _fits_display(
            info.get("pot"), pot_step, exact_pot
        ):
            exact_pot = None
        if exact_pot is not None:
            recoveries.append(
                dict(
                    seat=None,
                    field="pot",
                    before=info["pot"],
                    value=exact_pot,
                    step=pot_step,
                    reason=reason,
                )
            )
            view.update(pot=exact_pot, pot_step=1, pot_upper=exact_pot)
        else:
            interval = amounts.bounds(info.get("pot"), pot_step)
            view["pot"], view["pot_upper"] = interval or (None, None)
    if recoveries:
        events.emit_history(session, "amount_resolution", recoveries=recoveries)
    return view


def observe_deferred(session, finished):
    """Record each deferred opponent of the finished hand once, known if its preflop proves it.

    after_decision stops at the proof, and any identity gap of the seat before it leaves the sample
    unknown, so a player who folded and then left keeps the fold. Results are journaled."""
    pending = session.pending_samples
    if not pending or pending["hand_id"] != getattr(finished, "hand_id", None):
        flush_deferred(session)
        return
    session.pending_samples = None
    completed = {}
    withdrawn = any(
        e.get("type") == "gap" and e.get("reason") == "sitting_out_contradicted"
        for e in finished.events
    )
    for seat, item in pending["seats"].items():
        result = (
            None
            if withdrawn
            else opponent_samples.after_decision(
                finished.events,
                seat,
                item["posted"],
                item["clean"],
                pending["after_seq"],
            )
        )
        vpip, pfr = result if result is not None else (None, None)
        pfr = item["pfr"] if pfr is None else pfr
        players.observe(session.players, item["identity"], vpip, pfr)
        completed[seat] = dict(profile_id=item["identity"], vpip=vpip, pfr=pfr)
    events.emit_history(
        session,
        "opponent_samples_completed",
        result_hand_id=pending["hand_id"],
        samples=completed,
    )


def flush_deferred(session):
    """A hand that never finished in view keeps its deferred opponents as unknown observations."""
    pending, session.pending_samples = session.pending_samples, None
    for item in (pending or {}).get("seats", {}).values():
        players.observe(session.players, item["identity"], None, item["pfr"])
