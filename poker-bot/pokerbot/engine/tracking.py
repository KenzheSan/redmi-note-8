"""Track hand boundaries, effective stacks and opponent samples."""

import datetime

from pokerbot.adapters import storage
from pokerbot.adapters.vision import table
from pokerbot.engine import observations
from pokerbot.poker import players, strategy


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
        if session.hand.start_pending or board:
            session.hand.start = None  # an unmeasured deal must not merge several hands into one CSV result
        session.hand.hole, session.hand.aggressor, session.hand.observed = (
            tuple(hole),
            False,
            False,
        )
        (
            session.hand.start_pending,
            session.hand.stacks,
            session.hand.eff,
            session.hand.eff_bb,
        ) = True, {}, None, None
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


def effective_stack(info, in_hand):
    """Chips that can still be played between us and the deepest opponent in the hand: everyone's stack
    behind plus what they already have in front this street. None if any of those stacks didn't read -
    an unknown depth must never look short (that would allow an All-in)."""
    me = info.get("ME", {})
    if (
        not strategy.valid_amount(me.get("stack"))
        or not strategy.valid_amount(me.get("bet", 0))
        or not in_hand
    ):
        return None
    totals = []
    for seat in in_hand:
        rec = info.get(seat, {})
        if not strategy.valid_amount(rec.get("stack")) or not strategy.valid_amount(
            rec.get("bet", 0)
        ):
            return None
        totals.append(rec["stack"] + rec.get("bet", 0))
    return min(me["stack"] + me.get("bet", 0), max(totals))


def table_context(session, s, items):
    """Seats info, opponent seats in the hand, and our effective stack from one full-screen OCR."""
    seats = table.table_layout(s)
    info = table.read_seats(items, seats, s, precision=True)
    for rec in info.values():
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
    in_hand = table.in_hand_seats(s, seats)
    return seats, info, in_hand, effective_stack(depth_info, in_hand)


def record_hand_start(session, info, bb, pos, board=(), persist=True):
    """Close the previous deal using our preflop total. Retry unread stacks; never invent a late start."""
    if board:
        session.hand.start = None
        session.hand.start_pending = False
        return
    me = info.get("ME", {})
    if (
        not strategy.valid_amount(me.get("stack"))
        or not strategy.valid_amount(me.get("bet", 0))
        or not bb
    ):
        return
    now = me["stack"] + me.get("bet", 0)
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
