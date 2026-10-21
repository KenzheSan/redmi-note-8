"""Normalize exact chip sizes for diagnostic range penalties without I/O."""

_THREE_BANDS = (("small", 0.75), ("standard", 1.0), ("large", 1.25))
_POT_BANDS = (
    ("small", 0.75),
    ("standard", 1.0),
    ("pot", 1.25),
    ("overbet", 1.5),
)


def _neutral(reason):
    return {
        "known": False,
        "reason": reason,
        "basis": None,
        "ratio": None,
        "band": None,
        "exponent": 1.0,
    }


def _chips(value, positive=False):
    return type(value) is int and value >= (1 if positive else 0)


def _valid_size(event, sizing):
    if not all(_chips(event.get(key), True) for key in ("to", "amount")):
        return False
    if not all(
        _chips(sizing.get(key), True) for key in ("pot_before", "bb", "effective_stack")
    ):
        return False
    if not all(_chips(sizing.get(key)) for key in ("previous_to", "prior_bet")):
        return False
    total, paid = event["to"], event["amount"]
    previous, prior = sizing["previous_to"], sizing["prior_bet"]
    if paid != total - prior or prior > previous or sizing["pot_before"] < previous:
        return False
    if event["action"] == "bet":
        return previous == 0
    if event["action"] == "raise":
        return total > previous
    return total == previous > prior


def _effect(basis, numerator, denominator, limits, bands, factor=1.0):
    try:
        ratio = numerator / denominator
    except OverflowError:
        return _neutral("invalid_size")
    index = len(limits)
    for candidate, (upper, divisor) in enumerate(limits):
        # Compare exact chips before producing the display-only float ratio.
        if numerator * divisor <= denominator * upper:
            index = candidate
            break
    band, exponent = bands[index]
    return {
        "known": True,
        "reason": None,
        "basis": basis,
        "ratio": ratio,
        "band": band,
        "exponent": exponent * factor,
    }


def _preflop(event, sizing, label):
    if label == "open":
        return _effect(
            "open_bb", event["to"], sizing["bb"], ((3, 1), (5, 1)), _THREE_BANDS
        )
    if label not in ("3bet", "4bet", "5bet+"):
        return _neutral("raise_order_unknown")
    if sizing["previous_to"] == 0:
        return _neutral("invalid_size")
    factor = {"3bet": 1.0, "4bet": 1.25, "5bet+": 1.5}[label]
    return _effect(
        "reraise_multiple",
        event["to"],
        sizing["previous_to"],
        ((3, 1), (4, 1)),
        _THREE_BANDS,
        factor,
    )


def describe(event, label):
    """Return a neutral effect unless the recorded size is valid and uncapped."""
    if not isinstance(event, dict):
        return _neutral("size_unknown")
    action = event.get("action")
    if action not in ("bet", "raise", "call"):
        return _neutral("passive_action")
    sizing = event.get("sizing")
    if not isinstance(sizing, dict) or sizing.get("known") is not True:
        return _neutral("size_unknown")
    if event.get("street") not in (
        "preflop",
        "flop",
        "turn",
        "river",
    ) or not _valid_size(event, sizing):
        return _neutral("invalid_size")
    if event.get("allin") is True or event["amount"] >= sizing["effective_stack"]:
        return _neutral("stack_limited")
    pot = sizing["pot_before"]
    if action == "call":
        paid = event["amount"]
        return _effect(
            "call_pot_odds", paid, pot + paid, ((1, 5), (1, 3)), _THREE_BANDS
        )
    if event["street"] == "preflop":
        return _preflop(event, sizing, label)
    if action == "bet":
        basis, numerator, denominator = "bet_pot", event["amount"], pot
    else:
        basis = "raise_pot_after_call"
        numerator = event["to"] - sizing["previous_to"]
        denominator = pot + sizing["previous_to"] - sizing["prior_bet"]
    return _effect(basis, numerator, denominator, ((1, 3), (3, 4), (1, 1)), _POT_BANDS)
