"""Offline hypotheses from completed hands preceding each saved decision only."""

from collections import defaultdict

from pokerbot.poker import (
    hand_codes,
    history_events,
    opponent_responses,
    players,
    strategy,
)

MIN_OPPORTUNITIES = 20
CALL_RATE = 0.60
FOLD_RATE = 0.65
CHECK_BET_RATE = 0.60


def _safe_board(board):
    """A conservative dry-board filter; this is a hypothesis, not a value estimate."""
    if len(board) not in (3, 4, 5):
        return False
    ranks = [hand_codes.RV[c[0]] for c in board]
    if len(set(ranks)) != len(ranks) or max(board.count(c) for c in board) > 1:
        return False
    if max(sum(c[1] == suit for c in board) for suit in "shdc") > (
        1 if len(board) == 3 else 2
    ):
        return False
    # Any three ranks in five consecutive ranks can already connect strongly.
    values = set(ranks) | ({1} if 14 in ranks else set())
    return all(
        sum(low <= value <= low + 4 for value in values) < 3 for low in range(1, 11)
    )


def _qualified(rows, metric, threshold):
    """Unknown opportunities lower confidence rather than disappearing from the rate."""
    return [
        (key, row)
        for key, row in rows.items()
        if row.get("opportunities", 0) >= MIN_OPPORTUNITIES
        and row.get(metric, 0) / row["opportunities"] >= threshold
    ]


def suggest(event, prefix, profiles):
    """Return advice beside the actual action, never an executable replacement."""
    snapshot = next((e for e in reversed(prefix) if e.get("type") == "snapshot"), {})
    seats = snapshot.get("seats", {})
    ambiguous_labels = set()
    for observation in prefix:
        if observation.get("type") in ("hand_start", "snapshot"):
            observed_seats = observation.get("players", observation.get("seats", {}))
            ambiguous_labels.update(players.duplicate_labels(observed_seats))
    ids = players.identities(seats, ambiguous_labels)
    active = [n for n, rec in seats.items() if rec.get("cards") is True]
    opponents = [n for n in active if n != "ME"]
    mode = "heads_up" if len(active) == 2 else "multiway"
    street = event.get("street")
    board = event.get("board", [])
    start = next((e for e in prefix if e.get("type") == "hand_start"), {})
    acts_after = (
        opponent_responses.after_hero(
            snapshot.get("seat_order"), snapshot.get("dealer"), set(active), "ME"
        )
        if snapshot.get("dealer") == start.get("dealer")
        else None
    ) or []
    hole = start.get("hole", [])
    safe = strategy.valid_cards(hole, board) and _safe_board(board)
    strong = safe and strategy.classify(hole, board) == "strong"
    uncertain = (
        not history_events.start_complete(prefix)
        or snapshot.get("board") != board
        or (
            "frame" in snapshot
            and "frame" in event
            and snapshot["frame"] != event["frame"]
        )
        or any(history_events.is_observation_gap(e) for e in prefix)
    )
    results = []
    for seat in opponents or [None]:
        identity = ids.get(seat) if not uncertain else None
        profile = profiles.get(identity, {})
        response = {
            key: row
            for key, row in profile.get("responses", {}).items()
            if key.startswith(str(street) + "|")
            and key.endswith("|" + mode)
            and "unknown_size" not in key
        }
        after_check = {
            key: row
            for key, row in profile.get("after_check", {}).items()
            if key == str(street) + "|" + mode
        }
        advice = {
            "profile_id": identity,
            "label": seats.get(seat, {}).get("label"),
            "seat": seat,
            "opportunities": 0,
            "unknown": 0,
            "bucket": None,
            "requested_to": event.get("requested_to"),
            "reason": "Сведений мало или метка неизвестна: оставить базовую стратегию.",
        }
        calls = _qualified(response, "call", CALL_RATE)
        folds = _qualified(response, "fold", FOLD_RATE)
        aggression = _qualified(after_check, "bet", CHECK_BET_RATE)
        chosen = None
        if seat in snapshot.get("all_in", []):
            advice["reason"] = (
                "Соперник уже в all-in: добор, блеф и чек-ловушка против него неприменимы."
            )
        elif (
            aggression
            and strong
            and mode == "heads_up"
            and event.get("call") == 0
            and seat in acts_after
        ):
            # A check can induce a bet only from an opponent still to act after us.
            chosen = max(aggression, key=lambda item: item[1]["opportunities"])
            advice["reason"] = (
                "Часто ставит после нашего чека: рассмотреть чек сильной руки один на один на безопасном борде."
            )
        elif calls:
            chosen = max(calls, key=lambda item: item[1]["opportunities"])
            advice["reason"] = (
                "Часто коллирует: рассмотреть более крупный добор только с рукой, которой ответят хуже."
            )
        elif folds and safe and event.get("call") == 0:
            small = [item for item in folds if "|<=1/3|" in item[0]]
            if small:
                chosen = max(small, key=lambda item: item[1]["opportunities"])
                advice["reason"] = (
                    "Часто фолдит на малый размер: рассмотреть небольшую ставку до 1/3 банка на сухом борде."
                )
        if chosen:
            key, row = chosen
            advice.update(
                bucket=key,
                opportunities=row["opportunities"],
                unknown=row.get("unknown", 0),
            )
        else:
            advice["opportunities"] = sum(
                row["opportunities"] for row in response.values()
            )
            advice["unknown"] = sum(row.get("unknown", 0) for row in response.values())
        results.append(advice)
    return results


def at_decisions(rows):
    """Replay journal order; never read future hand actions or current players.json.

    Only a hand_end already encountered adds its finished-hand samples. A
    decision in the same hand cannot consume its later response or shown cards.
    """
    prefixes, profiles, result = defaultdict(list), {}, {}
    for event in rows:
        if event.get("dry_run") or not event.get("hand_id"):
            continue
        hand_id = event["hand_id"]
        prefix = prefixes[hand_id]
        if event.get("type") == "decision":
            result[(hand_id, event.get("seq"))] = suggest(event, prefix, profiles)
        prefix.append(event)
        if event.get("type") == "hand_end":
            observation = opponent_responses.collect(prefix)
            profiles = opponent_responses.merge(profiles, observation["profiles"])
    return result
