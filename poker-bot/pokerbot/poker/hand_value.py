"""Diagnostic relative hand value: who continues, who is better, how stable we are.

Hand strength and potentials follow Effective Hand Strength (Billings, Papp et al.):
EHS = HS + (1 - HS) * PPot - HS * NPot, with one card to come, measured here against the
weighted hands that continue in the range model. Independent opponents multiply.
Never used to act: strategy decisions stay in strategy.py until agreed with the user.
"""

from math import prod

from pokerbot.poker import hand_codes, strategy
from pokerbot.poker.equity import rank

VERSION = "relative-strength-v1"
# Draft class boundaries, to be reviewed against the journal before any strategy use.
NEAR_NUTS_MAX_BETTER = 0.03
NEAR_NUTS_MAX_NPOT = 0.10
ROBUST_MAX_NPOT = 0.20
STRONG_MIN_HS = 0.75
AHEAD_MIN_HS = 0.50
# Same A/K line as strategy.one_card_hand: only these lone cards are close to the top flush.
LONE_FLUSH_DRAW_MIN_RANK = hand_codes.RV["K"]
# Draft answers to a raise of our bet, shown offline only until agreed with the user.
RAISE_RESPONSES = {
    "near_nuts": "reraise",
    "robust": "call",
    "vulnerable": "price",
    "bluff_catcher": "fold",
}
AHEAD, TIED, BEHIND = 0, 1, 2


def _state(ours, theirs):
    return AHEAD if ours > theirs else (TIED if ours == theirs else BEHIND)


def _strong_draw(cards, board):
    """A flush draw, or a straight draw completed by two or more ranks, with a hole card in it."""
    if len(board) == 5:
        return False
    known = list(cards) + board
    for suit in "hdcs":
        own = [hand_codes.RV[c[0]] for c in cards if c[1] == suit]
        # On a three-suited board a lone low card of the suit rarely pays: it draws to a weak flush.
        if (
            own
            and sum(c[1] == suit for c in known) == 4
            and (len(own) == 2 or own[0] >= LONE_FLUSH_DRAW_MIN_RANK)
        ):
            return True

    def values(group):
        ranks = {hand_codes.RV[c[0]] for c in group}
        return ranks | {1} if 14 in ranks else ranks

    have, own = values(known), values(cards) - values(board)
    windows = [set(range(low, low + 5)) for low in range(1, 11)]
    completing = {
        missing
        for window in windows
        if own & window and len(have & window) == 4
        for missing in window - have
    }
    return len(completing) >= 2


def _continues(cards, board):
    """Who pays a bet: a hole card must play in a pair or better, or in a strong draw.

    Stricter than opponent_ranges._supports, which fits a range but counts a gutshot or a better
    kicker to board trips as made: that would inflate the worse hands that pay us. Ignores bet size.
    """
    score = rank(list(cards) + board)
    category = strategy.board_category(board)
    if score[0] >= 2 and score[0] > category:
        return True
    # A higher straight, flush or boat keeps the board's category; a better kicker does not count.
    if (
        len(board) == 5
        and score[0] == category
        and category in (4, 5, 6, 8)
        and score > rank(board)
    ):
        return True
    # The tiebreak of one pair or two pair starts with its paired ranks.
    if score[0] in (1, 2):
        paired = score[1][: score[0]]
        if any(hand_codes.RV[c[0]] in paired for c in cards):
            return True
    return _strong_draw(cards, board)


def _potentials(hole, board, continuing, states):
    """Return (ppot, npot) from next-card transitions; ties count as half, as in EHS."""
    start = [0.0, 0.0, 0.0]
    moved = [[0.0, 0.0, 0.0] for _ in range(3)]
    known = set(hole + board)
    for (cards, weight), state in zip(continuing, states):
        start[state] += weight
        rest = [c for c in strategy.DECK if c not in known and c not in cards]
        for card in rest:
            after = _state(
                rank(hole + board + [card]), rank(list(cards) + board + [card])
            )
            moved[state][after] += weight / len(rest)
    behind = start[BEHIND] + start[TIED] / 2
    ahead = start[AHEAD] + start[TIED] / 2
    gained = moved[BEHIND][AHEAD] + moved[BEHIND][TIED] / 2 + moved[TIED][AHEAD] / 2
    lost = moved[AHEAD][BEHIND] + moved[AHEAD][TIED] / 2 + moved[TIED][BEHIND] / 2
    return (gained / behind if behind else 0.0, lost / ahead if ahead else 0.0)


def _seat(hole, board, entries, potentials=True):
    """Metrics against one opponent; shares are of the hands that continue."""
    entries = [(tuple(cards), weight) for cards, weight in entries if weight > 0]
    continuing = [entry for entry in entries if _continues(entry[0], board)]
    total = sum(weight for _, weight in continuing)
    empty = dict.fromkeys(("better", "worse", "tie", "hs", "ehs", "ppot", "npot"))
    if not total:
        return dict(empty, **{"continue": 0})
    ours = rank(hole + board)
    states = [_state(ours, rank(list(cards) + board)) for cards, _ in continuing]
    shares = [0.0, 0.0, 0.0]
    for (_, weight), state in zip(continuing, states):
        shares[state] += weight / total
    hs = shares[AHEAD] + shares[TIED] / 2
    ppot, npot = (
        _potentials(hole, board, continuing, states)
        if potentials and len(board) < 5
        else (None, None)
    )
    return {
        "continue": total / sum(weight for _, weight in entries),
        "better": shares[BEHIND],
        "worse": shares[AHEAD],
        "tie": shares[TIED],
        "hs": hs,
        "ppot": ppot,
        "npot": npot,
        "ehs": hs + (1 - hs) * ppot - hs * npot if npot is not None else hs,
    }


def _bucket(hs, better, npot):
    if hs is None:
        return "unknown"
    stable = npot or 0
    if hs >= STRONG_MIN_HS and stable <= ROBUST_MAX_NPOT:
        if better <= NEAR_NUTS_MAX_BETTER and stable <= NEAR_NUTS_MAX_NPOT:
            return "near_nuts"
        return "robust"
    return "vulnerable" if hs >= AHEAD_MIN_HS else "bluff_catcher"


def evaluate(hole, board, ranges, potentials=True):
    """Rate our hand against every opponent's weighted range; ValueError on invalid input.

    potentials=False skips the next-card enumeration, about 20x cheaper: NPot stays None, so the
    class treats the hand as stable and can only split on HS and the better share.
    """
    if len(board) not in (3, 4, 5) or not strategy.valid_cards(hole, board):
        raise ValueError("invalid cards for hand value")
    if not ranges:
        raise ValueError("no opponents for hand value")
    hole, board = list(hole), list(board)
    seats = {
        seat: _seat(hole, board, entries, potentials)
        for seat, entries in ranges.items()
    }
    active = [seat for seat in seats.values() if seat["continue"]]
    potentials = [seat["npot"] for seat in active if seat["npot"] is not None]
    result = {
        "version": VERSION,
        "opponents": len(seats),
        "seats": seats,
        "hs": prod(seat["hs"] for seat in active) if active else None,
        "ehs": prod(seat["ehs"] for seat in active) if active else None,
        "better": max(seat["better"] for seat in active) if active else None,
        "npot": max(potentials) if potentials else None,
    }
    result["bucket"] = _bucket(result["hs"], result["better"], result["npot"])
    return result


def next_cards(hole, board, ranges):
    """Rate every unseen next card by HS alone, without combos that hold that card."""
    if len(board) not in (3, 4):
        raise ValueError("no next card for this board")
    rated = {}
    for card in strategy.DECK:
        if card in hole or card in board:
            continue
        remaining = {
            seat: [entry for entry in entries if card not in entry[0]]
            for seat, entries in ranges.items()
        }
        rated[card] = evaluate(hole, list(board) + [card], remaining, potentials=False)
    return rated
