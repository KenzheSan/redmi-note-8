"""Read the recorded hand history.

python3 history.py                 show the latest recorded hand
python3 history.py --last 3        show the last three hands
python3 history.py --dry-run       read the separate diagnostic journal
python3 history.py --short         short Russian story of the last 20 hands we played
python3 history.py --short --follow  keep printing each hand as it ends
python3 history.py --rules         per-rule results of the live journal (--archive adds archives)
"""

import argparse
import datetime
import os
import time

from pokerbot import settings
from pokerbot.adapters import journal, storage
from pokerbot.cli import bluffs, hand_value, ranges, river_block_bets
from pokerbot.poker import (
    bluff_audit,
    hand_story,
    hand_value_audit,
    history_events,
    regular_lines_audit,
    rule_report,
)


def _equity_lines(event):
    scope = "решение" if event.get("required") else "диагностика"
    if not event.get("known"):
        return [
            f"    ? шансы неизвестны ({scope}): {', '.join(event.get('reasons', []))}"
        ]
    if event.get("scope") == "bounded_call":
        summary = (
            f"    Шансы ({scope}, границы сумм): доля {event['equity']:.1%}; "
            f"цена не выше {event['pot_odds']:.1%}; EV не ниже {event['call_ev']:.1f}; "
            f"погрешность выплаты {event['stderr_return']:.1f}; "
            f"{event['method']} n={event['samples']}"
        )
    elif event.get("scope") == "showdown":
        summary = (
            f"    Шансы ({scope}, вскрытие): доля {event['equity']:.1%}; "
            f"EV неизвестен ({', '.join(event.get('money_reasons', []))}); "
            f"погрешность доли {event['stderr_equity']:.1%}; "
            f"{event['method']} n={event['samples']}"
        )
    else:
        summary = (
            f"    Шансы ({scope}): доля {event['equity']:.1%}; цена {event['pot_odds']:.1%}; "
            f"EV {event['call_ev']:.1f}; погрешность выплаты {event['stderr_return']:.1f}; "
            f"{event['method']} n={event['samples']}"
        )
    lines = [summary]
    for pot in event["per_pot"]:
        lines.append(
            f"      {pot['amount']}: {', '.join(pot['eligible'])}; победа {pot['win']:.1%}; "
            f"делёж {pot['tie']:.1%}; доля {pot['equity']:.1%}"
        )
    for seat, assumption in event.get("assumptions", {}).items():
        lines.append(f"      {seat}: предположение {assumption}")
    return lines


def render(rows):
    streets = {"preflop": "префлоп", "flop": "флоп", "turn": "тёрн", "river": "ривер"}
    names = {
        "fold": "фолд",
        "check": "чек",
        "call": "колл",
        "bet": "ставка",
        "raise": "рейз",
        "contribution": "вклад (действие неизвестно)",
        "allin": "олл-ин",
    }
    lines = []
    by_hand = {}
    for row in rows:
        by_hand.setdefault(row.get("hand_id"), []).append(row)
    for e in rows:
        kind = e["type"]
        if kind == "hand_start":
            mode = "dry-run" if e.get("dry_run") else "игра"
            lines.append(
                f"Раздача {e['hand_id']} | {' '.join(e.get('hole', []))} | {mode}"
                + (
                    " | начало неполное"
                    if not history_events.start_complete(by_hand[e.get("hand_id")])
                    else ""
                )
            )
        elif kind == "blinds_posted":
            lines.append(
                f"  блайнды выставлены: SB {e.get('small')}, BB {e.get('big')}"
            )
        elif kind == "street":
            lines.append(
                f"  {streets.get(e['street'], e['street'])}: {' '.join(e.get('board', []))}"
            )
        elif kind in ("action", "decision", "input_sent"):
            who = e.get("name") or e.get("seat") or "ME"
            action = names.get(e.get("action"), e.get("action", ""))
            to = e.get("to", e.get("actual_to", e.get("requested_to")))
            size = f" до {to}" if to else ""
            label = {
                "action": "",
                "decision": "решение: ",
                "input_sent": "отправлено: ",
            }[kind]
            uncertain = " [неизвестно]" if e.get("certainty") == "unknown" else ""
            allin = " ALL-IN" if e.get("allin") else ""
            lines.append(f"    {who}: {label}{action}{size}{allin}{uncertain}")
        elif kind == "gap":
            lines.append(
                f"    ? неизвестно: {e.get('reason')} {e.get('seat', '')}".rstrip()
            )
        elif kind == "pot_context" and e.get("required"):
            if e.get("known"):
                lines.append(
                    f"    Банки: доступно после колла {e['eligible_pot_after_call']}; доплата {e['call_cost']}"
                )
                for p in e["pots"]:
                    lines.append(f"      {p['amount']}: {', '.join(p['eligible'])}")
            else:
                lines.append(
                    f"    ? побочные банки неизвестны: {', '.join(e.get('reasons', []))}"
                )
        elif kind == "uncalled_return":
            lines.append(f"    {e['seat']}: возврат неуравнённой ставки {e['amount']}")
        elif kind == "all_in_status":
            labels = {
                "active": "есть фишки",
                "pending": "не подтверждён",
                "all_in": "подтверждён",
                "folded": "фолд",
            }
            for seat, state in e.get("states", {}).items():
                lines.append(
                    f"    {seat}: статус All-in — {labels.get(state, state)} ({e.get('reasons', {}).get(seat, '')})"
                )
        elif kind == "equity_context":
            lines.extend(_equity_lines(e))
        elif kind in ("range_prediction", "range_replay"):
            lines.append(ranges.describe(e))
        elif kind == "range_request":
            lines.append(ranges.describe_request(e))
        elif kind in ("range_prediction_skipped", "range_request_skipped"):
            lines.append(f"    ? прогноз диапазонов пропущен: {e.get('reason')}")
        elif kind == "hand_end":
            lines.append(
                f"  Конец записи: {e.get('reason')}"
                + ("; история неполная" if e.get("partial") else "")
            )
    return "\n".join(lines)


SHORT_LAST = 20
FOLLOW_INTERVAL = 2.0
RESULT_WAIT = 15.0


def _finished(events):
    return any(e["type"] == "hand_end" for e in events)


def short(path, last, follow, seats):
    """Print the short story; with `follow`, then each hand once it has ended. Results come from
    the hands file of the same table size as the journal."""
    rows, offset = journal.read_from(path, 0)
    groups = hand_story.by_hand(rows)
    done = [g for g in groups if _finished(g)] if follow else groups
    lines = hand_story.story(
        [e for g in done for e in g], storage.load_hands(seats=seats), last
    )
    print("\n".join(lines) if lines else "Раздач с нашими действиями нет.", flush=True)
    if not follow:
        return
    open_hands = {g[0]["hand_id"]: g for g in groups if not _finished(g)}
    ended = {}
    try:
        while True:
            time.sleep(FOLLOW_INTERVAL)
            new, offset = journal.read_from(path, offset)
            for event in new:
                open_hands.setdefault(event["hand_id"], []).append(event)
                if event["type"] == "hand_end":
                    ended.setdefault(event["hand_id"], time.monotonic())
            if not ended:
                continue
            hands = storage.load_hands(seats=seats)
            for hand_id in list(ended):
                events = open_hands[hand_id]
                waited = time.monotonic() - ended[hand_id]
                if (
                    hand_story.hand_result(events, hands) is None
                    and waited < RESULT_WAIT
                ):
                    continue
                block = hand_story.hand_lines(events, hands)
                if block:
                    print("\n".join(block), flush=True)
                del ended[hand_id], open_hands[hand_id]
    except KeyboardInterrupt:
        return


def _iso_date(text):
    """--since: an ISO date (2026-12-02), else a Russian argparse error."""
    try:
        return datetime.date.fromisoformat(text)
    except ValueError:
        raise argparse.ArgumentTypeError(
            f"дата {text!r}: нужен формат ГГГГ-ММ-ДД, например 2026-12-02"
        ) from None


def rules_report(path, archive, since, seats):
    """The per-rule table over the archives (oldest first) and `path`, streamed by record type.

    Corrections from the hands file of the same table size replace the journal's result of the
    same time; a cut archive is named."""
    corrections = {}
    for row in storage.load_hands(seats=seats):
        try:
            corrections[row["time"]] = float(row["delta_bb"])
        except (KeyError, TypeError, ValueError):
            continue
    problems = []
    sources = (journal.archive_paths() if archive else []) + [path]
    rows = (
        row
        for source in sources
        for row in journal.records(source, rule_report.TYPES, problems)
    )
    summary, responses = rule_report.collect(rows, since=since, corrections=corrections)
    if responses:
        hand_ids = set(responses)
        details = (
            row
            for source in sources
            for row in journal.records(
                source, rule_report.RESPONSE_TYPES, problems, hand_ids=hand_ids
            )
        )
        _, responses = rule_report.collect(details, since=since)
    text = rule_report.render(rule_report.with_responses(summary, responses))
    for damaged in dict.fromkeys(problems):
        text += f"\nВнимание: журнал {damaged} обрезан или повреждён — учтено только начало."
    return text


def main():
    parser = argparse.ArgumentParser(description="Просмотр локальной истории раздач")
    parser.add_argument("--file", default=None)
    parser.add_argument(
        "--seats",
        type=int,
        choices=settings.TABLE_SIZES,
        default=settings.Settings.seats,
        help="журнал стола на 5 (по умолчанию) или 9 мест",
    )
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--last", type=int, default=None)
    parser.add_argument(
        "--short",
        action="store_true",
        help="коротко по-русски: наши действия, причины и итог в фишках и ББ (по умолчанию 20 раздач)",
    )
    parser.add_argument(
        "--follow",
        action="store_true",
        help="с --short: печатать каждую новую раздачу, когда она закончится",
    )
    parser.add_argument("--hand", default=None)
    parser.add_argument(
        "--bluff-audit",
        action="store_true",
        help="объяснить кандидатов на полублеф офлайн без игровых действий",
    )
    parser.add_argument(
        "--hand-value",
        action="store_true",
        help="оценить относительную силу готовых рук офлайн без игровых действий",
    )
    parser.add_argument(
        "--regular-lines-audit",
        action="store_true",
        help="проверить три постфлоп-правила на журнале без игровых действий",
    )
    parser.add_argument(
        "--replay-ranges",
        action="store_true",
        help="воспроизвести диапазоны офлайн по сохранённым входам",
    )
    parser.add_argument(
        "--river-block-bet",
        action="store_true",
        help="проверить блок-бет по сохранённым ставкам и кадрам офлайн",
    )
    parser.add_argument(
        "--range-sizing",
        action="store_true",
        help="добавить офлайн-модель с размерами ставок; требует --replay-ranges",
    )
    parser.add_argument(
        "--rules",
        action="store_true",
        help="итог по каждому согласованному правилу: сколько раз сработало и ББ этих раздач",
    )
    parser.add_argument(
        "--archive",
        action="store_true",
        help="с --rules: добавить архивы журнала (archive/history-*.jsonl.gz)",
    )
    parser.add_argument(
        "--since",
        default=None,
        type=_iso_date,
        metavar="ГГГГ-ММ-ДД",
        help="с --rules: только раздачи с этой даты",
    )
    parser.add_argument(
        "--reveal",
        nargs=3,
        action="append",
        metavar=("SEAT", "CARD", "CARD"),
        help="проверить прогноз по вручную указанным картам вскрытия; можно повторять",
    )
    args = parser.parse_args()
    if args.river_block_bet and (
        args.bluff_audit
        or args.hand_value
        or args.regular_lines_audit
        or args.replay_ranges
        or args.range_sizing
        or args.reveal
    ):
        parser.error("--river-block-bet запускается отдельно от других аудитов")
    if args.bluff_audit and (args.replay_ranges or args.range_sizing or args.reveal):
        parser.error(
            "--bluff-audit несовместим с --replay-ranges, --range-sizing и --reveal"
        )
    if args.hand_value and (
        args.bluff_audit or args.replay_ranges or args.range_sizing or args.reveal
    ):
        parser.error(
            "--hand-value несовместим с --bluff-audit, --replay-ranges, --range-sizing и --reveal"
        )
    if args.regular_lines_audit and (
        args.bluff_audit
        or args.hand_value
        or args.replay_ranges
        or args.range_sizing
        or args.reveal
    ):
        parser.error("--regular-lines-audit запускается отдельно от других аудитов")
    if args.range_sizing and not args.replay_ranges:
        parser.error("--range-sizing требует --replay-ranges")
    if args.follow and not args.short:
        parser.error("--follow работает только с --short")
    if (args.archive or args.since) and not args.rules:
        parser.error("--archive и --since работают только с --rules")
    if args.file and settings.path_table_size(args.file) != args.seats:
        parser.error(
            f"--file {os.path.basename(args.file)} — журнал стола на "
            f"{settings.path_table_size(args.file)} мест: укажите --seats "
            f"{settings.path_table_size(args.file)}"
        )
    if args.archive and args.seats != 5:
        parser.error("--archive: архивы журнала есть только у стола на 5 мест")
    if args.rules and (
        args.dry_run
        or args.short
        or args.follow
        or args.last is not None
        or args.hand
        or args.bluff_audit
        or args.hand_value
        or args.regular_lines_audit
        or args.replay_ranges
        or args.river_block_bet
        or args.range_sizing
        or args.reveal
    ):
        parser.error(
            "--rules запускается отдельно: без --dry-run, --last, --hand и аудитов"
        )
    path = args.file or settings.table_path(
        journal.DRY_PATH if args.dry_run else journal.PATH, args.seats
    )
    if args.rules:
        print(rules_report(path, args.archive, args.since, args.seats))
        return
    if args.short:
        short(
            path,
            SHORT_LAST if args.last is None else args.last,
            args.follow,
            args.seats,
        )
        return
    rows = journal.load(path)
    ids = list(dict.fromkeys(e["hand_id"] for e in rows))
    selected = (
        {i for i in ids if args.hand in i}
        if args.hand
        else set(ids[-max(1, args.last or 1) :])
    )
    chosen = [e for e in rows if e["hand_id"] in selected]
    try:
        if args.river_block_bet:
            print(river_block_bets.render(chosen))
            return
        if args.regular_lines_audit:
            print(
                regular_lines_audit.render(
                    regular_lines_audit.audit(chosen, outcomes=rows)
                )
            )
            return
        if args.bluff_audit:
            print(bluffs.render(bluff_audit.audit(chosen)))
            return
        if args.hand_value:
            print(hand_value.render(hand_value_audit.audit(chosen)))
            return
        if args.replay_ranges:
            chosen = (
                ranges.replay_rows(chosen, include_sizing=True)
                if args.range_sizing
                else ranges.replay_rows(chosen)
            )
        output = render(chosen) or "История пока пуста"
        if args.reveal:
            output += "\n" + ranges.reveal_report(chosen, args.reveal)
    except ValueError as exc:
        parser.error(str(exc))
    print(output)
