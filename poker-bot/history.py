"""Passive hand history, JSONL journal and reader. No screen access or game decisions.

python3 history.py                 show the latest recorded hand
python3 history.py --last 3        show the last three hands
python3 history.py --dry-run       read the separate diagnostic journal
"""
import argparse
from copy import deepcopy
from difflib import SequenceMatcher
import json
import os
import uuid

import pots

HERE = os.path.dirname(os.path.abspath(__file__))
PATH = os.path.join(HERE, "history.jsonl")
DRY_PATH = os.path.join(HERE, "debug", "history-dry-run.jsonl")
STREETS = {0: "preflop", 3: "flop", 4: "turn", 5: "river"}


def _amount(value):
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else None


def _name(value):
    return "".join(c for c in (value or "").lower() if c.isalnum())


def _same_name(before, after):
    # Prefixes/suffixes occur with clipped names and badge text; tolerate small OCR edits only.
    return (before.startswith(after) or after.startswith(before) or before.endswith(after) or after.endswith(before)
            or SequenceMatcher(None, before, after).ratio() >= 0.65)


class HandHistory:
    """Derive only supported events from consecutive snapshots of one hand."""

    def __init__(self, hand_id, hole, dry_run=False):
        self.hand_id, self.hole, self.dry_run = hand_id, list(hole), dry_run
        self.events, self.previous, self.bets = [], None, {}
        self.street, self.frame, self.partial = None, 0, True
        self.folded, self.uncertain = set(), set()
        self.names = {}
        self.pot_ledger = pots.PotLedger()
        self.equity_cache = None
        self.fingerprint, self.invalid = None, None

    def record(self, kind, time, **fields):
        if kind == "gap":
            self.partial = True
        event = {"schema": 1, "session_id": self.hand_id.split(":", 1)[0],
                 "hand_id": self.hand_id, "seq": len(self.events) + 1,
                 "frame": self.frame, "time": time, "street": self.street,
                 "dry_run": self.dry_run, "type": kind, **fields}
        self.events.append(event)
        return event

    def _gap(self, time, reason, **fields):
        self.partial = True
        return self.record("gap", time, reason=reason, certainty="unknown", **fields)

    def observe(self, snapshot):
        start = len(self.events)
        s = deepcopy(snapshot)
        returns_before = len(self.pot_ledger.returns)
        self.pot_ledger.observe(s)
        refunds = self.pot_ledger.returns[returns_before:]
        now, board = s["time"], s.get("board", [])
        valid = len(board) in STREETS and all(len(c) == 2 and c[0] in "23456789TJQKA" and c[1] in "hdcs" for c in board)
        if not valid or len(set(board)) != len(board):
            signature = tuple(board)
            if signature != self.invalid:
                self._gap(now, "unread_board", board=board)
                self.invalid = signature
            return self.events[start:]
        self.invalid = None
        if self.previous is not None:
            old_board = self.previous["board"]
            if len(board) < len(old_board) or board[:len(old_board)] != old_board:
                return []  # card-collection animation or a bad read; a new hand needs a new hand id
        signature = json.dumps({k: v for k, v in s.items() if k != "time"}, sort_keys=True)
        if signature == self.fingerprint:
            return []
        self.fingerprint = signature
        self.frame += 1
        street = STREETS[len(board)]
        seats = s.setdefault("seats", {})
        for rec in seats.values():
            rec["bet"], rec["stack"] = _amount(rec.get("bet")), _amount(rec.get("stack"))
        first = self.previous is None
        new_street = street != self.street
        replaced = self._identities(s) if not first else set()
        self.street = street
        if first:
            self.partial = bool(board) or not s.get("at_start", False) or any(e["type"] == "gap" for e in self.events)
            self.record("hand_start", now, hole=self.hole, bb=s.get("bb"), dealer=s.get("dealer"),
                        table_size=s.get("table_size"), players=seats, partial=self.partial)
            self.names = {n: rec.get("name") for n, rec in seats.items() if rec.get("name")}
        if new_street:
            if not first:
                price = max((v for v in self.bets.values() if v is not None), default=0)
                missing = [n for n, rec in self.previous["seats"].items()
                           if rec.get("cards") is True and n not in self.folded and rec.get("stack") != 0
                           and (self.bets.get(n) is None or self.bets[n] < price)]
                if missing:
                    self._gap(now, "street_end_unobserved", seats=missing)
            self.record("street", now, board=board)
            if not first and len(board) - len(self.previous["board"]) > (3 if len(board) == 3 else 1):
                self._gap(now, "skipped_street")
            self.bets = {n: rec["bet"] for n, rec in seats.items()}
            self.uncertain = {n for n, bet in self.bets.items() if bet is None}
            # An already visible action belongs to an unobserved part of the new street.
            for n, rec in seats.items():
                if rec.get("badge") == "fold" and rec.get("cards") is False:
                    self.folded.add(n)
            if not first and any((rec["bet"] or 0) > 0 for rec in seats.values()):
                self._gap(now, "street_started_before_capture")
        else:
            self._changes(s, replaced | {r["seat"] for r in refunds})
        for refund in refunds:
            self.record("uncalled_return", now, **refund, certainty="inferred", source="balanced_chip_movements")
        self.record("snapshot", now, board=board, pot=s.get("pot"), pot_step=s.get("pot_step", 1), bb=s.get("bb"),
                    at_start=s.get("at_start", False),
                    dealer=s.get("dealer"), actor=s.get("actor"), table_size=s.get("table_size"), seats=seats)
        self.previous = s
        return self.events[start:]

    def _identities(self, s):
        """Retain the last readable name even when an action badge temporarily hides it."""
        now, seats, old = s["time"], s["seats"], self.previous["seats"]
        replaced = set()
        for n, rec in seats.items():
            before, after = _name(self.names.get(n)), _name(rec.get("name"))
            if n not in old:
                self._gap(now, "seat_joined", seat=n, name=rec.get("name"))
                self.pot_ledger.invalidate("seat_changed")
                replaced.add(n)
            elif before and after and not _same_name(before, after):
                self._gap(now, "player_changed", seat=n, previous_name=self.names[n], name=rec.get("name"))
                self.pot_ledger.invalidate("player_changed")
                replaced.add(n)
            if after and (n in replaced or len(after) >= len(before)):
                self.names[n] = rec["name"]
            if n in replaced:
                self.folded.discard(n)
        for n in old.keys() - seats.keys():
            self._gap(now, "seat_left", seat=n, name=self.names.pop(n, None))
            self.bets.pop(n, None)
            self.uncertain.discard(n)
        return replaced

    def _changes(self, s, replaced):
        now, seats, old = s["time"], s["seats"], self.previous["seats"]
        changed = []
        price = max((v for v in self.bets.values() if v is not None), default=0)
        known_price = all(v is not None for v in self.bets.values()) and not self.uncertain
        for n, rec in seats.items():
            if n in replaced:
                self.bets[n] = rec["bet"]
                continue
            bet, previous_bet = rec["bet"], self.bets.get(n)
            if bet is None:
                if old[n].get("bet") is not None:
                    self._gap(now, "unread_bet", seat=n)
                self.uncertain.add(n)
            elif previous_bet is not None and bet < previous_bet:
                if old[n].get("bet") != bet:
                    self._gap(now, "bet_decreased", seat=n, previous=previous_bet, to=bet)
                self.uncertain.add(n)
            elif bet > (previous_bet or 0):
                changed.append((n, rec, previous_bet))
            else:
                self.bets[n] = bet
                self.uncertain.discard(n)
        known_price = known_price and not self.uncertain and not replaced
        if len(changed) > 1:
            self._gap(now, "ambiguous_actions", seats=[n for n, _, _ in changed])
        for n, rec, previous_bet in changed:
            bet = rec["bet"]
            allin = rec["stack"] == 0 and rec.get("cards") is True
            certain = len(changed) == 1 and known_price and previous_bet is not None and n not in self.uncertain
            bb = s.get("bb")
            if self.street == "preflop" and bb and price < bb and bet <= bb:
                certain = False  # blinds may have appeared after our first baseline frame
            action = "contribution"
            if certain:
                if bet > price:
                    action = "raise" if price else "bet"
                elif bet == price or allin:
                    action = "call"
            if action == "contribution" and len(changed) == 1:
                self._gap(now, "unknown_action", seat=n, to=bet)
            self.record("action", now, seat=n, name=rec.get("name"), action=action,
                        amount=bet - previous_bet if previous_bet is not None else None, to=bet,
                        allin=allin, certainty="inferred" if action != "contribution" else "unknown", source="bet_delta")
            self.bets[n] = bet
            self.uncertain.discard(n)
        acted = {n for n, _, _ in changed}
        for n, rec in seats.items():
            if n not in old or n in replaced:
                continue
            if rec.get("badge") == "fold" and rec.get("cards") is False and n not in self.folded:
                self.record("action", now, seat=n, name=rec.get("name"), action="fold", amount=0, to=rec["bet"],
                            allin=False, certainty="observed", source="fold_badge")
                self.folded.add(n)
            elif old[n].get("cards") is True and rec.get("cards") is False and n not in self.folded:
                self._gap(now, "cards_disappeared", seat=n, name=rec.get("name"))
            # A tick can mean either Check or Call. Only a new tick at zero price after a known actor
            # leaves the turn identifies a free postflop Check; otherwise keep the raw observation.
            if (n not in acted and self.street != "preflop" and rec.get("badge") == "check_call"
                    and old[n].get("badge") != "check_call" and rec.get("cards") is True
                    and self.previous.get("actor") == n and s.get("actor") not in (None, n)
                    and not changed and price == 0 and known_price and rec["bet"] == 0):
                self.record("action", now, seat=n, name=rec.get("name"), action="check", amount=0, to=0,
                            allin=False, certainty="observed", source="tick_and_turn")

    def finish(self, reason, time):
        return self.record("hand_end", time, reason=reason, finished=reason == "new_hand",
                           partial=self.partial or reason != "new_hand")


class Journal:
    """Append each observation immediately. A journal write failure must not interrupt the game."""

    def __init__(self, path, dry_run=False, session_id=None, on_error=None):
        self.path, self.dry_run = path, dry_run
        self.session_id = session_id or uuid.uuid4().hex[:12]
        self.hand, self.key, self.disabled = None, None, False
        self.on_error = on_error

    def _write(self, events):
        if not events or self.disabled:
            return
        try:
            folder = os.path.dirname(os.path.abspath(self.path))
            os.makedirs(folder, exist_ok=True)
            needs_newline = False
            if os.path.exists(self.path) and os.path.getsize(self.path):
                with open(self.path, "rb") as f:
                    f.seek(-1, os.SEEK_END)
                    needs_newline = f.read(1) != b"\n"
            with open(self.path, "a", encoding="utf-8") as f:
                if needs_newline:
                    f.write("\n")
                f.write("".join(json.dumps(e, ensure_ascii=False, separators=(",", ":")) + "\n" for e in events))
        except OSError as e:
            self.disabled = True
            if self.on_error:
                self.on_error(f"history disabled: {e}")

    def observe(self, key, hole, snapshot):
        if self.hand is None or key != self.key:
            self.close("new_hand", snapshot["time"])
            self.key = key
            self.hand = HandHistory(f"{self.session_id}:{key}", hole, self.dry_run)
        self._write(self.hand.observe(snapshot))

    def event(self, kind, time, **fields):
        if self.hand is not None:
            self._write([self.hand.record(kind, time, **fields)])

    def close(self, reason, time):
        if self.hand is not None:
            self._write([self.hand.finish(reason, time)])
            self.hand = None


def load(path=PATH):
    """Read complete records; retain later sessions even after an interrupted JSONL line."""
    rows = []
    try:
        with open(path, "rb") as f:
            for line in f:
                try:
                    row = json.loads(line)
                except (ValueError, UnicodeDecodeError):
                    continue
                if isinstance(row, dict) and row.get("schema") == 1 and row.get("hand_id") and row.get("type"):
                    rows.append(row)
    except OSError:
        pass
    return rows


def render(rows):
    streets = {"preflop": "префлоп", "flop": "флоп", "turn": "тёрн", "river": "ривер"}
    names = {"fold": "фолд", "check": "чек", "call": "колл", "bet": "ставка", "raise": "рейз",
             "contribution": "вклад (действие неизвестно)", "allin": "олл-ин"}
    lines = []
    for e in rows:
        kind = e["type"]
        if kind == "hand_start":
            mode = "dry-run" if e.get("dry_run") else "игра"
            lines.append(f"Раздача {e['hand_id']} | {' '.join(e.get('hole', []))} | {mode}"
                         + (" | начало неполное" if e.get("partial") else ""))
        elif kind == "street":
            lines.append(f"  {streets.get(e['street'], e['street'])}: {' '.join(e.get('board', []))}")
        elif kind in ("action", "decision", "input_sent"):
            who = e.get("name") or e.get("seat") or "ME"
            action = names.get(e.get("action"), e.get("action", ""))
            to = e.get("to", e.get("actual_to", e.get("requested_to")))
            size = f" до {to}" if to else ""
            label = {"action": "", "decision": "решение: ", "input_sent": "отправлено: "}[kind]
            uncertain = " [неизвестно]" if e.get("certainty") == "unknown" else ""
            allin = " ALL-IN" if e.get("allin") else ""
            lines.append(f"    {who}: {label}{action}{size}{allin}{uncertain}")
        elif kind == "gap":
            lines.append(f"    ? неизвестно: {e.get('reason')} {e.get('seat', '')}".rstrip())
        elif kind == "pot_context" and e.get("required"):
            if e.get("known"):
                lines.append(f"    Банки: доступно после колла {e['eligible_pot_after_call']}; доплата {e['call_cost']}")
                for p in e["pots"]:
                    lines.append(f"      {p['amount']}: {', '.join(p['eligible'])}")
            else:
                lines.append(f"    ? побочные банки неизвестны: {', '.join(e.get('reasons', []))}")
        elif kind == "uncalled_return":
            lines.append(f"    {e['seat']}: возврат неуравнённой ставки {e['amount']}")
        elif kind == "equity_context":
            scope = "решение" if e.get("required") else "диагностика"
            if e.get("known"):
                lines.append(f"    Шансы ({scope}): доля {e['equity']:.1%}; цена {e['pot_odds']:.1%}; "
                             f"EV {e['call_ev']:.1f}; погрешность выплаты {e['stderr_return']:.1f}; "
                             f"{e['method']} n={e['samples']}")
                for p in e["per_pot"]:
                    lines.append(f"      {p['amount']}: {', '.join(p['eligible'])}; победа {p['win']:.1%}; "
                                 f"делёж {p['tie']:.1%}; доля {p['equity']:.1%}")
                for seat, assumption in e.get("assumptions", {}).items():
                    lines.append(f"      {seat}: предположение {assumption}")
            else:
                lines.append(f"    ? шансы неизвестны ({scope}): {', '.join(e.get('reasons', []))}")
        elif kind == "hand_end":
            lines.append(f"  Конец записи: {e.get('reason')}" + ("; история неполная" if e.get("partial") else ""))
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description="Просмотр локальной истории раздач")
    parser.add_argument("--file", default=None)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--last", type=int, default=1)
    parser.add_argument("--hand", default=None)
    args = parser.parse_args()
    rows = load(args.file or (DRY_PATH if args.dry_run else PATH))
    ids = list(dict.fromkeys(e["hand_id"] for e in rows))
    selected = {i for i in ids if args.hand in i} if args.hand else set(ids[-max(1, args.last):])
    print(render([e for e in rows if e["hand_id"] in selected]) or "История пока пуста")


if __name__ == "__main__":
    main()
