"""Per-rule results over journal records: how often each listed rule acted and what those hands brought.

Pure functions over the event dicts (no I/O); the records may stream (one pass). A rule acted in a hand
when a non-dry-run decision's reason carries its marker on the rule's street and the input it makes was
then sent (input_sent): a refused bluff, a check with a similar reason, and a bet the executor
redirected or cancelled do not count (review xhigh 2026-12-02). The hand result is its journaled
hand_result or unattributed_balance_change, replaced by the hands.csv row of the same time when one
exists (bust-and-rebuy rows are fixed there by hand). Hands without a result are counted but not
averaged; a hand counts once per rule and may count for several rules. The mean is per hand where the
rule acted, not BB/100, without all-in luck removed; an interval is shown only from MIN_HANDS known
results: judge a rule over distance (user's plan 2026-12-02).
"""

import math
from itertools import groupby

from pokerbot.poker import (
    amounts,
    call_bounds,
    facing_bet,
    four_bet,
    history_events,
    limits,
    preflop,
    strategy,
)

PREFLOP, POSTFLOP = "preflop", "postflop"
BIG_THREE_BET = "big_three_bet"
RULES = (
    (
        "bb_wide_suited",
        "Широкая защита BB одномастной",
        preflop.BB_WIDE_SUITED,
        ("call",),
        PREFLOP,
    ),
    (
        "bb_wide_offsuit_hu",
        "Защита BB разномастной один на один",
        preflop.BB_WIDE_OFFSUIT_HU,
        ("call",),
        PREFLOP,
    ),
    (
        "bb_vs_raise_hu",
        "Защита BB против рейза 2,5–4 ББ один на один",
        preflop.BB_WIDE_HU_RAISE,
        ("call",),
        PREFLOP,
    ),
    (
        "bb_set_mine",
        "Колл BB малой парой ради сета",
        preflop.BB_SET_MINE,
        ("call",),
        PREFLOP,
    ),
    (
        "cheap_reraise",
        "Колл дешёвого перерейза нашего открытия",
        " vs cheap reraise",
        ("call",),
        PREFLOP,
    ),
    (
        "unread_allin_call",
        "Колл олл-ина с непрочитанной ставкой после нашего рейза",
        preflop.UNREAD_ALLIN_CALL,
        ("call",),
        PREFLOP,
    ),
    (
        "reraise_behind_call",
        "Колл мелкого перерейза, когда за нами ещё игрок",
        preflop.RERAISE_BEHIND_CALL,
        ("call",),
        PREFLOP,
    ),
    (
        "light_reraise",
        "Колл лёгкого перерейза нашего открытия",
        " vs light reraise",
        ("call",),
        PREFLOP,
    ),
    (
        "bb_pair_check",
        "Чек 77–99 в BB после лимперов",
        preflop.BB_PAIR_CHECK,
        ("check",),
        PREFLOP,
    ),
    (
        BIG_THREE_BET,
        "3-бет ×4 с QQ+ и AK на CO/BTN",
        preflop.BIG_THREE_BET,
        ("raise",),
        PREFLOP,
    ),
    (
        "sb_late_3bet",
        "3-бет AQo с SB против позднего открытия",
        " 3bet vs late",
        ("raise",),
        PREFLOP,
    ),
    (
        "station_call",
        "Колл AQo/AJs/KQs против рейза станции",
        preflop.STATION_CALL,
        ("call",),
        PREFLOP,
    ),
    (
        "short_allin_call",
        "Колл короткого олл-ина до 10 ББ",
        " vs short allin",
        ("call",),
        PREFLOP,
    ),
    (
        "allin_behind_call",
        "Колл олл-ина при игроках за нами",
        preflop.ALLIN_BEHIND_CALL,
        ("call",),
        PREFLOP,
    ),
    (
        "big_raise_pair",
        "TT/JJ против рейза до 10 ББ",
        " vs big raise pair",
        ("call",),
        PREFLOP,
    ),
    (
        "called_reraise_fold",
        "Фолд на перерейз после нашего колла выше 8 ББ",
        preflop.RERAISED_AFTER_CALL,
        ("fold",),
        PREFLOP,
    ),
    (
        "ak_shove",
        "Олл-ин AK против рейза 15–40 ББ",
        preflop.AK_SHOVE,
        ("allin",),
        PREFLOP,
    ),
    (
        "ak_reg_fold",
        "Фолд AK на олл-ин регуляра глубже 100 ББ",
        preflop.AK_REG_FOLD,
        ("fold",),
        PREFLOP,
    ),
    ("preflop_cheap", "Префлоп-колл до 8% банка", " cheap price", ("call",), PREFLOP),
    ("limp_complete", "Доплата SB в лимп-банке", " limp complete", ("call",), PREFLOP),
    (
        "overlimp_edge",
        "Овер-лимп CO/BTN одномастным краем чарта",
        preflop.LIMP_EDGE,
        ("call",),
        PREFLOP,
    ),
    ("overlimp", "Овер-лимп CO/BTN", " overlimp", ("call",), PREFLOP),
    (
        "turn_check_raise_trap",
        "Чек сильной рукой на тёрне под чек-рейз",
        "turn_check_raise_trap mixed_check",
        ("check",),
        POSTFLOP,
    ),
    (
        "turn_check_raise_trap_bet",
        "Ставка сильной рукой на тёрне вместо чека (контроль)",
        "turn_check_raise_trap mixed_keep_bet",
        ("raise", "allin"),
        POSTFLOP,
    ),
    (
        "check_raise_trap",
        "Чек сильной рукой на флопе под чек-рейз",
        "check_raise_trap mixed_check",
        ("check",),
        POSTFLOP,
    ),
    (
        "check_raise_trap_bet",
        "Ставка сильной рукой на флопе вместо чека (контроль)",
        "check_raise_trap mixed_keep_bet",
        ("raise", "allin"),
        POSTFLOP,
    ),
    (
        "turn_scare_bluff",
        "Блеф на страшном тёрне",
        strategy.TURN_SCARE_BLUFF,
        ("raise",),
        POSTFLOP,
    ),
    (
        "turn_barrel",
        "Вторая ставка на тёрне",
        strategy.TURN_BARREL,
        ("raise",),
        POSTFLOP,
    ),
    ("turn_probe", "Проба на тёрне с дро", strategy.TURN_PROBE, ("raise",), POSTFLOP),
    (
        "river_delayed_bluff",
        "Блеф ривера после прочеканного тёрна",
        strategy.RIVER_DELAYED_BLUFF,
        ("raise",),
        POSTFLOP,
    ),
    (
        "river_bluff",
        "Блеф ривера после нашей ставки",
        strategy.RIVER_BLUFF,
        ("raise",),
        POSTFLOP,
    ),
    ("river_block_bet", "Блок-бет на ривере", "river block bet", ("raise",), POSTFLOP),
    (
        "multiway_draw",
        "Ставка дро втроём на флопе",
        strategy.MULTIWAY_DRAW,
        ("raise",),
        POSTFLOP,
    ),
    (
        "wet_air_cbet",
        "Контбет воздухом на мокром флопе",
        strategy.WET_AIR_CBET,
        ("raise",),
        POSTFLOP,
    ),
    ("air_cbet", "Контбет воздухом", strategy.AIR_CBET_FLOOR, ("raise",), POSTFLOP),
    ("bluff_cbet", "Блеф-контбет", strategy.BLUFF_CBET, ("raise",), POSTFLOP),
    (
        "semi_bluff_check_raise",
        "Чек-рейз комбо-дро",
        facing_bet.SEMI_BLUFF_CHECK_RAISE,
        ("raise",),
        POSTFLOP,
    ),
    (
        "short_stack_commit",
        "Олл-ин вэлью при остатке ≤ ⅓ банка",
        strategy.SHORT_STACK_COMMIT,
        ("allin",),
        POSTFLOP,
    ),
    (
        "spr_commit",
        "Олл-ин одной парой при SPR ≤ 1",
        strategy.SPR_COMMIT,
        ("allin", "raise"),
        POSTFLOP,
    ),
    (
        "small_bet_raise",
        "Рейз топ-парой на маленькую ставку",
        facing_bet.SMALL_BET_RAISE,
        ("raise", "allin"),
        POSTFLOP,
    ),
    (
        "street_call_limit",
        "Фолд одной парой или дро: третий колл на улице",
        strategy.STREET_CALL_LIMIT,
        ("fold",),
        POSTFLOP,
    ),
    (
        "short_depth_own",
        "Колл топ-парой или дро: наш стек меньше банка",
        facing_bet.SHORT_DEPTH_OWN,
        ("call",),
        POSTFLOP,
    ),
    (
        "short_depth_allin",
        "Колл олл-ина топ-парой или дро при коротком третьем игроке",
        facing_bet.SHORT_DEPTH_ALLIN,
        ("call",),
        POSTFLOP,
    ),
    (
        "second_barrel_call",
        "Колл второй ставки тёрна топ-парой",
        facing_bet.SECOND_BARREL_CALL,
        ("call",),
        POSTFLOP,
    ),
    (
        "checked_river_call",
        "Колл ставки ривера высокой парой после наших чеков",
        facing_bet.CHECKED_RIVER_CALL,
        ("call",),
        POSTFLOP,
    ),
    ("tilt_call", "Колл против тильтующего", preflop.TILT_CALL, ("call",), PREFLOP),
    (
        "pair_draw_call",
        "Колл ставки тёрна парой с дро",
        facing_bet.PAIR_DRAW_CALL,
        ("call",),
        POSTFLOP,
    ),
    (
        "reraised_pot_call",
        "Дешёвый колл оверкартами после нашего 3-бета или 4-бета",
        facing_bet.RERAISED_POT_CALL,
        ("call",),
        POSTFLOP,
    ),
    (
        "raised_pot_call",
        "Дешёвый колл оверкартами после нашего рейза",
        facing_bet.RAISED_POT_CALL,
        ("call",),
        POSTFLOP,
    ),
    (
        "second_pair_bet",
        "Ставка второй парой на спокойном флопе",
        strategy.SECOND_PAIR_BET,
        ("raise", "allin"),
        POSTFLOP,
    ),
    (
        "small_bet_call",
        "Колл мелкой ставки: оверкарты на флопе, средняя пара на тёрне",
        facing_bet.SMALL_BET_CALL,
        ("call",),
        POSTFLOP,
    ),
    (
        "last_chips_call",
        "Колл последних фишек соперника одной парой",
        facing_bet.LAST_CHIPS_CALL,
        ("call",),
        POSTFLOP,
    ),
    (
        "allin_raise_call",
        "Колл олл-ин-рейза топ-парой",
        " allin raise call",
        ("call",),
        POSTFLOP,
    ),
    (
        "flush_turn_call",
        "Без рейза на тёрне с четырьмя картами масти",
        facing_bet.FLUSH_TURN_NO_RAISE,
        ("call",),
        POSTFLOP,
    ),
    (
        "flush_turn_raise_fold",
        "Фолд на рейз нашей ставки на тёрне с четырьмя картами масти",
        strategy.FLUSH_TURN_RAISE_FOLD,
        ("fold",),
        POSTFLOP,
    ),
    (
        "river_raise_made_fold",
        "Фолд готовой рукой на рейз ривера",
        "river raise made fold",
        ("fold",),
        POSTFLOP,
    ),
    (
        "committed_raise_allin",
        "Олл-ин топ-парой на рейз нашей ставки флопа",
        facing_bet.COMMITTED_RAISE_ALLIN,
        ("allin", "raise"),
        POSTFLOP,
    ),
    (
        "river_nuts_reraise",
        "Олл-ин натсом на рейз нашей ставки ривера",
        facing_bet.RIVER_NUTS_RERAISE_ALLIN,
        ("allin", "raise"),
        POSTFLOP,
    ),
    (
        "river_low_full_house_call",
        "Младший фулл-хаус на ривере коллирует ставку",
        facing_bet.RIVER_LOW_FULL_HOUSE,
        ("call",),
        POSTFLOP,
    ),
    (
        "weak_strong_raise",
        "Слабая «сильная» рука коллирует",
        " weak strong raise",
        ("call",),
        POSTFLOP,
    ),
    (
        "cheap_equity_call",
        "Дешёвый колл по шансам",
        " cheap equity",
        ("call",),
        POSTFLOP,
    ),
    (
        "multiway_flop_draw_call",
        "Колл хорошего дро на флопе против двоих и более",
        facing_bet.MULTIWAY_FLOP_DRAW,
        ("call",),
        POSTFLOP,
    ),
    (
        "flop_draw_call",
        "Колл дро на флопе по шансам",
        " flop draw",
        ("call",),
        POSTFLOP,
    ),
    (
        "cheap_raise_call",
        "Колл пары на рейз нашей ставки до 10%",
        facing_bet.CHEAP_RAISE_CALL,
        ("call",),
        POSTFLOP,
    ),
    (
        "cheap_call_postflop",
        "Дешёвый колл после флопа (пара или карта выше доски)",
        " cheap price",
        ("call",),
        POSTFLOP,
    ),
)
SENT = {
    "raise": ("raise", "allin"),
    "allin": ("allin", "raise"),
    "call": ("call",),
    "fold": ("fold",),
    "check": ("check",),
}
RESULT_TYPES = ("hand_result", "unattributed_balance_change")
TYPES = ("decision", "input_sent") + RESULT_TYPES
RESPONSE_TYPES = ("decision", "input_sent", "action", "gap", "street", "snapshot")
MIN_HANDS = 20
T95 = {
    19: 2.093,
    20: 2.086,
    21: 2.080,
    22: 2.074,
    23: 2.069,
    24: 2.064,
    25: 2.060,
    26: 2.056,
    27: 2.052,
    28: 2.048,
    29: 2.045,
    30: 2.042,
}
Z95 = 1.96
EMPTY = "Правила в журнале не срабатывали"


def rule_of(event):
    """The RULES row whose marker is in this decision's reason on its street, or None."""
    why = event.get("why") or ""
    is_preflop = event.get("street") == PREFLOP
    for row in RULES:
        if row[2] in why and is_preflop == (row[4] == PREFLOP):
            return row
    return None


def _sent_bigger_three_bet(pick, delivery):
    """Credit the increase only when the dispatched amount lies above the previous target."""
    previous = pick.get("fallback_raise_to")
    planned, requested = pick.get("requested_to"), delivery.get("requested_to")
    low = (
        delivery.get("actual_to")
        if delivery.get("actual_to_exact") is True
        else delivery.get("min_actual_to")
    )
    return (
        limits.valid_amount(previous, positive=True)
        and limits.valid_amount(planned, positive=True)
        and limits.valid_amount(requested, positive=True)
        and previous < requested <= planned
        and limits.valid_amount(low, positive=True)
        and low > previous
    )


def _sent_rules(events, start, results, corrections):
    pending, sent = None, {}
    for index, row in enumerate(events):
        kind = row.get("type")
        if kind in RESULT_TYPES:
            delta = corrections.get(row.get("csv_time"), row.get("delta_bb"))
            if row.get("result_hand_id") and isinstance(delta, (int, float)):
                results[row["result_hand_id"]] = delta
        elif kind == "decision":
            pending = None
            rule = rule_of(row)
            day = (row.get("time") or "")[:10]
            if (
                rule is not None
                and not row.get("dry_run")
                and row.get("action") in rule[3]
                and not (start and day < start)
            ):
                pending = (rule[0], SENT[row["action"]], day, index)
        elif kind == "input_sent" and pending is not None:
            if row.get("action") == "open_raise_panel":
                continue
            key, inputs, day, decision = pending
            pending = None
            if row.get("action") not in inputs:
                continue
            if key != BIG_THREE_BET or _sent_bigger_three_bet(events[decision], row):
                sent.setdefault(key, (day, decision, index))
    return sent


def summarize(rows, since=None, corrections=None):
    """Summarize a stream containing both sent rules and their observations."""
    return with_responses(*collect(rows, since=since, corrections=corrections))


def collect(rows, since=None, corrections=None):
    """Return financial summaries and per-hand responses, if present in the stream.

    `since` filters acting decisions by date. `corrections` replaces deltas by hands.csv time.
    Every sent bigger 3-bet appears in the response map, including missing observations.
    """
    corrections = corrections or {}
    start = since.isoformat() if since else None
    results, acted, responses = {}, {}, {}
    for hand, group in groupby(rows, key=lambda row: row.get("hand_id")):
        events = list(group)
        for key, (day, decision, sent) in _sent_rules(
            events, start, results, corrections
        ).items():
            acted.setdefault(key, {}).setdefault(hand, day)
            if key == BIG_THREE_BET and hand not in responses:
                responses[hand] = _opener_response(events, decision, sent)
    summary = {key: _stats(hands, results) for key, hands in acted.items()}
    return summary, responses


def with_responses(summary, responses):
    """Attach the response counts to the financial summary."""
    if BIG_THREE_BET in summary:
        summary[BIG_THREE_BET].update(
            opener_folds=sum(action == "fold" for action in responses.values()),
            opener_confirmed=sum(action is not None for action in responses.values()),
        )
    return summary


def _opener_response(events, decision, sent):
    """Find an observed answer to this input before the price changes again."""
    pick, delivery = events[decision], events[sent]
    prefix = [e for e in events[: decision + 1] if e.get("street") == PREFLOP]
    if (
        pick.get("single_raise") is False
        or delivery.get("street") != PREFLOP
        or any(
            e.get("type") == "action" or history_events.is_observation_gap(e)
            for e in events[decision + 1 : sent]
        )
    ):
        return None
    opening = _opening_action(prefix, pick.get("bb"))
    if opening is None:
        return None
    opened = _wager_bounds(prefix, opening)
    raise_bounds = pick.get("single_raise_bounds")
    shown = pick.get("shown_call", pick.get("call"))
    low, high = raise_bounds if raise_bounds is not None else (shown, shown)
    if (
        not limits.valid_amount(low, positive=True)
        or not limits.valid_amount(high, positive=True)
        or opened is None
        or max(low, opened[0]) > min(high, opened[1])
    ):
        return None
    return _direct_response(
        events[sent + 1 :], opening["seat"], min(high, opened[1]), delivery
    )


def _opening_action(prefix, bb):
    raises = [
        e
        for e in prefix
        if e.get("type") == "action" and e.get("action") in ("bet", "raise")
    ]
    if not raises:
        return _opening_contribution(prefix, bb)
    if len(raises) == 1 and (raiser := _original_raiser(prefix)) is not None:
        return raises[0] if raiser == raises[0].get("seat") else None
    return None


def _opening_contribution(prefix, bb):
    """Recover an opener only when one turn and the full prefix prove a single raise."""
    if not limits.valid_amount(bb, positive=True):
        return None
    frames = {
        e["frame"]: e
        for e in prefix
        if e.get("type") == "snapshot" and type(e.get("frame")) is int
    }
    for event in prefix:
        if (
            event.get("type") != "action"
            or event.get("action") != "contribution"
            or event.get("allin") is not False
            or type(event.get("frame")) is not int
        ):
            continue
        frame = event["frame"]
        if not _opening_turn(frames.get(frame - 1), frames.get(frame), event, bb):
            continue
        proven = [
            dict(e, action="raise", certainty="inferred") if e is event else e
            for e in prefix
        ]
        proof = four_bet.preflop_context(proven, bb)
        if (
            proof
            and proof["level"] == 1
            and not proof["closed"]
            and _original_raiser(proven) == event["seat"]
        ):
            return event
    return None


def _opening_turn(before, after, wager, bb):
    """Attribute the only above-blind wager to the seat whose turn just ended."""
    if before is None or after is None:
        return False
    seat, order = wager.get("seat"), before.get("seat_order")
    if (
        seat in (None, "ME")
        or before.get("actor") != seat
        or not isinstance(order, list)
        or not all(isinstance(n, str) for n in order)
        or len(order) != len(set(order))
        or seat not in order
        or after.get("seat_order") != order
        or len(order) < 2
        or after.get("actor") != order[(order.index(seat) + 1) % len(order)]
    ):
        return False
    seats = after.get("seats") or {}
    opening = seats.get(seat, {})
    if (
        (before.get("seats") or {}).get(seat, {}).get("cards") is not True
        or opening.get("cards") is not True
        or seats.get(after["actor"], {}).get("cards") is not True
        or opening.get("badge") == "allin"
        or opening.get("bet") != wager.get("to")
        or (bound := call_bounds.interval(opening, "bet")) is None
        or bound[0] <= bb
    ):
        return False
    return all(
        (other_bound := call_bounds.interval(rec, "bet")) is not None
        and other_bound[1] <= bb
        for other, rec in seats.items()
        if other != seat
    )


def _original_raiser(prefix):
    resolved = history_events.resolved_wager_gap_frames(prefix, PREFLOP)
    return history_events.last_preflop_raiser(
        e for e in prefix if not _resolved_actions_gap(e, resolved)
    )


def _resolved_actions_gap(event, resolved_frames):
    return (
        event.get("type") == "gap"
        and event.get("reason") == "ambiguous_actions"
        and event.get("frame") in resolved_frames
    )


def _wager_bounds(events, wager):
    """Use the precision of the snapshot that produced this wager."""
    frame = wager.get("frame")
    for event in events:
        if (
            event.get("type") != "snapshot"
            or frame is None
            or event.get("frame") != frame
        ):
            continue
        rec = (event.get("seats") or {}).get(wager.get("seat"))
        if rec is None:
            continue
        if rec.get("bet") != wager.get("to") or (
            event.get("amount_recovery") or {}
        ).get("conflicts"):
            return None
        return call_bounds.interval(rec, "bet")
    return None if wager.get("rounded") else amounts.bounds(wager.get("to"), 1)


def _overlap(left, right):
    if left is None or right is None:
        return None
    low, high = max(left[0], right[0]), min(left[1], right[1])
    return (low, high) if low <= high else None


def _sent_raise_bounds(tail, event, opened_to, delivery):
    """Match a recorded hero wager to the dispatched preset or slider interval."""
    low = delivery.get("min_actual_to", delivery.get("actual_to"))
    high = delivery.get("max_actual_to", delivery.get("actual_to"))
    if not (
        limits.valid_amount(low, positive=True)
        and limits.valid_amount(high, positive=True)
    ):
        return None
    if event.get("action") == "contribution" or (
        event.get("action") == "raise"
        and event.get("certainty") in ("observed", "inferred")
    ):
        price = _overlap(_wager_bounds(tail, event), (low, high))
        if price is not None and price[0] > opened_to:
            return price
    return None


def _direct_response(tail, opener, opened_to, delivery):
    price = None
    resolved_frames = history_events.resolved_wager_gap_frames(tail, PREFLOP)
    for event in history_events.ordered_wagers(tail):
        kind, seat, action = event.get("type"), event.get("seat"), event.get("action")
        if event.get("street") != PREFLOP or kind == "input_sent":
            return None
        if history_events.is_observation_gap(event):
            reason = event.get("reason")
            if _resolved_actions_gap(event, resolved_frames):
                continue
            if reason == "cards_disappeared" and seat not in (None, "ME"):
                continue
            if (
                price is None
                and seat == "ME"
                and reason in ("unread_bet", "unknown_action")
            ):
                continue
            return None
        if kind != "action":
            continue
        if seat == "ME" and price is None:
            price = _sent_raise_bounds(tail, event, opened_to, delivery)
            if price is not None:
                continue
        if (
            price is None
            or seat in (None, "ME")
            or event.get("certainty") not in ("observed", "inferred")
        ):
            return None
        if action == "fold":
            if seat == opener:
                return action
            continue
        wager = _wager_bounds(tail, event)
        if action == "call":
            matched = _overlap(price, wager)
            if matched is not None:
                price = matched
            elif not (
                event.get("allin") is True
                and wager is not None
                and (opened_to if seat == opener else 0)
                < wager[0]
                <= wager[1]
                < price[0]
            ):
                return None
            if seat == opener:
                return action
        elif (
            action == "raise"
            and seat == opener
            and wager is not None
            and wager[0] > price[1]
        ):
            return action
        else:
            return None
    return None


def _stats(hands, results):
    deltas = [results[hand] for hand in hands if hand in results]
    n = len(deltas)
    mean = sum(deltas) / n if n else None
    ci = None
    if n >= MIN_HANDS:
        var = sum((d - mean) ** 2 for d in deltas) / (n - 1)
        ci = T95.get(n - 1, Z95) * math.sqrt(var / n)
    days = sorted(hands.values())
    return dict(
        hands=len(hands),
        known=n,
        total_bb=sum(deltas),
        mean_bb=mean,
        ci_bb=ci,
        won=sum(d > 0 for d in deltas),
        first=days[0],
        last=days[-1],
    )


def render(summary):
    """A Russian table, rules in RULES order."""
    if not summary:
        return EMPTY
    lines = [
        "Итог по правилам из списка (раздачи, где правило сработало и ввод ушёл; ББ — итог раздачи):",
        "Правило | раздач | с итогом | ББ всего | ББ на раздачу ± 95% | выиграно | период",
    ]
    for key, label, *_ in RULES:
        stats = summary.get(key)
        if stats is None:
            continue
        mean = "—" if stats["mean_bb"] is None else f"{stats['mean_bb']:+.1f}"
        mean += (
            f" ± {stats['ci_bb']:.1f}"
            if stats["ci_bb"] is not None
            else f" (мало раздач, < {MIN_HANDS})"
        )
        won = f"{stats['won']} из {stats['known']}" if stats["known"] else "—"
        lines.append(
            f"{label} | {stats['hands']} | {stats['known']} | {stats['total_bb']:+.1f} | "
            f"{mean} | {won} | {stats['first']} – {stats['last']}"
        )
        if key == BIG_THREE_BET:
            confirmed, folds = stats["opener_confirmed"], stats["opener_folds"]
            proportion = (
                f"{folds / confirmed:.1%}".replace(".", ",") if confirmed else None
            )
            rate = (
                f"{folds} из {confirmed} ({proportion})"
                if confirmed
                else "нет подтверждённых ответов"
            )
            lines.append(
                f"  Фолды исходного рейзера — {rate}, "
                f"неполных наблюдений — {stats['hands'] - confirmed}."
            )
    lines.append(
        "Без поправки на везение олл-инов; одна раздача может входить в несколько правил. "
        f"Вывод — только по интервалу от {MIN_HANDS} раздач."
    )
    return "\n".join(lines)
