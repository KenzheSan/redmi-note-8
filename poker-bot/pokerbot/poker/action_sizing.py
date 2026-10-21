"""Describe bet sizes only when consecutive exact chip movements balance."""

from pokerbot.poker.pots import amount


def describe(before, after, seat, previous_bet, price, certain, financial_known):
    result = {
        "known": False,
        "reasons": [],
        "pot_before": None,
        "previous_to": None,
        "prior_bet": None,
        "bb": None,
        "effective_stack": None,
    }
    old, new = before["seats"], after["seats"]
    if not certain or not financial_known:
        result["reasons"].append("financial_context_unknown")
        return result
    exact = old.keys() == new.keys() and all(
        amount(rec.get(key)) and rec.get(key + "_exact", True)
        for seats in (old, new)
        for rec in seats.values()
        for key in ("bet", "stack")
    )
    exact = exact and all(
        amount(s.get("pot")) and s.get("pot_step", 1) == 1 for s in (before, after)
    )
    if not exact:
        result["reasons"].append("amounts_inexact")
        return result
    delta = new[seat]["bet"] - old[seat]["bet"]
    balanced = (
        delta > 0
        and previous_bet == old[seat]["bet"]
        and price == max(rec["bet"] for rec in old.values())
        and before["pot"] + delta == after["pot"]
        and old[seat]["stack"] - delta == new[seat]["stack"]
        and all(
            old[n]["stack"] == new[n]["stack"] and old[n]["bet"] == new[n]["bet"]
            for n in old
            if n != seat
        )
    )
    if not balanced:
        result["reasons"].append("chip_movements_unbalanced")
    bb = before.get("bb")
    if not amount(bb) or bb == 0 or bb != after.get("bb"):
        result["reasons"].append("bb_unknown")
    opponents = [
        max(0, rec["stack"] + rec["bet"] - previous_bet)
        for n, rec in old.items()
        if n != seat and rec.get("cards") is True
    ]
    if not opponents:
        result["reasons"].append("opponents_unknown")
    if result["reasons"]:
        return result
    result.update(
        known=True,
        pot_before=before["pot"],
        previous_to=price,
        prior_bet=previous_bet,
        bb=bb,
        effective_stack=min(old[seat]["stack"], max(opponents)),
    )
    return result
