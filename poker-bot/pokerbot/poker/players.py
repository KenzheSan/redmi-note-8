"""Pure opponent statistics: VPIP/PFR from our first preflop decision, the rest from finished journal hands.

Only visible actions are counted, so numbers are approximate.
"""

from collections import Counter

MIN_HANDS = 20  # don't label anyone before this many observed hands
STATION_VPIP = 0.50  # plays more than half of hands
NIT_VPIP = 0.15  # plays fewer than 15% of hands
PUSHER_RATE = (
    0.10  # preflop All-in in at least 10% of journal hands (agreed with the user)
)
POSTFLOP = ("flop", "turn", "river")


# OCR mixes Latin look-alikes into Cyrillic names ("Ton oд" for "Топ од"); compare both scripts as one.
LOOKALIKES = str.maketrans("abcehkmnoprtxyfil1|", "авсенкмпоргтхудіііі")
MATCH_MIN_LEN = 4  # shorter skeletons must match exactly


def key(name):
    """Normalise an OCR'd name: names are truncated with '...' and OCR noise varies case/spaces."""
    return (name or "").replace("…", "").replace("...", "").strip().lower()[:10]


def skeleton(name):
    """Letters and digits of a name with look-alike letters merged; punctuation and spaces dropped."""
    return "".join(ch for ch in key(name).translate(LOOKALIKES) if ch.isalnum())


def label_key(label):
    """A complete visible note, without fuzzy edits or the nickname's ten-letter limit."""
    if (
        not isinstance(label, str)
        or "…" in label
        or "..." in label
        or not any(ch.isalpha() for ch in label)
    ):
        return ""
    value = "".join(ch for ch in label.casefold().translate(LOOKALIKES) if ch.isalnum())
    return value if len(value) >= 2 and not value.isdecimal() else ""


def duplicate_labels(seats):
    """A shared note remains ambiguous if one of its copies is hidden later."""
    counts = Counter(
        label_key(rec.get("label")) for n, rec in seats.items() if n != "ME"
    )
    return {label for label, count in counts.items() if label and count > 1}


def label_changed(previous, current):
    """A different complete note contradicts a known note even when the new note is shared."""
    before, after = label_key(previous), label_key(current)
    return bool(before and after and before != after)


def unique_labels(seats, excluded=()):
    """Only notes that distinguish one opponent in this observation."""
    labels = {n: label_key(rec.get("label")) for n, rec in seats.items() if n != "ME"}
    counts = Counter(labels.values())
    return {
        n: label
        for n, label in labels.items()
        if label and counts[label] == 1 and label not in excluded
    }


def _one_edit(a, b):
    if len(a) == len(b):
        return sum(x != y for x, y in zip(a, b)) <= 1
    short, long_ = sorted((a, b), key=len)
    return len(long_) - len(short) == 1 and any(
        long_[:i] + long_[i + 1 :] == short for i in range(len(long_))
    )


def same_player(a, b):
    """One misread letter, or up to two stray/cut letters at the edges ("оп од" in "Топ ода")."""
    if min(len(a), len(b)) < MATCH_MIN_LEN:
        return a == b
    short, long_ = sorted((a, b), key=len)
    return _one_edit(a, b) or (short in long_ and len(long_) - len(short) <= 2)


def resolve(db, name):
    """Existing db key for an OCR variant of this name (the most observed one), else a new key.
    Empty for unreadable names and misread amounts such as '25K)'."""
    k, s = key(name), skeleton(name)
    if len(s) < 2 or s[0].isdigit():
        return ""
    # An exact key does not win by itself: older players.json files already hold split OCR variants.
    matches = [other for other in db if same_player(skeleton(other), s)]
    if not matches:
        return k
    return max(
        matches,
        key=lambda other: (db[other].get("hands", 0) + db[other].get("seen", 0), other),
    )


def _record(db, name):
    k = resolve(db, name)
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
    p = db.get(resolve(db, name))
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
    names = {
        seat: name for seat, name in names.items() if seat != hero and resolve(db, name)
    }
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
    p = db.get(resolve(db, name)) or {}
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
