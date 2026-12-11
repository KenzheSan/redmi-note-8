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

from pokerbot.poker import facing_bet, preflop, strategy

PREFLOP, POSTFLOP = "preflop", "postflop"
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
        "big_three_bet",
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
        "allin_raise_call",
        "Колл олл-ин-рейза топ-парой",
        " allin raise call",
        ("call",),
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
TYPES = ("decision", "input_sent", "hand_result", "unattributed_balance_change")
RESULT_TYPES = ("hand_result", "unattributed_balance_change")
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


def summarize(rows, since=None, corrections=None):
    """{rule key: hands, known, total_bb, mean_bb, ci_bb, won, first, last} in one pass over `rows`.

    `since` (a date) drops hands whose acting decision is older; `corrections` maps a hands.csv time
    to its delta_bb, which replaces the journal's for that hand."""
    corrections = corrections or {}
    start = since.isoformat() if since else None
    results, acted, pending = {}, {}, {}
    for row in rows:
        kind, hand = row.get("type"), row.get("hand_id")
        if kind in RESULT_TYPES:
            delta = corrections.get(row.get("csv_time"), row.get("delta_bb"))
            if row.get("result_hand_id") and isinstance(delta, (int, float)):
                results[row["result_hand_id"]] = delta
        elif kind == "decision":
            pending.pop(hand, None)
            rule = rule_of(row)
            day = (row.get("time") or "")[:10]
            if (
                rule is not None
                and not row.get("dry_run")
                and row.get("action") in rule[3]
                and not (start and day < start)
            ):
                pending[hand] = (rule[0], SENT[row["action"]], day)
        elif kind == "input_sent" and hand in pending:
            if row.get("action") == "open_raise_panel":
                continue
            key, inputs, day = pending.pop(hand)
            if row.get("action") in inputs:
                acted.setdefault(key, {}).setdefault(hand, day)
    return {key: _stats(hands, results) for key, hands in acted.items()}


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
    lines.append(
        "Без поправки на везение олл-инов; одна раздача может входить в несколько правил. "
        f"Вывод — только по интервалу от {MIN_HANDS} раздач."
    )
    return "\n".join(lines)
