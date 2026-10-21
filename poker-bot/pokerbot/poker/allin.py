"""Per-seat all-in evidence. Unknown status does not imply unknown contributions."""


def _amount(value):
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


class AllInTracker:
    """Confirm a badge without counterevidence, or exact spending followed by zero."""

    def __init__(self):
        self.states, self.reasons, self.anchors = {}, {}, {}
        self.suppressed_badges = set()
        self.positive_seen = set()
        self.seen_hint = False

    @property
    def confirmed(self):
        return {n for n, state in self.states.items() if state == "all_in"}

    def _set(self, seat, state, reason):
        self.states[seat], self.reasons[seat] = state, reason

    def begin(self, snapshot):
        """Raw hints may revoke confirmation, but cannot create it on an unaccepted frame."""
        for n, rec in snapshot.get("seats", {}).items():
            if rec.get("badge") == "fold" and rec.get("cards") is False:
                self._set(n, "folded", "fold_badge")
            if self.states.get(n) == "folded":
                continue
            stack = rec.get("stack")
            badge = rec.get("badge") == "allin" and n not in self.suppressed_badges
            zero = (
                stack == 0 and not isinstance(stack, bool) and rec.get("cards") is True
            )
            self.seen_hint = self.seen_hint or badge or zero
            if _amount(stack) and stack > 0:
                self.positive_seen.add(n)
                if self.states.get(n) == "all_in":
                    # A counterobservation starts a new episode, even if its money frame is rejected.
                    self.anchors.pop(n, None)
                if self.states.get(n) != "active" or badge:
                    self._set(n, "pending", "positive_stack_unconfirmed")
            elif (badge or zero) and self.states.get(n) != "all_in":
                self._set(n, "pending", "all_in_unconfirmed")
            elif n not in self.states:
                self._set(n, "pending", "unread_stack")

    def accept(self, snapshot, contributions, refunded=()):
        """Use only accepted chip observations; a repeated zero supplies no new proof."""
        refunded = set(refunded)
        for n, rec in snapshot.get("seats", {}).items():
            if self.states.get(n) == "folded":
                continue
            stack, total = rec.get("stack"), contributions.get(n)
            precise = _amount(total) and rec.get("bet_exact", True)
            positive = _amount(stack) and stack > 0
            zero = _amount(stack) and stack == 0 and rec.get("stack_exact", True)
            anchor = self.anchors.get(n)
            spent = bool(precise and anchor and total - anchor[0] == anchor[1])
            badge = rec.get("badge") == "allin" and n not in self.suppressed_badges
            if n in refunded:
                self.suppressed_badges.add(n)
                self._set(n, "active", "uncalled_return")
            elif positive:
                self._set(
                    n,
                    "pending" if badge else "active",
                    "badge_stack_conflict" if badge else "positive_stack",
                )
            elif zero and spent:
                self._set(n, "all_in", "stack_exhausted")
            elif (
                precise
                and badge
                and (spent or (anchor is None and n not in self.positive_seen))
            ):
                self._set(n, "all_in", "all_in_badge")
            elif self.states.get(n) != "all_in" and (zero or badge):
                self._set(
                    n, "pending", "zero_unconfirmed" if zero else "badge_unconfirmed"
                )
            if (
                positive
                and precise
                and rec.get("stack_exact", True)
                and (not spent or n in refunded)
            ):
                self.anchors[n] = total, stack
            if n not in refunded and rec.get("badge") != "allin":
                self.suppressed_badges.discard(n)
