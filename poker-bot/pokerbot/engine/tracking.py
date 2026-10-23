"""Track hand boundaries, effective stacks and opponent samples."""

import datetime
import time

from pokerbot.adapters import storage
from pokerbot.adapters.vision import table
from pokerbot.engine import observations
from pokerbot.poker import amounts, players, strategy


def track_hand(session, hole, board=None, dealer=None):
    """Track every frame; a confirmed cardless gap or a new preflop dealer also separates identical hands.
    Partial/unknown cards and a single missing frame never wipe the preflop aggressor flag."""
    if not strategy.valid_cards(hole, []):
        session.hand.empty_frames = (
            session.hand.empty_frames + 1 if not hole and board == [] else 0
        )
        if session.hand.empty_frames >= 2:
            session.hand.between_hands = True
        return False
    session.hand.empty_frames = 0
    if board and session.hand.start_pending:
        commit_start(session)  # a single preflop read still measured this deal
    if board and session.hand.start_pending:
        session.hand.start = (
            None  # preflop was missed even if this frame has no action panel/OCR
        )
    dealer_changed = (
        board == []
        and dealer is not None
        and session.hand.dealer is not None
        and dealer != session.hand.dealer
    )
    if tuple(hole) != session.hand.hole or session.hand.between_hands or dealer_changed:
        commit_start(session)
        if session.hand.start_pending or board:
            session.hand.start = None  # an unmeasured deal must not merge several hands into one CSV result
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
        ) = True, None, {}, None, None
        session.hand.prev_dealer = session.hand.dealer
        session.hand.seen_at = time.monotonic()
        session.hand.position = None
        session.hand.dealer, session.hand.between_hands = (
            dealer if board == [] else None,
            False,
        )
        session.hand.history_id = session.hand.history_id + 1
        session.hand.raise_aggressor_before = None
        session.hand.raised_board = None
        session.pre_sig = None
        return True
    if board == [] and dealer is not None:
        session.hand.dealer = dealer
    return False


# The button chip normally reaches its new seat within this time after the new cards appear.
DEALER_SETTLE_SECONDS = 2.5
# Stop the session once our chips fall below this share of what we sat down with (agreed with the user:
# "2 buy-ins" of ~25bb each on these tables, i.e. half of the starting stack).
STOP_LOSS_SHARE = 0.5


class StopLoss(Exception):
    """The session lost its allowed share of the starting chips; stop before the next decision."""


def hand_position(session, s, board):
    """Position for this hand, or None while the button chip still sits on the previous hand's seat.
    Fixed at the first preflop decision: a player leaving mid-hand must not turn MP into BB."""
    if session.hand.position is not None:
        return session.hand.position
    pos = table.position(s)
    if board:
        return pos
    dealer = table.dealer_seat(s, table.table_layout(s))
    settling = time.monotonic() - session.hand.seen_at < DEALER_SETTLE_SECONDS
    if settling and dealer is not None and dealer == session.hand.prev_dealer:
        return None
    session.hand.position = pos
    return pos


def _shown_chips(me):
    """Stack and bet as displayed (possibly rounded), falling back to the exact fields. An unread bet
    stays None: it must not become a zero in a starting total."""
    return me.get("shown_stack", me.get("stack")), me.get("shown_bet", me.get("bet", 0))


def check_stop_loss(session, info):
    """Called at our first preflop decision of each hand with display-rounded seat reads."""
    stack, bet = _shown_chips(info.get("ME", {}))
    if not strategy.valid_amount(stack, positive=True) or not strategy.valid_amount(
        bet
    ):
        return
    chips = stack + bet
    if session.start_chips is None:
        session.start_chips = chips
    elif chips < session.start_chips * STOP_LOSS_SHARE:
        raise StopLoss(
            f"stop-loss: {chips} chips < {STOP_LOSS_SHARE:.0%} of {session.start_chips}"
        )


def effective_stack(info, in_hand):
    """Chips that can still be played between us and the deepest opponent in the hand: everyone's stack
    behind plus what they already have in front this street. An unread opponent (an action badge hides
    the first digits) only matters while every read one is shorter than us; then the depth is None - an
    unknown depth must never look short (that would allow an All-in)."""
    me = info.get("ME", {})
    if (
        not strategy.valid_amount(me.get("stack"))
        or not strategy.valid_amount(me.get("bet", 0))
        or not in_hand
    ):
        return None
    ours = me["stack"] + me.get("bet", 0)
    totals, unread = [], False
    for seat in in_hand:
        rec = info.get(seat, {})
        if not strategy.valid_amount(rec.get("stack")) or not strategy.valid_amount(
            rec.get("bet", 0)
        ):
            unread = True
            continue
        totals.append(rec["stack"] + rec.get("bet", 0))
    if unread and (not totals or max(totals) < ours):
        return None
    return min(ours, max(totals))


# A three-significant-digit K/M label misses by under 1% (same tolerance as a displayed Call price).
DEPTH_MAX_ERROR = 0.01


def _depth_amount(rec, field):
    """The exact amount, else the lowest chips a fine-grained rounded label can stand for, else None."""
    if strategy.valid_amount(rec.get(field)):
        return rec[field]
    value, step = rec.get("shown_" + field), rec.get(field + "_step")
    if (
        not strategy.valid_amount(value, positive=True)
        or not strategy.valid_amount(step, positive=True)
        or step > value * DEPTH_MAX_ERROR
    ):
        return None
    interval = amounts.bounds(value, step)
    return interval[0] if interval else None


def table_context(session, s, items):
    """Seats info, opponent seats in the hand, and our effective stack from one full-screen OCR."""
    seats = table.table_layout(s)
    info = table.read_seats(items, seats, s, precision=True)
    for rec in info.values():
        # Display-rounded chips (three significant digits) for results and the stop-loss: a K/M stack is
        # never exact, and requiring it recorded no hand at all on K tables. Badge-covered stays None.
        rec["shown_stack"], rec["shown_bet"] = rec["stack"], rec["bet"]
        for field in ("bet", "stack"):
            if not rec.get(field + "_exact", True):
                rec[field] = None
    captured = observations.current_amounts(session, s)
    if captured is not None and isinstance(captured["snapshot"], dict):
        for seat, raw in captured["snapshot"].get("seats", {}).items():
            if seat not in info:
                continue
            for field in ("bet", "stack"):
                info[seat][field] = (
                    raw.get(field) if raw.get(field + "_exact", True) else None
                )
    # Cached totals are conservative depth bounds, never observations of the current bet or stack.
    cache = session.hand.stacks
    if captured is not None and captured["hand"].pot_ledger.permanent & {
        "seat_changed",
        "player_changed",
    }:
        cache.clear()
    depth_info = {seat: dict(rec) for seat, rec in info.items()}
    for seat, rec in info.items():
        if strategy.valid_amount(rec["stack"]) and strategy.valid_amount(
            rec.get("bet")
        ):
            cache[seat] = rec["stack"] + rec.get("bet", 0)
        elif seat in cache:
            depth_info[seat]["stack"], depth_info[seat]["bet"] = cache[seat], 0
        else:
            # K tables print every stack rounded ('192K', '6.13K'): its lowest value is a depth estimate
            # within 1%, never cached as exact (agreed with the user).
            depth_info[seat]["stack"] = _depth_amount(rec, "stack")
            depth_info[seat]["bet"] = _depth_amount(rec, "bet")
    in_hand = table.in_hand_seats(s, seats)
    return seats, info, in_hand, effective_stack(depth_info, in_hand)


def record_hand_start(session, info, bb, pos, board=(), persist=True):
    """Close the previous deal using our preflop total. Retry unread stacks; never invent a late start."""
    if board:
        commit_start(session)
        if session.hand.start_pending:
            session.hand.start = None
            session.hand.start_pending = False
            session.hand.start_candidate = None
        return
    stack, bet = _shown_chips(info.get("ME", {}))
    if not strategy.valid_amount(stack) or not strategy.valid_amount(bet) or not bb:
        return
    now = stack + bet
    # Our total is constant preflop until chips reach the pot, but the first frame of a deal can catch
    # the blinds animating: 18:07:53 read '208K' + 625 for 628K + 2.5K and logged -426K / +419K. A read
    # is accepted when a second frame agrees; an unconfirmed one is used when the deal ends (commit_start).
    candidate = (now, bb, pos, persist)
    if session.hand.start_candidate is None or session.hand.start_candidate[0] != now:
        session.hand.start_candidate = candidate
        return
    _commit_start(session, *candidate)


def commit_start(session):
    """The deal is over without a second agreeing frame (e.g. we folded first): keep the single read."""
    if session.hand.start_pending and session.hand.start_candidate is not None:
        _commit_start(session, *session.hand.start_candidate)


def _commit_start(session, now, bb, pos, persist):
    prev_bb = session.hand.bb or bb
    if persist and session.hand.start is not None and prev_bb:
        delta = now - session.hand.start
        storage.append_hand(
            {
                "time": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "hole": "".join(session.hand.prev_hole or ()),
                "pos": session.hand.pos or "",
                "bb": prev_bb,
                "stack_start": session.hand.start,
                "stack_end": now,
                "delta": delta,
                "delta_bb": round(delta / prev_bb, 2),
            }
        )
    session.hand.start, session.hand.bb, session.hand.pos, session.hand.prev_hole = (
        now,
        bb,
        pos,
        session.hand.hole,
    )
    session.hand.start_pending = False
    session.hand.start_candidate = None


def observe_opponents(session, s, seats, info, in_hand, bb):
    """Item 4: one VPIP/PFR sample per opponent who has already acted when we first decide preflop."""
    occ = table.occupied(s, seats)
    btn = table.dealer_seat(s, seats)
    if btn not in occ or len(occ) < 2:
        return  # without the button we can't tell posted blinds from voluntary bets: skip this hand
    i = occ.index(btn)
    sb, bbs = (
        (occ[i], occ[(i + 1) % len(occ)])
        if len(occ) == 2
        else (occ[(i + 1) % len(occ)], occ[(i + 2) % len(occ)])
    )
    blind = {sb: bb / 2, bbs: bb}
    bets = {seat: info.get(seat, {}).get("bet", 0) for seat in occ if seat != "ME"}
    if any(not strategy.valid_amount(value) for value in bets.values()):
        return
    top = max(bets.values(), default=0)
    # The raiser is the one who has the most in front, if nobody matched it. A seat that only called a raise
    # holds the same amount as the raiser, so equal maxima mean we can't tell who raised: no PFR for anyone.
    raiser = (
        next((seat for seat, b in bets.items() if b == top), None)
        if top > bb and list(bets.values()).count(top) == 1
        else None
    )
    for seat in occ:
        if seat == "ME" or not info.get(seat, {}).get("name"):
            continue
        bet, has_cards, posted = bets[seat], seat in in_hand, blind.get(seat, 0)
        if has_cards and bet <= posted:
            continue  # hasn't acted yet (or only posted the blind)
        players.observe(
            session.players, info[seat]["name"], vpip=bet > posted, pfr=seat == raiser
        )
    storage.save_players(session.players)


def villain_kind(session, board, info, in_hand):
    """Type of the opponent we're up against: the only one left, or preflop the biggest bettor."""
    name = villain_name(board, info, in_hand)
    return players.kind(session.players, name) if name else None


def villain_pusher(session, board, info, in_hand):
    """True when that opponent shoves preflop often (players.pusher)."""
    name = villain_name(board, info, in_hand)
    return bool(name) and players.pusher(session.players, name)


def villain_name(board, info, in_hand):
    """Name of the only opponent left, or preflop of the single biggest bettor; None when ambiguous."""
    if len(in_hand) == 1:
        seat = in_hand[0]
    elif not board and in_hand:
        bets = {n: info.get(n, {}).get("bet", 0) for n in in_hand}
        if any(not strategy.valid_amount(value) for value in bets.values()):
            return None
        top = max(bets.values())
        if not top or list(bets.values()).count(top) > 1:
            return None  # nobody bet, or a raiser and a caller hold the same amount: ambiguous
        seat = next(n for n, b in bets.items() if b == top)
    else:
        return None
    return info.get(seat, {}).get("name")
