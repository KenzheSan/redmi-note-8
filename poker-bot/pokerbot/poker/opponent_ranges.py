"""Soft, explainable opponent ranges from supported observations, not known hole cards."""

from itertools import combinations

from pokerbot.poker import hand_codes, strategy
from pokerbot.poker import ranges as preflop_ranges
from pokerbot.poker.equity import rank

VERSION = "soft-actions-v2"
TAIL = {"unknown": 0.25, "station": 0.50, "nit": 0.05, "maniac": 0.50}
STREETS = {0: "preflop", 3: "flop", 4: "turn", 5: "river"}


def _supports(cards, board, action):
    score = rank(list(cards) + board)
    bcat = strategy.board_category(board)
    hv = [hand_codes.RV[c[0]] for c in cards]
    bv = [hand_codes.RV[c[0]] for c in board]
    pair = hv[0] == hv[1] or bool(set(hv) & set(bv))
    top = max(bv) in hv or (hv[0] == hv[1] and hv[0] > max(bv))
    if len(board) == 5 and score == rank(board):
        pair = top = (
            False  # Hole pairs do not improve a hand played entirely from the board.
        )
    made = score[0] >= 2 and (
        score[0] > bcat or (len(board) == 5 and score > rank(board))
    )
    all_cards = list(cards) + board
    flush_draw = len(board) < 5 and any(
        sum(c[1] == su for c in all_cards) == 4 and any(c[1] == su for c in cards)
        for su in "hdcs"
    )
    vals = {hand_codes.RV[c[0]] for c in all_cards}
    if 14 in vals:
        vals.add(1)
    hole_vals = set(hv) | ({1} if 14 in hv else set())
    board_vals = set(bv) | ({1} if 14 in bv else set())
    own_vals = hole_vals - board_vals
    straight_draw = len(board) < 5 and any(
        len(vals & set(range(lo, lo + 5))) == 4 and own_vals & set(range(lo, lo + 5))
        for lo in range(1, 11)
    )
    return made or top or flush_draw or straight_draw or (action == "call" and pair)


def build(hole, board, seats, events, profiles=None, positions=None, table_size=5):
    """Return weighted concrete combos and the assumptions that produced each seat's range."""
    profiles, positions = profiles or {}, positions or {}
    known = hole + board
    if (
        len(hole) != 2
        or len(board) not in STREETS
        or len(set(known)) != len(known)
        or any(c not in strategy.DECK for c in known)
        or "ME" in seats
        or len(set(seats)) != len(seats)
    ):
        raise ValueError("invalid cards or opponent seats")
    combos = list(combinations([c for c in strategy.DECK if c not in known], 2))
    boards = {STREETS[len(board)]: list(board)}
    for e in events:
        if e.get("type") in ("street", "snapshot"):
            b = e.get("board", [])
            if len(b) in STREETS and b == board[: len(b)]:
                boards[STREETS[len(b)]] = list(b)
    actions, seen = [], set()
    for e in events:
        if (
            e.get("type") != "action"
            or e.get("action") not in ("bet", "raise", "call")
            or e.get("certainty") not in ("observed", "inferred")
            or e.get("street") not in STREETS.values()
        ):
            continue
        sig = tuple(e.get(k) for k in ("street", "seat", "action", "to", "amount"))
        if sig not in seen:
            actions.append(e)
            seen.add(sig)
    pre_gap = any(
        e.get("type") == "gap" and e.get("street") == "preflop" for e in events
    )
    pre_raises = [
        e for e in actions if e["street"] == "preflop" and e["action"] == "raise"
    ]
    priority = {"call": 0, "bet": 1, "raise": 2}
    result = {"ranges": {}, "assumptions": {}}
    for seat in seats:
        profile = profiles.get(seat) if profiles.get(seat) in TAIL else "unknown"
        weights = [1.0] * len(combos)
        applied, skipped = [], []
        for event in events:
            if (
                event.get("seat") == seat
                and event.get("type") == "gap"
                and event.get("reason") == "deferred_amount_unconfirmed"
            ):
                reason = str(event.get("street")) + ":deferred_action_unknown"
                if reason not in skipped:
                    skipped.append(reason)
        for street in STREETS.values():
            observed = [
                e for e in actions if e["seat"] == seat and e["street"] == street
            ]
            if not observed:
                continue
            e = max(
                enumerate(observed),
                key=lambda item: (priority[item[1]["action"]], item[0]),
            )[1]
            if street == "preflop":
                if (
                    e["action"] == "raise"
                    and not pre_gap
                    and any(
                        x["seat"] != seat for x in pre_raises[: pre_raises.index(e)]
                    )
                ):
                    group, label = strategy.VS_BIG_RAISE, "confirmed_reraise"
                elif e["action"] in ("raise", "bet"):
                    group, label = (
                        strategy.open_range(positions.get(seat), table_size),
                        "open",
                    )
                else:
                    group, label = strategy.LIMP_CALL | preflop_ranges.BB_DEFEND, "call"
                supported = [hand_codes.hand_code(*c) in group for c in combos]
            elif street not in boards:
                skipped.append(street + ":board_unknown")
                continue
            else:
                supported = [_supports(c, boards[street], e["action"]) for c in combos]
                label = "made_or_draw"
            weights = [
                w * (1.0 if ok else TAIL[profile]) for w, ok in zip(weights, supported)
            ]
            applied.append({"street": street, "action": e["action"], "group": label})
        result["ranges"][seat] = list(zip(combos, weights))
        result["assumptions"][seat] = {
            "model": VERSION,
            "profile": profile,
            "position": positions.get(seat),
            "table_size": table_size,
            "actions": applied,
            "skipped": skipped,
            "combos": len(combos),
            "tail": TAIL[profile],
        }
    return result
