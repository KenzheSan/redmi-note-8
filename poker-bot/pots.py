"""Contributions, side pots and call costs. Pure chip accounting, no game actions or I/O."""
from copy import deepcopy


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
            result["pots"].append({"from": previous, "to": level, "amount": chips,
                                   "contributors": contributors, "eligible": [n for n in contributors if n not in folded]})
        previous = level
    return result


def call_context(contributions, street_bets, stacks, folded, hero, displayed_call, all_in=()):
    """Project only our call. Per-opponent obligations overlap rather than add together."""
    result = {"known": False, "required": bool(all_in), "reasons": [], "obligations": {}}
    if hero not in contributions or hero in folded:
        result["reasons"].append("hero_not_active")
        return result
    if any(not amount(v) for v in contributions.values()) or any(not amount(street_bets.get(n)) for n in contributions):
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
            "street_bet": street_bets[n], "total_contributed": contributions[n],
            "call_cost": min(remaining, max(0, street_bets[n] - ours)) if owed else 0,
            "max_additional": min(remaining, max(0, street_bets[n] + stack - ours)) if amount(stack) and amount(remaining) else None}
    if not amount(displayed_call) or displayed_call not in (owed, cost):
        result["reasons"].append("call_mismatch")
        return result
    projected = dict(contributions)
    projected[hero] += cost
    layers = split_pots(projected, folded)
    eligible = [p for p in layers["pots"] if hero in p["eligible"]]
    after = sum(p["amount"] for p in eligible)
    result.update(known=True, call_cost=cost, street_call=owed, eligible_pot_after_call=after,
                  eligible_pot_before_call=after - cost, pots=layers["pots"], unmatched=layers["unmatched"],
                  opponents_by_pot=[[n for n in p["eligible"] if n != hero] for p in eligible])
    return result


class PotLedger:
    """Track cumulative contributions from snapshots, separately from action names and journal I/O."""

    def __init__(self):
        self.prior, self.bets, self.precise, self.stacks = {}, {}, {}, {}
        self.folded, self.all_in = set(), set()
        self.all_in_conflicts = set()
        self.board, self.last_good = None, None
        self.permanent, self.errors, self.returns = set(), set(), []
        self.initialized, self.required = False, False
        self.awaiting_close = False

    def _totals(self, bets=None):
        return {n: self.prior.get(n, 0) + b for n, b in (self.bets if bets is None else bets).items()}

    def invalidate(self, reason):
        """An externally confirmed participant change cannot inherit the previous player's money."""
        self.permanent.add(reason)

    @staticmethod
    def _matches(total, snapshot):
        pot = snapshot.get("pot")
        step = snapshot.get("pot_step", 1)
        if not amount(pot) or not amount(step) or step <= 0 or pot % step:
            return False
        unit = (1000 if step <= 1000 else 1000000) if step > 1 else 0
        minimum = unit if pot >= unit else 0
        # Cover nearest rounding and truncation, but not a full step below the shown amount.
        # In particular 200 chips cannot be displayed as 1K.
        return total >= minimum and 2 * total >= 2 * pot - step and total < pot + step

    def _refund(self, s, candidate):
        """A lower bet alone never proves a refund; require exact balancing chip movements."""
        old = self.last_good
        if old is None or self.permanent or self.awaiting_close or s.get("actor") is not None or not all(self.precise.values()):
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
        if (delta != excess or not amount(before.get("stack")) or not amount(after.get("stack"))
                or not before.get("stack_exact", True) or not after.get("stack_exact", True)
                or after["stack"] - before["stack"] != delta
                or not amount(s.get("pot")) or old["pot"] - s["pot"] != delta):
            return False
        self.bets = candidate
        self.returns.append({"seat": n, "amount": delta})
        if after["stack"] > 0:
            self.all_in.discard(n)
        return True

    def observe(self, snapshot):
        s = deepcopy(snapshot)
        board, seats = s.get("board", []), s.get("seats", {})
        self.errors = set()
        previous_conflicts = set(self.all_in_conflicts)
        # Detect the need for side-pot safety even if the frame's amounts cannot be trusted.
        for n, rec in seats.items():
            if rec.get("badge") == "allin" or (rec.get("stack") == 0 and rec.get("cards") is True):
                self.all_in.add(n)
            if n in self.all_in and amount(rec.get("stack")) and rec["stack"] > 0:
                self.all_in.discard(n)
                self.all_in_conflicts.add(n)
        self.required = self.required or bool(self.all_in) or bool(self.all_in_conflicts) or bool(s.get("side_pots"))
        valid = (len(board) in (0, 3, 4, 5) and len(set(board)) == len(board)
                 and all(isinstance(c, str) and len(c) == 2 and c[0] in "23456789TJQKA" and c[1] in "hdcs" for c in board))
        if not valid or (self.board is not None and board[:len(self.board)] != self.board):
            self.errors.add("unread_board")
            return
        first = self.board is None
        new_street = not first and board != self.board
        if first:
            self.prior = {n: 0 for n in seats}
            self.bets = {n: 0 for n in seats}
            self.precise = {n: True for n in seats}
            if board:
                self.permanent.add("late_start")
        elif new_street:
            if self.awaiting_close:
                self.permanent.add("missing_street_data")
            price = max(self.bets.values(), default=0)
            old_seats = self.last_good["seats"] if self.last_good else {}
            closing_folds = {n for n, rec in seats.items() if rec.get("badge") == "fold" and rec.get("cards") is False}
            if any(n not in self.folded | closing_folds and n not in self.all_in and rec.get("cards") is True
                   and self.bets[n] < price for n, rec in old_seats.items() if n in self.bets):
                self.permanent.add("missing_street_action")
            if not self.initialized:
                self.permanent.add("missing_street_data")
            if len(board) - len(self.board) != (3 if not self.board else 1):
                self.permanent.add("skipped_street")
            if not all(self.precise.values()):
                self.permanent.add("imprecise_contribution")
            self.prior = self._totals()
            self.bets = {n: 0 for n in self.bets}
            self.precise = {n: True for n in self.bets}
            self.last_good = None
            self.awaiting_close = True
        self.board = list(board)
        for n in seats.keys() - self.bets.keys():
            self.permanent.add("seat_changed")
            self.prior[n], self.bets[n], self.precise[n] = 0, 0, True
        for n in self.bets.keys() - seats.keys():
            if n not in self.folded:
                self.errors.add("seat_missing")
            self.stacks[n] = None
        for n, rec in seats.items():
            if rec.get("badge") == "fold" and rec.get("cards") is False:
                self.folded.add(n)
            if rec.get("cards") is not True and n not in self.folded and n not in self.all_in:
                self.errors.add("card_state_unknown")
            stack = rec.get("stack")
            self.stacks[n] = stack if amount(stack) and rec.get("stack_exact", True) else None
        if not seats or any(not amount(rec.get("bet")) for rec in seats.values()):
            self.errors.add("unread_bet")
            return
        raw = {n: seats[n]["bet"] if n in seats else self.bets[n] for n in self.bets}
        decreased = any(raw[n] < self.bets[n] for n in raw)
        refunded = False
        if decreased and not new_street:
            refunded = self._refund(s, raw)
            if refunded:
                returned = self.returns[-1]
                # The entire positive remainder must come from this return, not an older nonzero stack.
                if returned["seat"] not in previous_conflicts and seats[returned["seat"]]["stack"] == returned["amount"]:
                    self.all_in_conflicts.discard(returned["seat"])
            if not refunded:
                self.errors.add("bet_regressed")
        candidate = raw if refunded else {n: max(b, raw[n]) for n, b in self.bets.items()}
        total = sum(self._totals(candidate).values())
        if not self.initialized and s.get("pot_step", 1) > 1 and not s.get("at_start"):
            self.errors.add("initial_pot_rounded")
            return
        if not self._matches(total, s):
            self.errors.add("pot_mismatch" if amount(s.get("pot")) else "pot_unread")
            return
        if self.awaiting_close and s.get("pot_step", 1) == 1:
            self.awaiting_close = False
        if not decreased or refunded:
            self.bets = candidate
            for n, rec in seats.items():
                if rec["bet"] >= candidate[n]:
                    self.precise[n] = rec.get("bet_exact", True)
            self.initialized = True
            self.last_good = s
        if not all(self.precise.values()):
            self.errors.add("imprecise_contribution")

    def context(self, displayed_call, hero="ME"):
        totals = self._totals()
        r = call_context(totals, self.bets, self.stacks, self.folded, hero, displayed_call, self.all_in)
        reasons = self.permanent | self.errors | set(r["reasons"])
        if self.all_in_conflicts:
            reasons.add("all_in_stack_conflict")
        if not self.initialized:
            reasons.add("contributions_unknown")
        if self.awaiting_close:
            reasons.add("round_end_unconfirmed")
        r.update(known=not reasons, required=self.required, reasons=sorted(reasons),
                 contributions=totals, street_bets=dict(self.bets), folded=sorted(self.folded),
                 all_in=sorted(self.all_in), returns=list(self.returns))
        return r
