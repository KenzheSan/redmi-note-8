"""A bounded opening bet on a newly dangerous heads-up river."""

from typing import NamedTuple, Tuple

from pokerbot.poker import amounts, analysis, opponent_responses, strategy, varied_lines

REASON = "river block bet"


class BlockBet(NamedTuple):
    amount: int
    max_amount: int
    pot_bounds: Tuple[int, int]


def _bet(seat):
    step = seat.get("bet_step", 1)
    if not seat.get("bet_conflict") and (
        step != 1 or seat.get("bet_exact") is not False
    ):
        return amounts.bounds(seat.get("bet"), step)
    return None


def _money_conflicted(frame):
    return frame.get("pot_conflict") or (frame.get("amount_recovery") or {}).get(
        "conflicts"
    )


def _pot(frame):
    if not _money_conflicted(frame):
        return amounts.bounds(frame.get("pot"), frame.get("pot_step", 1))
    return None


def _live_bets_zero(frame):
    return all(
        _bet(seat) == (0, 0)
        for seat in frame.get("seats", {}).values()
        if seat.get("cards") is True
    )


def opponent_allowed(villain, info, opponent, identities):
    return bool(
        villain not in ("nit", "reg", "maniac")
        and not varied_lines.aggressive_postflop(info.get("postflop_observed"))
        and info.get("seat") == opponent
        and info.get("profile_id")
        and identities.get(opponent) == info["profile_id"]
    )


def _pot_after_opening(
    events, street, board, next_board, *, prior_pot=None, current_pot=None
):
    inputs = [
        i
        for i, event in enumerate(events)
        if event.get("street") == street
        and event.get("type") == "input_sent"
        and event.get("action") in ("raise", "allin", "call")
    ]
    if len(inputs) != 1 or events[inputs[0]].get("action") != "raise":
        return None
    sent = inputs[0]
    # A stale no-input decision remains in the journal. Only the decision that sent the wager counts.
    index = next(
        (i for i in range(sent - 1, -1, -1) if events[i].get("type") == "decision"),
        None,
    )
    if index is None:
        return None
    decision = events[index]
    if (
        decision.get("action") != "raise"
        or decision.get("call") != 0
        or decision.get("board") != board
    ):
        return None
    before = next(
        (
            event
            for event in reversed(events[:index])
            if event.get("type") == "snapshot"
        ),
        {},
    )
    if (
        before.get("board") != board
        or before.get("actor") != "ME"
        or (before.get("seats", {}).get("ME") or {}).get("cards") is not True
        or not _live_bets_zero(before)
    ):
        return None
    command = events[sent]
    target = command.get("actual_to")
    upper = command.get("max_actual_to", target)
    if (
        not strategy.valid_amount(target, positive=True)
        or not strategy.valid_amount(upper, positive=True)
        or upper < target
    ):
        return None
    # Older inputs lack the slider's lower bound. Keep their original replay rule.
    lower = command.get("min_actual_to", max(1, 2 * target - upper))
    if not strategy.valid_amount(lower, positive=True) or lower > upper:
        return None
    start_pot = _pot(before)
    next_frames = [
        frame
        for frame in events[sent + 1 :]
        if frame.get("type") == "snapshot" and frame.get("board") == next_board
    ]
    next_pot = next(
        (
            interval
            for frame in next_frames
            if _live_bets_zero(frame) and (interval := _pot(frame)) is not None
        ),
        None,
    )
    if start_pot is None or next_pot is None:
        return None
    if prior_pot is not None:
        start_pot = max(start_pot[0], prior_pot[0]), min(start_pot[1], prior_pot[1])
        if start_pot[0] > start_pot[1]:
            return None
    end_low, end_high = next_pot
    if current_pot is not None:
        end_low = max(end_low, current_pot[0])
        end_high = min(end_high, current_pot[1])
    if end_low > end_high:
        return None
    opening_players = {
        seat for seat, view in before["seats"].items() if view.get("cards") is True
    }
    # A seat first read on a later frame of the new street paid to reach it too.
    continuing_players = {"ME"} | {
        seat
        for frame in next_frames
        for seat, view in frame.get("seats", {}).items()
        if view.get("cards") is True
    }
    if not continuing_players <= opening_players:
        return None
    for frame in events[sent + 1 :]:
        if frame.get("type") != "snapshot":
            continue
        if frame.get("board") != board:
            break
        if _money_conflicted(frame):
            continue
        own = _bet(frame.get("seats", {}).get("ME", {}))
        if own is None:
            continue
        wager_low, wager_high = max(own[0], lower), min(own[1], upper)
        # Count our contribution plus an integer number of callers. Keep the wager integral,
        # even when a rounded label leaves several possible chip values.
        for contributors in range(
            max(2, len(continuing_players)), len(opening_players) + 1
        ):
            low = max(
                wager_low, (end_low - start_pot[1] + contributors - 1) // contributors
            )
            high = min(wager_high, (end_high - start_pot[0]) // contributors)
            if low <= high:
                return (
                    max(end_low, start_pot[0] + contributors * low),
                    min(end_high, start_pot[1] + contributors * high),
                )
    return None


def sizing(hand, hole, board, *, dealer, opponent, pot, displayed, bb, pair_cap):
    """Return a target and hard executor ceiling only for a witnessed two-barrel line."""
    snapshot = hand.previous or {}
    if (
        snapshot.get("board") != board
        or snapshot.get("actor") != "ME"
        or snapshot.get("dealer") != dealer
        or hand.hole != hole
        or snapshot.get("all_in")
        or snapshot.get("side_pots")
        or strategy.classify(hole, board) != "pair_top"
        or not strategy.own_one_pair(hole, board)
        or strategy.weak_top_pair(hole, board)
        or not strategy.scary(board)
        or strategy.scary(board[:4])
    ):
        return None
    seats = snapshot.get("seats", {})
    active = {name for name, seat in seats.items() if seat.get("cards") is True}
    if (
        active != {"ME", opponent}
        or analysis.showdown_opponents(hand) != [opponent]
        or opponent_responses.after_hero(
            snapshot.get("seat_order"), dealer, active, "ME"
        )
        != [opponent]
    ):
        return None
    intervals = []
    for name in ("ME", opponent):
        seat = seats[name]
        step = seat.get("stack_step")
        stack = amounts.bounds(seat.get("stack"), step)
        if (
            stack is None
            or stack[0] == 0
            or (step == 1 and seat.get("stack_exact") is False)
            or seat.get("stack_conflict")
            or seat.get("badge") in ("allin", "fold")
            or _bet(seat) != (0, 0)
        ):
            return None
        intervals.append(stack[0])
    pot_range = _pot(snapshot)
    raw_pot = _pot(displayed)
    if not (
        pot_range
        and raw_pot
        and max(pot_range[0], raw_pot[0]) <= pot <= min(pot_range[1], raw_pot[1])
    ):
        return None
    # The executor's fresh OCR frame cannot recover the ledger's exact pot.
    ceiling = min(pot_range[0] // 4, raw_pot[0] // 4, min(intervals) // 2)
    if pair_cap is not None:
        ceiling = min(ceiling, pair_cap)
    target = ceiling * 95 // 100
    if target < bb:
        return None
    turn_pot = _pot_after_opening(hand.events, "flop", board[:3], board[:4])
    if turn_pot is None:
        return None
    proven = _pot_after_opening(
        hand.events,
        "turn",
        board[:4],
        board,
        prior_pot=turn_pot,
        current_pot=(max(pot_range[0], raw_pot[0]), min(pot_range[1], raw_pot[1])),
    )
    return BlockBet(target, ceiling, proven) if proven is not None else None
