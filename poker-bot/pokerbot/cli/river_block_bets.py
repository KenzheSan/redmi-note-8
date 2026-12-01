"""Verify river block-bet decisions against saved delivery evidence, with no game I/O."""

from collections import defaultdict

from pokerbot.poker import hand_eval, limits, players, river_block_bet, strategy
from pokerbot.poker.history import HandHistory


def _displayed_pot(snapshot):
    recoveries = (snapshot.get("amount_recovery") or {}).get("recoveries", ())
    for recovery in recoveries:
        if recovery.get("field") == "pot" and recovery.get("seat") is None:
            return {"pot": recovery.get("before"), "pot_step": recovery.get("step")}
    return snapshot


def _replay(hand_id, prefix, decision):
    snapshot = next((e for e in reversed(prefix) if e.get("type") == "snapshot"), {})
    start = next((e for e in prefix if e.get("type") == "hand_start"), {})
    money = next((e for e in reversed(prefix) if e.get("type") == "pot_context"), None)
    hole, board = start.get("hole", ()), decision.get("board", ())
    pot, bb = decision.get("pot"), decision.get("bb")
    opponent = (decision.get("villain_info") or {}).get("seat")
    if (
        not snapshot
        or snapshot.get("frame") != decision.get("frame")
        or money is None
        or money.get("frame") != decision.get("frame")
        or decision.get("all_in_signal")
        or decision.get("amount_conflict")
        or money.get("required")
        or money.get("all_in")
        or not hand_eval.valid_cards(hole, board)
        or len(board) != 5
        or not limits.valid_amount(pot, positive=True)
        or not limits.valid_amount(bb, positive=True)
        or not river_block_bet.opponent_allowed(
            decision.get("villain"),
            decision.get("villain_info") or {},
            opponent,
            players.identities(snapshot.get("seats", {})),
        )
    ):
        return None
    hand = HandHistory(hand_id, hole)
    hand.events = prefix
    hand.previous = snapshot
    hand.folded.update(money.get("folded", ()))
    return river_block_bet.sizing(
        hand,
        hole,
        board,
        dealer=decision.get("dealer", snapshot.get("dealer")),
        opponent=opponent,
        pot=pot,
        displayed=_displayed_pot(snapshot),
        bb=bb,
        pair_cap=strategy.own_pair_bet_cap(
            decision.get("eff"),
            decision.get("eff_low"),
            bb,
            decision.get("hero_stack_low"),
        ),
    )


def render(rows):
    hands = defaultdict(list)
    for row in rows:
        hands[row["hand_id"]].append(row)
    result = []
    for hand_id, events in hands.items():
        events = sorted(events, key=lambda event: event.get("seq", 0))
        decisions = [
            i
            for i, event in enumerate(events)
            if (event.get("type"), event.get("street")) == ("decision", "river")
        ]
        for index, next_index in zip(decisions, decisions[1:] + [len(events)]):
            decision = events[index]
            outcome = events[index + 1 : next_index]
            submitted = any(
                e.get("type") == "input_sent" and e.get("street") == "river"
                for e in outcome
            )
            if not submitted and any(
                e.get("type") == "gap"
                and e.get("reason")
                in ("decision_stale_after_equity", "decision_stale_after_pause")
                for e in outcome
            ):
                continue
            if decision.get("call") == 0 and (
                decision.get("action") == "check"
                or decision.get("why", "").endswith(river_block_bet.REASON)
            ):
                bet = _replay(hand_id, events[:index], decision)
                if bet is None:
                    result.append(f"{hand_id} — чек, условий блок-бета не видно")
                else:
                    result.append(
                        f"{hand_id} — блок-бет {bet.amount}, потолок {bet.max_amount}"
                    )
            if submitted:
                break
    return "\n".join(result) or "В выбранной истории нет подходящих риверных решений"
