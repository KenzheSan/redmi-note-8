"""Contributions, side pots and call costs. Pure chip accounting, no game actions or I/O."""

from copy import deepcopy

from pokerbot.poker import forced_bets, street_closure
from pokerbot.poker.allin import AllInTracker
from pokerbot.poker.amounts import AmountTracker


def amount(value):
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def split_pots(contributions, folded=()):
    """Split exact cumulative contributions. An uncalled top layer is not a contested pot."""
    if any(not amount(v) for v in contributions.values()):
        raise ValueError("contributions must be known nonnegative integer chips")
    result = {"pots": [], "unmatched": {}, "total": sum(contributions.values())}
    previous = 0
    for level in sorted(set(contributions.values()) - {0}):
        contributors = sorted(n for n, v in contributions.items() if v >= level)
        chips = (level - previous) * len(contributors)
        if len(contributors) == 1:
            result["unmatched"][contributors[0]] = chips
        else:
            result["pots"].append(
                {
                    "from": previous,
                    "to": level,
                    "amount": chips,
                    "contributors": contributors,
                    "eligible": [n for n in contributors if n not in folded],
                }
            )
        previous = level
    return result


def call_context(
    contributions, street_bets, stacks, folded, hero, displayed_call, all_in=()
):
    """Project only our call. Per-opponent obligations overlap rather than add together."""
    result = {
        "known": False,
        "required": bool(all_in),
        "reasons": [],
        "obligations": {},
    }
    if hero not in contributions or hero in folded:
        result["reasons"].append("hero_not_active")
        return result
    if any(not amount(v) for v in contributions.values()) or any(
        not amount(street_bets.get(n)) for n in contributions
    ):
        result["reasons"].append("contribution_unknown")
        return result
    if any(street_bets[n] > total for n, total in contributions.items()):
        result["reasons"].append("street_exceeds_total")
        return result
    ours, remaining = street_bets[hero], stacks.get(hero)
    active = [n for n in contributions if n != hero and n not in folded]
    owed = max((max(0, street_bets[n] - ours) for n in active), default=0)
    if owed and not amount(remaining):
        result["reasons"].append("hero_stack_unknown")
        return result
    cost = min(remaining, owed) if owed else 0
    for n in active:
        stack = stacks.get(n)
        result["obligations"][n] = {
            "street_bet": street_bets[n],
            "total_contributed": contributions[n],
            "call_cost": min(remaining, max(0, street_bets[n] - ours)) if owed else 0,
            "max_additional": min(remaining, max(0, street_bets[n] + stack - ours))
            if amount(stack) and amount(remaining)
            else None,
        }
    if not amount(displayed_call) or displayed_call not in (owed, cost):
        result["reasons"].append("call_mismatch")
        return result
    projected = dict(contributions)
    projected[hero] += cost
    layers = split_pots(projected, folded)
    eligible = [p for p in layers["pots"] if hero in p["eligible"]]
    after = sum(p["amount"] for p in eligible)
    result.update(
        known=True,
        call_cost=cost,
        street_call=owed,
        eligible_pot_after_call=after,
        eligible_pot_before_call=after - cost,
        pots=layers["pots"],
        unmatched=layers["unmatched"],
        opponents_by_pot=[[n for n in p["eligible"] if n != hero] for p in eligible],
    )
    return result


LATE_CARD_READ = "late_card_read"
PARTICIPANT_RESET_REASONS = frozenset(
    {"seat_changed", "player_changed", "missing_street_action", LATE_CARD_READ}
)


def still_folded(record):
    """A previously observed fold may outlast its badge."""
    return record.get("cards") is False and record.get("badge") in (None, "fold")


def new_seat_reason(record):
    """Cards identify a participant first seen mid-deal, but cannot recover past contributions."""
    if record.get("cards") is True and record.get("badge") != "fold":
        return LATE_CARD_READ
    if record.get("cards") is False and record.get("bet") == 0:
        return None
    return "seat_changed"


class PotLedger:
    """Track cumulative contributions from snapshots, separately from action names and journal I/O."""

    def __init__(self):
        self.prior, self.bets, self.precise, self.stacks = {}, {}, {}, {}
        self.folded = set()
        self.folds_before_first_snapshot = set()
        self.all_in_status = AllInTracker()
        self.all_in_closures: set[str] = set()
        self.street_all_in_participants: set[str] = set()
        self.board, self.last_good = None, None
        self.last_good_raw = None
        self.permanent, self.errors, self.returns = set(), set(), []
        self.participant_resets = 0
        self.reset_seats: list = []
        self.initialized, self.required = False, False
        self.awaiting_close = False
        self.amounts = AmountTracker()
        self.resolved = None
        self.amount_recovery = {"recoveries": [], "conflicts": []}

    @property
    def all_in(self):
        return self.all_in_status.confirmed

    @property
    def sizing_anchor_known(self):
        """Accepted accounting may support diagnostics; current-frame permission is separate.

        describe() still requires original exact, balanced source snapshots.
        Deferral alone revokes current money, without damaging the accepted anchor.
        """
        return (
            self.initialized
            and not self.permanent
            and not (self.errors - {"money_frame_deferred"})
            and not self.awaiting_close
            and all(self.precise.values())
        )

    def _totals(self, bets=None):
        return {
            n: self.prior.get(n, 0) + b
            for n, b in (self.bets if bets is None else bets).items()
        }

    def _mark(self, reason, seats=None):
        """The only write of a permanent reason, so the reset counter cannot be bypassed."""
        self.permanent.add(reason)
        if reason in PARTICIPANT_RESET_REASONS:
            self.participant_resets += 1
            self.reset_seats.append(None if seats is None else frozenset(seats))

    def invalidate(self, reason, seat=None):
        """An externally confirmed participant change cannot inherit the previous player's money."""
        self._mark(reason, None if seat is None else {seat})
        self.amounts.clear()

    @staticmethod
    def _matches(total, snapshot):
        pot = snapshot.get("pot")
        step = snapshot.get("pot_step", 1)
        if not amount(pot) or not amount(step) or step <= 0 or pot % step:
            return False
        unit = (1000 if step <= 1000 else 1000000) if step > 1 else 0
        minimum = unit if pot >= unit else 0
        return total >= minimum and 2 * total >= 2 * pot - step and total < pot + step

    def _refund(self, s, candidate):
        """A lower bet alone never proves a refund; require exact balancing chip movements."""
        old = self.last_good_raw
        if (
            old is None
            or self.permanent
            or self.awaiting_close
            or s.get("actor") is not None
            or not all(self.precise.values())
            or self.amount_recovery["recoveries"]
        ):
            return False
        if s.get("pot_step", 1) != 1 or old.get("pot_step", 1) != 1:
            return False
        decreased = [n for n in self.bets if candidate[n] < self.bets[n]]
        if len(decreased) != 1 or any(candidate[n] > self.bets[n] for n in self.bets):
            return False
        n = decreased[0]
        delta = self.bets[n] - candidate[n]
        excess = split_pots(self._totals(), self.folded)["unmatched"].get(n)
        before = old["seats"].get(n, {})
        after = s["seats"].get(n, {})
        if (
            delta != excess
            or not amount(before.get("stack"))
            or not amount(after.get("stack"))
            or not before.get("stack_exact", True)
            or not after.get("stack_exact", True)
            or not before.get("bet_exact", True)
            or not after.get("bet_exact", True)
            or after["stack"] - before["stack"] != delta
            or not amount(s.get("pot"))
            or old["pot"] - s["pot"] != delta
        ):
            return False
        self.bets = candidate
        self.returns.append({"seat": n, "amount": delta})
        return True

    def _pending_return(self, s, candidate):
        """Keep the financial baseline when only the stack part of an exact return has arrived."""
        old = self.last_good_raw
        if (
            old is None
            or candidate != self.bets
            or old.get("board", []) != s.get("board", [])
            or old.get("pot_step", 1) != 1
            or s.get("pot_step", 1) != 1
            or old.get("pot") != s.get("pot")
        ):
            return False
        excess = split_pots(self._totals(), self.folded)["unmatched"]
        for n, chips in excess.items():
            before, after = old["seats"].get(n, {}), s["seats"].get(n, {})
            if (
                amount(before.get("stack"))
                and amount(after.get("stack"))
                and before.get("stack_exact", True)
                and after.get("stack_exact", True)
                and after["stack"] - before["stack"] == chips
            ):
                return True
        return False

    def defer(self):
        """Keep accepted accounting, but revoke current-frame monetary permission."""
        self.resolved = None
        self.amount_recovery = {"recoveries": [], "conflicts": []}
        self.errors.add("money_frame_deferred")

    def record_deferred_fold(self, seat, record):
        """Remember an observed fold independently of the seat's first accepted bet."""
        self.folded.add(seat)
        self.all_in_status.begin({"seats": {seat: record}})
        if seat not in self.bets and LATE_CARD_READ in self.permanent:
            self.folds_before_first_snapshot.add(seat)

    def observe(self, snapshot):
        """Publish only accepted recovery values; all-in evidence remains the raw frame."""
        self.resolved = deepcopy(snapshot)
        self.amount_recovery = {"recoveries": [], "conflicts": []}
        self._observe(snapshot)
        return deepcopy(self.resolved)

    def observe_status(self, snapshot, *, observe_folds=True):
        """Read raw status counterevidence without accepting monetary values."""
        status = snapshot
        if not observe_folds:
            status = dict(
                snapshot,
                seats={
                    n: dict(rec, badge=None) if rec.get("badge") == "fold" else rec
                    for n, rec in snapshot.get("seats", {}).items()
                },
            )
        self.all_in_status.begin(status)
        if self.all_in_closures - self.all_in:
            self._mark("all_in_closure_invalidated")
        self.folded.update(
            n for n, state in self.all_in_status.states.items() if state == "folded"
        )
        self.required = (
            self.required
            or self.all_in_status.seen_hint
            or bool(snapshot.get("side_pots"))
        )

    def _observe(self, snapshot):
        s = deepcopy(snapshot)
        board, seats = s.get("board", []), s.get("seats", {})
        self.errors = set()
        self.observe_status(s)
        valid = (
            len(board) in (0, 3, 4, 5)
            and len(set(board)) == len(board)
            and all(
                isinstance(c, str)
                and len(c) == 2
                and c[0] in "23456789TJQKA"
                and c[1] in "hdcs"
                for c in board
            )
        )
        if not valid or (
            self.board is not None and board[: len(self.board)] != self.board
        ):
            self.errors.add("unread_board")
            self.amounts.clear()
            return
        first = self.board is None
        new_street = not first and board != self.board
        close_proof = None
        if first:
            self.prior = {n: 0 for n in seats}
            self.bets = {n: 0 for n in seats}
            self.precise = {n: True for n in seats}
            if board:
                self._mark("late_start")
        elif new_street:
            close_proof = self._close_street(snapshot, board, seats)
        self.board = list(board)
        self._track_seat_changes(seats)
        resolved = self._recover_amounts(s, close_proof)
        if resolved is not None:
            self._reconcile_bets(
                snapshot, resolved, new_street=new_street, close_proof=close_proof
            )

    def _close_street(self, snapshot, board, seats):
        if self.awaiting_close:
            self._mark("missing_street_data")
        price = max(self.bets.values(), default=0)
        old_seats = self.last_good["seats"] if self.last_good else {}
        closing_folds = {
            n
            for n, rec in seats.items()
            if rec.get("badge") == "fold" and rec.get("cards") is False
        }
        short = {
            n
            for n, rec in old_seats.items()
            if n in self.bets
            and n not in self.folded | closing_folds
            and (rec.get("cards") is True or n in self.street_all_in_participants)
            and self.bets[n] < price
        }
        self.all_in_closures.update(short & self.all_in)
        if short - self.all_in:
            self._mark("missing_street_action", short - self.all_in)
        if not self.initialized:
            self._mark("missing_street_data")
        if len(board) - len(self.board) != (3 if not self.board else 1):
            self._mark("skipped_street")
        if not all(self.precise.values()):
            self._mark("imprecise_contribution")
        close_proof = street_closure.prove(self, snapshot)
        self.prior = self._totals()
        self.bets = {n: 0 for n in self.bets}
        self.precise = {n: True for n in self.bets}
        self.last_good = None
        self.last_good_raw = None
        self.street_all_in_participants = set()
        self.awaiting_close = True
        return close_proof

    def _track_seat_changes(self, seats):
        for n in seats.keys() - self.bets.keys():
            self.prior[n], self.bets[n], self.precise[n] = 0, 0, True
            if n in self.folds_before_first_snapshot:
                self.folds_before_first_snapshot.remove(n)
                if still_folded(seats[n]):
                    continue
            reason = new_seat_reason(seats[n])
            if reason:
                self._mark(reason, {n})
        for n in self.bets.keys() - seats.keys():
            if n not in self.folded:
                self.errors.add("seat_missing")
            self.stacks[n] = None

    def _recover_amounts(self, s, close_proof):
        if self.permanent:
            self.amounts.clear()
            return s
        seats = s.get("seats", {})
        blind_recoveries = []
        if not self.initialized:
            s, blind_recoveries = forced_bets.recover(s)
        if close_proof is not None:
            s.update(pot=close_proof["value"], pot_step=1, pot_exact=True)
        prior = (
            self.prior
            if self.initialized
            and not self.awaiting_close
            and all(self.precise.values())
            and self.prior.keys() == seats.keys()
            else None
        )
        s, self.amount_recovery = self.amounts.resolve(s, prior)
        self.amount_recovery["recoveries"].extend(blind_recoveries)
        if close_proof is not None:
            self.amount_recovery["recoveries"].append(close_proof)
        if self.amount_recovery["conflicts"]:
            self.errors.add("amount_conflict")
            return None
        return s

    def _reconcile_bets(self, raw, resolved, *, new_street, close_proof):
        seats = resolved.get("seats", {})
        for n, rec in seats.items():
            if rec.get("badge") == "fold" and rec.get("cards") is False:
                self.folded.add(n)
            stack = rec.get("stack")
            self.stacks[n] = (
                stack if amount(stack) and rec.get("stack_exact", True) else None
            )
        if not seats or any(not amount(rec.get("bet")) for rec in seats.values()):
            self.errors.add("unread_bet")
            return
        observed_bets = {
            n: seats[n]["bet"] if n in seats else self.bets[n] for n in self.bets
        }
        decreased = any(observed_bets[n] < self.bets[n] for n in observed_bets)
        refunded = False
        if decreased and not new_street:
            refunded = self._refund(resolved, observed_bets)
            if not refunded:
                self.errors.add("bet_regressed")
        candidate = (
            observed_bets
            if refunded
            else {n: max(b, observed_bets[n]) for n, b in self.bets.items()}
        )
        if not self._pot_matches_bets(resolved, candidate):
            return
        if self.awaiting_close and (
            raw.get("pot_step", 1) == 1 or close_proof is not None
        ):
            self.awaiting_close = False
        pending_return = False
        if not decreased or refunded:
            pending_return = self._accept_bets(
                raw, resolved, candidate, refunded=refunded
            )
        if any(
            rec.get("cards") is not True
            and n not in self.folded
            and n not in self.all_in
            for n, rec in seats.items()
        ):
            self.errors.add("card_state_unknown")
        if not all(self.precise.values()):
            self.errors.add("imprecise_contribution")
        if not self.errors and not self.permanent and not self.awaiting_close:
            if not pending_return:
                self.amounts.accept(raw)
            self.resolved = deepcopy(resolved)

    def _pot_matches_bets(self, resolved, candidate):
        total = sum(self._totals(candidate).values())
        if (
            not self.initialized
            and resolved.get("pot_step", 1) > 1
            and not resolved.get("at_start")
        ):
            self.errors.add("initial_pot_rounded")
            return False
        if self._matches(total, resolved):
            return True
        if amount(resolved.get("pot")):
            self.errors.add("pot_mismatch")
            if (
                self.initialized
                and not self.permanent
                and all(self.precise.values())
                and all(
                    rec.get("bet_exact", True)
                    for rec in resolved.get("seats", {}).values()
                )
            ):
                self.resolved["pot_conflict"] = True
        else:
            self.errors.add("pot_unread")
        return False

    def _accept_bets(self, raw, resolved, candidate, *, refunded):
        pending_return = not refunded and self._pending_return(resolved, candidate)
        self.bets = candidate
        for n, rec in resolved.get("seats", {}).items():
            if rec["bet"] >= candidate[n]:
                self.precise[n] = rec.get("bet_exact", True)
        self.initialized = True
        self.all_in_status.accept(
            raw, self._totals(), {self.returns[-1]["seat"]} if refunded else ()
        )
        self.street_all_in_participants.update(self.all_in)
        if not pending_return:
            self.last_good = resolved
            self.last_good_raw = deepcopy(raw)
        return pending_return

    def context(self, displayed_call, hero="ME"):
        totals = self._totals()
        r = call_context(
            totals,
            self.bets,
            self.stacks,
            self.folded,
            hero,
            displayed_call,
            self.all_in,
        )
        reasons = self.permanent | self.errors | set(r["reasons"])
        if not self.initialized:
            reasons.add("contributions_unknown")
        if self.awaiting_close:
            reasons.add("round_end_unconfirmed")
        r.update(
            known=not reasons,
            required=self.required,
            reasons=sorted(reasons),
            contributions=totals,
            street_bets=dict(self.bets),
            folded=sorted(self.folded),
            all_in=sorted(self.all_in),
            all_in_states=dict(self.all_in_status.states),
            all_in_reasons=dict(self.all_in_status.reasons),
            returns=list(self.returns),
        )
        return r
