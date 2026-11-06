"""Render offline candidate evidence without suggesting a game action."""

REASONS = {
    "invalid_prefix": "нарушен порядок или источник событий",
    "missing_prefix": "нет полного префикса решения",
    "stale_snapshot": "снимок не соответствует решению",
    "invalid_cards": "карты не подтверждены",
    "cards_invalid": "карты не подтверждены",
    "unsupported_street": "новая ветка разрешена только на флопе или тёрне",
    "action_unknown": "записанное решение неизвестно",
    "existing_action": "записанное решение уже агрессивное",
    "call_unknown": "цена действия неизвестна",
    "facing_bet": "нет бесплатного чека",
    "opponents_unknown": "состав соперников неизвестен",
    "position_unknown": "позиция неизвестна",
    "not_heads_up": "соперник не один",
    "not_last_to_act": "мы действуем не последними",
    "opponent_not_checked": "чек соперника не подтверждён",
    "opponent_check_unproven": "чек соперника не подтверждён",
    "pot_unknown": "банк неизвестен",
    "pot_inexact": "банк прочитан неточно",
    "pot_mismatch": "банк противоречит подтверждённым вкладам",
    "amount_conflict": "суммы противоречат подтверждённым опорам",
    "bet_regressed": "уменьшение ставки не подтверждено возвратом",
    "all_in_closure_invalidated": "прежнее закрытие торговли по олл-ину опровергнуто",
    "effective_stack_unknown": "эффективный стек неизвестен",
    "all_in_unknown": "статус олл-ина неизвестен",
    "possible_all_in": "возможен олл-ин соперника",
    "identity_unknown": "личность соперника не подтверждена",
    "villain_unknown": "профиль соперника неизвестен",
    "excluded_villain": "профиль соперника исключён из новой ветки",
    "aggressor_unknown": "префлоп-агрессор неизвестен",
    "existing_aggressor_rules": "применяются прежние правила префлоп-агрессора",
    "insufficient_outs": "недостаточно аутов",
    "dangerous_board": "опасная доска",
    "made_hand": "готовая рука обрабатывается прежними правилами",
    "draw_too_weak": "недостаточно аутов сильного дро",
    "clean_outs_insufficient": "недостаточно консервативно очищенных аутов",
    "amount_zero": "расчётный размер равен нулю",
    "amount_exceeds_cap": "треть банка превышает предел эффективного стека",
    "strong_draw": "сильное дро",
    "conservative_clean_outs": "ауты прошли консервативную очистку",
}


def _value(value):
    if value is None:
        return "неизвестно"
    if value is True:
        return "да"
    if value is False:
        return "нет"
    if isinstance(value, list):
        return " ".join(str(item) for item in value) or "нет"
    return str(value)


def _describe(row):
    def value(key):
        return _value(row.get(key))

    board = row.get("board")
    street = {3: "флоп", 4: "тёрн", 5: "ривер"}.get(
        len(board) if isinstance(board, list) else 0, "улица неизвестна"
    )
    status = "кандидат для проверки" if row.get("candidate") else "отказ"
    action = row.get("action")
    if isinstance(action, str):
        action = {
            "check": "чек",
            "fold": "фолд",
            "call": "колл",
            "raise": "рейз",
            "bet": "ставка",
        }.get(action, action)
    else:
        action = "неизвестно"
    lines = [
        f"Раздача {value('hand_id')} | seq={value('seq')} | {value('time')} | {street}: {status}",
        f"  Карты: {value('hole')}; доска: {value('board')}; записанное решение: {action}",
        f"  Участники: ME; соперники: {value('opponents')}; позиция: {value('position')}; "
        f"последними: {value('last_to_act')}; чек соперника: {value('opponent_checked')}",
        f"  Опоры сумм: цена: {value('call')}; банк: {value('pot')} (шаг {value('pot_step')}); "
        f"эффективный стек: {value('effective_stack')}; возможен олл-ин: {value('possible_all_in')}",
        f"  Личность известна: {value('identity_known')}; профиль: {value('villain')}; "
        f"префлоп-агрессор: {value('aggressor')}",
        f"  Дро: ауты: {value('outs')}; чистые ауты: {value('clean_outs')}; "
        f"диагностический размер: {value('amount')}; верхний предел: {value('max_amount')}",
    ]
    reasons = row.get("reasons") or []
    if reasons:
        labels = [
            f"{REASONS.get(code, 'основание аудита')} [{code}]" for code in reasons
        ]
        title = "Основания допуска" if row.get("candidate") else "Причины отказа"
        lines.append(f"  {title}: " + "; ".join(labels))
    else:
        lines.append("  Перечисленные ограничения пройдены; EV неизвестен.")
    threshold = row.get("zero_equity_fold_threshold")
    if threshold is not None:
        lines.append(
            f"  Справочный порог безубыточности одной улицы при нулевой equity: {threshold:.1%}; "
            "это не оценка вероятности фолда соперника."
        )
    return "\n".join(lines)


def render(reports):
    """Return a Russian evidence report for already audited decisions."""
    count = sum(bool(row.get("candidate")) for row in reports)
    lines = [
        f"Аудит полублефов (офлайн): решений: {len(reports)}; кандидатов: {count}."
    ]
    if reports:
        lines.extend(_describe(row) for row in reports)
        lines.append(
            "Очищенные ауты — консервативные натсовые завершения на следующей карте; "
            "последующие доезды соперника и итоговая equity здесь не оцениваются."
        )
    else:
        lines.append("Постфлоп-решений нет.")
    lines.append(
        "Только офлайн-анализ: кандидат не разрешает ставку; EV неизвестен; "
        "положительный EV не доказан."
    )
    return "\n".join(lines)
