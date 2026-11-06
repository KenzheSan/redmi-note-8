"""Free turn after our delivered flop bet: one pair checks when mostly better hands would pay.

Agreed with the user 2026-11-06. It only turns a free bet into a check, using the range model
already built for this decision and no new observation. HS alone stays cheap, but it cannot see
redraws, so stronger hands and strong draws keep today's rules.
"""

from pokerbot.poker import hand_value, strategy

VERSION = "turn-value-v1"
# Owned here, apart from the report's draft classes: changing this threshold changes the game.
CHECK_BELOW_HS = 0.5
REDRAW_MIN_OUTS = 8
# These hide what an opponent did. Most other gaps in the journal only concern reading a frame.
ACTION_UNKNOWN_GAPS = {
    "ambiguous_actions",
    "player_changed",
    "skipped_street",
    "unknown_action",
}


def checks(hole, board, value):
    """The hand rule alone: one pair without a strong redraw, behind most hands that pay."""
    hs = value["hs"]
    return (
        hs is not None
        and hs < CHECK_BELOW_HS
        and strategy.classify(hole, board) == "pair_top"
        and strategy.outs(hole, board) < REDRAW_MIN_OUTS
    )


def _action_unknown(events, seats):
    return any(
        event.get("type") == "gap"
        and event.get("reason") in ACTION_UNKNOWN_GAPS
        and event.get("street") in ("flop", "turn")
        and event.get("seat") in (None, *seats)
        for event in events
    )


def _observed(ranges, hole, board, in_hand, events):
    """The model is this decision's, of the seats still in, and each one's flop call was seen."""
    if (
        ranges is None
        or ranges.get("hole") != list(hole)
        or ranges.get("board") != list(board)
    ):
        return False
    model = ranges["model"]
    seats = set(model["ranges"])
    return (
        bool(seats)
        and seats == set(in_hand)
        and not _action_unknown(events, seats)
        and all(
            not assumption.get("skipped")
            and any(
                item.get("street") == "flop" for item in assumption.get("actions", ())
            )
            for assumption in model["assumptions"].values()
        )
    )


def evaluate(
    hole,
    board,
    call,
    action,
    flop_bet_delivered,
    ranges,
    in_hand,
    possible_all_in,
    events,
):
    """Return why this bet should become a check, or None to keep the decision."""
    if (
        len(board) != 4
        or call != 0
        or action not in ("raise", "allin")
        or not flop_bet_delivered
        or possible_all_in  # a seat all-in cannot pay a bet, yet it would count in HS
        or strategy.classify(hole, board) != "pair_top"
        or not _observed(ranges, hole, board, in_hand, events)
    ):
        return None
    value = hand_value.evaluate(
        hole, board, ranges["model"]["ranges"], potentials=False
    )
    if not checks(hole, board, value):
        return None
    return {
        "version": VERSION,
        "hs": value["hs"],
        "better": value["better"],
        "opponents": value["opponents"],
    }
