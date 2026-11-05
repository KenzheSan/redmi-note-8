"""Print a Russian report from saved journal, CSV and opponent profiles."""

import argparse

from pokerbot.adapters import journal, storage
from pokerbot.poker import session_report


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
    args = parser.parse_args()
    if args.decisions < 0:
        parser.error("--decisions должен быть неотрицательным")
    rows = journal.load()
    if args.session and not any(
        not row.get("dry_run")
        and (row.get("session_id") or row["hand_id"].split(":", 1)[0]) == args.session
        for row in rows
    ):
        parser.error("игровая сессия с таким идентификатором не найдена")
    print(
        session_report.render(
            rows,
            storage.load_hands(),
            storage.load_players(),
            session_id=args.session,
            all_sessions=args.all,
            max_decisions=args.decisions,
        )
    )
