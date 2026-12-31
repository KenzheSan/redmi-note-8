"""Prepare strategy inputs and journal pot and equity evidence from the decision frame."""

from pokerbot.engine import events, timings, tracking
from pokerbot.poker import analysis as hand_analysis
from pokerbot.poker import call_bounds, history_events, limits, players


def build(session, frame, board, info, *, history_hand, seat_info, in_hand, eff, bb):
    """Build the strategy inputs from this frame and the accepted hand history."""
    hand = session.hand
    current_history = (
        history_hand is not None
        and history_hand.previous is not None
        and history_hand.previous.get("time") == getattr(frame, "_history_time", None)
        and history_hand.previous.get("board") == board
        and getattr(history_hand, "pending_pot_snapshot", None) is None
    )
    earlier_bet_delivered = _earlier_bet_delivered(
        hand.bet_delivered_board, board, hand.street_actions
    )
    ctx = {
        "eff": eff,
        "eff_low": hand.depth_low,
        "limped_preflop": hand.preflop_limp,
        "called_preflop": not board
        and hand.called_preflop_to is not None
        and tracking.label_grew(
            *hand.called_preflop_to, info["call"], info.get("call_step", 1)
        ),
        "opponent_seats": tuple(in_hand),
        "small_pair_limp": hand.small_pair_limp,
        "reraised_preflop": hand.reraised_preflop,
        "raised_preflop": bool(board) and hand.aggressor,
        "second_pair_bet": len(board) == 3 and hand.second_pair_board == tuple(board),
        "villain": tracking.villain_kind(session, board, seat_info, in_hand),
        "raised_this_street": bool(board) and hand.raised_board == tuple(board),
        "checked_this_street": hand.street_actions.get(len(board)) == "check",
        "allin_attempted_this_street": bool(board)
        and hand.street_actions.get(len(board)) == "allin",
        "bet_delivered_this_street": bool(board)
        and hand.bet_delivered_board == tuple(board),
        "history_events": history_hand.events if history_hand is not None else (),
        "history_profile_ids": (
            history_hand.profile_ids if history_hand is not None else None
        ),
        "four_bet_current": current_history,
        "prev_street_action": hand.street_actions.get({4: 3, 5: 4}.get(len(board))),
        "pusher": tracking.villain_pusher(session, board, seat_info, in_hand),
        "opener_position": opener_position(history_hand, board),
        "journal_position": journal_position(history_hand, board),
        "villain_raised_preflop": history_hand is not None
        and history_events.preflop_raiser_in_hand(history_hand.events, in_hand),
        "flop_bet_delivered": bool(board)
        and hand.bet_delivered_board == tuple(board[:3]),
        "flop_air_cbet": len(board) == 4
        and hand.flop_air_cbet_board == tuple(board[:3]),
        "flop_multiway_draw": len(board) in (4, 5)
        and hand.multiway_draw_board == tuple(board[:3])
        and hand.bet_delivered_board == tuple(board[:3]),
        "turn_bet_delivered": len(board) == 5
        and earlier_bet_delivered
        and hand.bet_delivered_board == tuple(board[:4]),
        "earlier_bet_delivered": earlier_bet_delivered,
        "flop_turn_bets_called": _flop_turn_bets_called(
            hand.bet_delivered_board, board, hand.street_actions
        ),
        "hero_stack_low": tracking.hero_stack_low(seat_info),
        "table_read": _table_read(session, board, info, seat_info, in_hand),
        "regular_seated": tracking.regular_seated(session, seat_info),
    }
    villain_info = tracking.villain_diagnostics(
        session, board, seat_info, in_hand, ctx["villain"]
    )
    ctx["villain_reason"] = villain_info.get("reason")
    ctx["villain_aggressive_preflop"] = players.aggressive_preflop(
        session.players, villain_info.get("profile_id")
    )
    ctx["villain_passive_preflop"] = players.passive_preflop(
        session.players, villain_info.get("profile_id")
    )
    ctx["preflop_kinds"] = (
        None if board else tracking.shove_kinds(session, seat_info, in_hand)
    )
    ctx["tilting_seats"] = (
        () if board else tracking.tilting_seats(session, seat_info, in_hand)
    )
    ctx["matched_raiser"] = (
        _matched_raiser(session, history_hand, board, seat_info, ctx["preflop_kinds"])
        if villain_info.get("seat") is None
        else None
    )
    call = tracking.call_increment(info["call"], seat_info.get("ME"))
    ctx["tight_allin"] = not board and tracking.tight_allin(
        session, seat_info, in_hand, call
    )
    label = (
        (info["call"], info.get("call_step", 1))
        if info.get("call_known", True)
        else None
    )
    if len(board) == 3 and label is not None:
        interval = call_bounds.interval(info, "call")
        ctx["call_upper"] = call + interval[1] - label[0] if interval else None
    pot_label = (
        (info["pot"], info.get("pot_step", 1))
        if limits.valid_amount(info.get("pot"), positive=True)
        else None
    )
    ctx.update(
        tracking.allin_call_context(
            session, frame, call, bb, shown=label, pot=pot_label, preflop=not board
        )
    )
    ctx["bettor_depth"] = tracking.bettor_depth(
        hand.depth_reads, seat_info, ctx.get("bettors")
    )
    ctx["all_in_signal"] = all_in_signal(history_hand, seat_info, in_hand)
    ctx["live_opponents"] = live_opponents(session, frame, board, seat_info, in_hand)
    ctx["shown_call"] = info["call"]
    ctx["hero_open_to"] = hand.open_to
    ctx["hero_open_varied"] = hand.open_varied
    ctx["called_this_street"] = tracking.called_this_street(
        hand.called_to, board, call, info["call"], seat_info.get("ME")
    )
    ctx["calls_this_street"] = tracking.count_delivered_calls(
        hand, board, ctx["called_this_street"], call, info
    )
    return ctx, villain_info, call


def _matched_raiser(session, history_hand, board, seat_info, kinds):
    """Preflop: the journal's proven last raiser when a caller matched his bet, else None.

    Equal bets name no single leader (tracking.villain_seat), so AK never shoved over a raise and its
    caller (review 2026-12-22)."""
    if board or history_hand is None:
        return None
    seat = history_events.last_preflop_raiser(history_hand.events)
    if seat not in kinds:
        return None
    identity = tracking.current_identity(session, seat_info, seat)
    return dict(
        kind=kinds[seat], passive=players.passive_preflop(session.players, identity)
    )


def range_positions(session, hand, order):
    """Only use a confirmed chip if the resulting map matches our fixed position and table."""
    state = session.hand
    dealer = (
        state.dealer if state.dealer_confirmed and not state.dealer_uncertain else None
    )
    positions = hand_analysis._positions(
        hand, order, dealer if state.position else None
    )
    if state.position and state.position != (
        positions.get("ME"),
        len(positions),
        len(order),
    ):
        return {}
    return positions


def _roster_conflict(in_hand, money, showdown):
    """Compare seat identities, including confirmed all-ins even when the cards disappear."""
    opponents = money.get("obligations") if money.get("known") else showdown
    if opponents is None:
        return None
    expected = set(in_hand) | (set(money.get("all_in", ())) - {"ME"})
    model = set(opponents)
    if model == expected:
        return None
    return {
        "missing_from_model": sorted(expected - model),
        "only_in_model": sorted(model - expected),
    }


def record_equity(session, frame, hole, board, call, seats, displayed, ctx, *, in_hand):
    """Attach pot and equity evidence, and publish it before the decision."""
    shown_call = ctx["shown_call"]
    money_note = f" shown_call={shown_call}" if call != shown_call else ""
    history = session.history
    if (
        history is None
        or history.hand is None
        or history.key != session.hand.history_id
    ):
        return None, {}, money_note

    hand = history.hand
    money = hand.pot_ledger.context(call)
    ctx["pots"] = money
    events.emit_history(session, "pot_context", **money)
    if money["required"]:
        money_note = (
            f" eligible={money['eligible_pot_after_call']} cost={money['call_cost']}"
            if money["known"]
            else f" sidepots=unknown[{','.join(money['reasons'])}]"
        )
    showdown = hand_analysis.showdown_opponents(hand)
    conflict = _roster_conflict(in_hand, money, showdown) if board else None
    profiles = {
        n: players.kind(session.players, hand.profile_ids.get(n))
        for n in (showdown or money["obligations"])
    }
    order = [n for n, _, _ in seats]
    equity_result = timings.call(
        session,
        "analysis",
        hand_analysis.context,
        hand,
        hole,
        board,
        call,
        profiles,
        order,
        positions=range_positions(session, hand, order) if board else None,
        displayed=displayed,
        observed_at=getattr(frame, "__dict__", {}).get("_history_time"),
    )
    if equity_result is not None:
        if conflict:
            equity_result["roster_conflict"] = conflict
        ctx["equity"] = equity_result
        events.emit_history(session, "equity_context", **equity_result)
        money_note += _equity_note(equity_result)
    return equity_result, profiles, money_note


def opener_position(history_hand, board):
    """Preflop: the position of the proven last raiser (history_events.last_preflop_raiser),
    else None (preflop.sb_late_three_bet_limpers, agreed 2026-11-29)."""
    if board or history_hand is None:
        return None
    raiser = history_events.last_preflop_raiser(history_hand.events)
    if raiser is None:
        return None
    order = (history_hand.previous or {}).get("seat_order") or []
    return hand_analysis.journal_positions(history_hand, order).get(raiser)


def journal_position(history_hand, board):
    """Preflop: our position in the same journal mapping as opener_position, else None: a shifted
    dealer read must not relabel an early opener (review 2026-11-29)."""
    if board or history_hand is None:
        return None
    order = (history_hand.previous or {}).get("seat_order") or []
    return hand_analysis.journal_positions(history_hand, order).get("ME")


def live_opponents(session, frame, board, seat_info, in_hand):
    """Postflop kinds of the in-hand seats not proven all-in (strategy.short_stack_commit), or None.

    The proof needs the All-in badge, which only the raw seats observations captured on this exact
    frame carry (_bot_call_seats); the table read in seat_info has none, so without them every seat
    stays live (review 2026-12-05: Q♠Q♦ 05.12 14:56 kept the all-in A♥A♣ as a second opponent)."""
    if not board:
        return None
    raw = getattr(frame, "__dict__", {}).get("_bot_call_seats", {})
    return tracking.seat_kinds(
        session, seat_info, tracking.live_opponents(raw, in_hand)
    )


def all_in_signal(history_hand, seat_info, in_hand):
    """Any explicit sign that someone in the hand is all-in; an unread stack alone is not one."""
    if any(
        (seat_info.get(name) or {}).get("badge") == "allin" for name in ("ME", *in_hand)
    ):
        return True
    if history_hand is None:
        return False
    ledger = history_hand.pot_ledger
    tracker = getattr(ledger, "all_in_status", None)
    return bool(
        getattr(ledger, "all_in", False)
        or getattr(ledger, "required", False)
        or getattr(tracker, "seen_hint", False)
        or (getattr(history_hand, "previous", None) or {}).get("side_pots")
    )


def _earlier_bet_delivered(delivered_board, board, street_actions):
    """True when our last delivered bet was on an earlier street of this board and stood: that
    street ended on our bet, not on a call of a raise over it (review 2026-11-16)."""
    return bool(
        delivered_board
        and len(delivered_board) < len(board)
        and tuple(board[: len(delivered_board)]) == tuple(delivered_board)
        and street_actions.get(len(delivered_board)) in ("raise", "allin")
    )


def _flop_turn_bets_called(delivered_board, board, street_actions):
    """True on the river when our flop and turn bets both stood: the opponent called two bets
    (agreed 2026-12-19, no river bluff after them)."""
    return bool(
        len(board) == 5
        and delivered_board
        and tuple(delivered_board) == tuple(board[:4])
        and street_actions.get(3) in ("raise", "allin")
        and street_actions.get(4) in ("raise", "allin")
    )


def _table_read(session, board, info, seat_info, in_hand):
    """The table read only where our open or isolation may follow: preflop, at most a big blind due."""
    call, bb = info.get("call"), info.get("bb")
    if board or not limits.valid_amount(bb, positive=True):
        return None
    if not limits.valid_amount(call) or call > bb:
        return None
    return tracking.table_read(session, seat_info, in_hand)


def _equity_note(result):
    """Format the equity diagnostic appended to a decision in the text log."""
    note = ""
    if result.get("range_version"):
        reasons = (result.get("range_selection") or {}).get("reasons", [])
        note = f" model={result['range_version']} model_reason={','.join(reasons)}"
    if not result["known"]:
        return note + f" equity=unknown[{','.join(result['reasons'])}]"
    if result.get("scope") == "bounded_call":
        return note + (
            f" equity={result['equity']:.1%} price<={result['pot_odds']:.1%}"
            f" EV>={result['call_ev']:.1f} n={result['samples']} [closing,bounds]"
        )
    if result.get("scope") == "showdown":
        return note + (
            f" equity={result['equity']:.1%} n={result['samples']}"
            f" [showdown; EV=unknown:{','.join(result['money_reasons'])}]"
        )
    return note + (
        f" equity={result['equity']:.1%} price={result['pot_odds']:.1%}"
        f" EV={result['call_ev']:.1f} n={result['samples']}"
        + (" [closing]" if result["required"] else " [estimate]")
    )
