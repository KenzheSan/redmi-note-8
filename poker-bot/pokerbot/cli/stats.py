"""Print a Russian report from saved journal, CSV and opponent profiles."""

import argparse
from collections import defaultdict

from pokerbot import settings
from pokerbot.adapters import journal, storage
from pokerbot.poker import opponent_actions, players, session_report


def backfill_after_check(rows, db, write=False):
    """Preview full-history replacement, preserving unproven nonzero live totals."""
    hands = defaultdict(list)
    for event in rows:
        hands[event["hand_id"]].append(event)
    totals = {}
    for events in hands.values():
        for identity, sample in opponent_actions.collect_after_check(events).items():
            totals[identity] = opponent_actions.merge_after_check(
                totals.get(identity, {}), sample
            )
    print("После нашего чека: заполнение из завершённых раздач всей истории")
    print("Метка | Было (ставок/возможностей) | Станет | Примечание")
    replacements = {}

    def display(counts):
        return f"{counts['bet']}/{counts['bet'] + counts['check']}"

    for identity, record in sorted(db.items()):
        if not identity.startswith(players.LABEL_PREFIX):
            continue
        before = players.after_check_counts(record)
        target = totals.get(identity, {"bet": 0, "check": 0})
        blocked = any(before.values()) and before != target
        after = before if blocked else target
        note = (
            f"пропущен: происхождение живых счётчиков не доказано; в истории {display(target)}"
            if blocked
            else "замена итогом истории"
        )
        print(
            f"{identity[len(players.LABEL_PREFIX) :]} | {display(before)} | {display(after)} | {note}"
        )
        if not blocked:
            replacements[identity] = target
    absent = sorted(set(totals) - set(db))
    print(
        "Нет в players.json, профили не создаются: "
        + (", ".join(f"{n}={display(totals[n])}" for n in absent) or "нет")
    )
    if write:
        print(
            "ВНИМАНИЕ: бот должен быть остановлен. Работающий бот перезапишет players.json своей копией в памяти.",
            flush=True,
        )
        changed = storage.backfill_after_check(db, replacements)
        print(
            "Записано; исходный файл сохранён в players.json.bak."
            if changed
            else "Изменений нет; файл и резервная копия не перезаписаны."
        )
    else:
        print(
            "Только просмотр: players.json не изменён. Для записи остановите бота и используйте --write."
        )


def main():
    parser = argparse.ArgumentParser(description="Отчёт по сохранённым игровым сессиям")
    selection = parser.add_mutually_exclusive_group()
    selection.add_argument(
        "--all", action="store_true", help="все сохранённые игровые сессии"
    )
    selection.add_argument(
        "--session", metavar="ID", help="идентификатор сохранённой сессии"
    )
    parser.add_argument(
        "--decisions",
        type=int,
        default=3,
        metavar="N",
        help="число решений с офлайн-гипотезами (по умолчанию 3)",
    )
    selection.add_argument(
        "--backfill-after-check",
        action="store_true",
        help="пересчитать после нашего чека по всей истории; по умолчанию только просмотр",
    )
    parser.add_argument(
        "--seats",
        type=int,
        choices=settings.TABLE_SIZES,
        default=settings.Settings.seats,
        help="стол на 5 (по умолчанию) или 9 мест",
    )
    parser.add_argument(
        "--write",
        action="store_true",
        help="записать заполнение после резервной копии (только с --backfill-after-check)",
    )
    args = parser.parse_args()
    if args.write and not args.backfill_after_check:
        parser.error("--write требует --backfill-after-check")
    if args.decisions < 0:
        parser.error("--decisions должен быть неотрицательным")
    if args.backfill_after_check:
        if args.seats != settings.Settings.seats:
            parser.error(
                "--backfill-after-check заполняет общий players.json по журналам обоих "
                "столов; --seats не нужен"
            )
        rows = [
            row
            for size in settings.TABLE_SIZES
            for row in journal.load(settings.table_path(journal.PATH, size))
        ]
        if not rows:
            parser.error("журнал пуст или недоступен; заполнение отменено")
        try:
            backfill_after_check(rows, storage.load_players_for_backfill(), args.write)
        except (OSError, ValueError) as exc:
            parser.error(str(exc))
        return
    rows = journal.load(settings.table_path(journal.PATH, args.seats))
    if args.session and not any(
        not row.get("dry_run")
        and (row.get("session_id") or row["hand_id"].split(":", 1)[0]) == args.session
        for row in rows
    ):
        parser.error("игровая сессия с таким идентификатором не найдена")
    print(
        session_report.render(
            rows,
            storage.load_hands(seats=args.seats),
            storage.load_players(),
            session_id=args.session,
            all_sessions=args.all,
            max_decisions=args.decisions,
        )
    )
