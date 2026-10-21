"""Pure weighted-range showdown equity with a shared outcome for all pot layers."""

from bisect import bisect_right
from math import isfinite, sqrt
from numbers import Real
from random import Random
from time import monotonic

_CARDS = {
    r + s: i * 4 + j
    for i, r in enumerate("23456789TJQKA")
    for j, s in enumerate("hdcs")
}
_DECK = tuple(range(52))


def _straight(mask):
    runs = mask & (mask >> 1) & (mask >> 2) & (mask >> 3) & (mask >> 4)
    return runs.bit_length() + 5 if runs else (5 if mask & 0x100F == 0x100F else 0)


def _rank(cards):
    """Rank encoded, distinct cards without enumerating five-card subsets."""
    counts = [0] * 15
    suits = [0] * 4
    suit_counts = [0] * 4
    mask = 0
    for card in cards:
        value = card // 4 + 2
        bit = 1 << (value - 2)
        counts[value] += 1
        suits[card % 4] |= bit
        suit_counts[card % 4] += 1
        mask |= bit
    flush = next((s for s, count in zip(suits, suit_counts) if count >= 5), 0)
    if flush:
        high = _straight(flush)
        if high:
            return (8, (high,))
    values = [v for v in range(14, 1, -1) if counts[v]]
    quads = next((v for v in values if counts[v] == 4), 0)
    if quads:
        return (7, (quads, next(v for v in values if v != quads)))
    trips = [v for v in values if counts[v] == 3]
    pairs = [v for v in values if counts[v] >= 2]
    if trips:
        other = next((v for v in pairs if v != trips[0]), 0)
        if other:
            return (6, (trips[0], other))
    if flush:
        return (5, tuple(v for v in values if flush & (1 << (v - 2)))[:5])
    high = _straight(mask)
    if high:
        return (4, (high,))
    if trips:
        return (3, (trips[0],) + tuple(v for v in values if v != trips[0])[:2])
    if len(pairs) >= 2:
        return (2, (pairs[0], pairs[1], next(v for v in values if v not in pairs[:2])))
    if pairs:
        return (1, (pairs[0],) + tuple(v for v in values if v != pairs[0])[:3])
    return (0, tuple(values[:5]))


def _cards(cards, lengths):
    if not isinstance(cards, (list, tuple)) or len(cards) not in lengths:
        raise ValueError("invalid_cards")
    if any(not isinstance(card, str) or card not in _CARDS for card in cards):
        raise ValueError("invalid_cards")
    encoded = tuple(_CARDS[card] for card in cards)
    if len(set(encoded)) != len(encoded):
        raise ValueError("duplicate_cards")
    return encoded


def rank(cards):
    """Return (category, tiebreak tuple), ordered as strategy.best, for 5..7 cards."""
    return _rank(_cards(cards, (5, 6, 7)))


class _Unknown(Exception):
    pass


def _check(deadline):
    if monotonic() >= deadline:
        raise _Unknown("time_budget")


def _number(value):
    return isinstance(value, Real) and not isinstance(value, bool) and isfinite(value)


def _prepare(hole, board, ranges, pots, hero, call_cost, deadline):
    _check(deadline)
    hole = _cards(hole, (2,))
    board = _cards(board, (3, 4, 5))
    seen = hole + board
    if len(set(seen)) != len(seen):
        raise _Unknown("duplicate_cards")
    if not _number(call_cost) or call_cost < 0:
        raise _Unknown("invalid_call_cost")
    if not isinstance(ranges, dict):
        raise _Unknown("invalid_ranges")
    if not isinstance(pots, (list, tuple)):
        raise _Unknown("invalid_pots")
    layers = []
    required = set()
    for pot in pots:
        _check(deadline)
        if not isinstance(pot, dict):
            raise _Unknown("invalid_pots")
        amount, eligible = pot.get("amount"), pot.get("eligible")
        if (
            not isinstance(amount, int)
            or isinstance(amount, bool)
            or amount < 0
            or not isinstance(eligible, (list, tuple))
            or not eligible
            or len(set(eligible)) != len(eligible)
        ):
            raise _Unknown("invalid_pots")
        if hero in eligible:
            layers.append({"amount": amount, "eligible": list(eligible)})
            required.update(seat for seat in eligible if seat != hero)
    if not layers or not sum(p["amount"] for p in layers):
        raise _Unknown("no_eligible_pots")
    for seat in required:
        if seat not in ranges:
            raise _Unknown("missing_range:" + str(seat))
    blocked = sum(1 << card for card in seen)
    prepared = []
    for seat, entries in ranges.items():
        _check(deadline)
        if seat == hero or not isinstance(entries, (list, tuple)):
            raise _Unknown("invalid_range")
        valid = []
        for entry in entries:
            _check(deadline)
            if not isinstance(entry, (list, tuple)) or len(entry) != 2:
                raise _Unknown("invalid_range")
            cards, weight = entry
            combo = tuple(sorted(_cards(cards, (2,))))
            if not _number(weight) or weight < 0:
                raise _Unknown("invalid_weight")
            bits = (1 << combo[0]) | (1 << combo[1])
            if weight > 0 and not bits & blocked:
                valid.append((combo, bits, float(weight)))
        if not valid:
            raise _Unknown("empty_range:" + str(seat))
        # Scaling before merging avoids overflow when finite duplicate weights add.
        scale = max(w for _, _, w in valid)
        merged = {}
        for combo, bits, weight in valid:
            _check(deadline)
            key = (combo, bits)
            merged[key] = merged.get(key, 0.0) + weight / scale
        combos, cumulative, total = [], [], 0.0
        for (combo, bits), weight in sorted(merged.items()):
            _check(deadline)
            total += weight
            combos.append((combo, bits, weight))
            cumulative.append(total)
        prepared.append((seat, combos, cumulative, total))
    if 2 * len(prepared) + len(seen) + 5 - len(board) > 52:
        raise _Unknown("impossible_ranges")
    _check(deadline)
    return hole, board, blocked, prepared, layers


def _possible(ranges, blocked, deadline):
    """Find one disjoint assignment, or exhaust the proof within the budget."""
    ordered = sorted(ranges, key=lambda entry: len(entry[1]))
    union = 0
    for _, combos, _, _ in ordered:
        for _, bits, _ in combos:
            _check(deadline)
            union |= bits
    if bin(union).count("1") < 2 * len(ordered):
        return False

    def visit(index, used):
        _check(deadline)
        if index == len(ordered):
            return True
        for _, bits, _ in ordered[index][1]:
            _check(deadline)
            if not used & bits and visit(index + 1, used | bits):
                return True
        return False

    return visit(0, blocked)


def _outcome(hole, board, hands, layers, hero):
    ranks = {hero: _rank(hole + board)}
    ranks.update((seat, _rank(cards + board)) for seat, cards in hands)
    outcomes = []
    payout = 0.0
    for pot in layers:
        top = max(ranks[seat] for seat in pot["eligible"])
        winners = [seat for seat in pot["eligible"] if ranks[seat] == top]
        won = hero in winners
        share = 1.0 / len(winners) if won else 0.0
        outcomes.append(
            (int(won and len(winners) == 1), int(won and len(winners) > 1), share)
        )
        payout += pot["amount"] * share
    return outcomes, payout


def _finish(result, totals, layers, denominator, stderr, method):
    per_pot = []
    expected = 0.0
    for pot, values in zip(layers, totals):
        win, tie, share = (value / denominator for value in values)
        payout = pot["amount"] * share
        per_pot.append(
            dict(pot, win=win, tie=tie, equity=share, expected_return=payout)
        )
        expected += payout
    result.update(
        known=True,
        reasons=[],
        method=method,
        per_pot=per_pot,
        expected_return=expected,
        equity=expected / result["eligible_pot_after_call"],
        call_ev=expected - result["call_cost"],
        stderr_return=stderr,
    )
    return result


def estimate(
    hole,
    board,
    ranges,
    pots,
    hero="ME",
    call_cost=0,
    seed=0,
    max_samples=4096,
    min_samples=512,
    time_budget=0.35,
):
    """Estimate weighted joint showdowns; unknown results never expose partial EV.

    Monte Carlo independently draws every opponent, rejects the entire tuple on
    collision, and draws one uniform shared runout. Its error is the standard
    error of total payout, including covariance between pot layers.
    """
    started = monotonic()
    result = {
        "known": False,
        "reasons": [],
        "method": "unknown",
        "samples": 0,
        "per_pot": [],
        "expected_return": None,
        "eligible_pot_after_call": None,
        "equity": None,
        "call_cost": call_cost,
        "call_ev": None,
        "stderr_return": None,
    }
    try:
        if not _number(time_budget) or time_budget < 0:
            raise _Unknown("invalid_time_budget")
        deadline = started + time_budget
        if (
            not isinstance(max_samples, int)
            or isinstance(max_samples, bool)
            or not isinstance(min_samples, int)
            or isinstance(min_samples, bool)
            or min_samples <= 0
            or max_samples < min_samples
        ):
            raise _Unknown("invalid_sampling")
        hole, board, blocked, prepared, layers = _prepare(
            hole, board, ranges, pots, hero, call_cost, deadline
        )
        result["eligible_pot_after_call"] = sum(p["amount"] for p in layers)
        result["per_pot"] = [
            dict(p, win=None, tie=None, equity=None, expected_return=None)
            for p in layers
        ]
        if not _possible(prepared, blocked, deadline):
            raise _Unknown("impossible_ranges")
        totals = [[0.0, 0.0, 0.0] for _ in layers]
        if len(board) == 5 and len(prepared) <= 1:
            if prepared:
                seat, combos, _, denominator = prepared[0]
                cases = [(weight, [(seat, cards)]) for cards, _, weight in combos]
            else:
                denominator, cases = 1.0, [(1.0, [])]
            for weight, hands in cases:
                _check(deadline)
                outcomes, _ = _outcome(hole, board, hands, layers, hero)
                _check(deadline)
                for total, values in zip(totals, outcomes):
                    for i in range(3):
                        total[i] += weight * values[i]
                result["samples"] += 1
            _check(deadline)
            return _finish(result, totals, layers, denominator, 0.0, "exact")

        rng = Random(seed)
        count, mean, squared_deviations = 0, 0.0, 0.0
        result["method"] = "monte_carlo"
        try:
            while count < max_samples:
                _check(deadline)
                used, hands, collision = blocked, [], False
                for seat, combos, cumulative, total in prepared:
                    index = bisect_right(cumulative, rng.random() * total)
                    cards, bits, _ = combos[min(index, len(combos) - 1)]
                    if used & bits:
                        collision = True
                    used |= bits
                    hands.append((seat, cards))
                if collision:
                    continue
                remaining = 5 - len(board)
                runout = (
                    tuple(
                        rng.sample([c for c in _DECK if not used & (1 << c)], remaining)
                    )
                    if remaining
                    else ()
                )
                outcomes, payout = _outcome(hole, board + runout, hands, layers, hero)
                _check(deadline)
                count += 1
                result["samples"] = count
                # Accumulate bounded payout fractions so squaring large, valid
                # integer chip amounts cannot overflow the sample variance.
                fraction = payout / result["eligible_pot_after_call"]
                delta = fraction - mean
                mean += delta / count
                squared_deviations += delta * (fraction - mean)
                for total, values in zip(totals, outcomes):
                    for i in range(3):
                        total[i] += values[i]
        except _Unknown:
            if count < min_samples:
                raise
        if count < min_samples:
            raise _Unknown("insufficient_samples")
        stderr = (
            (
                sqrt(max(0.0, squared_deviations / (count - 1) / count))
                * result["eligible_pot_after_call"]
            )
            if count > 1
            else 0.0
        )
        return _finish(result, totals, layers, count, stderr, "monte_carlo")
    except (_Unknown, ValueError, TypeError, OverflowError) as error:
        result["reasons"] = [str(error) or "invalid_data"]
        return result
