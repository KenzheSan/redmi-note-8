"""Canonical starting-hand notation and range expansion."""

RANKS = "23456789TJQKA"
RV = {r: i + 2 for i, r in enumerate(RANKS)}


def hand_code(c1, c2):
    """('Ah','Kd') -> 'AKo', ('7s','7h') -> '77'."""
    a, b = sorted([c1, c2], key=lambda c: RV[c[0]], reverse=True)
    if a[0] == b[0]:
        return a[0] * 2
    return a[0] + b[0] + ("s" if a[1] == b[1] else "o")


def expand(spec):
    """'AA-77, A8s+, KTs+, ATo+, KQo' -> set of hand codes."""
    out = set()
    for part in [p.strip() for p in spec.split(",") if p.strip()]:
        if "-" in part and part[0] == part[1]:
            hi, lo = RV[part[0]], RV[part[3]]
            if hi < lo:
                raise ValueError(f"pair range must start with the higher pair: {part}")
            out |= {RANKS[v - 2] * 2 for v in range(lo, hi + 1)}
        elif part.endswith("+"):
            base = part[:-1]
            if base[0] == base[1]:
                out |= {RANKS[v - 2] * 2 for v in range(RV[base[0]], 15)}
            else:
                hi, lo, kind = base[0], RV[base[1]], base[2]
                out |= {hi + RANKS[v - 2] + kind for v in range(lo, RV[hi])}
        else:
            out.add(part)
    return out
