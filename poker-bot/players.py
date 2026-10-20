"""Opponent stats (item 4): rough VPIP / PFR per player name, persisted in players.json.

Only actions taken before our first preflop decision are visible, so numbers are approximate.
"""
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
PATH = os.path.join(HERE, "players.json")
MIN_HANDS = 20       # don't label anyone before this many observed hands
STATION_VPIP = 0.50  # plays more than half of hands
NIT_VPIP = 0.15      # plays fewer than 15% of hands


def load():
    try:
        with open(PATH) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def save(db):
    with open(PATH, "w") as f:
        json.dump(db, f, ensure_ascii=False, indent=1)


def key(name):
    """Normalise an OCR'd name: names are truncated with '...' and OCR noise varies case/spaces."""
    return (name or "").replace("…", "").replace("...", "").strip().lower()[:10]


def observe(db, name, vpip, pfr):
    k = key(name)
    if not k:
        return
    p = db.setdefault(k, {"hands": 0, "vpip": 0, "pfr": 0})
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


def summary(db):
    rows = sorted(db.items(), key=lambda kv: -kv[1]["hands"])
    out = []
    for name, p in rows:
        h = p["hands"]
        out.append(f"{name:12} hands={h:4}  VPIP={p['vpip'] / h:5.0%}  PFR={p['pfr'] / h:5.0%}  {kind(db, name) or ''}")
    return "\n".join(out)
