"""Evaluate three proposed postflop lines using only recorded decision prefixes."""

from collections import Counter

from pokerbot.poker import (
    call_bounds,
    history_events,
    regular_lines,
    session_report,
    strategy,
)
from pokerbot.poker import (
    postflop_history as betting,
)

LABELS = {
    "overpair_turn": "Оверпара против второй ставки",
    "river_bluff": "Блеф с промахнувшимся флеш-дро",
    "thin_value": "Добор со второй парой",
}
# Play does not evaluate the lines after these guards or a policy that handled the decision.
GUARDED_WHY = ("small pair limp no set", "sub_bb_opponent check", "4bet flop commit")


def _handled_elsewhere(prefix, decision):
    why = decision.get("why") or ""
    return (
        why.startswith(GUARDED_WHY)
        or strategy.SPR_COMMIT in why
        or any(
            e.get("type") in ("bet_policy", "varied_policy")
            and e.get("handled") is True
            and e.get("frame") == decision.get("frame")
            for e in prefix
        )
    )


def _fold_chips(result, decision, snap, tail):
    """End stack after an observed Call vs the exact stack kept by folding."""
    if (
        not result
        or result["low"] != result["high"]
        or result["bb"] != decision.get("bb")
    ):
        return None
    closing = next((i for i, e in enumerate(tail) if e.get("type") == "hand_end"), None)
    if closing is None or tail[closing].get("finished") is not True:
        return None
    tail = tail[: closing + 1]
    if any(
        e.get("seq") != seq or history_events.is_observation_gap(e)
        for seq, e in enumerate(tail, decision["seq"] + 1)
    ):
        return None
    stack = call_bounds.interval(snap["seats"]["ME"], "stack")
    start, end = (result["event"].get(key) for key in ("stack_start", "stack_end"))
    if (
        not stack
        or stack[0] != stack[1]
        or not strategy.valid_amount(start)
        or not strategy.valid_amount(end)
        or end - start != result["delta"]
    ):
        return None
    observed = next(
        (
            e
            for e in tail
            if e.get("type") in ("action", "decision")
            and (e["type"] == "decision" or e.get("seat") == "ME")
        ),
        {},
    )
    if (
        observed.get("type") != "action"
        or observed.get("action") != "call"
        or observed.get("street") != "turn"
        or observed.get("certainty") not in ("observed", "inferred")
        or observed.get("to") != decision.get("call")
    ):
        return None
    inputs = [
        e for e in tail if e.get("type") == "input_sent" and e["seq"] < observed["seq"]
    ]
    if (
        len(inputs) != 1
        or inputs[0].get("action") != "call"
        or inputs[0].get("street") != "turn"
        or inputs[0].get("frame") != decision.get("frame")
    ):
        return None
    paid = next(
        (
            e
            for e in tail
            if e.get("type") == "snapshot" and e.get("frame") == observed.get("frame")
        ),
        {},
    )
    cost = decision["call"]
    if (
        paid.get("board") != snap["board"]
        or betting._money_conflicted(paid)
        or betting._bet(paid["seats"].get("ME", {})) != (cost, cost)
    ):
        return None
    return stack[0] - end


def audit(rows, *, outcomes=None):
    """Return candidates and refusals separately. Future rows are used only to score outcomes."""
    hands = {}
    for row in rows:
        if row.get("hand_id"):
            hands.setdefault(row["hand_id"], []).append(row)
    decisions = []
    results, _ = session_report._confirmed_results(
        rows if outcomes is None else outcomes,
        {hand_id.split(":", 1)[0] for hand_id in hands},
    )
    for hand_id, events in hands.items():
        hole = None
        seen = set()
        for i, decision in enumerate(events):
            if decision.get("type") == "hand_start":
                hole = decision.get("hole")
                continue
            if decision.get("type") != "decision" or decision.get("opponents") not in (
                None,
                1,
            ):
                continue
            board = decision.get("board") or []
            if (
                not isinstance(hole, list)
                or not isinstance(board, list)
                or not strategy.valid_cards(hole, board)
            ):
                continue
            line, original = regular_lines.applied_line(decision)
            applied = line is not None
            if not applied:
                line, original = (
                    regular_lines.select_line(decision, hole, board),
                    decision,
                )
            if line is None:
                continue
            evidence = events[: i + 1]
            sequence = [e.get("seq") for e in evidence]
            if applied:
                # The bot already played the line: the outcome of the replaced action is unknown.
                candidate, amount, refusal, snap = (
                    decision["action"],
                    decision.get("requested_to"),
                    None,
                    None,
                )
            elif any(
                type(seq) is not int or seq != n for n, seq in enumerate(sequence, 1)
            ):
                candidate, amount, refusal, snap = (
                    None,
                    None,
                    "неполная последовательность",
                    None,
                )
            elif _handled_elsewhere(evidence[:-1], decision):
                candidate, amount, refusal, snap = (
                    None,
                    None,
                    "решение приняла другая политика",
                    None,
                )
            else:
                candidate, amount, refusal, snap = regular_lines.evaluate(
                    evidence[:-1], decision, hole, board, line
                )
            chips = None
            if (
                candidate == "fold"
                and line not in seen
                and not applied
                and not decision.get("dry_run")
            ):
                chips = _fold_chips(
                    results.get(hand_id), decision, snap, events[i + 1 :]
                )
            if candidate:
                seen.add(line)
            decisions.append(
                dict(
                    line=line,
                    hand_id=hand_id,
                    time=decision.get("time"),
                    seq=decision.get("seq"),
                    hole=hole,
                    board=board,
                    villain=decision.get("villain") or "unknown",
                    before=original["action"],
                    candidate=candidate,
                    applied=applied,
                    amount=amount,
                    refusal=refusal,
                    chips=chips,
                )
            )
    return {"hands": len(hands), "decisions": decisions}


def render(report):
    names = {"call": "Колл", "fold": "фолд", "check": "Чек", "raise": "Ставка"}
    lines = [f"Офлайн-проверка трёх линий | раздач {report['hands']}"]
    for line in LABELS:
        rows = [row for row in report["decisions"] if row["line"] == line]
        candidates = [row for row in rows if row["candidate"]]
        measured = [row["chips"] for row in candidates if row["chips"] is not None]
        applied = sum(row["applied"] for row in candidates)
        lines.append(
            f"{LABELS[line]} — отобрано {len(rows)}, изменений {len(candidates)} "
            f"(применено ботом {applied}), проверен результат {len(measured)}"
        )
        if measured:
            lines.append(f"  Фишки на проверенных раздачах {sum(measured):+d}")
        selected = Counter(row["villain"] for row in rows)
        changed = Counter(row["villain"] for row in candidates)
        if selected:
            lines.append(
                "  Профили, изменения из отобранных — "
                + ", ".join(
                    f"{kind} {changed[kind]}/{n}"
                    for kind, n in sorted(selected.items())
                )
            )
        rejected = Counter(row["refusal"] for row in rows if row["refusal"])
        if rejected:
            lines.append(
                "  Отказы — "
                + ", ".join(f"{reason} ({n})" for reason, n in rejected.most_common())
            )
        for row in candidates:
            action = names[row["candidate"]].lower()
            amount = f" {row['amount']}" if row["amount"] is not None else ""
            chips = (
                " · результат неизвестен"
                if row["chips"] is None
                else f" · {row['chips']:+d} фишек"
            )
            played = " · применено ботом" if row["applied"] else ""
            lines.append(
                f"  {row['hand_id']} #{row['seq']} {row['villain']} "
                f"{' '.join(row['hole'])} на {' '.join(row['board'])} "
                f"{names[row['before']]} → {action}{amount}{played}{chips}"
            )
    return "\n".join(lines)
