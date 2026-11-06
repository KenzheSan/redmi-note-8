"""Rate recorded made-hand decisions offline, from each decision's verified prefix only."""

from pokerbot.poker import (
    hand_value,
    opponent_ranges,
    range_predictions,
    range_replay,
    strategy,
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
        model = range_predictions.restore(frozen, opponent_ranges.VERSION)
    except ValueError as error:
        return dict(row, refusal="replay_refused", detail=str(error))
    return dict(
        row,
        baseline_source=request.get("baseline_source"),
        value=hand_value.evaluate(hole, board, model["ranges"]),
    )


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
