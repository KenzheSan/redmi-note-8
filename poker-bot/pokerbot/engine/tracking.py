"""Track hand boundaries, effective stacks and opponent samples."""

import datetime
import itertools
import time

from pokerbot.adapters import storage
from pokerbot.adapters.vision import table
from pokerbot.engine import events, game_log, observations
from pokerbot.poker import (
    amounts,
    forced_bets,
    hand_eval,
    history_events,
    limits,
    opponent_responses,
    opponent_samples,
    players,
    pots,
    ranges,
)

UNCLEAR_SEATS_MAX = 3


def track_hand(
    session, hole, board=None, dealer=None, *, observation=None, occupied=None
):
    """Track cards immediately and confirm dealer-only boundaries on distinct frames.
    Partial/unknown cards and a single missing frame never wipe the preflop aggressor flag.
    Pass the same frame object to every tracking/position call for that observation."""
    token = object() if observation is None else observation
    if session.hand.tracking_observation is token:
        return False
    session.hand.tracking_observation = token
    if not hand_eval.valid_cards(hole, []):
        session.hand.empty_frames = (
            session.hand.empty_frames + 1 if not hole and board == [] else 0
        )
        if session.hand.empty_frames >= 2:
            session.hand.between_hands = True
        return False
    session.hand.empty_frames = 0
    known_board = board_started(board)
    if known_board and session.hand.start_pending:
        commit_start(session)
    new_cards = tuple(hole) != session.hand.hole
    if not new_cards and board and hand_eval.valid_cards(hole, board):
        session.hand.board_seen = True
    dealer_changed = False
    if not new_cards and not session.hand.between_hands and board == []:
        dealer_changed = _observe_dealer(session, dealer, token, occupied)
    if new_cards or session.hand.between_hands or dealer_changed:
        confirmed_dealer = session.hand.dealer_candidate if dealer_changed else None
        commit_start(session)
        _missing_current_result(session, "start_unconfirmed")
        if known_board:
            _discard_result_start(session, "joined_postflop")
        session.hand.hole, session.hand.aggressor, session.hand.observed = (
            tuple(hole),
            False,
            False,
        )
        (
            session.hand.start_pending,
            session.hand.start_candidate,
            session.hand.stacks,
            session.hand.eff,
            session.hand.eff_bb,
        ) = not known_board, None, {}, None, None
        session.chips_candidate = None
        session.hand.depth_reads, session.hand.depth_low = {}, None
        session.hand.depth_resets_seen = 0
        session.hand.hero_stack_floor = None
        session.hand.street_actions = {}
        session.hand.preflop_limp = False
        session.hand.small_pair_limp = False
        session.hand.called_preflop_to = None
        session.hand.flop_float = None
        session.hand.prev_dealer = session.hand.dealer
        session.hand.seen_at = time.monotonic()
        session.hand.position = None
        session.hand.dealer, session.hand.between_hands = (
            dealer if board == [] else None,
            False,
        )
        session.hand.dealer_candidate = confirmed_dealer
        session.hand.dealer_confirmed = dealer_changed
        session.hand.dealer_uncertain = None
        session.hand.board_seen = bool(board) and hand_eval.valid_cards(hole, board)
        if confirmed_dealer is not None:
            confirmed_dealer["new_hand"] = False
            confirmed_dealer["initial"] = True
            confirmed_dealer["first_seen"] = session.hand.seen_at
        elif board == []:
            _observe_dealer(session, dealer, token)
        session.hand.history_id = session.hand.history_id + 1
        session.hand.raise_aggressor_before = None
        session.hand.raise_panel_pending = False
        session.hand.raise_watch = None
        session.hand.raised_board = None
        session.hand.capped_pair_bet_board = None
        session.hand.bet_delivered_board = None
        session.hand.flop_air_cbet_board = None
        session.hand.multiway_draw_board = None
        session.hand.size_cancel_board = None
        session.hand.shown = {}
        session.pre_sig = None
        return True
    return False


DEALER_SETTLE_SECONDS = 2.5
DEALER_INITIAL_SECONDS = 5.0
DEALER_CONFIRM_SECONDS = 5.0
BALANCE_BREAK_BB = 2


def occupied_reader(session, s):
    """Seats with a player on this frame, read only if a dealer-only boundary needs them."""
    return lambda: table.occupied(s, table.table_layout(session.table_size))


def _observe_dealer(session, dealer, observation, occupied=None):
    """Return a dealer-only hand boundary after two agreeing frames, retaining only one candidate.
    While we are still playing, a chip may move because the dealer left: 23:46:00 3s3h and 10:27:41
    3s3d were each split in two, which lost the start of the 157000 pot from hands.csv."""
    hand = session.hand
    if dealer is None:
        return False
    previous = hand.dealer_candidate
    if previous is not None and previous["observation"] is observation:
        if previous["dealer"] == dealer:
            return previous["new_hand"]
        hand.dealer_candidate = None
        return False
    now = time.monotonic()
    agrees = (
        previous is not None
        and previous["dealer"] == dealer
        and now - previous["last_seen"] <= DEALER_CONFIRM_SECONDS
    )
    candidate = {
        "dealer": dealer,
        "observation": observation,
        "confirmed": agrees,
        "first_seen": previous["first_seen"] if agrees else now,
        "last_seen": now,
        "initial": (
            previous["initial"]
            if agrees
            else now - hand.seen_at <= DEALER_INITIAL_SECONDS and not hand.board_seen
        ),
        "new_hand": False,
    }
    hand.dealer_candidate = candidate
    if dealer == hand.dealer:
        if agrees:
            hand.dealer_confirmed = True
        return False
    if not agrees:
        return False
    preflop_action = hand.street_actions.get(0)
    if not hand.board_seen and (
        hand.dealer is None
        or (
            preflop_action != "fold"
            and (
                candidate["initial"]
                or preflop_action in ("check", "call", "raise", "allin")
                or (occupied is not None and hand.dealer not in occupied())
            )
        )
    ):
        if hand.dealer is not None and (hand.position is not None or hand.observed):
            hand.dealer_uncertain = "dealer_changed_after_position"
        hand.dealer = dealer
        hand.dealer_confirmed = True
        return False
    candidate["new_hand"] = True
    return True


def dealt_seats(session):
    """Seats seen in this deal with cards, an action badge or chips in front, plus ours.

    A folded player shows cards earlier or a fold badge later; a seated player sitting out never shows
    any of them during the deal. None without this hand's journal, so the frame decides as before."""
    hand = session.history.hand if session.history is not None else None
    if hand is None or session.history.key != session.hand.history_id:
        return None
    return history_events.dealt_seats(hand.events)


def blind_button(session):
    """The button proven by this deal's posted blinds (first frame that proves it), or None."""
    hand = session.history.hand if session.history is not None else None
    if hand is None or session.history.key != session.hand.history_id:
        return None
    return forced_bets.first_blind_button(hand.events, dealt_seats(session) or set())


def hand_position(session, s, board, *, observation=None):
    """Fix position only with a confirmed dealer; a pending change waits for the next normal frame.
    Early dealer movement updates the current hand without rewriting an already fixed position."""
    if board:
        return (
            session.hand.position
            if session.hand.position is not None
            else table.position(
                s,
                table.table_layout(session.table_size),
                dealt=dealt_seats(session),
                dealer=blind_button(session),
            )
        )
    seats = table.table_layout(session.table_size)
    dealer = table.dealer_seat(s, seats)
    token = s if observation is None else observation
    if _observe_dealer(session, dealer, token, occupied_reader(session, s)):
        return None
    button = blind_button(session)
    if button is not None:
        if session.hand.position is None:
            session.hand.position = table.position(
                s, seats, dealt=dealt_seats(session), dealer=button
            )
        return session.hand.position
    if dealer is None:
        if session.hand.street_actions.get(0) == "fold":
            return None
        return session.hand.position
    if dealer != session.hand.dealer or not session.hand.dealer_confirmed:
        return None
    if session.hand.position is not None:
        return session.hand.position
    settling = time.monotonic() - session.hand.seen_at < DEALER_SETTLE_SECONDS
    if settling and dealer == session.hand.prev_dealer:
        return None
    session.hand.position = table.position(s, seats, dealt=dealt_seats(session))
    return session.hand.position


def _shown_chips(me):
    """Stack and bet as displayed (possibly rounded), falling back to the exact fields. An unread bet
    stays None: it must not become a zero in a starting total."""
    return me.get("shown_stack", me.get("stack")), me.get("shown_bet", me.get("bet"))


def _chip_read(info):
    """Return the displayed total and its known interval, never treating missing precision as exact."""
    me = info.get("ME", {})
    values = _shown_chips(me)
    intervals = []
    for field, value in zip(("stack", "bet"), values):
        step = me.get(field + "_step")
        exact = me.get(field + "_exact")
        if step is None:
            if exact is False or me.get(field) != value:
                return None
            step = 1
        if (exact is True and step != 1) or (exact is False and step == 1):
            return None
        interval = amounts.bounds(value, step)
        if interval is None:
            return None
        intervals.append(interval)
    low, high = (sum(interval[i] for interval in intervals) for i in (0, 1))
    if low <= 0:
        return None
    return sum(values), (low, high)


def _observe_chips(session, info, bb, pos, observation, *, board=()):
    """Confirm compatible intervals from separate frames in one hand, street, blind level and position.
    Pass the frame itself as observation; repeated calls with that object cannot confirm a read.
    Without a frame token, only distinct info objects count as separate observations."""
    if info.get("_balance_verified") is False:
        session.balance_pending = True
        if _shown_chips(info.get("ME", {}))[0] is None:
            return None
        session.chips_candidate = None
        session.hand.start_candidate = None
        return None
    read = _chip_read(info)
    if read is None:
        session.chips_candidate = None
        return None
    shown, interval = read
    token = info if observation is None else observation
    scope = session.hand.history_id, bb, pos, tuple(board)
    previous = session.chips_candidate
    if previous is not None and previous["observation"] is token:
        if previous["scope"] == scope and previous["read_bounds"] == interval:
            return previous
        session.chips_candidate = None
        return None
    confirmed = False
    overlap = interval
    if previous is not None and previous["scope"] == scope:
        overlap = (
            max(previous["bounds"][0], interval[0]),
            min(previous["bounds"][1], interval[1]),
        )
        confirmed = overlap[0] <= overlap[1]
        if not confirmed:
            overlap = interval
    candidate = {
        "scope": scope,
        "observation": token,
        "read_bounds": interval,
        "bounds": overlap,
        "shown": min(max(shown, overlap[0]), overlap[1]),
        "confirmed": confirmed,
    }
    session.chips_candidate = candidate
    return candidate


def check_balance(session, info, *, bb=None, pos=None, observation=None, board=()):
    """Verify current-street chip readings without comparing them to a session loss limit.
    Startup, a changed blind level and recovery from conflicting OCR need separate agreeing frames.
    Ordinary verified balances may rise or fall by any amount without suspending play."""
    needs_verification = session.balance_bb != bb
    if not limits.valid_amount(bb, positive=True):
        return False
    candidate = _observe_chips(session, info, bb, pos, observation, board=board)
    if candidate is None:
        if needs_verification:
            session.balance_pending = True
        return not needs_verification and not session.balance_pending
    if needs_verification or session.balance_pending:
        if not candidate["confirmed"]:
            session.balance_pending = True
            return False
        previous_bb = session.balance_bb
        session.balance_bb = bb
        if previous_bb is not None and previous_bb != bb:
            events.emit_history(
                session,
                "balance_reset",
                reason="limit_changed",
                previous_bb=previous_bb,
                bb=bb,
                balance=candidate["shown"],
                balance_bounds=list(candidate["bounds"]),
                samples=2,
            )
    session.balance_pending = False
    return True


def effective_stack(info, in_hand):
    """Chips that can still be played between us and the deepest opponent in the hand: everyone's stack
    behind plus what they already have in front this street. An unread opponent (an action badge hides
    the first digits) only matters while every read one is shorter than us; then the depth is None - an
    unknown depth must never look short (that would allow an All-in)."""
    me = info.get("ME", {})
    if (
        not limits.valid_amount(me.get("stack"))
        or not limits.valid_amount(me.get("bet", 0))
        or not in_hand
    ):
        return None
    ours = me["stack"] + me.get("bet", 0)
    totals, unread = [], False
    for seat in in_hand:
        rec = info.get(seat, {})
        if not limits.valid_amount(rec.get("stack")) or not limits.valid_amount(
            rec.get("bet", 0)
        ):
            unread = True
            continue
        totals.append(rec["stack"] + rec.get("bet", 0))
    if unread and (not totals or max(totals) < ours):
        return None
    return min(ours, max(totals))


DEPTH_MAX_ERROR = 0.01


def _depth_amount(rec, field):
    """The exact amount, else the lowest chips a fine-grained rounded label can stand for, else None."""
    if limits.valid_amount(rec.get(field)):
        return rec[field]
    value, step = rec.get("shown_" + field), rec.get(field + "_step")
    if (
        not limits.valid_amount(value, positive=True)
        or not limits.valid_amount(step, positive=True)
        or step > value * DEPTH_MAX_ERROR
    ):
        return None
    interval = amounts.bounds(value, step)
    return interval[0] if interval else None


def reject_impossible_own_stack(session, me):
    """Within a hand our chips behind only move into our own bet in front, so stack + bet never falls
    below the stack behind of an earlier frame. A lower exact read is OCR noise: 114K read as '4' on
    our turn (13.11 11:41) made the depth 4 and checked a flopped full house three streets. Such a
    stack is unread; an unread own bet leaves the read unchecked."""
    if not me:
        return
    floor = session.hand.hero_stack_floor
    stack, bet = me.get("stack"), me.get("bet")
    if (
        floor is not None
        and limits.valid_amount(stack)
        and limits.valid_amount(bet)
        and stack + bet < floor
    ):
        events.emit_history(
            session,
            "gap",
            reason="own_stack_impossible",
            certainty="unknown",
            seat="ME",
            stack=stack,
            bet=bet,
            floor=floor,
        )
        me["stack"] = me["shown_stack"] = None
        return
    low = _depth_amount(me, "stack")
    if low is not None:
        session.hand.hero_stack_floor = low


def board_started(board):
    """One recognised board card proves the flop; only unread symbols stay unknown."""
    return any(card in hand_eval.DECK for card in board or ())


def hero_stack_low(seat_info):
    """Our own stack behind: exact, or the lowest chips of a fine K/M label; else None."""
    return _depth_amount((seat_info or {}).get("ME") or {}, "stack")


def heads_up_stack_behind(seat_info, opponent):
    """Current effective stack behind, using exact or fine rounded frame amounts."""
    ours = hero_stack_low(seat_info)
    theirs = _depth_amount(seat_info.get(opponent, {}), "stack")
    if ours is None or theirs is None:
        return None
    return min(ours, theirs)


def call_increment(shown, me):
    """The chips we add to call. RST prints the total to call ('Call 120K' with our 57.3K in front,
    12:59 2026-10-26); strategy and the pot ledger expect the increment. A rounded own bet counts at
    its lowest chips, so the increment is never understated; an unread own bet keeps the shown total."""
    own = _depth_amount(me or {}, "bet")
    if not limits.valid_amount(shown, positive=True) or not own or own >= shown:
        return shown
    return shown - own


def called_this_street(called_to, board, call, shown_call, me=None):
    """Our Call on this street reached the table and someone raised after it.

    called_to = (board, shown total, its step) of the Call we sent; me is our seat record. Our chips
    in front must reach that whole total, so a lost Call that leaves only an earlier bet of ours
    proves nothing (review 2026-11-18), and the shown total must now be higher. Both checks compare
    display intervals: call_increment takes our rounded bet at its lowest chips, so 4495 in front of a
    4500 label hid 8 of 11 delivered calls (review 2026-12-24)."""
    if not called_to or not board or tuple(called_to[0]) != tuple(board):
        return False
    _, paid, step = called_to
    if not (
        limits.valid_amount(paid, positive=True)
        and limits.valid_amount(call, positive=True)
        and limits.valid_amount(shown_call, positive=True)
        and call < shown_call
    ):
        return False
    paid_low, paid_high = amounts.bounds(paid, step) or (paid, paid)
    front = shown_call - call
    me = me or {}
    bet = me.get("bet") if limits.valid_amount(me.get("bet")) else me.get("shown_bet")
    ours = amounts.bounds(bet, me.get("bet_step", 1))
    front_high = max(front, ours[1]) if ours else front
    return front_high >= paid_low and shown_call > paid_high


def label_grew(paid, step, shown_call, shown_step):
    """The Call label is proven higher than the one we paid; 12 360 read again as 12.4K is not."""
    if not limits.valid_amount(paid, positive=True) or not limits.valid_amount(
        shown_call, positive=True
    ):
        return False
    paid_high = (amounts.bounds(paid, step) or (paid, paid))[1]
    shown = amounts.bounds(shown_call, shown_step)
    return shown is not None and shown[0] > paid_high


def count_delivered_calls(hand, board, called, call, info):
    """How many Calls of ours on this street reached the table and were raised after.

    called is called_this_street for hand.called_to. Every delivered call has a higher label, so the
    same one read on several frames counts once; a lost call and another board count nothing. With
    our bet unread the Call label is the whole debt; the turn came back to a higher label, so the
    call was delivered (review 2026-12-25)."""
    calls = tuple(c for c in hand.delivered_calls if c[0] == tuple(board))
    if not called and hand.called_to and hand.called_to[0] == tuple(board):
        _, paid, step = hand.called_to
        called = label_grew(paid, step, info["call"], info.get("call_step", 1)) and (
            limits.valid_amount(call, positive=True) and call >= info["call"]
        )
    if called and hand.called_to not in calls:
        calls += (hand.called_to,)
    hand.delivered_calls = calls
    return len(calls)


def table_context(session, s, items):
    """Seats info, opponent seats in the hand, and our effective stack from one full-screen OCR."""
    seats = table.table_layout(session.table_size)
    info = _read_table_amounts(session, s, seats, items)
    reject_impossible_own_stack(session, info.get("ME"))
    depth_info = _prepare_depth_reads(session, info)
    in_hand = table.in_hand_seats(s, seats, cache=session.vision)
    session.hand.depth_low = remembered_depth_low(
        session.hand.depth_reads, info, in_hand
    )
    return seats, info, in_hand, effective_stack(depth_info, in_hand)


def _read_table_amounts(session, s, seats, items):
    """Keep displayed amounts for balance and use accepted same-frame amounts for exact fields."""
    raw_info = table.read_seats(items, seats, s, precision=True)
    info = {seat: _depth_view(rec) for seat, rec in raw_info.items()}
    captured = observations.current_amounts(session, s)
    if captured is not None and isinstance(captured["snapshot"], dict):
        for seat, raw in captured["snapshot"].get("seats", {}).items():
            if seat not in info:
                continue
            for field in ("bet", "stack"):
                info[seat][field] = (
                    raw.get(field) if raw.get(field + "_exact", True) else None
                )
    return info


def _current_history_hand(session):
    """Use journal evidence only while it belongs to the active hand."""
    if session.history is None or session.history.key != session.hand.history_id:
        return None
    return session.history.hand


def _prepare_depth_reads(session, info):
    """Update depth memory and build the separate view used to estimate effective stack."""
    cache = session.hand.stacks
    hand = _current_history_hand(session)
    ledger = hand.pot_ledger if hand is not None else None
    if ledger is not None and ledger.permanent & pots.PARTICIPANT_RESET_REASONS:
        cache.clear()
    _apply_depth_resets(session, ledger)
    depth_info = {seat: dict(rec) for seat, rec in info.items()}
    for seat, rec in info.items():
        if limits.valid_amount(rec["stack"]) and limits.valid_amount(rec.get("bet")):
            cache[seat] = rec["stack"] + rec.get("bet", 0)
        elif seat in cache:
            depth_info[seat]["stack"], depth_info[seat]["bet"] = cache[seat], 0
        else:
            depth_info[seat]["stack"] = _depth_amount(rec, "stack")
            depth_info[seat]["bet"] = _depth_amount(rec, "bet")
    return depth_info


def _total_bounds(rec):
    """Stack plus street bet as an inclusive interval, from exact or fine-grained rounded labels."""
    total = [0, 0]
    for field in ("stack", "bet"):
        if limits.valid_amount(rec.get(field)):
            low = high = rec[field]
        else:
            value, step = rec.get("shown_" + field), rec.get(field + "_step")
            if (
                not limits.valid_amount(value, positive=True)
                or not limits.valid_amount(step, positive=True)
                or step > value * DEPTH_MAX_ERROR
            ):
                return None
            interval = amounts.bounds(value, step)
            if interval is None:
                return None
            low, high = interval
        total[0] += low
        total[1] += high
    return tuple(total)


def _apply_depth_resets(session, ledger):
    """Apply the ledger's new participant resets to the remembered depth reads, once each."""
    resets = ledger.participant_resets if ledger is not None else 0
    if resets > session.hand.depth_resets_seen:
        forget_reset_seats(
            session.hand.depth_reads,
            getattr(ledger, "reset_seats", None),
            session.hand.depth_resets_seen,
            resets,
        )
        session.hand.depth_resets_seen = resets


def observe_depth(session, s):
    """Remember opponents' depth from every journaled frame, not only from our decision frames.

    On our turn the opponent who just acted is usually covered by his Check/Call badge: 13-18.11
    eff_low was unknown in 511 of 2799 postflop decisions, and a replay of the journal's own frames
    leaves 145. Only the journal's accepted amounts of this frame count, the same source
    table_context uses (review 2026-11-18: a deferred frame of a bet still counting up understated
    our total), and an own total below the floor is OCR noise (13.11 11:41 114K read as '4')."""
    captured = observations.current_amounts(session, s)
    if captured is None:
        return
    _apply_depth_resets(session, captured["hand"].pot_ledger)
    view = {
        seat: _depth_view(rec)
        for seat, rec in captured["snapshot"].get("seats", {}).items()
        if isinstance(rec, dict)
    }
    ours = _total_bounds(view.get("ME", {}))
    floor = session.hand.hero_stack_floor
    if ours is not None and floor is not None and ours[1] < floor:
        return
    remember_reads(session.hand.depth_reads, view)


def _depth_view(rec):
    """A journal seat in table_context's form: inexact amounts only as shown_* with their step."""
    view = dict(rec)
    for field in ("stack", "bet"):
        view["shown_" + field] = rec.get(field)
        if not rec.get(field + "_exact", True):
            view[field] = None
    return view


def forget_reset_seats(reads, reset_seats, seen, resets):
    """Drop the remembered reads that the new ledger resets concern.

    A seat that missed the closing bet may have gone all-in short or been replaced; seats that
    matched it lost exactly our drop, so their reads stay (13-18.11: the whole memory was cleared
    in most of 721 postflop decisions without eff_low). An event without seats clears everything."""
    events = list(reset_seats or ())[seen:resets]
    if len(events) < resets - seen or any(
        seats is None or "ME" in seats for seats in events
    ):
        reads.clear()
        return
    for seats in events:
        for seat in seats:
            reads.pop(seat, None)


def remember_reads(reads, info):
    """Store each readable opponent total with our own total on the same frame.

    Returns (our total bounds, seats read now); (None, empty) when our own total is unread, as a
    read without it cannot be carried to a later frame. An all-in opponent is forgotten."""
    ours = _total_bounds(info.get("ME", {}))
    if ours is None:
        return None, set()
    fresh = set()
    for seat, rec in info.items():
        if seat == "ME":
            continue
        if rec.get("badge") == "allin":
            reads.pop(seat, None)
            continue
        total = _total_bounds(rec)
        if total is not None:
            reads[seat] = (total, ours)
            fresh.add(seat)
    return ours, fresh


def remembered_depth_low(reads, info, in_hand):
    """Lower bound of the effective stack while action badges hide opponents' stacks.

    Within a street stack + bet stays constant. When a street closes, everyone still in the hand
    matched the same final bet as we did, so a remembered total drops by at most our own drop since
    that frame. An all-in opponent could not match it and is forgotten. Updates `reads` in place."""
    ours, fresh = remember_reads(reads, info)
    if ours is None:
        return None
    lows = []
    for seat in in_hand:
        if seat not in reads:
            continue
        (seat_low, _), (_, ours_then_high) = reads[seat]
        drop = 0 if seat in fresh else max(0, ours_then_high - ours[0])
        lows.append(max(0, seat_low - drop))
    return min(ours[0], max(lows)) if lows else None


def record_hand_start(
    session, info, bb, pos, board=(), persist=True, *, observation=None
):
    """Close the previous deal using our preflop total. Retry unread stacks; never invent a late start."""
    if board and not board_started(board):
        return
    if board:
        commit_start(session)
        return
    if session.hand.observed:
        commit_start(session)
        return
    if not session.hand.start_pending or not limits.valid_amount(bb, positive=True):
        return
    candidate = _observe_chips(session, info, bb, pos, observation)
    session.hand.start_candidate = candidate
    if candidate is not None and candidate["confirmed"]:
        _commit_start(
            session, candidate["shown"], bb, pos, persist, candidate["bounds"]
        )


def _result_id(session, number):
    session_id = getattr(session.history, "session_id", None)
    if isinstance(session_id, str) and type(number) is int and number > 0:
        return f"{session_id}:{number}"
    return None


def _missing_result(session, result_id, reason, **fields):
    """Journal a skipped result once, even when its envelope belongs to the next hand."""
    journal_hand = getattr(session.history, "hand", None)
    if journal_hand is None or not isinstance(
        getattr(session.history, "session_id", None), str
    ):
        return
    for hand in (journal_hand, session.finished_history) if result_id else ():
        recorded = getattr(hand, "events", None)
        if isinstance(recorded, list) and any(
            event.get("type")
            in (
                "hand_result",
                "unattributed_balance_change",
                "hand_result_missing",
                "balance_break",
            )
            and event.get("result_hand_id") == result_id
            for event in recorded
        ):
            return
    events.emit_history(
        session,
        "hand_result_missing",
        result_hand_id=result_id,
        reason=reason,
        attributed=False,
        **fields,
    )


def _missing_current_result(session, reason):
    """An unmeasured hand is not allowed to disappear when cards change or a run ends."""
    hand = session.hand
    target = _result_id(session, hand.history_id)
    if target is None or hand.start_history_id == hand.history_id:
        return
    candidate = hand.start_candidate
    _missing_result(
        session,
        target,
        reason,
        hole=list(hand.hole or ()),
        stack_start=None,
        start_bounds=None,
        stack_end=None,
        end_bounds=None,
        candidate_bounds=list(candidate["bounds"]) if candidate else None,
        candidate_samples=1 if candidate else 0,
    )


def _discard_result_start(session, reason):
    """Keep a lost anchor for gap accounting only, never for a later CSV row."""
    hand = session.hand
    if hand.start is not None:
        target = _result_id(session, hand.start_history_id)
        _missing_result(
            session,
            target,
            reason,
            hole=list(hand.prev_hole or ()),
            bb=hand.bb,
            stack_start=hand.start,
            start_bounds=hand.start_bounds,
            stack_end=None,
            end_bounds=None,
        )
        if session.result_gap is None:
            session.result_gap = dict(
                first_result_hand_id=target,
                stack_start=hand.start,
                start_bounds=hand.start_bounds,
                bb=hand.bb,
            )
    hand.start = None
    hand.start_bounds = None
    hand.start_history_id = None


def commit_start(session, reason=None):
    """End a pending measurement without accepting one frame or merging results across the gap."""
    if session.hand.start_pending:
        _discard_result_start(session, reason or "next_start_unconfirmed")
        _missing_current_result(session, reason or "start_unconfirmed")
        session.hand.start_pending = False
        session.hand.start_candidate = None
        session.chips_candidate = None


def finish_results(session, reason="session_closed"):
    """Close unresolved accounting explicitly, without reading a late or cross-session balance."""
    if session.pending_samples:
        observations.flush_deferred(session)
        storage.save_players(session.players)
    commit_start(session, reason)
    _missing_current_result(session, reason)
    _discard_result_start(session, reason)
    session.result_gap = None


def _close_result_gap(session, now, bb, bounds):
    gap = session.result_gap
    if gap is None:
        return
    same_level = gap["bb"] == bb and limits.valid_amount(bb, positive=True)
    delta = now - gap["stack_start"] if same_level else None
    start_bounds = gap["start_bounds"]
    events.emit_history(
        session,
        "hand_result_gap",
        **gap,
        through_result_hand_id=getattr(session.finished_history, "hand_id", None),
        stack_end=now,
        end_bounds=list(bounds),
        end_bb=bb,
        delta=delta,
        delta_bb=round(delta / bb, 2) if delta is not None else None,
        delta_bounds=[bounds[0] - start_bounds[1], bounds[1] - start_bounds[0]]
        if start_bounds is not None and same_level
        else None,
        reason="unconfirmed_hand_boundaries" if same_level else "blind_level_changed",
        attributed=False,
    )


def _result_attribution(session, low, high):
    """Only exact reconciled contributions and a proven fold outcome explain a delta.

    No payout event is currently observed at showdown. Its stack delta therefore
    stays unattributed, rather than guessing a winner from later cards or money.
    """
    hand = session.finished_history
    expected_id = (
        f"{getattr(session.history, 'session_id', '')}:{session.hand.start_history_id}"
    )
    if (
        hand is None
        or hand.hand_id != expected_id
        or not opponent_responses.complete(hand.events)
    ):
        return {
            "attributed": False,
            "attribution_reason": "incomplete_or_gapped_history",
        }
    if (
        players.history_identities(
            hand.events, outside=history_events.sitting_out_seats(hand.events)
        )
        is None
    ):
        return {"attributed": False, "attribution_reason": "ambiguous_identity"}
    ledger = hand.pot_ledger
    if (
        not ledger.initialized
        or ledger.permanent
        or ledger.errors
        or ledger.awaiting_close
        or not all(ledger.precise.values())
    ):
        return {"attributed": False, "attribution_reason": "unreconciled_money_events"}
    totals = ledger._totals()
    if "ME" not in totals or any(type(v) is not int or v < 0 for v in totals.values()):
        return {"attributed": False, "attribution_reason": "contributions_unknown"}
    folds = {
        e.get("seat")
        for e in hand.events
        if e.get("type") == "action"
        and e.get("action") == "fold"
        and e.get("certainty") in ("observed", "inferred")
    }
    if "ME" in folds:
        expected, reason = -totals["ME"], "hero_fold_reconciled"
    elif set(totals) - folds == {"ME"}:
        expected, reason = (
            sum(totals.values()) - totals["ME"],
            "uncontested_pot_reconciled",
        )
    else:
        return {"attributed": False, "attribution_reason": "payout_unobserved"}
    if not low <= expected <= high:
        return {"attributed": False, "attribution_reason": "balance_not_reconciled"}
    return {
        "attributed": True,
        "attribution_reason": reason,
        "reconciled_delta": expected,
        "contributions": totals,
    }


def _gap_may_hide_our_chips(event):
    """Another seat's gap says nothing about us, and an ambiguous action name still reads every bet."""
    if not history_events.is_observation_gap(event):
        return False
    if event.get("reason") == "ambiguous_actions":
        return False
    seats = event.get("seats")
    if isinstance(seats, list):
        return "ME" in seats
    return event.get("seat") in (None, "ME")


def _journal_seats(event):
    """Our seat as one journal event saw it, including a frame held back or restored later."""
    kind = event.get("type")
    if kind == "hand_start":
        return event.get("players")
    if kind == "snapshot":
        return event.get("seats")
    held = event.get("deferred_snapshot") or event.get("snapshot")
    return held.get("seats") if isinstance(held, dict) else None


def _chips_stayed_out(events, bb):
    """Positive proof from the journal that we folded before the flop for at most a blind.

    Every hand here is partial, so gaps count only before our fold: once folded we cannot pay, and the
    re-entry itself happens after it. Up to the fold no observation may be able to hide our chips."""
    fold_at = next(
        (
            index
            for index, event in enumerate(events)
            if event.get("type") == "action"
            and event.get("seat") == "ME"
            and event.get("action") == "fold"
            and event.get("certainty") in ("observed", "inferred")
        ),
        None,
    )
    if fold_at is None or events[fold_at].get("street") != "preflop":
        return False
    fold_frame = events[fold_at].get("frame")
    for index, event in enumerate(events):
        kind = event.get("type")
        before_fold = index < fold_at
        if kind == "input_sent" and event.get("action") != "fold":
            if before_fold or event.get("action") not in (
                "note_open",
                "note_add",
                "note_text",
                "note_yellow",
                "note_fill",
                "note_save",
                "note_cancel",
                "note_close",
            ):
                return False
        if (
            before_fold
            and _gap_may_hide_our_chips(event)
            and not (
                event.get("reason") == "bet_decreased"
                and event.get("seat") == "ME"
                and event.get("frame") == fold_frame
            )
        ):
            return False
        if kind == "action" and event.get("seat") == "ME":
            amount = event.get("amount")
            if event.get("action") != "fold" and (amount is None or amount > bb):
                return False
        seats = _journal_seats(event)
        if seats is None:
            continue
        me = seats.get("ME") or {}
        bet = me.get("bet")
        if before_fold and not limits.valid_amount(bet):
            return False
        if bet is not None and (not limits.valid_amount(bet) or bet > bb):
            return False
        if event.get("board") and (before_fold or me.get("cards")):
            return False
    return True


def _stack_rose_while_out(events, bb):
    """Positive proof that chips came from outside: our stack grew past the whole pot after our cards left.

    No hand pays a player more than the pot, and the displayed pot includes the street bets (16.11
    journal: 4 x 500 read as 2000). 16.11 02:19 a top-up took a folded 6c2h from 53300 to 100000 with a
    2500 pot, and 01:56 9s7h lost its cards on the turn of a 2000 pot and read 100000 later; both went
    to hands.csv as wins. The rise is measured from the highest stack read in the hand against the
    largest pot read in it: a pot cleared before the payout or a stack cut by a badge cannot fake it.
    After the first pot read every frame must be present with a read pot, otherwise a peak may be
    missed; any all-in in the hand may hide side pots, so it proves nothing."""
    stack_high = pot_high = previous_frame = None
    for event in events:
        if event.get("type") != "snapshot":
            continue
        seats = event.get("seats") or {}
        if event.get("all_in") or any(
            (rec or {}).get("badge") == "allin" for rec in seats.values()
        ):
            return False
        frame = event.get("frame")
        if previous_frame is not None and (
            not isinstance(frame, int)
            or frame not in (previous_frame, previous_frame + 1)
        ):
            return False
        previous_frame = frame
        pot = amounts.bounds(event.get("pot"), event.get("pot_step"))
        if pot is None:
            if pot_high is not None:
                return False
            continue
        pot_high = pot[1] if pot_high is None else max(pot_high, pot[1])
        me = seats.get("ME") or {}
        stack = amounts.bounds(me.get("stack"), me.get("stack_step"))
        if stack is None:
            continue
        if (
            stack_high is not None
            and not me.get("cards")
            and stack[0] - stack_high > pot_high + BALANCE_BREAK_BB * bb
        ):
            return True
        stack_high = stack[1] if stack_high is None else max(stack_high, stack[1])
    return False


def _balance_break(session, now_bounds, bb):
    """True only when the hand cannot explain the change, so chips moved outside the game.

    The whole interval of displayed totals must lie past the limit: 1.18M + 5000 to 1.17M + 2500
    reads as -12500 and can still be a 5000 loss. Anything unproven stays an ordinary change."""
    hand = session.finished_history
    expected_id = (
        f"{getattr(session.history, 'session_id', '')}:{session.hand.start_history_id}"
    )
    start_bounds = session.hand.start_bounds
    if hand is None or hand.hand_id != expected_id or start_bounds is None:
        return False
    limit = BALANCE_BREAK_BB * bb
    if not (
        now_bounds[1] - start_bounds[0] < -limit
        or now_bounds[0] - start_bounds[1] > limit
    ):
        return False
    return _chips_stayed_out(hand.events, bb) or _stack_rose_while_out(hand.events, bb)


def _commit_start(session, now, bb, pos, persist, bounds):
    prev_bb = session.hand.bb
    broken = (
        persist
        and session.hand.start is not None
        and prev_bb == bb
        and _balance_break(session, bounds, bb)
    )
    events.emit_history(
        session,
        "hand_balance_start",
        start_hand_id=_result_id(session, session.hand.history_id),
        stack_start=now,
        start_bounds=list(bounds),
        bb=bb,
        pos=pos,
        hole=list(session.hand.hole or ()),
        samples=2,
        persist=persist,
    )
    if broken:
        events.emit_history(
            session,
            "balance_break",
            result_hand_id=(
                f"{getattr(session.history, 'session_id', '')}"
                f":{session.hand.start_history_id}"
            ),
            stack_start=session.hand.start,
            stack_end=now,
            delta=now - session.hand.start,
            bb=bb,
        )
    elif session.hand.start is not None and (not persist or prev_bb != bb):
        _missing_result(
            session,
            _result_id(session, session.hand.start_history_id),
            "persistence_disabled" if not persist else "blind_level_changed",
            stack_start=session.hand.start,
            start_bounds=session.hand.start_bounds,
            stack_end=now,
            end_bounds=list(bounds),
            bb=prev_bb,
            end_bb=bb,
        )
    elif session.hand.start is None:
        previous = session.finished_history
        target = getattr(previous, "hand_id", None)
        _missing_result(
            session,
            target if isinstance(target, str) else None,
            "start_unconfirmed" if target else "session_start_untracked",
            stack_start=None,
            start_bounds=None,
            stack_end=now,
            end_bounds=list(bounds),
            bb=bb,
        )
    _close_result_gap(session, now, bb, bounds)
    if persist and session.hand.start is not None and prev_bb == bb and not broken:
        delta = now - session.hand.start
        row = {
            "time": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "hole": "".join(session.hand.prev_hole or ()),
            "pos": session.hand.pos or "",
            "bb": prev_bb,
            "stack_start": session.hand.start,
            "stack_end": now,
            "delta": delta,
            "delta_bb": round(delta / prev_bb, 2),
        }
        storage.append_hand(row, seats=session.table_size)
        game_log.hand_finished(session, row)
        session_id = getattr(session.history, "session_id", None)
        if (
            session_id is not None
            and session.hand.start_history_id is not None
            and session.hand.start_bounds is not None
        ):
            delta_bounds = [
                bounds[0] - session.hand.start_bounds[1],
                bounds[1] - session.hand.start_bounds[0],
            ]
            attribution = _result_attribution(session, *delta_bounds)
            events.emit_history(
                session,
                "hand_result"
                if attribution["attributed"]
                else "unattributed_balance_change",
                **attribution,
                result_hand_id=f"{session_id}:{session.hand.start_history_id}",
                quality="confirmed_display",
                stack_start=row["stack_start"],
                stack_end=now,
                delta=delta,
                delta_bb=row["delta_bb"],
                bb=prev_bb,
                delta_bounds=delta_bounds,
                samples=2,
                csv_time=row["time"],
            )
    session.hand.start, session.hand.bb, session.hand.pos, session.hand.prev_hole = (
        now,
        bb,
        pos,
        session.hand.hole,
    )
    session.hand.start_pending = False
    session.hand.start_candidate = None
    session.hand.start_bounds = bounds
    session.hand.start_history_id = session.hand.history_id
    session.result_gap = None


def observe_opponents(session, s, seats, info, in_hand, bb):
    """Register each opponent's proven and unknown observations once per preflop hand."""
    hand = _current_history_hand(session)
    prefix = hand.events if hand is not None else ()
    samples, occupied, button, unclear_order = _collect_opponent_samples(
        session, s, seats, info, in_hand, bb, prefix
    )
    observations.flush_deferred(session)
    posted = (
        None
        if unclear_order or len(occupied) == 2
        else opponent_samples.posted_blinds(occupied, button, bb)
    )
    _record_opponent_samples(session, info, samples, hand, prefix, occupied, posted)


def _collect_opponent_samples(session, s, seats, info, in_hand, bb, prefix):
    """Collect VPIP/PFR and retain the seat order evidence needed for deferral."""
    proven = history_events.proven_button(prefix)
    button = proven or table.dealer_seat(s, seats)
    sitting_out = history_events.sitting_out_seats(prefix)
    occupied = [seat for seat in table.occupied(s, seats) if seat not in sitting_out]
    dealt = dealt_seats(session)
    unclear = [
        seat
        for seat in occupied
        if dealt is not None
        and seat not in dealt
        and seat not in in_hand
        and seat not in ("ME", button)
    ]
    button_unclear = (
        proven is None
        and dealt is not None
        and button not in dealt
        and button not in in_hand
        and button != "ME"
    )
    samples = opponent_samples.collect(
        info, occupied, button, in_hand, bb, events=prefix
    )
    if button_unclear or len(unclear) > UNCLEAR_SEATS_MAX:
        samples = {seat: dict(vpip=None, pfr=None) for seat in samples}
    elif unclear:
        readings = [
            opponent_samples.collect(
                info,
                [seat for seat in occupied if seat not in absent],
                button,
                in_hand,
                bb,
                events=prefix,
            )
            for k in range(1, len(unclear) + 1)
            for absent in itertools.combinations(unclear, k)
        ]
        samples = {
            seat: {
                metric: value
                if all(
                    reading.get(seat, {}).get(metric, "absent") == value
                    for reading in readings
                )
                else None
                for metric, value in sample.items()
            }
            for seat, sample in samples.items()
        }
    return samples, occupied, button, bool(unclear) or button_unclear


def _record_opponent_samples(session, info, samples, hand, prefix, occupied, posted):
    """Record samples for confirmed identities and keep untouched seats pending when proven."""
    defer = (
        hand is not None
        and bool(prefix)
        and posted is not None
        and not opponent_samples.seat_changed(prefix)
    )
    clean = opponent_samples.untouched(prefix, occupied, posted) if defer else set()
    deferred = {}
    recorded = {}
    for seat, sample in samples.items():
        identity = current_identity(session, info, seat)
        if not identity:
            continue
        if sample["vpip"] is None and seat in clean:
            deferred[seat] = dict(
                identity=identity,
                pfr=sample["pfr"],
                clean=seat in clean,
                posted=posted.get(seat, 0),
            )
        else:
            players.observe(session.players, identity, **sample)
        if identity in session.opponent_visits:
            session.opponent_visits[identity]["hands"] += 1
        recorded[seat] = dict(
            sample,
            profile_id=identity,
            label=info.get(seat, {}).get("label"),
            name=info.get(seat, {}).get("name"),
        )
    if deferred:
        session.pending_samples = dict(
            hand_id=hand.hand_id, after_seq=prefix[-1].get("seq", 0), seats=deferred
        )
    storage.save_players(session.players)
    if recorded:
        events.emit_history(
            session, "opponent_samples", samples=recorded, deferred=sorted(deferred)
        )


def current_identity(session, info, seat):
    """Use only the current unique visible label, never a nickname or stale note."""
    identity = players.identities(info).get(seat)
    hand = session.history.hand if session.history is not None else None
    if hand is not None and (
        session.history.key != session.hand.history_id
        or hand.profile_ids.get(seat) != identity
    ):
        return None
    return identity


def table_read(session, info, in_hand):
    """Average VPIP of the opponents still in the hand with enough known hands (agreed 2026-11-16).

    Only confirmed current labels count, as for villain_kind; the result sizes our preflop raise."""
    rates, kinds = [], set()
    for seat in in_hand:
        identity = current_identity(session, info, seat)
        if not identity:
            continue
        kinds.add(players.kind(session.players, identity))
        profile = session.players.get(players.resolve(session.players, identity)) or {}
        known = players.sample_count(profile, "vpip")
        if known < players.MIN_HANDS:
            continue
        rates.append(profile.get("vpip", 0) / known)
    return dict(
        vpip=sum(rates) / len(rates) if rates else None,
        known=len(rates),
        nit="nit" in kinds,
        loose=sum(rate >= ranges.OPEN_LOOSE_BEHIND_VPIP for rate in rates),
        reg="reg" in kinds,
    )


def _labelled_regular(session, rec):
    """The visible label belongs to a regular's profile; caution needs no confirmed identity."""
    identity = players.profile_id((rec or {}).get("label"))
    return players.kind(session.players, identity) == "reg"


def regular_seated(session, info):
    """Any seat of the frame carries the label of a regular by statistics."""
    return any(_labelled_regular(session, rec) for rec in info.values())


def tight_seated(session, info, in_hand):
    """An in-hand seat is a nit or a regular by its visible label or by the player this hand has
    already confirmed there; caution needs no confirmed identity (review 2026-12-26)."""
    hand = session.history.hand if session.history is not None else None
    current = hand is not None and session.history.key == session.hand.history_id
    confirmed = hand.profile_ids if current else {}
    return any(
        players.kind(session.players, identity) in ("nit", "reg")
        for seat in in_hand
        for identity in (
            players.profile_id((info.get(seat) or {}).get("label")),
            confirmed.get(seat),
        )
        if identity
    )


def live_opponents(info, in_hand):
    """The in-hand seats except one proven all-in on this frame: an exact zero stack (step 1) and
    the All-in badge (agreed with the user 2026-12-05, strategy.short_stack_commit). Any unread,
    rounded or missing part keeps the seat live."""
    live = []
    for seat in in_hand:
        rec = info.get(seat) or {}
        stack, step = rec.get("stack"), rec.get("stack_step")
        proven = (
            rec.get("badge") == "allin"
            and limits.valid_amount(stack)
            and stack == 0
            and limits.valid_amount(step, positive=True)
            and step == 1
        )
        if not proven:
            live.append(seat)
    return live


def seat_kinds(session, info, seats):
    """Each seat's own kind for the all-in raise call (facing_bet.allin_raise_pair_call): a
    confirmed player's statistics; an unconfirmed identity is "unconfirmed", not an unknown player, and
    stays "reg" under a regular's label (review 2026-11-26: a blocked regular counted as unknown)."""
    kinds = {}
    for seat in seats:
        identity = current_identity(session, info, seat)
        if identity:
            kinds[seat] = players.kind(session.players, identity)
        elif _labelled_regular(session, info.get(seat)):
            kinds[seat] = "reg"
        else:
            kinds[seat] = "unconfirmed"
    return kinds


def shove_kinds(session, info, seats):
    """seat_kinds for our AK all-in: a player who rarely enters a pot counts as a nit."""
    kinds = seat_kinds(session, info, seats)
    for seat, kind in kinds.items():
        if kind is None and players.rarely_plays(
            session.players, current_identity(session, info, seat)
        ):
            kinds[seat] = "nit"
    return kinds


def tight_allin(session, info, in_hand, call):
    """A regular or a nit holds the top bet and is all-in, or his bet takes our whole stack.

    The badge or an exact zero stack must be his own: another player's all-in proves nothing about him.
    A caller who matched the bet does not hide him; an unread bet leads only when he is alone."""
    kinds = seat_kinds(session, info, in_hand)
    bets = {seat: _villain_bet_bounds(info.get(seat)) for seat in in_hand}
    top = max((bound[0] for bound in bets.values() if bound is not None), default=0)
    ours = hero_stack_low(info)
    covered = limits.valid_amount(ours, positive=True) and call >= ours
    for seat, kind in kinds.items():
        bound = bets[seat]
        leads = len(in_hand) == 1 if bound is None else bound[1] >= top
        if kind not in ("nit", "reg") or not leads:
            continue
        record = info.get(seat) or {}
        broke = record.get("stack") == 0 and record.get("stack_step") == 1
        if covered or broke or record.get("badge") == "allin":
            return True
    return False


def villain_kind(session, board, info, in_hand):
    """The statistical kind of the opponent we face, gated by confirmed label identity."""
    seat = villain_seat(board, info, in_hand)
    identity = current_identity(session, info, seat)
    if not identity:
        return None
    return players.kind(session.players, identity)


def villain_diagnostics(session, board, info, in_hand, kind):
    """Explain the existing profile decision using current-frame evidence, without I/O."""
    seat = villain_seat(board, info, in_hand)
    detail = {"seat": seat, "profile_id": None, "reason": "ambiguous_opponent"}
    if seat is None:
        return detail
    if not players.label_key(info.get(seat, {}).get("label")):
        detail["reason"] = "label_unread"
        return detail
    identity = current_identity(session, info, seat)
    if identity is None:
        detail["reason"] = "identity_unconfirmed"
        return detail
    profile = session.players.get(identity, {})
    known, unknown = (
        players.sample_count(profile, "vpip"),
        players.unknown_count(profile, "vpip"),
    )
    detail.update(
        profile_id=identity,
        known_hands=known,
        unknown_hands=unknown,
        postflop_observed=players.postflop_counts(profile),
        after_check=players.after_check_counts(profile),
    )
    detail["reason"] = (
        "classified"
        if kind is not None
        else "too_few_known_hands"
        if known < players.MIN_HANDS
        else "unclassified_statistics"
    )
    return detail


def villain_pusher(session, board, info, in_hand):
    """True when that uniquely labelled opponent has enough proven shove observations."""
    seat = villain_seat(board, info, in_hand)
    identity = current_identity(session, info, seat)
    return bool(identity) and players.pusher(session.players, identity)


def villain_name(board, info, in_hand):
    """Name of the only opponent left, or preflop of the single biggest bettor; None when ambiguous."""
    seat = villain_seat(board, info, in_hand)
    return info.get(seat, {}).get("name") if seat else None


def _villain_bet_bounds(rec):
    """Use current fine-rounded bets to identify a leader, never to publish exact money."""
    if not rec:
        return None
    value = rec.get("bet", 0)
    if limits.valid_amount(value):
        return value, value
    shown, step = rec.get("shown_bet"), rec.get("bet_step")
    if (
        rec.get("bet_exact") is False
        and limits.valid_amount(shown, positive=True)
        and limits.valid_amount(step, positive=True)
        and step > 1
        and step <= shown * DEPTH_MAX_ERROR
    ):
        return amounts.bounds(shown, step)
    return None


def villain_seat(board, info, in_hand):
    """Only opponent, or a proven unique leader of this street's bets, including disjoint fine K/M
    intervals. Postflop multiway this is the bettor or raiser we face (agreed 2026-11-16: 230 of 337
    multiway decisions facing a bet 13-16.11); a free action or a bet already called stays None."""
    if len(in_hand) == 1:
        seat = in_hand[0]
    elif in_hand:
        bets = {n: _villain_bet_bounds(info.get(n)) for n in in_hand}
        if any(value is None for value in bets.values()):
            return None
        leaders = [
            n
            for n, (low, _) in bets.items()
            if low > 0
            and all(low > high for other, (_, high) in bets.items() if other != n)
        ]
        if len(leaders) != 1:
            return None
        seat = leaders[0]
    else:
        return None
    return seat


def single_raise_level(bets, bb):
    """One bet level above the big blind on this frame: a raise and its callers, no earlier raise.

    Every bet above a big blind must overlap every other (callers match the raise; rounding of one
    amount is no second level). A cold 3-bet over an open, or our own call re-raised, leaves two
    disjoint levels (review 2026-11-21: a 2bb open and a 6bb 3-bet passed the pot bound)."""
    above = [
        interval
        for interval in bets.values()
        if interval is not None and interval[0] > bb
    ]
    return bool(above) and max(low for low, _ in above) <= min(
        high for _, high in above
    )


def label_proven_seats(raw, shown, pot=None, preflop=False):
    """The frame's seats with an unread all-in bet filled from the Call label (2026-11-22).

    RST prints the total to call (our street bet plus the debt). When exactly one live opponent's
    bet is unread and he shows the All-in badge, every other bet is read, the label's lower bound
    is above every other bet's upper bound, and our stack covers the debt (the label is not capped
    by us), that seat holds the top bet and the label is its amount, at the label's own step.
    Anything else returns the seats unchanged. 21.11 00:20 KhQc folded 655 into 2955 to an 8 BB
    shove whose bet was unread. Review 2026-11-22: preflop only, where the read pot is exactly the
    bets on the table and must hold them with the label's total; every other seat's bet must be
    read (with or without card backs) and the unread one must not be an OCR conflict."""
    if not shown or not preflop or not pot:
        return raw
    pot_bounds = amounts.bounds(*pot)
    if pot_bounds is None:
        return raw
    value, step = shown
    label = amounts.bounds(value, step)
    if label is None or not limits.valid_amount(value, positive=True):
        return raw
    bets = {
        seat: amounts.bounds(rec.get("bet"), rec.get("bet_step", 1))
        for seat, rec in raw.items()
    }
    unread = [
        seat
        for seat, rec in raw.items()
        if seat != "ME"
        and rec.get("cards")
        and rec.get("badge") != "fold"
        and bets[seat] is None
    ]
    me = raw.get("ME", {})
    if (
        len(unread) != 1
        or raw[unread[0]].get("badge") != "allin"
        or raw[unread[0]].get("bet_conflict")
        or bets.get("ME") is None
        or any(bets[seat] is None for seat in raw if seat != unread[0])
    ):
        return raw
    known = [interval for seat, interval in bets.items() if seat != unread[0]]
    if not (
        sum(low for low, _ in known) + label[0] <= pot_bounds[1]
        and sum(high for _, high in known) + label[1] >= pot_bounds[0]
    ):
        return raw
    others = max(interval[1] for interval in bets.values() if interval is not None)
    stack, stack_step = me.get("stack"), me.get("stack_step", 1)
    own = amounts.bounds(stack, stack_step)
    if (
        label[0] <= others
        or own is None
        or me.get("stack_conflict")
        or not limits.valid_amount(stack_step, positive=True)
        or not (stack_step == 1 or stack_step <= stack * DEPTH_MAX_ERROR)
        or own[0] <= label[1] - bets["ME"][0]
    ):
        return raw
    result = dict(raw)
    result[unread[0]] = dict(
        raw[unread[0]], bet=value, bet_step=step, bet_from_label=True
    )
    return result


def _could_hide_short_reraise(raw, bets, bb, price_high):
    """An unread or overlapping All-in might sit above another voluntary wager."""
    above_blind = {
        seat: bound for seat, bound in bets.items() if bound and bound[0] > bb
    }
    for seat, bound in bets.items():
        rec = raw[seat]
        zero_stack = (
            amounts.bounds(rec.get("stack"), rec.get("stack_step", 1)) == (0, 0)
            and rec.get("stack_exact", True) is True
            and not rec.get("stack_conflict")
        )
        if seat == "ME" or not (rec.get("badge") == "allin" or zero_stack):
            continue
        if bound is None:
            return True
        if bound[0] <= bb < bound[1]:
            return True
        if bound[0] <= bb:
            continue
        high = min(bound[1], price_high)
        if high >= bound[0] and any(
            other != seat and other_bound[0] < high
            for other, other_bound in above_blind.items()
        ):
            return True
    return False


def _single_raise_bounds(raw, bets, bb, shown, price, stack):
    """Prove a compatible full price without treating a capped Call as the table bet."""
    low, high = price
    label = amounts.bounds(*shown) if shown is not None else None
    if label is not None:
        low = max(low, label[0])
        if (
            stack is not None
            and not raw["ME"].get("stack_conflict")
            and stack[0] + bets["ME"][0] > label[1]
        ):
            high = min(high, label[1])
    if low > high or _could_hide_short_reraise(raw, bets, bb, high):
        return None
    return low, high


def allin_call_values(raw, call, bb, shown=None, pot=None, preflop=False):
    """Current-frame badge evidence only; never borrow effective or cached stacks. `shown` is the
    Call label (value, step) that may prove an unread all-in bet (label_proven_seats)."""
    proven = label_proven_seats(raw, shown, pot, preflop)
    from_label = proven is not raw
    raw = proven
    result = dict(
        villain_allin=False,
        live_behind=0,
        hero_covers=False,
        allin_badge_max=False,
        single_raise=False,
        owed_high=None,
        owed_low=None,
        top_bet_high=None,
        other_bets_low=None,
        bets_at_blind=None,
        bets_above_blind=None,
        bets_below_blind=None,
        hero_bet_low=None,
        bettors=None,
        owed_by_seat=None,
        behind_unpaid=False,
        closing_raiser=None,
        pot_floor=None,
        bystander_allin=False,
        bettor_stack=None,
    )
    if preflop:
        result["single_raise_bounds"] = None
    result["owed_from_label"] = from_label
    if not limits.valid_amount(call, positive=True) or not limits.valid_amount(
        bb, positive=True
    ):
        return result
    me = raw.get("ME", {})
    stack, step = me.get("stack"), me.get("stack_step", 1)
    interval = amounts.bounds(stack, step)
    result["hero_covers"] = bool(
        interval
        and limits.valid_amount(stack, positive=True)
        and limits.valid_amount(step, positive=True)
        and (step == 1 or step <= stack * DEPTH_MAX_ERROR)
        and not me.get("stack_conflict")
        and interval[0] > call
    )
    bets = {
        seat: amounts.bounds(rec.get("bet"), rec.get("bet_step", 1))
        for seat, rec in raw.items()
    }
    price_known = all(
        bets[seat] is not None for seat, rec in raw.items() if rec.get("cards")
    )
    maximum = max(
        (rec["bet"] for rec in raw.values() if limits.valid_amount(rec.get("bet"))),
        default=0,
    )
    hidden_short_raise = any(
        rec.get("badge") == "allin"
        and bets.get(seat) is not None
        and bets[seat][0] <= bb < bets[seat][1]
        for seat, rec in raw.items()
    )
    result["single_raise"] = (
        price_known and not hidden_short_raise and single_raise_level(bets, bb)
    )
    if price_known and bets.get("ME") is not None:
        top = max(interval[1] for interval in bets.values() if interval is not None)
        result["owed_high"] = max(0, top - bets["ME"][0])
        top_low = max(interval[0] for interval in bets.values() if interval is not None)
        result["owed_low"] = max(0, top_low - bets["ME"][1])
        result["hero_bet_low"] = bets["ME"][0]
        result["owed_by_seat"] = {
            seat: max(0, interval[1] - bets["ME"][0])
            for seat, interval in bets.items()
            if seat != "ME" and interval is not None and interval[1] > 0
        }
        result["bettors"] = sorted(
            seat
            for seat, interval in bets.items()
            if seat != "ME"
            and interval is not None
            and interval[1] > 0
            and raw[seat].get("badge") != "fold"
        )
        result["top_bet_high"] = top
        if preflop and result["single_raise"]:
            result["single_raise_bounds"] = _single_raise_bounds(
                raw, bets, bb, shown, (top_low, top), interval
            )
        top_seat = max(
            (seat for seat in bets if bets[seat] is not None),
            key=lambda seat: bets[seat][1],
        )
        result["other_bets_low"] = sum(
            interval[0]
            for seat, interval in bets.items()
            if interval is not None and seat not in (top_seat, "ME")
        )
        others = [
            interval
            for seat, interval in bets.items()
            if seat != "ME" and interval is not None and interval[1] > 0
        ]
        result["bets_at_blind"] = sum(low <= bb <= high for low, high in others)
        result["bets_above_blind"] = sum(low > bb for low, _ in others)
        result["bets_below_blind"] = sum(high < bb for _, high in others)
    behind = []
    for seat, rec in raw.items():
        if seat == "ME" or not rec.get("cards") or rec.get("badge") == "fold":
            continue
        stack = rec.get("stack")
        if rec.get("badge") == "allin":
            if (
                price_known
                and bets[seat] is not None
                and maximum > 0
                and all(
                    interval[1] <= bets[seat][0]
                    for other, interval in bets.items()
                    if other != seat and interval is not None
                )
            ):
                result["allin_badge_max"] = True
            if (
                (stack is None or limits.valid_amount(stack) and stack < bb)
                and price_known
                and maximum > 0
                and rec.get("bet") == maximum
            ):
                result["villain_allin"] = True
        elif (stack is None or not limits.valid_amount(stack) or stack > 0) and (
            bets[seat] is None
            or any(
                interval is None or bets[seat][0] < interval[1]
                for other, interval in bets.items()
                if other != seat and (raw[other].get("cards") or interval is not None)
            )
        ):
            result["live_behind"] += 1
            behind.append(seat)
    result["behind_unpaid"] = _behind_unpaid(behind, bets, price_known)
    result["bystander_allin"] = bystander_allin(raw, bb)
    result["bettor_stack"] = _bettor_stack(raw, result["bettors"])
    if preflop:
        result["pot_floor"] = _pot_floor(bets, pot)
        result["closing_raiser"] = _closing_raiser(raw, result, call)
    return result


def _bettor_stack(raw, bettors):
    """The shortest stack among the bettors, or None when any of them is unread or disputed (step 0:
    2026-12-26 a stack of 82 500 was read as 32 500)."""
    records = [raw[seat] for seat in bettors or ()]
    if not records or not all(
        limits.valid_amount(rec.get("stack"))
        and limits.valid_amount(rec.get("stack_step", 1), positive=True)
        for rec in records
    ):
        return None
    return min(rec["stack"] for rec in records)


def bystander_allin(raw, bb):
    """Every All-in badge belongs to a player who bet nothing on this street, and every bettor
    still shows at least a big blind behind (agreed with the user 2026-12-26, small_bet_raise)."""
    live = [
        rec
        for seat, rec in raw.items()
        if seat != "ME" and rec.get("cards") and rec.get("badge") != "fold"
    ]
    badged = [rec for rec in live if rec.get("badge") == "allin"]
    bettors = [
        rec for rec in live if rec.get("badge") != "allin" and rec.get("bet") != 0
    ]
    return (
        bool(badged)
        and bool(bettors)
        and all(rec.get("bet") == 0 for rec in badged)
        and all(
            limits.valid_amount(rec.get("stack")) and rec["stack"] >= bb
            for rec in bettors
        )
    )


def _pot_floor(bets, pot):
    """The least preflop pot both the Pot label and the bets on the frame allow, or None.

    Preflop the read pot is exactly the bets on the table (label_proven_seats): every seat's bet
    must be read and the label's interval must meet their sum (review 2026-12-04: a 10.2K label
    over 8 950 of bets priced 88 at 44.6% instead of 47.8%)."""
    label = amounts.bounds(*pot) if pot else None
    if label is None or not bets or any(interval is None for interval in bets.values()):
        return None
    low = sum(interval[0] for interval in bets.values())
    high = sum(interval[1] for interval in bets.values())
    if low > label[1] or high < label[0]:
        return None
    return max(low, label[0])


def _behind_unpaid(behind, bets, price_known):
    """Every live seat behind bet provably less than the top bet: no one of them already paid it
    (review 2026-12-04: equal rounded labels left a caller counted as a player behind)."""
    tops = [interval[0] for seat, interval in bets.items() if seat != "ME" and interval]
    if not price_known or not tops:
        return False
    top_low = max(tops)
    return all(bets[seat] is not None and bets[seat][1] < top_low for seat in behind)


def _closing_raiser(raw, result, call):
    """The raiser's seat when our full Call ends the round, else None: he has no badge, every other
    live seat shows the Call badge and his exact label. live_behind counts such payers, because equal
    rounded labels overlap (2026-12-26: 88 folded 7.3bb at 11% to three paid seats)."""
    low, high = result["owed_low"], result["owed_high"]
    if low is None or high is None or not low <= call <= high:
        return None
    live = {
        seat: rec
        for seat, rec in raw.items()
        if seat != "ME" and rec.get("cards") is not False and rec.get("badge") != "fold"
    }
    raisers = [seat for seat, rec in live.items() if rec.get("badge") is None]
    if len(raisers) != 1 or not all(rec.get("cards") for rec in live.values()):
        return None
    top = live[raisers[0]]
    paid = top["bet"] > raw["ME"]["bet"] and all(
        rec.get("badge") in (None, "check_call")
        and not rec.get("bet_conflict")
        and (rec["bet"], rec.get("bet_step", 1)) == (top["bet"], top.get("bet_step", 1))
        for rec in live.values()
    )
    return raisers[0] if paid else None


def allin_call_context(session, s, call, bb, shown=None, pot=None, preflop=False):
    """Use raw seats captured by observations on this exact Screen, never history snapshots."""
    conflicts = getattr(s, "__dict__", {}).get("_bot_call_conflicts", [])
    bet_conflict = any("bet" in str(reason) for reason in conflicts)
    hero_stack_conflict = any(
        str(reason).startswith("ME:stack") for reason in conflicts
    )
    raw = getattr(s, "__dict__", {}).get("_bot_call_seats", {})
    if bet_conflict:
        shown = None
    if hero_stack_conflict and "ME" in raw:
        raw = dict(raw, ME=dict(raw["ME"], stack_conflict=True))
    result = allin_call_values(raw, call, bb, shown=shown, pot=pot, preflop=preflop)
    raw = label_proven_seats(raw, shown, pot, preflop)
    result["top_bet_allin"] = not bet_conflict and (
        result["villain_allin"] or result["allin_badge_max"]
    )
    if result["villain_allin"] or result["allin_badge_max"]:
        bets = {
            seat: amounts.bounds(rec.get("bet"), rec.get("bet_step", 1))
            for seat, rec in raw.items()
        }
        maximum_low = max(
            (interval[0] for interval in bets.values() if interval is not None),
            default=0,
        )
        if any(
            rec.get("cards")
            and rec.get("badge") == "allin"
            and bets[seat] is not None
            and bets[seat][1] >= maximum_low
            and villain_kind(session, [], raw, [seat]) in ("nit", "reg")
            for seat, rec in raw.items()
            if seat != "ME"
        ):
            result["villain_allin"] = False
            result["allin_badge_max"] = False
        if result["allin_badge_max"] and any(
            rec.get("cards")
            and bets[seat] is not None
            and bets[seat][1] >= maximum_low
            and villain_kind(session, [], raw, [seat]) in ("nit", "reg")
            for seat, rec in raw.items()
            if seat != "ME"
        ):
            result["allin_badge_max"] = False
    conflicts = getattr(s, "__dict__", {}).get("_bot_call_conflicts", [])
    result["amount_conflict"] = bool(conflicts)
    result["pot_conflict"] = bool(getattr(s, "__dict__", {}).get("_bot_pot_conflict"))
    result["hero_stack_conflict"] = hero_stack_conflict
    if hero_stack_conflict:
        result["hero_covers"] = False
    if bet_conflict:
        result.update(
            allin_badge_max=False,
            single_raise=False,
            owed_high=None,
            owed_low=None,
            top_bet_high=None,
            other_bets_low=None,
            hero_bet_low=None,
            bettors=None,
            owed_by_seat=None,
            behind_unpaid=False,
            closing_raiser=None,
            pot_floor=None,
        )
        if preflop:
            result["single_raise_bounds"] = None
    return result


def trap_opponents(session, info, in_hand):
    """Current confirmed profiles only; unknown opponents remain explicitly unknown."""
    result = {}
    for seat in in_hand:
        identity = current_identity(session, info, seat)
        result[seat] = dict(
            kind=players.kind(session.players, identity) if identity else None,
            after_check=players.after_check_counts(session.players.get(identity, {}))
            if identity
            else None,
            identity_confirmed=bool(identity),
        )
    return result
