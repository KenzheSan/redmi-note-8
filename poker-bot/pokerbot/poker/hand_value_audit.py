"""Rate recorded made-hand decisions offline, from each decision's verified prefix only."""

from pokerbot.poker import (
    hand_value,
    opponent_ranges,
    range_predictions,
    range_replay,
    strategy,
    turn_value_policy,
)

MADE_KINDS = ("strong", "pair_top", "pair_mid")


def _hand_rows(rows):
    hands = {}
    for row in rows:
        hands.setdefault(row.get("hand_id"), []).append(row)
    return hands


def _request_for(decision, hand_rows):
    """The range request frozen for this decision: it brackets the decision on the same board."""
    for row in hand_rows:
        if (
            row.get("type") == "range_request"
            and row.get("seq", 0) > decision["seq"]
            and row.get("through_seq", decision["seq"]) < decision["seq"]
            and row.get("board") == decision["board"]
        ):
            return row
    return None


def _preflop_aggressor(hand_rows):
    actions = [
        row.get("action")
        for row in hand_rows
        if row.get("type") == "decision" and not row.get("board")
    ]
    return bool(actions) and actions[-1] == "raise"


def _villain(request):
    profiles = list(request.get("profiles", {}).values())
    known = len(profiles) == 1 and profiles[0] != "unknown"
    return profiles[0] if known else None


def turn_plan(hole, board, ranges, pot, bb, aggressor, villain, betting=True):
    """Rate each turn after our flop bet, and list where today's rules bet a bluff catcher.

    betting=False keeps the ratings only: after our All-in no further bet or raise is possible.
    """
    classes = {}
    bets = []
    context = {"bb": bb, "villain": villain, "prev_street_action": "raise"}
    for card, value in hand_value.next_cards(hole, board, ranges).items():
        classes.setdefault(value["bucket"], []).append(card)
        if not betting:
            continue
        action = strategy.postflop(
            hole, board + [card], 0, pot, aggressor, len(ranges), context
        )[0]
        # A one-pair bet here would become a check in the game, so only other bets remain listed.
        if (
            value["bucket"] == "bluff_catcher"
            and action in ("raise", "allin")
            and not turn_value_policy.checks(hole, board + [card], value)
        ):
            bets.append(card)
    return {
        "classes": classes,
        "bets_into_bluff_catcher": bets,
        "betting_applicable": betting,
    }


def _audit_decision(decision, hole, hand_rows):
    board = decision["board"]
    row = {
        "hand_id": decision["hand_id"],
        "seq": decision["seq"],
        "hole": hole,
        "board": board,
        "kind": strategy.classify(hole, board),
        "action": decision.get("action"),
        "requested_to": decision.get("requested_to"),
        "call": decision.get("call"),
        "pot": decision.get("pot"),
        "why": decision.get("why"),
    }
    if row["kind"] not in MADE_KINDS:
        return None
    request = _request_for(decision, hand_rows)
    if request is None:
        return dict(row, refusal="no_request")
    try:
        frozen = range_replay.replay(request, hand_rows)
        version = frozen.get("baseline_version", opponent_ranges.VERSION)
        model = range_predictions.restore(frozen, version)
    except ValueError as error:
        return dict(row, refusal="replay_refused", detail=str(error))
    value = hand_value.evaluate(hole, board, model["ranges"])
    row.update(
        baseline_source=request.get("baseline_source"),
        baseline_version=version,
        value=value,
    )
    if len(board) == 3 and row["action"] in ("raise", "allin"):
        betting = row["action"] != "allin"
        row["raise_response"] = (
            hand_value.RAISE_RESPONSES.get(value["bucket"]) if betting else None
        )
        row["turn_plan"] = turn_plan(
            hole,
            board,
            model["ranges"],
            pot=(row["pot"] or 0) + 2 * (row["requested_to"] or 0),
            bb=decision.get("bb"),
            aggressor=_preflop_aggressor(hand_rows),
            villain=_villain(request),
            betting=betting,
        )
    return row


def audit(rows):
    """Return one row per postflop made-hand decision; a refusal never guesses a value."""
    report = []
    for hand_rows in _hand_rows(rows).values():
        start = next((r for r in hand_rows if r.get("type") == "hand_start"), {})
        hole = start.get("hole")
        for decision in hand_rows:
            board = decision.get("board")
            if (
                decision.get("type") != "decision"
                or not board
                or not strategy.valid_cards(hole or [], board)
            ):
                continue
            row = _audit_decision(decision, hole, hand_rows)
            if row is not None:
                report.append(row)
    return report
