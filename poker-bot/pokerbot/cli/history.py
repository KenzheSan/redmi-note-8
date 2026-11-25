"""Read the recorded hand history.

python3 history.py                 show the latest recorded hand
python3 history.py --last 3        show the last three hands
python3 history.py --dry-run       read the separate diagnostic journal
"""

import argparse

from pokerbot.adapters import journal
from pokerbot.cli import bluffs, hand_value, ranges
from pokerbot.poker import (
    bluff_audit,
    hand_value_audit,
    history_events,
    regular_lines_audit,
)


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
            scope = "решение" if e.get("required") else "диагностика"
            if e.get("known"):
                if e.get("scope") == "bounded_call":
                    lines.append(
                        f"    Шансы ({scope}, границы сумм): доля {e['equity']:.1%}; "
                        f"цена не выше {e['pot_odds']:.1%}; EV не ниже {e['call_ev']:.1f}; "
                        f"погрешность выплаты {e['stderr_return']:.1f}; "
                        f"{e['method']} n={e['samples']}"
                    )
                elif e.get("scope") == "showdown":
                    lines.append(
                        f"    Шансы ({scope}, вскрытие): доля {e['equity']:.1%}; "
                        f"EV неизвестен ({', '.join(e.get('money_reasons', []))}); "
                        f"погрешность доли {e['stderr_equity']:.1%}; "
                        f"{e['method']} n={e['samples']}"
                    )
                else:
                    lines.append(
                        f"    Шансы ({scope}): доля {e['equity']:.1%}; цена {e['pot_odds']:.1%}; "
                        f"EV {e['call_ev']:.1f}; погрешность выплаты {e['stderr_return']:.1f}; "
                        f"{e['method']} n={e['samples']}"
                    )
                for p in e["per_pot"]:
                    lines.append(
                        f"      {p['amount']}: {', '.join(p['eligible'])}; победа {p['win']:.1%}; "
                        f"делёж {p['tie']:.1%}; доля {p['equity']:.1%}"
                    )
                for seat, assumption in e.get("assumptions", {}).items():
                    lines.append(f"      {seat}: предположение {assumption}")
            else:
                lines.append(
                    f"    ? шансы неизвестны ({scope}): {', '.join(e.get('reasons', []))}"
                )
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


def main():
    parser = argparse.ArgumentParser(description="Просмотр локальной истории раздач")
    parser.add_argument("--file", default=None)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--last", type=int, default=1)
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
        "--range-sizing",
        action="store_true",
        help="добавить офлайн-модель с размерами ставок; требует --replay-ranges",
    )
    parser.add_argument(
        "--reveal",
        nargs=3,
        action="append",
        metavar=("SEAT", "CARD", "CARD"),
        help="проверить прогноз по вручную указанным картам вскрытия; можно повторять",
    )
    args = parser.parse_args()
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
    rows = journal.load(
        args.file or (journal.DRY_PATH if args.dry_run else journal.PATH)
    )
    ids = list(dict.fromkeys(e["hand_id"] for e in rows))
    selected = (
        {i for i in ids if args.hand in i}
        if args.hand
        else set(ids[-max(1, args.last) :])
    )
    chosen = [e for e in rows if e["hand_id"] in selected]
    try:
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
