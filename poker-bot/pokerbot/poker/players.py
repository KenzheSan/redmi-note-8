"""Pure opponent statistics: VPIP/PFR from our first preflop decision, the rest from finished journal hands.

Only visible actions are counted, so numbers are approximate.
"""

MIN_HANDS = 20  # don't label anyone before this many observed hands
STATION_VPIP = 0.50  # plays more than half of hands
NIT_VPIP = 0.15  # plays fewer than 15% of hands
PUSHER_RATE = (
    0.10  # preflop All-in in at least 10% of journal hands (agreed with the user)
)
POSTFLOP = ("flop", "turn", "river")


def key(name):
    """Normalise an OCR'd name: names are truncated with '...' and OCR noise varies case/spaces."""
    return (name or "").replace("…", "").replace("...", "").strip().lower()[:10]


def _record(db, name):
    k = key(name)
    if not k:
        return None
    p = db.setdefault(k, {"hands": 0, "vpip": 0, "pfr": 0})
    for field in (
        "seen",
        "pushes",
        "cbet_faced",
        "cbet_folded",
        "post_aggr",
        "post_calls",
    ):
        p.setdefault(field, 0)
    return p


def observe(db, name, vpip, pfr):
    p = _record(db, name)
    if p is None:
        return
    p["hands"] += 1
    p["vpip"] += int(vpip)
    p["pfr"] += int(pfr)


def kind(db, name):
    """'station', 'nit' or None (unknown / regular / too few hands)."""
    p = db.get(key(name))
    if not p or p["hands"] < MIN_HANDS:
        return None
    rate = p["vpip"] / p["hands"]
    if rate > STATION_VPIP:
        return "station"
    if rate < NIT_VPIP:
        return "nit"
    return None


def observe_hand(db, events, names, hero="ME"):
    """Count one finished journal hand: seen, preflop All-in, our flop c-bet faced/folded, postflop
    bets+raises vs calls. Only seats with a read name count; unknown contributions are ignored."""
    names = {seat: name for seat, name in names.items() if seat != hero and key(name)}
    pushed, cbet_at, faced = set(), None, {}
    post_aggr, post_calls = dict.fromkeys(names, 0), dict.fromkeys(names, 0)
    for e in sorted(events, key=lambda e: e.get("seq", 0)):
        street = e.get("street")
        if e.get("type") == "decision" and street == "flop" and cbet_at is None:
            if e.get("action") == "raise" and "c-bet" in (e.get("why") or ""):
                cbet_at = e.get("seq", 0)
            continue
        seat, action = e.get("seat"), e.get("action")
        if e.get("type") != "action" or seat not in names:
            continue
        if street == "preflop" and e.get("allin"):
            pushed.add(seat)
        if street in POSTFLOP and action in ("bet", "raise"):
            post_aggr[seat] += 1
        elif street in POSTFLOP and action == "call":
            post_calls[seat] += 1
        if cbet_at is not None and street == "flop" and seat not in faced:
            if action in ("fold", "call", "raise"):
                faced[seat] = action == "fold"
    for seat, name in names.items():
        p = _record(db, name)
        p["seen"] += 1
        p["pushes"] += seat in pushed
        p["cbet_faced"] += seat in faced
        p["cbet_folded"] += faced.get(seat, False)
        p["post_aggr"] += post_aggr[seat]
        p["post_calls"] += post_calls[seat]


def pusher(db, name):
    """Shoves preflop often: at least MIN_HANDS journal hands and PUSHER_RATE of them All-in."""
    p = db.get(key(name)) or {}
    seen = p.get("seen", 0)
    return seen >= MIN_HANDS and p.get("pushes", 0) / seen >= PUSHER_RATE


def summary(db):
    rows = sorted(db.items(), key=lambda kv: -kv[1]["hands"])
    out = []
    for name, p in rows:
        h, seen = p["hands"], p.get("seen", 0)
        faced, aggr, calls = (
            p.get("cbet_faced", 0),
            p.get("post_aggr", 0),
            p.get("post_calls", 0),
        )
        vpip = (
            f"VPIP={p['vpip'] / h:5.0%}  PFR={p['pfr'] / h:5.0%}"
            if h
            else "VPIP=    -  PFR=    -"
        )
        push = f"push={p.get('pushes', 0) / seen:4.0%}" if seen else "push=   -"
        fold = f"fold_cbet={p.get('cbet_folded', 0)}/{faced}"
        tag = " ".join(
            t for t in (kind(db, name), "pusher" if pusher(db, name) else None) if t
        )
        out.append(
            f"{name:12} hands={h:4}  {vpip}  seen={seen:4}  {push}  {fold}  aggr={aggr}/calls={calls}  {tag}"
        )
    return "\n".join(out)
