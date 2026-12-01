"""Render saved-session evidence without I/O or re-evaluating past decisions."""

from collections import Counter, defaultdict
from datetime import datetime, timedelta
from math import isfinite

from pokerbot.poker import (
    history_events,
    opponent_advice,
    opponent_responses,
    players,
    regular_lines,
)

STREETS = {"preflop": "префлоп", "flop": "флоп", "turn": "тёрн", "river": "ривер"}
ACTIONS = {
    "fold": "фолд",
    "check": "чек",
    "call": "колл",
    "bet": "ставка",
    "raise": "рейз",
    "allin": "олл-ин",
    "pre_check": "предварительный чек",
    "pre_check_fold": "предварительный чек/фолд",
}
GAME_INPUTS = {"fold", "check", "call", "bet", "raise", "allin"}
REASONS = {
    "amount_conflict": "показания сумм противоречат друг другу",
    "bet_regressed": "снижение ставки не удалось объяснить возвратом",
    "call_mismatch": "цена колла не сходится с вкладами",
    "card_state_unknown": "неясно, кто ещё участвует в банке",
    "cards_mismatch": "карты расчёта не совпали с наблюдением",
    "cards_disappeared": "исчезновение карт не доказало фолд",
    "contribution_unknown": "часть вкладов игроков неизвестна",
    "contributions_unknown": "часть вкладов игроков неизвестна",
    "hero_stack_unknown": "наш стек не прочитан достаточно точно",
    "imprecise_contribution": "округлённые ставки не дают точных вкладов",
    "initial_pot_rounded": "начальный банк округлён",
    "late_start": "начало раздачи пропущено",
    "missing_street_action": "часть действий на улице пропущена",
    "missing_street_data": "не хватает данных предыдущей улицы",
    "participants_unknown": "неясно, кто ещё участвует в банке",
    "pot_mismatch": "банк не сходится с наблюдаемыми вкладами",
    "pot_unread": "банк не прочитан",
    "round_end_unconfirmed": "закрытие торговли не подтверждено",
    "all_in_closure_invalidated": "прежнее подтверждение закрытия торговли устарело",
    "unread_bet": "часть ставок не прочитана",
    "unread_board": "борд не прочитан",
    "street_end_unobserved": "часть действий на улице пропущена",
    "street_started_before_capture": "первые действия новой улицы пропущены",
    "skipped_street": "одна из улиц пропущена",
    "seat_changed": "состав стола изменился или не прочитан",
    "seat_missing": "состав стола изменился или не прочитан",
    "seat_joined": "состав стола изменился или не прочитан",
    "seat_left": "состав стола изменился или не прочитан",
    "player_changed": "состав стола изменился или не прочитан",
    "input_unconfirmed": "доставка нажатия не подтверждена",
    "input_failed": "команда ввода завершилась с ошибкой",
    "decision_stale_after_equity": "ход или карты изменились до нажатия",
    "decision_stale_after_pause": "ход или карты изменились во время паузы перед нажатием",
    "time_budget": "расчёт не уложился в отведённое время",
    "insufficient_samples": "не хватило исходов для оценки модели",
}


def _number(value):
    if isinstance(value, bool):
        return None
    try:
        value = float(value)
    except (TypeError, ValueError):
        return None
    return value if isfinite(value) else None


def _fmt(value, signed=False):
    return (
        format(value, "+,.2f" if signed else ",.2f")
        .rstrip("0")
        .rstrip(".")
        .replace(",", " ")
    )


def _count(value, forms):
    ending = value % 10
    index = (
        2
        if 11 <= value % 100 <= 14
        else (0 if ending == 1 else 1 if ending in (2, 3, 4) else 2)
    )
    return f"{value} {forms[index]}"


def _session(row):
    return row.get("session_id") or str(row.get("hand_id", "")).split(":", 1)[0]


def _time(value):
    try:
        return datetime.fromisoformat(str(value))
    except ValueError:
        return None


def _cards(cards):
    suits = {"s": "♠", "h": "♥", "d": "♦", "c": "♣"}
    if not cards:
        return "карты неизвестны"
    return " ".join(
        ("10" if c[0] == "T" else c[0]) + suits[c[1]]
        if isinstance(c, str) and len(c) == 2 and c[1] in suits
        else "?"
        for c in cards
    )


def _reason_text(reasons):
    labels = list(
        dict.fromkeys(
            REASONS.get(r, "не хватает подтверждённых данных") for r in reasons
        )
    )
    return "; ".join(labels[:2]) or "не хватает подтверждённых данных"


def _selected_csv(rows, selected, all_sessions):
    if all_sessions or not selected:
        return list(rows)
    times = [t for e in selected if (t := _time(e.get("time"))) is not None]
    if not times:
        return []
    start, end = min(times).replace(microsecond=0), max(times) + timedelta(seconds=1)
    return [
        r for r in rows if (t := _time(r.get("time"))) is not None and start <= t <= end
    ]


def _confirmed_results(rows, session_ids, attributed=True):
    results, conflicts = {}, set()
    for event in rows:
        hand_id = event.get("result_hand_id", "")
        if (
            event.get("type") not in ("hand_result", "unattributed_balance_change")
            or (event.get("attributed") is True) != attributed
            or (attributed and event.get("type") != "hand_result")
            or event.get("dry_run")
            or str(hand_id).split(":", 1)[0] not in session_ids
            or event.get("quality") != "confirmed_display"
            or (_number(event.get("samples")) or 0) < 2
        ):
            continue
        bb, delta = _number(event.get("bb")), _number(event.get("delta"))
        bounds = event.get("delta_bounds", [])
        if not isinstance(bounds, (list, tuple)) or len(bounds) != 2:
            continue
        low, high = (_number(v) for v in bounds)
        if bb is None or bb <= 0 or delta is None or low is None or high is None:
            continue
        if not low <= delta <= high:
            continue
        result = {"bb": bb, "delta": delta, "low": low, "high": high, "event": event}
        if hand_id in results and any(
            results[hand_id][k] != result[k] for k in ("bb", "delta", "low", "high")
        ):
            conflicts.add(hand_id)
        else:
            results[hand_id] = result
    return {k: v for k, v in results.items() if k not in conflicts}, len(conflicts)


def _legacy_rows(csv_rows, results):
    confirmed = Counter(
        (str(r["event"].get("csv_time", "")), r["bb"], r["delta"])
        for r in results.values()
    )
    legacy = []
    for row in csv_rows:
        key = (
            str(row.get("time", "")),
            _number(row.get("bb")),
            _number(row.get("delta")),
        )
        if confirmed[key]:
            confirmed[key] -= 1
        else:
            legacy.append(row)
    suspicious = set()
    for i, row in enumerate(legacy):
        bb, delta = _number(row.get("bb")), _number(row.get("delta"))
        if bb and delta is not None and abs(delta / bb) > 300:
            suspicious.add(i)
        if not i or not bb or delta is None:
            continue
        previous = legacy[i - 1]
        before = _number(previous.get("delta"))
        if (
            _number(previous.get("bb")) == bb
            and before is not None
            and before * delta < 0
            and min(abs(before), abs(delta)) >= 25 * bb
            and abs(before + delta) <= max(abs(before), abs(delta)) * 0.1
            and _number(previous.get("stack_end")) == _number(row.get("stack_start"))
        ):
            suspicious.update((i - 1, i))
    return (
        legacy,
        [r for i, r in enumerate(legacy) if i not in suspicious],
        len(suspicious),
    )


def _legacy_summary(rows):
    grouped = defaultdict(list)
    invalid = 0
    for row in rows:
        bb, delta = _number(row.get("bb")), _number(row.get("delta"))
        start, end = _number(row.get("stack_start")), _number(row.get("stack_end"))
        if (
            bb is None
            or bb <= 0
            or delta is None
            or start is None
            or end is None
            or abs((end - start) - delta) > 0.01
        ):
            invalid += 1
            continue
        grouped[bb].append(delta)
    lines = []
    for bb, values in sorted(grouped.items()):
        delta = sum(values)
        lines.append(
            f"  Оценка старого CSV при ББ {_fmt(bb)}: ≈{_fmt(delta, True)} фишек / {delta / bb:+.2f} ББ по {len(values)} строкам; не подтверждённый итог сессии."
        )
    if invalid:
        lines.append(
            f"  Некорректных или непрочитанных строк CSV: {invalid}; в оценку не включены."
        )
    return lines


def _decisions(hands):
    decisions = []
    for hand_id, events in hands.items():
        hole, analysis, current = [], None, None
        for event in events:
            kind = event.get("type")
            if kind == "hand_start":
                hole = event.get("hole", [])
            elif kind == "equity_context":
                analysis = event
            elif kind == "decision":
                # A model is usable only when saved before this decision on the same board.
                model = (
                    analysis
                    if analysis
                    and analysis.get("board") == event.get("board")
                    and (
                        "frame" not in analysis
                        or "frame" not in event
                        or analysis["frame"] == event["frame"]
                    )
                    else None
                )
                current = {
                    "event": event,
                    "hand_id": hand_id,
                    "hole": hole,
                    "model": model,
                    "input": None,
                }
                decisions.append(current)
            elif (
                kind == "input_sent"
                and current is not None
                and event.get("action") in ACTIONS
            ):
                current["input"] = event
    return decisions


def _ev_kind(model):
    if not model or not model.get("known") or _number(model.get("call_ev")) is None:
        return "unknown"
    if model.get("scope") == "bounded_call" and model.get("ev_bound") == "lower":
        return "lower"
    money_known = model.get("money_known")
    if "money_known" not in model:
        # Older known contexts had only the monetary path, before showdown-only estimates existed.
        eligible = _number(model.get("eligible_pot_after_call"))
        money_known = eligible is not None and eligible > 0
    return "known" if money_known and model.get("scope", "pot") == "pot" else "unknown"


# The replaced reason stays inside the recorded one, so an applied line is named before any token.
APPLIED_LINE_REASONS = {
    "overpair_turn": "фолд оверпары на вторую ставку тёрна, закрывшего флеш или стрит",
    "river_bluff": "чек вместо блефа с промахнувшимся флеш-дро на ривере",
    "thin_value": "добор второй парой ⅓ банка после чеков соперника",
}


def _decision_reason(event):
    why = event.get("why", "")
    if why.startswith("turn-value-v1"):
        return "чек на тёрне вместо ставки с ловцом блефов"
    line, _ = regular_lines.applied_line(event)
    if line is not None:
        return APPLIED_LINE_REASONS[line]
    if "equity" in why:
        return "сравнение ожидаемой выгоды колла по модели"
    if "loose table" in why:
        return "опен или изоляция крупнее за лузовым столом"
    if "loose callers" in why:
        return "опен 5 ББ: после нас двое и больше лузовых игроков"
    if "light reraise" in why:
        return "колл лёгкого 3-бета нашего открытия"
    if "cheap reraise" in why:
        return "колл дешёвого 3-бета нашего открытия"
    if event.get("street") == "preflop":
        for token, label in (
            (" vs short allin", "колл короткого олл-ина до 10 ББ"),
            (" cheap price", "префлоп-колл до 8% банка"),
            (" vs big raise pair", "колл TT/JJ против рейза до 10 ББ"),
            # Wider BB defence (2026-12-02), scored per reason over distance.
            (" bb wide suited", "широкая защита BB одномастной рукой"),
            (" bb wide offsuit hu", "защита BB разномастной один на один"),
            (" bb vs raise hu", "защита BB против рейза 2,5–4 ББ один на один"),
            (" bb set mine", "колл BB малой парой ради сета"),
        ):
            if token in why:
                return label
        return (
            "правило короткого стека"
            if "short" in why
            else "префлоп-правило диапазона и позиции"
        )
    for token, label in (
        ("raised by station", "правило ответа на рейз часто коллирующего соперника"),
        ("vs nit", "правило против тайтового соперника"),
        ("turn barrel", "вторая ставка на тёрне после нашего контбета"),
        ("turn probe", "проба на тёрне с дро после прочеканного флопа"),
        (
            "turn scare bluff",
            "блеф на тёрне, пришедшем третьей картой масти или к стриту",
        ),
        ("river bluff", "блеф на ривере без пары"),
        ("multiway flop draw", "колл хорошего дро на флопе против двоих и более"),
        ("flop draw", "колл дешёвой ставки на флопе с дро"),
        ("committed spr", "олл-ин при малом SPR после рейза нашей ставки"),
        ("spr_commit", "олл-ин одной парой при SPR не больше 1"),
        ("check to raiser", "чек префлоп-рейзеру после нашего колла"),
        ("cheap wide price", "дешёвый колл до 8% банка"),
        ("c-bet", "правило продолженной ставки"),
        ("multiway draw bet", "ставка дро втроём на флопе"),
        ("draw", "правило для дро и цены колла"),
        ("strong", "правило для сильной готовой руки"),
        ("pair_top", "правило для старшей пары или оверпары"),
        ("pair_mid", "правило для средней пары"),
        ("weak", "правило для слабой готовой руки"),
    ):
        if token in why:
            return label
    return "действующее правило стратегии; подробная причина не сохранена"


def _decision_line(item):
    event, model, sent = item["event"], item["model"], item["input"]
    street = STREETS.get(event.get("street"), "улица неизвестна")
    action = ACTIONS.get(event.get("action"), "действие неизвестно")
    size = _number(event.get("requested_to"))
    selected = action + (f" до {_fmt(size)}" if size is not None else "")
    call = _number(event.get("call"))
    if event.get("action") == "call" and call is not None:
        selected += f" (цена {_fmt(call)} фишек)"
    if sent:
        action = ACTIONS[sent["action"]]
        amount = _number(sent.get("actual_to"))
        label = "≈" if sent.get("actual_to_exact") is False else ""
        delivery = f"отправлена команда: {action}" + (
            f" до {label}{_fmt(amount)}" if amount is not None else ""
        )
        if sent["action"].startswith("pre_"):
            delivery += "; действие после смены хода неизвестно"
    else:
        delivery = "игровая команда не подтверждена журналом"
    board = f", борд {_cards(event['board'])}" if event.get("board") else ""
    lines = [
        f"  №{item['hand_id'].split(':')[-1]}: {_cards(item['hole'])}, {street}{board} — {selected}; {delivery}.",
        f"    Основание: {_decision_reason(event)}.",
    ]
    if model:
        eq = _number(model.get("equity")) if model.get("known") else None
        text = (
            f"Шансы против модели диапазона: {eq:.1%}"
            if eq is not None
            else "Шансы против модели диапазона неизвестны"
        )
        ev_kind = _ev_kind(model)
        if ev_kind != "unknown":
            prefix = "не ниже " if ev_kind == "lower" else ""
            text += f"; ожидаемая выгода колла (EV) {prefix}{_fmt(float(model['call_ev']), signed=True)} фишек"
            if not model.get("required"):
                text += " без последующих ставок"
        else:
            reasons = model.get("money_reasons") or model.get("reasons") or []
            text += f"; ожидаемая выгода колла (EV) неизвестна: {_reason_text(reasons)}"
        lines.append(f"    {text}.")
    elif event.get("street") != "preflop":
        lines.append(
            "    Оценка шансов и ожидаемой выгоды до этого решения не сохранена."
        )
    for advice in item.get("advice", []):
        label = advice.get("label") or "неизвестна"
        bucket = advice.get("bucket") or "размер неизвестен"
        size = _number(advice.get("requested_to"))
        size_text = _fmt(size) if size is not None else "не задан"
        lines.append(
            f"    Офлайн-гипотеза, метка {label}: {advice['reason']} "
            f"Наблюдений {advice['opportunities']}, неизвестно {advice['unknown']}; "
            f"группа {bucket}; размер реального решения {size_text}."
        )
    return lines


def _profile_lines(profiles, selected):
    if not profiles:
        return []
    names = []
    for event in selected:
        if event.get("type") in ("hand_start", "snapshot"):
            seats = event.get("players", event.get("seats", {}))
            for seat, rec in seats.items():
                if seat != "ME" and seat in players.identities(seats):
                    name = players.identities(seats)[seat]
                    if name in profiles and name not in names:
                        names.append(name)
    if not names:
        return [
            "Соперники: уникальные метки этой сессии не сопоставлены с профилями. Старые записи по никам не подтверждают личность."
        ]
    chosen = sorted(
        names, key=lambda name: -players.sample_count(profiles[name], "vpip")
    )[:3]
    lines = ["Соперники (накопленные наблюдения, до 3 профилей этой сессии):"]
    kinds = {
        "station": "часто входит в банк",
        "nit": "редко входит в банк",
        "maniac": "часто повышает до флопа",
    }
    for name in chosen:
        profile = profiles[name]
        metrics = []
        for metric in ("vpip", "pfr"):
            known = players.sample_count(profile, metric)
            unknown = players.unknown_count(profile, metric)
            count = profile.get(metric, 0)
            rate = f"{count / known:.0%}" if known else "неизвестно"
            label = (
                "входит в банк (VPIP)"
                if metric == "vpip"
                else "повышает до флопа (PFR)"
            )
            metrics.append(f"{label} {rate} ({count}/{known}, неизвестно {unknown})")
        kind = kinds.get(players.kind(profiles, name), "стиль пока не установлен")
        lines.append(f"  {name}: {'; '.join(metrics)}; {kind}.")
        lines.append("    " + players.action_summary(profile))
        lines.append("    " + players.bet_response_summary(profile))
        lines.append("    " + players.after_check_summary(profile))
    return lines


def render(
    journal_rows,
    csv_rows,
    profiles=None,
    session_id=None,
    all_sessions=False,
    max_decisions=3,
):
    """Return a Russian report from saved evidence; default to the last live session.

    Result events can be stored under the following hand: result_hand_id is
    authoritative. Legacy CSV rows alone never prove a result.
    """
    live = [r for r in journal_rows if not r.get("dry_run") and r.get("hand_id")]
    session_ids = list(dict.fromkeys(_session(r) for r in live))
    chosen_ids = set(
        session_ids
        if all_sessions
        else [session_id or (session_ids[-1] if session_ids else "")]
    )
    selected = [r for r in live if _session(r) in chosen_ids]
    title = (
        "Все сохранённые игровые сессии"
        if all_sessions
        else f"Сессия {session_id or (session_ids[-1] if session_ids else 'не найдена')}"
    )
    lines = [f"{title} · виртуальные фишки"]
    hands = defaultdict(list)
    for event in selected:
        hands[event["hand_id"]].append(event)
    for events in hands.values():
        events.sort(key=lambda event: event.get("seq", 0))
    results, conflicts = _confirmed_results(live, chosen_ids)
    display_changes, display_conflicts = _confirmed_results(
        live, chosen_ids, attributed=False
    )
    finished = {
        hid
        for hid, events in hands.items()
        if any(e.get("type") == "hand_end" and e.get("finished") for e in events)
    }
    partial = sum(
        not any(e.get("type") == "hand_end" for e in events)
        or not history_events.start_complete(events)
        or any(e.get("partial") for e in events if e.get("type") == "hand_end")
        for events in hands.values()
    )
    lines.append(f"Записано раздач: {len(hands)}; с неполной историей: {partial}.")
    if results:
        grouped = defaultdict(list)
        for result in results.values():
            grouped[result["bb"]].append(result)
        lines.append(
            f"Атрибутированный покерный результат для {len(results)} раздач; денежные события согласованы, округление учтено:"
        )
        for bb, group in sorted(grouped.items()):
            delta, low, high = (
                sum(r[k] for r in group) for k in ("delta", "low", "high")
            )
            bounds = f" [{_fmt(low, True)}…{_fmt(high, True)}]" if low != high else ""
            lines.append(
                f"  ББ {_fmt(bb)}: ≈{_fmt(delta, True)}{bounds} фишек; ≈{delta / bb:+.2f} ББ за {len(group)} раздач."
            )
    else:
        lines.append(
            "Подтверждённый результат неизвестен: надёжных записей результата пока нет."
        )
    if display_changes:
        old = sum(
            r["event"].get("type") == "hand_result" for r in display_changes.values()
        )
        lines.append(
            f"Экранный стек подтверждён, связь с раздачей не проверена: {len(display_changes)} изменений "
            f"(старых событий {old}; непривязанных изменений баланса {len(display_changes) - old}). "
            "В покерный результат не включены; ребай по ним не доказан."
        )
        changes_by_bb = defaultdict(list)
        for result in display_changes.values():
            changes_by_bb[result["bb"]].append(result)
        for bb, group in sorted(changes_by_bb.items()):
            delta = sum(r["delta"] for r in group)
            lines.append(
                f"  Изменение баланса при ББ {_fmt(bb)}: ≈{_fmt(delta, True)} фишек / {delta / bb:+.2f} ББ."
            )
    if display_conflicts:
        lines.append(
            f"Противоречивых непривязанных изменений: {display_conflicts}; суммы исключены."
        )
    breaks = [
        event
        for event in live
        if event.get("type") == "balance_break"
        and str(event.get("result_hand_id", "")).split(":", 1)[0] in chosen_ids
    ]
    if breaks:
        lines.append(
            f"Перезаходы и докупки (стек изменился вне раздачи): {len(breaks)}; в результат не включены."
        )
    missing = set(hands) - set(results)
    if missing:
        lines.append(
            f"Без подтверждённого результата: {len(missing)} раздач (с законченной записью: {len(missing & finished)}). Это не нулевой результат."
        )
    if conflicts:
        lines.append(
            f"Противоречивых записей результата: {conflicts}; в итог не включены."
        )
    selected_csv = _selected_csv(csv_rows, selected, all_sessions)
    legacy, usable_legacy, suspicious = _legacy_rows(
        selected_csv, {**results, **display_changes}
    )
    if legacy:
        note = (
            f"; строк с подозрительными скачками или обратными скачками: {suspicious}"
            if suspicious
            else ""
        )
        lines.append(
            f"Непроверенный архив CSV: {len(legacy)} строк{note}. В подтверждённый итог не включён; нужна сверка с журналом."
        )
        lines.extend(_legacy_summary(usable_legacy))
    decisions = [
        d
        for d in _decisions(hands)
        if d["event"].get("action") in GAME_INPUTS
        and not d["event"].get("preselection")
    ]
    advice = opponent_advice.at_decisions(live)
    for item in decisions:
        item["advice"] = advice.get((item["hand_id"], item["event"].get("seq")), [])
    postflop = [
        d for d in decisions if d["event"].get("street") in ("flop", "turn", "river")
    ]
    eq_known = sum(
        bool(
            d["model"]
            and d["model"].get("known")
            and _number(d["model"].get("equity")) is not None
        )
        for d in postflop
    )
    ev = Counter(_ev_kind(d["model"]) for d in postflop)
    sent = sum(
        e.get("type") == "input_sent" and e.get("action") in GAME_INPUTS
        for e in selected
    )
    lines.extend(
        [
            "",
            f"Обычные решения: {len(decisions)}; отправлено игровых команд: {sent} (выполнение хода этим не доказано).",
        ]
    )
    if postflop:
        lines.append(
            f"После флопа: шансы против модели диапазона известны {eq_known}/{len(postflop)}; ожидаемая выгода колла (EV): оценка {ev['known']}, нижняя граница {ev['lower']}, неизвестна {ev['unknown']}."
        )
    lines.append(
        "Результат раздачи не доказывает качество решения; оценка использует только сведения, сохранённые до него."
    )
    if decisions and max_decisions > 0:

        def importance(item):
            event = item["event"]
            bb = _number(event.get("bb")) or 1
            amount = max(
                _number(event.get("call")) or 0, _number(event.get("requested_to")) or 0
            )
            return (
                event.get("street") in ("flop", "turn", "river"),
                amount / bb,
                bool(item["model"]),
            )

        lines.append("Ключевые решения (сначала после флопа, по размеру ставки/колла):")
        for item in sorted(decisions, key=importance, reverse=True)[:max_decisions]:
            lines.extend(_decision_line(item))
    issues = Counter()
    for d in postflop:
        model = d["model"]
        if _ev_kind(model) == "unknown":
            reasons = (
                (model.get("money_reasons") or model.get("reasons") or [])
                if model
                else []
            )
            for reason in sorted(
                set(REASONS.get(r, "другие неподтверждённые данные") for r in reasons)
            ):
                issues[reason] += 1
            if not reasons:
                issues["модельный расчёт до решения не сохранён"] += 1
    gap_hands = sum(
        any(history_events.is_observation_gap(e) for e in events)
        for events in hands.values()
    )
    if issues or gap_hands:
        lines.append("Что мешало:")
        for reason, count in issues.most_common(3):
            lines.append(
                f"  {reason.capitalize()} — {_count(count, ('решение', 'решения', 'решений'))}."
            )
        if gap_hands:
            lines.append(
                f"  Пропуски или неоднозначности наблюдений — {gap_hands} раздач; неизвестное действие не считается фолдом."
            )
    resets = sum(e.get("type") == "balance_reset" for e in selected)
    if resets:
        lines.append(
            f"Смен лимита с новой базой баланса: {resets}; переход между лимитами не считается выигрышем или проигрышем."
        )
    preselected = sum(
        e.get("type") == "input_sent" and str(e.get("action", "")).startswith("pre_")
        for e in selected
    )
    if preselected:
        lines.append(
            f"В старой записи отправлено предварительных кнопок: {preselected}; фактические действия после смены хода по ним не восстанавливаются."
        )
    lines.extend(_profile_lines(profiles, selected))
    responses = opponent_responses.aggregate(selected)
    lines.append("Ответы на ставки (завершённые истории, по уникальным меткам):")
    if not responses["profiles"]:
        lines.append(
            "  Частоты неизвестны: пригодных полных историй с точными размерами и метками пока нет."
        )
    for identity, profile in sorted(responses["profiles"].items()):
        label = identity.removeprefix(players.LABEL_PREFIX)
        lines.append(f"  Метка {label}: завершённых раздач {profile['hands']}.")
        for bucket, row in sorted(profile["responses"].items()):
            known = row["opportunities"] - row["unknown"]
            lines.append(
                f"    {bucket}: fold {row['fold']}/{known}, call {row['call']}/{known}, "
                f"raise {row['raise']}/{known}; возможностей {row['opportunities']}, неизвестно {row['unknown']}."
            )
        for bucket, row in sorted(profile["after_check"].items()):
            known = row["opportunities"] - row["unknown"]
            lines.append(
                f"    После нашего чека {bucket}: bet {row['bet']}/{known}; возможностей {row['opportunities']}, неизвестно {row['unknown']}."
            )
    skipped = sum(responses["skipped"].values())
    if skipped:
        lines.append(
            f"  Неполных, неоднозначных или пропущенных историй: {skipped}; неизвестное не превращается в фолд."
        )
    lines.append(
        "Офлайн-гипотезы используют только завершённые раздачи до решения; минимум 20 возможностей в группе, неизвестные снижают долю. Это не доказательство преимущества; игровые правила не меняются."
    )
    return "\n".join(lines)
