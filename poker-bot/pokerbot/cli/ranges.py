"""Explain recorded forecasts and compare them with manually supplied showdown cards."""

from math import isfinite

from pokerbot.poker import opponent_ranges, range_predictions, range_replay


def describe_request(request):
    return (
        f"    Срез диапазонов {request.get('request_id', '?')} до seq={request.get('through_seq')}; "
        "расчёт через --replay-ranges"
    )


def replay_rows(rows, *, include_sizing=False):
    """Replace saved requests with explicitly offline results; preserve source rows."""
    options = {"include_sizing": True} if include_sizing else {}
    return [
        range_replay.replay(e, rows, **options) if e["type"] == "range_request" else e
        for e in rows
    ]


def _describe_size(effect):
    damaged = "повреждённые признаки размера"
    if not isinstance(effect, dict):
        return damaged
    if effect.get("known") is False and isinstance(effect.get("reason"), str):
        return f"размер пропущен: {effect['reason']}"
    if effect.get("known") is not True or not isinstance(effect.get("basis"), str):
        return damaged
    values = [effect.get(key) for key in ("ratio", "exponent", "penalty")]
    if any(type(value) not in (int, float) for value in values):
        return damaged
    try:
        valid = all(isfinite(value) for value in values)
    except OverflowError:
        return damaged
    ratio, exponent, penalty = values
    if not valid or ratio < 0 or exponent <= 0 or not 0 < penalty <= 1:
        return damaged
    return (
        f"{effect['basis']}={ratio:.3g}; exponent={exponent:.3g}; "
        f"штраф вне группы ×{penalty:.4g}"
    )


def describe(prediction):
    try:
        range_predictions.validate(prediction)
    except ValueError as exc:
        return f"    ? повреждённый прогноз диапазонов: {exc}"
    replayed = prediction.get("type") == "range_replay"
    label = "Офлайн-воспроизведение" if replayed else "Прогноз диапазонов"
    lines = [
        f"    {label} {prediction.get('prediction_id', '?')} "
        f"до seq={prediction.get('through_seq')} [диагностика]"
    ]
    if replayed:
        source = (
            "модель расчёта equity"
            if prediction.get("baseline_source") == "equity_analysis"
            else "сравнительная модель"
        )
        lines.append(
            f"      Рабочая при записи: {prediction.get('baseline_version', opponent_ranges.VERSION)} "
            f"({source}); сравнение рассчитано офлайн"
        )
    for model, data in prediction.get("models", {}).items():
        for seat, assumption in data.get("assumptions", {}).items():
            line = (
                " → ".join(
                    f"{a['street']}:{a['action']}({a['group']})"
                    for a in assumption.get("actions", [])
                )
                or "нет подтверждённых действий"
            )
            lines.append(f"      {model} {seat}: {line}")
            for event in assumption.get("actions", []):
                if "size_effect" in event:
                    detail = _describe_size(event["size_effect"])
                    lines.append(
                        f"        {event['street']}:{event['action']}: {detail}"
                    )
    return "\n".join(lines)


def _sequence(event):
    value = event.get("seq")
    if not isinstance(value, int) or isinstance(value, bool) or value < 1:
        raise ValueError("В записи отсутствует корректный seq")
    return value


def _forecasts(rows, seat):
    ends = [_sequence(e) for e in rows if e["type"] == "hand_end"]
    if not ends:
        raise ValueError("Ручное вскрытие доступно после конца записи раздачи")
    cutoff = min(ends)
    reveals = [_sequence(e) for e in rows if e["type"] == "showdown"]
    if reveals:
        cutoff = min(cutoff, min(reveals))
    changed = max(
        (
            _sequence(e)
            for e in rows
            if e["type"] == "gap"
            and e.get("seat") == seat
            and e.get("reason") in ("player_changed", "seat_joined", "seat_left")
        ),
        default=0,
    )
    forecasts = []
    for event in rows:
        if event["type"] not in ("range_prediction", "range_replay"):
            continue
        range_predictions.validate(event)
        seq, through = _sequence(event), event.get("through_seq")
        if (
            not isinstance(through, int)
            or isinstance(through, bool)
            or not 0 < through < seq
        ):
            raise ValueError("Некорректная граница прогноза")
        if seq >= cutoff:
            raise ValueError("Прогноз записан после вскрытия или конца раздачи")
        if seq > changed and all(
            seat in m.get("ranges", {}) for m in event.get("models", {}).values()
        ):
            forecasts.append(event)
    if not forecasts:
        if any(e["type"] == "range_request" for e in rows):
            raise ValueError("Для сохранённых входов сначала укажите --replay-ranges")
        raise ValueError(
            f"Нет сохранённых прогнозов для этого игрока {seat} до вскрытия"
        )
    return forecasts


def reveal_report(rows, reveals):
    """Do not write manual cards or infer population accuracy from shown hands."""
    if len({e["hand_id"] for e in rows}) != 1:
        raise ValueError("Выберите ровно одну раздачу через --hand или --last 1")
    seats = [seat for seat, _, _ in reveals]
    cards = [card for _, first, second in reveals for card in (first, second)]
    if len(set(seats)) != len(seats) or len(set(cards)) != len(cards):
        raise ValueError("В ручном вскрытии повторяются места или карты")
    boards = [
        e["board"] for e in rows if e["type"] in ("street", "snapshot") and "board" in e
    ]
    final_board = boards[-1] if boards else None
    lines = [
        "Ручное вскрытие: оценка замороженных прогнозов только по показанным рукам; без обучения.",
        "Вероятности условны на итоговом борде; меньший log loss лучше.",
    ]
    if any(e["type"] == "range_replay" for e in rows):
        lines.append(
            "Офлайн-воспроизведение использует сохранённый вход; новая модель рассчитана после игры."
        )
    for seat, first, second in reveals:
        lines.append(f"  {seat}: {first} {second}")
        for prediction in _forecasts(rows, seat):
            scored = range_predictions.evaluate(
                prediction, seat, [first, second], final_board
            )
            lines.append(
                f"    до seq={prediction['through_seq']} ({prediction['prediction_id']}):"
            )
            for model, score in scored["models"].items():
                lines.append(
                    f"      {model}: p={score['probability']:.4%}; log loss={score['log_loss']:.4f}; "
                    f"комбинаций={score['combos']}"
                )
    return "\n".join(lines)
