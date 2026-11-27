"""Derive passive hand history from observations without file or screen access."""

import json
from copy import deepcopy

from pokerbot.poker import (
    action_sizing,
    amounts,
    forced_bets,
    history_events,
    players,
    pots,
)

STREETS = {0: "preflop", 3: "flop", 4: "turn", 5: "river"}
# The first frame of a hand often comes before the blinds are posted (18-21.11: 2923 of 2937
# hands, bets 0 or mid-animation). The journal still starts on it, marked awaiting_blinds; frames
# of the posting animation only move the baseline, and the frame where forced_bets proves the
# blinds (and nothing else) completes the start with a blinds_posted event.


def _table_key(snapshot):
    return (
        snapshot.get("dealer"),
        tuple(snapshot.get("seat_order") or ()),
        snapshot.get("bb"),
    )


def _blind_wait(snapshot, out):
    """None unless nothing but blinds being posted fits this raw frame, else whether both blinds
    show in full. `out`: seats proven to sit out (sat_out_before_blinds)."""
    if not isinstance(snapshot, dict) or snapshot.get("board") != []:
        return None
    bb = snapshot.get("bb")
    if not isinstance(bb, int) or isinstance(bb, bool) or bb <= 0 or bb % 2:
        return None
    positions = forced_bets.blind_seats(snapshot, out)
    if positions is None or _foreign_actor(snapshot):
        return None
    posted = {positions[0]: bb // 2, positions[1]: bb}
    complete = True
    for seat, record in snapshot["seats"].items():
        if record.get("cards") is not True:
            continue  # sits out: blind_seats proved it shows nothing
        if record.get("badge") is not None:
            return None
        bet = amounts.bounds(record.get("bet"), record.get("bet_step", 1))
        want = posted.get(seat, 0)
        if bet is None or bet[0] > want:
            return None
        complete = complete and bet[0] <= want <= bet[1]
    total = bb + bb // 2
    pot = amounts.bounds(snapshot.get("pot"), snapshot.get("pot_step", 1))
    if pot is not None and (pot[0] > total or (complete and total > pot[1])):
        return None
    return complete


def blind_wait_frame(snapshot, out=frozenset()):
    """Nothing but blinds being posted is compatible with this raw frame.

    One predicate for the first frame, the animation and held-back frames (reviews 2026-11-22):
    preflop, the blind seats from the explicit seat order and dealer, every seat dealt in without
    a badge (a seat without cards must be in `out` and show nothing, forced_bets.blind_seats),
    every bet a valid display interval (a step of 0 proves nothing), other seats exactly at zero
    and no blind seat surely above its blind. A readable pot never exceeds the posted 1.5 BB (it
    may lead the counting labels); once both blinds show in full it must contain it. Stacks are
    not needed: an unread stack or a stack step of 0 keeps the wait."""
    return _blind_wait(snapshot, out) is not None


def sat_out_before_blinds(snapshot):
    """Seats this raw frame proves sitting out: no cards and nothing in front of them on a frame
    before any chip of the deal (every bet exactly 0, no turn indicator, the pot unread or 0).
    Nobody acts before the blinds. A frame with blind chips proves nothing: a lagging blind label
    or an unread pot and turn indicator can hide a started round with a fresh fold before its
    badge (reviews 2026-11-22; 109 of 128 proofs of 18-22.11 had such a zero frame)."""
    if (
        not isinstance(snapshot, dict)
        or snapshot.get("board") != []
        or snapshot.get("actor") is not None
    ):
        return frozenset()
    seats = snapshot.get("seats")
    if not isinstance(seats, dict) or any(
        not isinstance(record, dict)
        or amounts.bounds(record.get("bet"), record.get("bet_step", 1)) != (0, 0)
        for record in seats.values()
    ):
        return frozenset()
    if amounts.bounds(snapshot.get("pot"), snapshot.get("pot_step", 1)) not in (
        None,
        (0, 0),
    ):
        return frozenset()
    candidates = frozenset(
        seat for seat, record in seats.items() if forced_bets.sitting_out(record)
    )
    if candidates and _blind_wait(snapshot, candidates) is not None:
        return candidates
    return frozenset()


def _foreign_actor(snapshot):
    """The turn indicator sits on a seat that holds no cards on this frame: unread (missing from
    the snapshot, f77ce6f55bca:147) or taken for sitting out. The deal's roster is then not the
    one the frame shows (reviews 2026-11-22)."""
    actor = snapshot.get("actor")
    seats = snapshot.get("seats") or {}
    return actor is not None and (seats.get(actor) or {}).get("cards") is not True


def _dealt(snapshot):
    return {
        seat
        for seat, record in (snapshot.get("seats") or {}).items()
        if record.get("cards") is True
    }


def reconciled_within_blinds(snapshot, out=frozenset()):
    """The ledger-reconciled frame puts nobody above the compulsory amounts: blind bets at most
    their blind, others zero, the pot at most 1.5 BB, no conflict (review 2026-11-22: a 1K label
    recovered as 1,005 must reach the ordinary classification, not move the wait's baseline)."""
    if (snapshot.get("amount_recovery") or {}).get("conflicts"):
        return False
    positions = forced_bets.blind_seats(snapshot, out)
    bb = snapshot.get("bb")
    if positions is None or not isinstance(bb, int):
        return False
    posted = {positions[0]: bb // 2, positions[1]: bb}
    for seat, record in snapshot["seats"].items():
        bet = record.get("bet")
        if bet is None or bet > posted.get(seat, 0):
            return False
    pot = snapshot.get("pot")
    if pot is not None and pot > bb + bb // 2:
        return False
    # The ledger may report a recovered amount while keeping the raw label (an unread pot):
    # 1,005 recovered under a 1K label is an overpayment (review 2026-11-22).
    for item in (snapshot.get("amount_recovery") or {}).get("recoveries") or ():
        value, field = item.get("value"), item.get("field")
        if not isinstance(value, int):
            continue
        if field == "bet" and value > posted.get(item.get("seat"), 0):
            return False
        if field == "pot" and value > bb + bb // 2:
            return False
    return True


def reconciled_blinds(snapshot, small, big):
    """The ledger-reconciled frame agrees with the compulsory amounts: blind bets exact, others
    zero, the pot holding 1.5 BB, every recovered bet or pot equal to them, no conflict (review
    2026-11-22: a 1K label fit the proof while the ledger recovered 1,005)."""
    bb = snapshot.get("bb")
    recovery = snapshot.get("amount_recovery") or {}
    if recovery.get("conflicts"):
        return False
    posted = {small: bb // 2, big: bb}
    total = bb + bb // 2
    if any(
        record.get("bet") != posted.get(seat, 0)
        for seat, record in snapshot["seats"].items()
    ):
        return False
    pot = amounts.bounds(snapshot.get("pot"), snapshot.get("pot_step", 1))
    if pot is None or not pot[0] <= total <= pot[1]:
        return False
    for item in recovery.get("recoveries") or ():
        field, seat = item.get("field"), item.get("seat")
        if field == "bet" and item.get("value") != posted.get(seat, 0):
            return False
        if field == "pot" and item.get("value") != total:
            return False
    return True


def _amount(value):
    return (
        value
        if isinstance(value, int) and not isinstance(value, bool) and value >= 0
        else None
    )


def _bet_bounds(rec):
    """Inclusive chips a bet label may stand for: exact, a K/M label's rounding interval, or None."""
    value, step = _amount(rec.get("bet")), rec.get("bet_step", 1)
    if value is None:
        return None
    if rec.get("bet_exact", True) is True and step == 1:
        return value, value
    shown = _amount(rec.get("shown_bet"))
    if rec.get("bet_exact") is False and isinstance(step, int) and step > 1:
        return amounts.bounds(value if shown is None else shown, step)
    return None


def _rounded_action(bet, price, bb, allin):
    """bet/raise/call from rounding intervals, or None. A raise adds at least a big blind, so labels
    whose combined interval is narrower than that can only be a call; a short all-in may add less."""
    if bet is None or price is None or not _amount(bb):
        return None
    (lo, hi), (price_lo, price_hi) = bet, price
    if lo > price_hi:
        if price_lo > 0:
            return "raise"
        return "bet" if price_hi == 0 else None
    if allin or hi < price_lo:
        return None
    return "call" if max(hi, price_hi) - min(lo, price_lo) < bb else None


def _name(value):
    return "".join(c for c in (value or "").lower() if c.isalnum())


def _chip_bounds(rec, fields):
    """Inclusive chips behind `fields` of one seat read, or None when any part is unproven."""
    low = high = 0
    for field in fields:
        value, step = _amount(rec.get(field)), rec.get(field + "_step", 1)
        if value is None:
            return None
        if step == 1 and rec.get(field + "_exact", True) is True:
            interval = value, value
        elif isinstance(step, int) and step > 1:
            interval = amounts.bounds(value, step)
        else:
            return None
        if interval is None:
            return None
        low, high = low + interval[0], high + interval[1]
    return low, high


def _chips_jumped(before, after):
    """Proven different chips: neither the stack nor stack plus street bet can match (chips only move
    from stack to bet). A read hidden by an action badge proves nothing."""
    read = False
    for fields in (("stack",), ("stack", "bet")):
        a, b = _chip_bounds(before, fields), _chip_bounds(after, fields)
        if a is None or b is None:
            continue
        read = True
        if a[0] <= b[1] and b[0] <= a[1]:
            return False
    return read


def _bet_counting_up(before, after):
    """The app counts a new bet up while the stack already shows the drop: 16:16 BL went 40.3K/0 ->
    38.3K/1.20K -> 2.00K, 16:21 a 7000 raise showed 2620. Proven: the stack fell, the bet rose, and
    stack plus bet fell short of the earlier chips. A zero stack is left to the all-in confirmation."""
    stacks = _chip_bounds(before, ("stack",)), _chip_bounds(after, ("stack",))
    bets = _chip_bounds(before, ("bet",)), _chip_bounds(after, ("bet",))
    if None in stacks + bets:
        return False
    return (
        0 < stacks[1][1] < stacks[0][0]
        and bets[1][0] > bets[0][1]
        and stacks[1][1] + bets[1][1] < stacks[0][0] + bets[0][0]
    )


def _pot_ahead(before, after):
    """A hidden stack cannot explain a pot already beyond all visible bet increases."""
    if after.get("actor") is not None or before.get("board") != after.get("board"):
        return set()
    old_pot, new_pot = _chip_bounds(before, ("pot",)), _chip_bounds(after, ("pot",))
    old, new = before.get("seats", {}), after.get("seats", {})
    if old_pot is None or new_pot is None or old.keys() != new.keys():
        return set()
    maximum_increase, pending = 0, set()
    for seat, rec in new.items():
        previous, current = _bet_bounds(old[seat]), _bet_bounds(rec)
        if previous is None or current is None or current[1] < previous[0]:
            return set()
        maximum_increase += max(0, current[1] - previous[0])
        if current[0] > previous[1] and _chip_bounds(rec, ("stack",)) is None:
            pending.add(seat)
    return pending if new_pot[0] - old_pot[1] > maximum_increase else set()


class HandHistory:
    """Derive only supported events from consecutive snapshots of one hand."""

    def __init__(self, hand_id, hole, dry_run=False):
        self.hand_id, self.hole, self.dry_run = hand_id, list(hole), dry_run
        self.events, self.previous, self.bets = [], None, {}
        # The last frames were skipped as covered: a hand ending so missed its last actions.
        self.covered = False
        # Rounding interval behind each entry of self.bets; None once that seat's bet is unproven.
        self.bounds = {}
        self.street, self.frame, self.partial = None, 0, True
        self.folded, self.uncertain = set(), set()
        self.names = {}
        self.labels = {}
        self.ambiguous_labels = set()
        self.profile_ids = {}
        self.identity_history = {}
        self.identity_blocked = set()
        self.pot_ledger = pots.PotLedger()
        # Raw last accepted frame and the seats whose bet was counting up in the skipped one after it.
        self.previous_raw, self.counting = None, set()
        self.pot_counting = False
        self.pending_pot_snapshot = None
        self.pending_pot_seats = set()
        self.price_unconfirmed = False
        self.equity_cache = None
        self.decision_ranges = None
        self.range_request_key = None
        self.fingerprint, self.invalid = None, None
        self.awaiting_blinds = False
        self.start_table = None
        # Seats seen with cards while the journal awaits the blinds; losing them is a fold.
        self.wait_dealt = set()
        # Seats proven to sit out before the blinds (sat_out_before_blinds).
        self.sat_out = frozenset()

    def record(self, kind, time, **fields):
        event = {
            "schema": 1,
            "session_id": self.hand_id.split(":", 1)[0],
            "hand_id": self.hand_id,
            "seq": len(self.events) + 1,
            "frame": self.frame,
            "time": time,
            "street": self.street,
            "dry_run": self.dry_run,
            "type": kind,
            **fields,
        }
        if history_events.is_observation_gap(event):
            self.partial = True
            # A lost observation (an unread board, say) may hide cards at a seat: the wait cannot
            # prove a sit-out across it (review 2026-11-22).
            self.awaiting_blinds = False
        self.events.append(event)
        return event

    def skip_covered(self):
        """A frame with a covered felt sample, observed or throttled away: a turn indicator or a
        fold may show only under the cover, so the blind wait cannot prove the roster across it,
        and a hand ending now missed its last actions (reviews 2026-11-22). Hidden seats are no
        departures."""
        self.covered = True
        self.awaiting_blinds = False

    def _gap(self, time, reason, **fields):
        return self.record("gap", time, reason=reason, certainty="unknown", **fields)

    def _record_all_in_changes(self, time, previous_states, *, source=None):
        status = self.pot_ledger.all_in_status
        changed = {
            seat: state
            for seat, state in status.states.items()
            if previous_states.get(seat) != state
        }
        if changed:
            self.record(
                "all_in_status",
                time,
                states=changed,
                reasons={seat: status.reasons[seat] for seat in changed},
                confirmed=sorted(self.pot_ledger.all_in),
                **({"source": source} if source is not None else {}),
            )

    def observe(self, snapshot):
        if snapshot.get("felt_covered") is True:
            self.skip_covered()
            # The felt sample is covered (showdown chips, a profile card, the bet panel, the emoji
            # menu): seats and card backs read as gone or as invented (1337 frames 18-22.11 lost
            # seats that came back). The frame is skipped like a repeat; the next clean frame shows
            # every change (review 2026-11-22).
            return []
        start = len(self.events)
        pending = self.pending_pot_snapshot
        candidates = set(self.pending_pot_seats)
        restored = set()
        unread = False
        for seat in candidates:
            current = _bet_bounds(snapshot.get("seats", {}).get(seat, {}))
            unread = unread or current is None
        if pending is not None and self._restore_pending_bets(
            snapshot, pending, candidates
        ):
            restored = candidates
            pending = None
        self._observe(snapshot, restored)
        if pending is not None and unread:
            # An unread amount is not collection or a settled replacement.
            # Readable wagers may already have been published by _observe.
            published = {
                e.get("seat")
                for e in self.events[start:]
                if e["type"] == "action"
                and e.get("action") in ("bet", "raise", "call", "contribution")
            }
            self.pending_pot_snapshot = pending
            self.pending_pot_seats = candidates - published
            self.pot_counting = True
        return self.events[start:]

    def _restore_pending_bets(self, snapshot, pending, candidates):
        board = snapshot.get("board", [])
        collected = False
        decreased = False
        for seat, rec in pending.get("seats", {}).items():
            observed = _bet_bounds(rec)
            current = _bet_bounds(snapshot.get("seats", {}).get(seat, {}))
            decreased = decreased or (
                observed is not None
                and current is not None
                and current[1] < observed[0]
            )
            collected = collected or (
                observed is not None and observed[0] > 0 and current == (0, 0)
            )
        if not (
            len(board) in STREETS
            and (len(board) > len(pending["board"]) or decreased)
            and len(board) >= len(pending["board"])
            and board[: len(pending["board"])] == pending["board"]
            and all(
                isinstance(c, str)
                and len(c) == 2
                and c[0] in "23456789TJQKA"
                and c[1] in "hdcs"
                for c in board
            )
            and len(set(board)) == len(board)
        ):
            return False
        self.pending_pot_snapshot = None
        self.pending_pot_seats = set()
        self.price_unconfirmed = True
        # Collection or a refund proves neither the final wager nor a missed call.
        # Preserve unknown contributions and the raw evidence without publishing them twice.
        reason = "bet_decreased"
        if len(board) > len(pending["board"]):
            reason = "street_transition"
        elif collected:
            reason = "bet_collected"
        self.record(
            "observation_restored",
            snapshot["time"],
            reason=reason,
            snapshot=deepcopy(pending),
        )
        for seat in sorted(candidates):
            self._gap(snapshot["time"], "deferred_amount_unconfirmed", seat=seat)
            self.record(
                "action",
                snapshot["time"],
                seat=seat,
                name=pending["seats"][seat].get("name"),
                action="contribution",
                amount=None,
                to=None,
                observed_to=pending["seats"][seat].get("bet"),
                allin=None,
                certainty="unknown",
                source="deferred_bet_observation",
                sizing={"known": False, "reasons": ["deferred_amount_unconfirmed"]},
            )
        return True

    def _observe(self, snapshot, restored):
        deferred = self._counting_up(snapshot)
        identity_changes = self._identity_changes(
            snapshot.get("seats", {}), monetary=not deferred
        )
        for seat, change in identity_changes.items():
            if change["money_reason"]:
                # Identity evidence must revoke anchors even on a deferred frame.
                self.pot_ledger.invalidate(change["money_reason"], seat)
        if deferred:
            self._defer_frame(snapshot, identity_changes)
            return
        # Before any return or gap of this frame (unread board, collection animation, a repeat):
        # participation at a sit-out seat counts on every frame (reviews 2026-11-22).
        self._sit_out_contradicted(snapshot, snapshot["time"])
        s = deepcopy(snapshot)
        financial_known = self.pot_ledger.sizing_anchor_known
        returns_before = len(self.pot_ledger.returns)
        previous_all_in = self.pot_ledger.all_in
        previous_states = dict(self.pot_ledger.all_in_status.states)
        s = self.pot_ledger.observe(s)
        if any(self.pot_ledger.amount_recovery.values()):
            s["amount_recovery"] = deepcopy(self.pot_ledger.amount_recovery)
        refunds = self.pot_ledger.returns[returns_before:]
        now, board = s["time"], s.get("board", [])
        if not self._accept_frame(s, board, identity_changes):
            return

        street = STREETS[len(board)]
        first = self.previous is None
        new_street = street != self.street
        replaced = self._identities(s, identity_changes) if not first else set()
        self.street = street
        if first:
            self._start_hand(snapshot, s, board)
        if new_street:
            self._start_street(s, board, previous_all_in)
        elif not self._blinds_progress(snapshot, s, replaced or refunds):
            self._changes(
                s,
                replaced | {r["seat"] for r in refunds},
                financial_known
                and not self.pot_ledger.permanent
                and not self.pot_ledger.errors
                and not s.get("amount_recovery", {}).get("recoveries")
                and not self.previous.get("amount_recovery", {}).get("recoveries"),
                restored,
            )
        for refund in refunds:
            self.record(
                "uncalled_return",
                now,
                **refund,
                certainty="inferred",
                source="balanced_chip_movements",
            )
        self._record_all_in_changes(now, previous_states)
        self._record_snapshot(snapshot, s, board)

    def _defer_frame(self, snapshot, identity_changes):
        if self.awaiting_blinds:
            out = self.sat_out | sat_out_before_blinds(snapshot)
            if (
                _table_key(snapshot) != self.start_table
                or not self.wait_dealt <= _dealt(snapshot)
                or not blind_wait_frame(snapshot, out)
            ):
                # The dealer, seat order or blind changed on a held-back frame, or a seat lost its
                # cards: positions in hand_start are no longer proven (reviews 2026-11-22).
                self.awaiting_blinds = False
            else:
                self.sat_out = out
                self.wait_dealt |= _dealt(snapshot)
        # Participation shows on a held-back frame too; its amounts stay unaccepted. Checked
        # before this frame records its own gaps (review 2026-11-22).
        self._sit_out_contradicted(snapshot, snapshot["time"])
        # A duplicate can invalidate a profile without changing the occupant of any seat.
        replaced = (
            self._identities(snapshot, identity_changes, changed_only=True)
            if identity_changes or players.duplicate_labels(snapshot.get("seats", {}))
            else set()
        )
        previous_states = dict(self.pot_ledger.all_in_status.states)
        self.pot_ledger.observe_status(snapshot, observe_folds=False)
        self.pot_ledger.defer()
        self._deferred_folds(snapshot, replaced)
        self._record_all_in_changes(
            snapshot["time"], previous_states, source="raw_deferred_frame"
        )

    def _accept_frame(self, s, board, identity_changes):
        """Accept a distinct frame as evidence for the journal's betting line."""
        valid = (
            len(board) in STREETS
            and len(set(board)) == len(board)
            and all(
                len(c) == 2 and c[0] in "23456789TJQKA" and c[1] in "hdcs"
                for c in board
            )
        )
        old_board = self.previous["board"] if self.previous is not None else []
        if not valid or board[: len(old_board)] != old_board:
            self._reject_board(s, board, identity_changes, unread=not valid)
            return False
        self.invalid = None
        signature = json.dumps(
            {k: v for k, v in s.items() if k != "time"}, sort_keys=True
        )
        if signature == self.fingerprint:
            # The same state as the last accepted frame: nothing hid under a cover in between.
            self.covered = False
            return False
        self.fingerprint = signature
        self.frame += 1
        seats = s.setdefault("seats", {})
        for rec in seats.values():
            rec["bet"], rec["stack"] = (
                _amount(rec.get("bet")),
                _amount(rec.get("stack")),
            )
        return True

    def _reject_board(self, s, board, identity_changes, *, unread):
        # Rejected money is unusable, but complete contradictory notes still revoke identity.
        now = s["time"]
        self.pot_ledger.resolved = None
        if unread:
            signature = tuple(board)
            if signature != self.invalid:
                self._gap(now, "unread_board", board=board)
                self.invalid = signature
        else:
            self.invalid = None
        seats = s.get("seats", {})
        for seat, change in identity_changes.items():
            if change["reason"] == "player_changed" and players.label_changed(
                self.labels.get(seat), seats.get(seat, {}).get("label")
            ):
                self._record_identity_change(
                    now, seats, seat, "player_changed", "label_changed"
                )
                self.profile_ids.pop(seat, None)
        duplicates = players.duplicate_labels(seats)
        self.ambiguous_labels.update(duplicates)
        ambiguous_ids = {players.profile_id(label) for label in duplicates}
        for seat, identity in list(self.profile_ids.items()):
            if identity in ambiguous_ids:
                self.profile_ids.pop(seat)
                self.record("identity_unavailable", now, seat=seat)

    def _start_hand(self, raw, s, board):
        seats = s["seats"]
        self.partial = (
            bool(board)
            or not s.get("at_start", False)
            or any(history_events.is_observation_gap(e) for e in self.events)
        )
        self.sat_out = sat_out_before_blinds(raw)
        self.awaiting_blinds = (
            self.partial
            and not any(history_events.is_observation_gap(e) for e in self.events)
            and blind_wait_frame(raw, self.sat_out)
        )
        self.record(
            "hand_start",
            s["time"],
            hole=self.hole,
            bb=s.get("bb"),
            dealer=s.get("dealer"),
            table_size=s.get("table_size"),
            players=seats,
            partial=self.partial,
            **({"awaiting_blinds": True} if self.awaiting_blinds else {}),
        )
        self.start_table = _table_key(raw)
        self.wait_dealt = _dealt(raw)
        self.names = {n: rec.get("name") for n, rec in seats.items() if rec.get("name")}
        self.ambiguous_labels.update(players.duplicate_labels(seats))
        self.labels = {
            n: seats[n]["label"]
            for n in players.unique_labels(seats, self.ambiguous_labels)
        }
        self.profile_ids = players.identities(seats, self.ambiguous_labels)
        self.identity_history = dict(self.profile_ids)

    def _start_street(self, s, board, previous_all_in):
        now, seats = s["time"], s["seats"]
        first = self.previous is None
        self.price_unconfirmed = False
        if not first:
            price = max((v for v in self.bets.values() if v is not None), default=0)
            closing_all_in = previous_all_in & self.pot_ledger.all_in
            missing = [
                n
                for n, rec in self.previous["seats"].items()
                if rec.get("cards") is True
                and n not in self.folded | self.pot_ledger.folded
                and n not in closing_all_in
                and (self.bets.get(n) is None or self.bets[n] < price)
            ]
            if missing:
                self._gap(now, "street_end_unobserved", seats=missing)
        self.record("street", now, board=board)
        if not first and len(board) - len(self.previous["board"]) > (
            3 if len(board) == 3 else 1
        ):
            self._gap(now, "skipped_street")
        self.bets = {n: rec["bet"] for n, rec in seats.items()}
        self.bounds = {n: _bet_bounds(rec) for n, rec in seats.items()}
        self.uncertain = {
            n
            for n, bet in self.bets.items()
            if bet is None or not seats[n].get("bet_exact", True)
        }
        # An already visible action belongs to an unobserved part of the new street.
        for n, rec in seats.items():
            if rec.get("badge") == "fold" and rec.get("cards") is False:
                self.folded.add(n)
        if not first and any((rec["bet"] or 0) > 0 for rec in seats.values()):
            self._gap(now, "street_started_before_capture")

    def _record_snapshot(self, raw, s, board):
        # A usable frame of this hand supersedes skipped covered frames; a rejected one (unread or
        # shortened board, card collection) does not (review 2026-11-22).
        self.covered = False
        self.record(
            "snapshot",
            s["time"],
            board=board,
            pot=s.get("pot"),
            pot_step=s.get("pot_step", 1),
            bb=s.get("bb"),
            at_start=s.get("at_start", False),
            dealer=s.get("dealer"),
            actor=s.get("actor"),
            table_size=s.get("table_size"),
            **({"seat_order": list(s["seat_order"])} if "seat_order" in s else {}),
            seats=s["seats"],
            all_in=sorted(self.pot_ledger.all_in),
            all_in_states=dict(self.pot_ledger.all_in_status.states),
            **({"pot_conflict": True} if s.get("pot_conflict") else {}),
            **(
                {"amount_recovery": deepcopy(self.pot_ledger.amount_recovery)}
                if any(self.pot_ledger.amount_recovery.values())
                else {}
            ),
        )
        self.previous = s
        self.previous_raw = deepcopy(raw)
        self.pot_counting = False
        self.pending_pot_snapshot = None
        self.pending_pot_seats = set()

    def _blinds_progress(self, raw, s, disturbed):
        """Handle a frame while the journal awaits the blinds; False lets _changes classify it.

        A posting-animation frame (blind_wait_frame, no bet going down) changes nothing: the
        baseline stays on the first frame until the proof. The frame
        where forced_bets proves the blinds (bounds, pot, stacks, no badges, others at zero) records
        blinds_posted and completes the start when no observation gap came before. Anything else
        (a voluntary bet, a badge, a pot that contradicts the blinds, an identity change or a
        refund) ends the wait and goes through the ordinary classification and its gaps."""
        if not self.awaiting_blinds:
            return False
        seats = s["seats"]
        out = self.sat_out | sat_out_before_blinds(raw)
        # The button may still move after the first frame (DEALER_SETTLE_SECONDS): positions in
        # hand_start come from its dealer, so a moved dealer, seat order or blind ends the wait.
        settled = (
            not disturbed
            and self.street == "preflop"
            and _table_key(raw) == self.start_table
            # PotLedger rejected an amount on this frame (review 2026-11-22).
            and not (s.get("amount_recovery") or {}).get("conflicts")
            # A confirmed all-in (a blind's last chips) is a wager, not animation (review 2026-11-22).
            and not self.pot_ledger.all_in
            and set(seats) == set(self.bets)
            # A seat that held cards and shows none folded: a sitting-out seat never had them.
            and self.wait_dealt <= _dealt(raw)
            and all(
                seats[n]["bet"] is not None
                and (self.bets[n] is None or seats[n]["bet"] >= self.bets[n])
                for n in seats
            )
        )
        proven = (
            settled
            and not _foreign_actor(raw)
            and forced_bets.proves_blinds(raw, out)
            and reconciled_blinds(s, *forced_bets.blind_seats(raw, out))
        )
        if not proven:
            if (
                settled
                and blind_wait_frame(raw, out)
                and reconciled_within_blinds(s, out)
            ):
                # The baseline stays on the first frame: if the wait ends later, _changes sees
                # the whole delta (a short blind's last chips, an overpayment) and keeps it
                # (review 2026-11-22: a moved baseline lost such wagers).
                self.wait_dealt |= _dealt(raw)
                self.sat_out = out
                return True
            self.awaiting_blinds = False
            return False
        self.awaiting_blinds = False
        small, big = forced_bets.blind_seats(raw, out)
        self.record(
            "blinds_posted",
            s["time"],
            small=small,
            big=big,
            bets={small: seats[small]["bet"], big: seats[big]["bet"]},
            # Seated without cards since before the blinds: outside this deal.
            sitting_out=sorted(set(raw["seats"]) - _dealt(raw)),
            # The dealer read of this frame, proven by the posted blinds.
            button=raw["dealer"],
            dealt=sorted(_dealt(raw)),
            certainty="observed",
            source="forced_bets",
        )
        self._move_baseline(seats)
        if not any(history_events.is_observation_gap(e) for e in self.events):
            self.partial = False
        return True

    def _sit_out_contradicted(self, snapshot, now):
        """A seat proven to sit out shows cards, a badge, chips or the turn indicator: who is in the
        deal is no longer proven, and sitting_out_seats withdraws it (reviews 2026-11-22). Checked
        to the end of this hand's journal: no event proves the deal is over (bet_decreased and new
        streets go on within a hand, ab21088ca96e:51). The next deal's cards under the old hand id
        (08c8cfe48072:120) then withdraw a right exclusion: data is lost, nothing wrong is kept."""
        seats = snapshot.get("seats") or {}
        contradicted = sorted(
            n
            for n in history_events.sitting_out_seats(self.events)
            if n in seats
            and (
                seats[n].get("cards")
                or seats[n].get("badge")
                or (seats[n].get("bet") or 0) > 0
                or snapshot.get("actor") == n
            )
        )
        if contradicted:
            self._gap(now, "sitting_out_contradicted", seats=contradicted)

    def _move_baseline(self, seats):
        for n, rec in seats.items():
            self.bets[n] = rec["bet"]
            self.bounds[n] = _bet_bounds(rec)
            if rec.get("bet_exact", True):
                self.uncertain.discard(n)
            else:
                self.uncertain.add(n)

    def _deferred_folds(self, snapshot, replaced):
        """A fold badge is independent of the deferred monetary fields."""
        if self.previous is None or snapshot.get("board") != self.previous["board"]:
            return
        folds = [
            (seat, rec)
            for seat, rec in snapshot.get("seats", {}).items()
            if (
                seat not in replaced
                and seat not in self.folded
                and seat in self.previous["seats"]
                and rec.get("cards") is False
                and rec.get("badge") == "fold"
            )
        ]
        if folds:
            self._gap(
                snapshot["time"],
                "deferred_action_order_unknown",
                seats=[n for n, _ in folds],
            )
        for seat, rec in folds:
            self.record(
                "action",
                snapshot["time"],
                seat=seat,
                name=rec.get("name"),
                action="fold",
                amount=0,
                to=None,
                allin=False,
                certainty="observed",
                source="fold_badge",
            )
            self.folded.add(seat)
            self.pot_ledger.folded.add(seat)
            self.pot_ledger.all_in_status.begin({"seats": {seat: rec}})

    def _counting_up(self, snapshot):
        """Skip a frame whose bet is still counting up; the settled frame is compared with the one
        before it. Stack evidence skips once per seat; a pot ahead of visible bets skips once
        globally until an accepted frame, so alternating hidden stacks cannot extend the wait."""
        old = self.previous_raw
        if old is None or len(snapshot.get("board") or []) != len(
            old.get("board") or []
        ):
            self.counting = set()
            self.pot_counting = False
            return False
        before = old.get("seats") or {}
        seats = {
            n
            for n, rec in (snapshot.get("seats") or {}).items()
            if n in before and _bet_counting_up(before[n], rec)
        }
        fresh = seats - self.counting
        self.counting = seats
        pot_seats = _pot_ahead(old, snapshot)
        fresh_pot = bool(pot_seats) and not self.pot_counting
        if fresh_pot:
            self.pending_pot_snapshot = deepcopy(snapshot)
            # Deferral withholds every changed monetary field, including readable bets.
            self.pending_pot_seats = {
                n
                for n, rec in snapshot.get("seats", {}).items()
                if n in before
                and _bet_bounds(rec) is not None
                and _bet_bounds(before[n]) is not None
                and _bet_bounds(rec)[0] > _bet_bounds(before[n])[1]
            }
        self.pot_counting = self.pot_counting or fresh_pot
        return bool(fresh) or fresh_pot

    def _identity_changes(self, seats, *, monetary=True):
        """Detect monetary discontinuities independently of profile identification."""
        if self.previous is None:
            return {}
        old = self.previous["seats"]
        excluded = self.ambiguous_labels | players.duplicate_labels(seats)
        current = players.identities(seats, excluded)
        changes = {}
        for seat in old.keys() | seats.keys():
            if seat == "ME":
                continue
            rec = seats.get(seat, {})
            reason = None
            if seat not in old:
                previous_identity = self.identity_history.get(seat)
                reason = (
                    "player_changed"
                    if previous_identity
                    and current.get(seat)
                    and previous_identity != current[seat]
                    else "seat_joined"
                )
            elif seat not in seats:
                reason = "seat_left"
            elif players.label_changed(self.labels.get(seat), rec.get("label")):
                reason = "player_changed"
            elif not (
                current.get(seat)
                and current[seat] == self.identity_history.get(seat)
                and seat not in self.identity_blocked
            ):
                before, after = _name(self.names.get(seat)), _name(rec.get("name"))
                if (
                    monetary
                    and before
                    and after
                    and before != after
                    and _chips_jumped(old[seat], rec)
                ):
                    reason = "player_changed"
            if reason:
                # A new observer has no previous contribution or monetary state.
                idle_join = (
                    reason == "seat_joined"
                    and seat not in self.pot_ledger.bets
                    and rec.get("cards") is False
                    and rec.get("bet") == 0
                )
                if idle_join:
                    money_reason = None
                elif reason == "seat_left" or (
                    reason == "seat_joined" and seat in self.pot_ledger.bets
                ):
                    money_reason = "missing_street_action"
                elif reason == "seat_joined":
                    money_reason = "seat_changed"
                else:
                    money_reason = "player_changed"
                changes[seat] = {"reason": reason, "money_reason": money_reason}
        return changes

    def _record_identity_change(self, now, seats, seat, reason, identity_reason):
        self._gap(
            now,
            reason,
            seat=seat,
            previous_label=self.labels.get(seat),
            label=seats.get(seat, {}).get("label"),
            identity_reason=identity_reason,
        )
        # A newly different note cannot relabel earlier actions in this hand.
        if reason == "player_changed":
            self.identity_blocked.add(seat)
        self.labels.pop(seat, None)

    def _identities(self, s, changes, *, changed_only=False):
        """Labels establish identity; nicknames are retained for display only."""
        now, seats, old = s["time"], s["seats"], self.previous["seats"]
        self.ambiguous_labels.update(players.duplicate_labels(seats))
        current = players.identities(seats, self.ambiguous_labels)
        replaced = set()
        for seat in old.keys() | seats.keys():
            if seat == "ME":
                continue
            if changed_only and seat not in changes:
                continue
            before = self.identity_history.get(seat)
            after = current.get(seat)
            change = changes.get(seat)
            if not change and self.profile_ids.get(seat) and not after:
                # A lost/ambiguous OCR note removes profile evidence, not the card holder.
                self.record("identity_unavailable", now, seat=seat)
            if change:
                self._record_identity_change(
                    now,
                    seats,
                    seat,
                    change["reason"],
                    "label_changed" if before and after else "label_unknown",
                )
                replaced.add(seat)
                self.bets.pop(seat, None)
                self.bounds.pop(seat, None)
                self.uncertain.discard(seat)
            if seat in seats and seats[seat].get("name"):
                self.names[seat] = seats[seat]["name"]
            elif seat not in seats:
                self.names.pop(seat, None)
            if after and seat not in self.identity_blocked:
                self.labels[seat] = seats[seat]["label"]
                self.identity_history[seat] = after
        self.profile_ids = {
            seat: identity
            for seat, identity in current.items()
            if seat not in self.identity_blocked
        }
        return replaced

    def _price_against(self, seat):
        """Rounding interval of the price `seat` faced, or None when any bet is unproven or the seat
        already led the betting (nobody raises their own bet). Read after this frame's unread bets."""
        others = [self.bounds.get(m) for m in self.bets if m != seat]
        own = self.bounds.get(seat)
        if not others or own is None or any(b is None for b in others):
            return None
        low, high = max(b[0] for b in others), max(b[1] for b in others)
        if own[0] > high:
            return None
        return max(low, own[0]), max(high, own[1])

    def _maybe_all_in(self, seat, rec):
        """An all-in that rounding cannot rule out: a badge, a zero stack or an unconfirmed all-in.
        'pending' alone only means the frame is not accepted yet - every positive stack has it."""
        return (
            seat in self.pot_ledger.all_in
            or rec.get("badge") == "allin"
            or rec.get("stack") == 0
            or self.pot_ledger.all_in_status.reasons.get(seat)
            in ("all_in_unconfirmed", "badge_stack_conflict")
        )

    def _sequence(self, changed, s, bb):
        """{seat: action} for several bets in one frame, or {}. The seat to act now shows who acted
        last; the others acted before it around the table. Each bet is read against the price the
        earlier ones left (2026-10-26: 69 voluntary frames, ~128 opponent actions were unknown)."""
        if self.price_unconfirmed:
            return {}
        order = s.get("seat_order") or self.previous.get("seat_order") or []
        actor = s.get("actor")
        seats = [n for n, _, _ in changed]
        if actor not in order or actor in seats or any(n not in order for n in seats):
            return {}
        if any(previous is None for _, _, previous in changed):
            return {}
        others = [self.bounds.get(m) for m in self.bets if m not in seats]
        before = [self.bounds.get(n) for n in seats]
        if any(b is None for b in others + before):
            return {}
        price = (max(b[0] for b in others + before), max(b[1] for b in others + before))
        if self.street == "preflop" and bb and price[1] < bb:
            return {}  # blinds still being posted
        here = order.index(actor)
        records = {n: rec for n, rec, _ in changed}
        result = {}
        for n in sorted(
            seats, key=lambda m: (here - order.index(m)) % len(order), reverse=True
        ):
            own, bet = self.bounds.get(n), _bet_bounds(records[n])
            if bet is None or own[0] > price[1]:
                return {}
            action = _rounded_action(bet, price, bb, self._maybe_all_in(n, records[n]))
            if action is None:
                return {}
            result[n] = action
            price = (max(price[0], bet[0]), max(price[1], bet[1]))
        return result

    def _changes(self, s, replaced, financial_known, restored):
        now, seats, old = s["time"], s["seats"], self.previous["seats"]
        changed = []
        price = max((v for v in self.bets.values() if v is not None), default=0)
        known_price = (
            not self.price_unconfirmed
            and all(v is not None for v in self.bets.values())
            and not self.uncertain
            and all(rec.get("bet_exact", True) for rec in old.values())
        )
        for n, rec in seats.items():
            if n in replaced or n in restored:
                self.bets[n] = rec["bet"]
                self.bounds[n] = _bet_bounds(rec)
                continue
            bet, previous_bet = rec["bet"], self.bets.get(n)
            if bet is None:
                if old[n].get("bet") is not None:
                    self._gap(now, "unread_bet", seat=n)
                self.uncertain.add(n)
                self.bounds[n] = None
            elif previous_bet is not None and bet < previous_bet:
                if old[n].get("bet") != bet:
                    self._gap(
                        now, "bet_decreased", seat=n, previous=previous_bet, to=bet
                    )
                self.uncertain.add(n)
                self.bounds[n] = None
            elif bet > (previous_bet or 0):
                changed.append((n, rec, previous_bet))
            else:
                self.bets[n] = bet
                self.bounds[n] = _bet_bounds(rec)
                self.uncertain.discard(n)
            if not rec.get("bet_exact", True):
                self.uncertain.add(n)
        known_price = known_price and not self.uncertain and not replaced
        sequence = {}
        if len(changed) > 1:
            self._gap(now, "ambiguous_actions", seats=[n for n, _, _ in changed])
            if not replaced:
                sequence = self._sequence(changed, s, s.get("bb"))
        for n, rec, previous_bet in changed:
            bet = rec["bet"]
            allin = n in self.pot_ledger.all_in
            certain = (
                len(changed) == 1
                and known_price
                and previous_bet is not None
                and n not in self.uncertain
            )
            bb = s.get("bb")
            if self.street == "preflop" and bb and price < bb and bet <= bb:
                certain = (
                    False  # blinds may have appeared after our first baseline frame
                )
            action, rounded = "contribution", False
            if certain:
                if bet > price:
                    action = "raise" if price else "bet"
                elif bet == price or allin:
                    action = "call"
            elif (
                len(changed) == 1
                and not self.price_unconfirmed
                and previous_bet is not None
                and not replaced
                and not (self.street == "preflop" and bb and price < bb and bet <= bb)
            ):
                # K/M labels (2026-10-26: 388 of 396 single opponent actions stayed unknown).
                guess = _rounded_action(
                    _bet_bounds(rec),
                    self._price_against(n),
                    bb,
                    self._maybe_all_in(n, rec),
                )
                if guess is not None:
                    action, rounded = guess, True
            if n in sequence:
                action = sequence[n]
            if action == "contribution" and len(changed) == 1:
                self._gap(now, "unknown_action", seat=n, to=bet)
            self.record(
                "action",
                now,
                seat=n,
                name=rec.get("name"),
                action=action,
                amount=bet - previous_bet if previous_bet is not None else None,
                to=bet,
                allin=allin,
                certainty="inferred" if action != "contribution" else "unknown",
                source="bet_delta",
                **({"rounded": True} if rounded else {}),
                **({"sequence": True} if n in sequence else {}),
                sizing=action_sizing.describe(
                    self.previous, s, n, previous_bet, price, certain, financial_known
                ),
            )
            self.bets[n] = bet
            self.bounds[n] = _bet_bounds(rec)
            self.uncertain.discard(n)
        acted = {n for n, _, _ in changed}
        for n, rec in seats.items():
            if n not in old or n in replaced:
                continue
            if (
                rec.get("badge") == "fold"
                and rec.get("cards") is False
                and n not in self.folded
            ):
                self.record(
                    "action",
                    now,
                    seat=n,
                    name=rec.get("name"),
                    action="fold",
                    amount=0,
                    to=rec["bet"],
                    allin=False,
                    certainty="observed",
                    source="fold_badge",
                )
                self.folded.add(n)
            elif (
                old[n].get("cards") is True
                and rec.get("cards") is False
                and n not in self.folded
            ):
                self._gap(now, "cards_disappeared", seat=n, name=rec.get("name"))
            # A tick can mean either Check or Call. Only a new tick at zero price after a known actor
            # leaves the turn identifies a free postflop Check; otherwise keep the raw observation.
            if (
                n not in acted
                and self.street != "preflop"
                and rec.get("badge") == "check_call"
                and old[n].get("badge") != "check_call"
                and rec.get("cards") is True
                and self.previous.get("actor") == n
                and s.get("actor") not in (None, n)
                and not changed
                and price == 0
                and known_price
                and rec["bet"] == 0
            ):
                self.record(
                    "action",
                    now,
                    seat=n,
                    name=rec.get("name"),
                    action="check",
                    amount=0,
                    to=0,
                    allin=False,
                    certainty="observed",
                    source="tick_and_turn",
                )

    def finish(self, reason, time):
        if self.pending_pot_snapshot is not None or self.covered:
            self.partial = True
        return self.record(
            "hand_end",
            time,
            reason=reason,
            finished=reason == "new_hand",
            partial=self.partial or reason != "new_hand",
            **(
                {"deferred_snapshot": deepcopy(self.pending_pot_snapshot)}
                if self.pending_pot_snapshot is not None
                else {}
            ),
        )
