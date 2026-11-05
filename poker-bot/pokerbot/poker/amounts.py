"""Conservative chip reconciliation from accepted same-street observations."""

from copy import deepcopy

from pokerbot.poker import players


def _amount(value):
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def bounds(value, step):
    """Inclusive union of nearest-rounding and truncation display intervals."""
    if not _amount(value) or not _amount(step) or not step or value % step:
        return None
    if step == 1:
        return value, value
    return max(0, (2 * value - step + 1) // 2), value + step - 1


def _exact(record, field):
    step = record.get(field + "_step", 1)
    return (
        _amount(record.get(field))
        and record.get(field + "_exact", True) is True
        and _amount(step)
        and step == 1
    )


def _rounded(record, field):
    step = record.get(field + "_step", 1)
    # The existing pot contract records precision only in pot_step.
    inexact = field == "pot" or record.get(field + "_exact") is False
    return (
        inexact
        and _amount(step)
        and step > 1
        and bounds(record.get(field), step) is not None
    )


def _scope(snapshot):
    board, seats = snapshot.get("board", []), snapshot.get("seats", {})
    if (
        not isinstance(board, (list, tuple))
        or len(board) not in (0, 3, 4, 5)
        or not isinstance(seats, dict)
        or not seats
        or any(not isinstance(record, dict) for record in seats.values())
        or any(
            not isinstance(card, str)
            or len(card) != 2
            or card[0] not in "23456789TJQKA"
            or card[1] not in "hdcs"
            for card in board
        )
        or len(set(board)) != len(board)
    ):
        return None
    return tuple(board), {
        seat: {"name": deepcopy(record.get("name")), "label": record.get("label")}
        for seat, record in seats.items()
    }


def _prior_total(prior, seats):
    if (
        not isinstance(prior, dict)
        or prior.keys() != seats.keys()
        or any(not _amount(value) for value in prior.values())
    ):
        return None
    return sum(prior.values())


class AmountTracker:
    """Keep one scope and at most one accepted stack+bet invariant per seat."""

    def __init__(self):
        self.clear()

    def clear(self):
        self._identity = None
        self._totals = {}
        self._labels = {}
        self._ambiguous_labels = set()

    def _same_scope(self, snapshot):
        identity = _scope(snapshot)
        if identity is None:
            self.clear()
            return False
        scope_matches = (
            self._identity is not None
            and identity[0] == self._identity[0]
            and identity[1].keys() == self._identity[1].keys()
        )
        if not scope_matches:
            self._labels = {}
            self._ambiguous_labels = set()
        self._ambiguous_labels.update(players.duplicate_labels(identity[1]))
        labels = players.unique_labels(identity[1], self._ambiguous_labels)
        same = scope_matches
        if scope_matches:
            before, after = self._identity[1], identity[1]
            prior_labels = players.unique_labels(self._labels, self._ambiguous_labels)
            same = all(
                not players.label_changed(
                    self._labels.get(n, {}).get("label"), after[n]["label"]
                )
                and (
                    prior_labels[n] == labels[n]
                    if n in prior_labels and n in labels
                    else (n == "ME" or bool(before[n]["name"]))
                    and before[n]["name"] == after[n]["name"]
                )
                for n in before
            )
        if not same:
            self._totals = {}
            self._labels = {}
        for n in labels:
            self._labels[n] = {"label": identity[1][n]["label"]}
        self._identity = identity
        return same

    def accept(self, snapshot):
        """Establish raw exact invariants only after the financial owner accepts them."""
        self._same_scope(snapshot)
        if self._identity is None:
            return
        for seat, record in snapshot["seats"].items():
            if _exact(record, "bet") and _exact(record, "stack"):
                # Even a financially accepted exact frame can show stack and bet
                # at different animation stages. Same-street physical totals stay fixed.
                self._totals.setdefault(seat, record["bet"] + record["stack"])

    def resolve(self, snapshot, prior=None):
        """Return a copy with uniquely proven rounded fields, or no changes on conflict."""
        result = deepcopy(snapshot)
        report = {"recoveries": [], "conflicts": []}
        if not self._same_scope(snapshot):
            return result, report
        seats = result["seats"]
        past = _prior_total(prior, seats)

        def recover(seat, field, value, reason):
            raw = snapshot if seat is None else snapshot["seats"][seat]
            target = result if seat is None else seats[seat]
            interval = bounds(raw.get(field), raw.get(field + "_step", 1))
            if (
                not _amount(value)
                or interval is None
                or not interval[0] <= value <= interval[1]
            ):
                report["conflicts"].append(f"{seat or 'pot'}:{field}:display_mismatch")
                return
            target[field] = value
            target[field + "_exact"] = True
            target[field + "_step"] = 1
            report["recoveries"].append(
                {
                    "seat": seat,
                    "field": field,
                    "before": raw[field],
                    "value": value,
                    "step": raw[field + "_step"],
                    "reason": reason,
                }
            )

        def recover_pairs():
            for seat, record in seats.items():
                total = self._totals.get(seat)
                if total is None:
                    continue
                if _exact(record, "stack") and _rounded(record, "bet"):
                    recover(
                        seat, "bet", total - record["stack"], "accepted_stack_bet_total"
                    )
                if _exact(record, "bet") and _rounded(record, "stack"):
                    recover(
                        seat, "stack", total - record["bet"], "accepted_stack_bet_total"
                    )

        recover_pairs()
        unknown = [seat for seat, record in seats.items() if not _exact(record, "bet")]
        if past is not None and _exact(snapshot, "pot") and len(unknown) == 1:
            seat = unknown[0]
            if _rounded(seats[seat], "bet"):
                residual = (
                    snapshot["pot"]
                    - past
                    - sum(
                        record["bet"]
                        for other, record in seats.items()
                        if other != seat
                    )
                )
                recover(seat, "bet", residual, "exact_pot_residual")
                recover_pairs()
        if past is not None and all(_exact(record, "bet") for record in seats.values()):
            if _rounded(result, "pot"):
                recover(
                    None,
                    "pot",
                    past + sum(record["bet"] for record in seats.values()),
                    "exact_contribution_sum",
                )
        if report["recoveries"]:
            self._validate(result, snapshot, past, report)
        if report["conflicts"]:
            report["recoveries"] = []
            return deepcopy(snapshot), report
        return result, report

    def _validate(self, result, raw, past, report):
        recovered_seat_amount = any(
            item["field"] in ("bet", "stack") for item in report["recoveries"]
        )
        # Seat recovery requires a synchronized frame; an exact contribution sum
        # already proves a pot-only recovery without relying on stack invariants.
        for seat, record in result["seats"].items():
            if (
                recovered_seat_amount
                and seat in self._totals
                and _exact(record, "bet")
                and _exact(record, "stack")
                and record["bet"] + record["stack"] != self._totals[seat]
            ):
                report["conflicts"].append(f"{seat}:stack_bet_total_mismatch")
        if past is None or raw.get("pot") is None:
            return
        pot_bounds = bounds(raw.get("pot"), raw.get("pot_step", 1))
        if pot_bounds is None:
            report["conflicts"].append("pot:invalid_display")
            return
        minimum, maximum = past, past
        for record in result["seats"].values():
            if _exact(record, "bet"):
                interval = (record["bet"], record["bet"])
            elif _rounded(record, "bet"):
                interval = bounds(record["bet"], record["bet_step"])
            else:
                maximum = None
                continue
            minimum += max(0, interval[0])
            if maximum is not None:
                maximum += interval[1]
        if minimum > pot_bounds[1] or maximum is not None and maximum < pot_bounds[0]:
            report["conflicts"].append("pot:contribution_sum_mismatch")
