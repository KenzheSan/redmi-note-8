"""Render the offline relative hand value audit; it never suggests a game action."""

from collections import Counter

BUCKETS = {
    "near_nuts": "почти натс",
    "robust": "сильная и устойчивая",
    "vulnerable": "уязвимая",
    "bluff_catcher": "ловец блефов",
    "unknown": "неизвестно",
}
REFUSALS = {
    "no_request": "нет сохранённого запроса",
    "replay_refused": "воспроизведение отклонено",
}


def _share(value):
    return "—" if value is None else f"{value:.0%}"


def _line(row):
    head = (
        f"{row['hand_id']}#{row['seq']} {' '.join(row['hole'])} | {' '.join(row['board'])}"
        f" | {row['kind']} {row['action']}"
        + (f" до {row['requested_to']}" if row.get("requested_to") else "")
        + f" | call {row['call']} pot {row['pot']}"
    )
    if "refusal" in row:
        return f"{head} | отказ: {REFUSALS[row['refusal']]}"
    value = row["value"]
    return (
        f"{head} | соперников {value['opponents']}"
        f" | лучше {_share(value['better'])} HS {_share(value['hs'])}"
        f" EHS {_share(value['ehs'])} NPot {_share(value['npot'])}"
        f" | {BUCKETS[value['bucket']]}"
    )


def render(rows):
    if not rows:
        return "Нет постфлоп-решений с готовой рукой"
    lines = [_line(row) for row in rows]
    counts = Counter(
        (row["kind"], row["value"]["bucket"]) for row in rows if "value" in row
    )
    lines.append("Сводка:")
    for kind in sorted({kind for kind, _ in counts}):
        parts = [
            f"{BUCKETS[bucket]} {counts[kind, bucket]}"
            for bucket in BUCKETS
            if counts[kind, bucket]
        ]
        lines.append(f"  {kind}: {', '.join(parts)}")
    lines.append(f"  отказов: {sum('refusal' in row for row in rows)}")
    lines.append("Диагностика: решения бота эта оценка не меняет.")
    return "\n".join(lines)
