"""Pure opponent statistics: VPIP/PFR from our first preflop decision, the rest from finished journal hands.

Only visible actions are counted, so numbers are approximate.
"""

import unicodedata
from collections import Counter

LABEL_PREFIX = "label:"

MIN_HANDS = 10
PUSHER_MIN_HANDS = 20
STATION_VPIP = 0.50
NIT_VPIP = 0.15
STATION_KNOWN_MIN_HANDS = 15
STATION_KNOWN_VPIP = 0.60
MANIAC_MIN_HANDS = 15
MANIAC_PFR = 0.30
PUSHER_RATE = 0.10
POSTFLOP = ("flop", "turn", "river")
REG_MIN_HANDS = 100
REG_VPIP_MIN = 0.15
REG_VPIP_MAX = 0.32
REG_RAISE_SHARE = 0.5
RARE_MIN_HANDS = 50
PASSIVE_MIN_HANDS = 100
PASSIVE_PFR = 0.03


LOOKALIKES = str.maketrans("abcehkmnoprtxyfil1|ı", "авсенкмпоргтхудііііі")
MATCH_MIN_LEN = 4


def key(name):
    """Normalise an OCR'd name: names are truncated with '...' and OCR noise varies case/spaces."""
    return (name or "").replace("…", "").replace("...", "").strip().lower()[:10]


def skeleton(name):
    """Letters and digits of a name with look-alike letters merged; punctuation, spaces and accent
    marks dropped (29.11: the table's 'Renē' is the profile's 'René')."""
    plain = "".join(
        ch
        for ch in unicodedata.normalize("NFKD", key(name))
        if not unicodedata.combining(ch)
    )
    return "".join(ch for ch in plain.translate(LOOKALIKES) if ch.isalnum())


def label_key(label):
    """A complete visible note without spaces, fuzzy edits or the nickname's ten-letter limit.

    OCR's '/' for a note's '7' reads as '7'."""
    if not isinstance(label, str):
        return ""
    compact = "".join(label.casefold().split()).replace("/", "7")
    if "…" in compact or "..." in compact or not any(ch.isalpha() for ch in compact):
        return ""
    return compact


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


def profile_id(label):
    """Namespaced identity; legacy nickname keys are never promoted to labels."""
    value = label_key(label)
    return LABEL_PREFIX + value if value else ""


def identities(seats, excluded=()):
    """Current unique visible labels only; a missing label stays unknown."""
    return {
        seat: profile_id(label)
        for seat, label in unique_labels(seats, excluded).items()
    }


def history_identities(events, hero="ME", outside=()):
    """Stable unique labels across a hand, independently of response sampling.

    `outside`: seats proven not in the deal; they need no label (review 2026-11-22: an unlabelled
    sitting-out player dropped every response of the hand), but their labels still make a shared
    label ambiguous."""
    starts = [event for event in events if event.get("type") == "hand_start"]
    if len(starts) != 1:
        return None
    seats = starts[0].get("players", {})

    def dealt(found):
        return {seat: i for seat, i in found.items() if seat not in outside}

    known = dealt(identities(seats))
    if any(seat not in (hero, *outside) and seat not in known for seat in seats):
        return None
    if any(
        dealt(identities(event.get("seats", {}))) != known
        for event in events
        if event.get("type") == "snapshot"
    ):
        return None
    return known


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
    if isinstance(name, str) and name.startswith(LABEL_PREFIX):
        return name if profile_id(name[len(LABEL_PREFIX) :]) == name else ""
    k, s = key(name), skeleton(name)
    if len(s) < 2 or s[0].isdigit():
        return ""
    matches = [
        other
        for other in db
        if not other.startswith(LABEL_PREFIX) and same_player(skeleton(other), s)
    ]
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
    for metric in ("vpip", "pfr"):
        p.setdefault(metric + "_hands", p.get("hands", 0))
        p.setdefault(metric + "_unknown", 0)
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
    """Register one opportunity; None remains unknown, with its own counter.

    hands retains known-hand semantics for old consumers. Each metric has its
    own proven denominator and unknown count; legacy hands initialize both.
    """
    p = _record(db, name)
    if p is None:
        return
    p["hands"] += vpip is not None or pfr is not None
    for metric, value in (("vpip", vpip), ("pfr", pfr)):
        if value is None:
            p[metric + "_unknown"] += 1
        else:
            p[metric + "_hands"] += 1
            p[metric] += int(value)


def sample_count(record, metric):
    """Proven observations, with the original common denominator for legacy JSON."""
    return record.get(metric + "_hands", record.get("hands", 0))


def unknown_count(record, metric):
    return record.get(metric + "_unknown", 0)


def _statistics(db, name):
    """The player's counters, summed over the spellings of a label that differ only in the dot of an i.

    OCR reads annia also as annıa and saves two profiles; the saved ones are not changed here."""
    own = resolve(db, name) if name else ""
    dotted = own.replace("ı", "i")
    if not own.startswith(LABEL_PREFIX) or "i" not in dotted:
        return db.get(own)
    records = [db[other] for other in db if other.replace("ı", "i") == dotted]
    if len(records) < 2:
        return records[0] if records else None
    total = dict(hands=sum(record.get("hands", 0) for record in records))
    for metric in ("vpip", "pfr"):
        total[metric] = sum(record.get(metric, 0) for record in records)
        total[metric + "_hands"] = sum(sample_count(r, metric) for r in records)
        total[metric + "_unknown"] = sum(unknown_count(r, metric) for r in records)
    return total


def rate_bounds(record, metric):
    """Conservative rate if every unknown opportunity were negative or positive."""
    known, unknown = sample_count(record, metric), unknown_count(record, metric)
    total = known + unknown
    if not total:
        return None
    positive = record.get(metric, 0)
    return positive / total, (positive + unknown) / total


def aggressive_preflop(db, name):
    """Preflop raises above the maniac share of known VPIP chances, at any hand count: a player may be
    labelled a station (10 hands) before the maniac label (15) can apply (air c-bet, 2026-11-27)."""
    p = _statistics(db, name)
    if not p:
        return False
    chances = sample_count(p, "vpip")
    return bool(chances) and p.get("pfr", 0) / chances > MANIAC_PFR


def passive_preflop(db, name):
    """A long history with almost no preflop raises: a big raise from this player is a real hand
    (agreed 2026-12-22; shown first big raisers up to this rate held JJ+/AK in 21 of 40 hands)."""
    p = _statistics(db, name)
    if not p:
        return False
    known = sample_count(p, "vpip")
    return known >= PASSIVE_MIN_HANDS and p.get("pfr", 0) / known <= PASSIVE_PFR


def rarely_plays(db, name):
    """Few of many known hands played, though unknown ones keep the nit label away (agreed 2026-12-22)."""
    p = _statistics(db, name)
    if not p:
        return False
    known = sample_count(p, "vpip")
    return known >= RARE_MIN_HANDS and p.get("vpip", 0) / known < NIT_VPIP


def _is_regular(record):
    """Enough known hands, few of them played and at least half of those raised (agreed 2026-12-22)."""
    known, played = sample_count(record, "vpip"), record.get("vpip", 0)
    return (
        known >= REG_MIN_HANDS
        and REG_VPIP_MIN <= played / known <= REG_VPIP_MAX
        and record.get("pfr", 0) >= REG_RAISE_SHARE * played
    )


def kind(db, name):
    """'maniac', 'station', 'nit', 'reg' or None (unknown / too few hands), by statistics only.

    The user's in-app notes only identify a player and never name a kind (user, 2026-12-22)."""
    p = _statistics(db, name)
    if not p:
        return None
    chances = sample_count(p, "vpip")
    if chances >= MANIAC_MIN_HANDS and p.get("pfr", 0) / chances > MANIAC_PFR:
        return "maniac"
    if sample_count(p, "vpip") < MIN_HANDS:
        return None
    lower, upper = rate_bounds(p, "vpip")
    known = sample_count(p, "vpip")
    if lower > STATION_VPIP or (
        known >= STATION_KNOWN_MIN_HANDS
        and p.get("vpip", 0) / known > STATION_KNOWN_VPIP
    ):
        return "station"
    if upper < NIT_VPIP:
        return "nit"
    return "reg" if _is_regular(p) else None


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
    """Shoves preflop often: at least 20 journal hands and PUSHER_RATE of them All-in."""
    p = db.get(resolve(db, name)) or {}
    seen = p.get("seen", 0)
    return seen >= PUSHER_MIN_HANDS and p.get("pushes", 0) / seen >= PUSHER_RATE


def postflop_counts(record):
    """Observed action counts, not rates or proof of passive play or bluffing."""
    streets = record.get("observed_actions", {}).get("streets", {})
    return {
        key: sum(streets.get(street, {}).get(key, 0) for street in POSTFLOP)
        for key in ("fold", "check", "call", "bet", "raise", "unknown", "rounded")
    }


def after_check_counts(record):
    """Known first responses to our delivered unbet checks; old profiles have zero."""
    counts = record.get("after_hero_check", {})
    return {key: counts.get(key, 0) for key in ("bet", "check")}


def after_check_summary(record):
    counts = after_check_counts(record)
    return f"после нашего чека ставит {counts['bet']} из {sum(counts.values())}"


def action_summary(record):
    """Keep entry width separate from incomplete, selectively observed postflop actions."""
    counts = postflop_counts(record)
    if not any(counts.values()):
        return "После флопа: наблюдений пока нет; частота блефа неизвестна."
    return (
        "После флопа (видимые действия): "
        f"ставки/рейзы={counts['bet'] + counts['raise']}; коллы={counts['call']}; "
        f"чеки={counts['check']}; фолды={counts['fold']}; "
        f"неразобранные={counts['unknown']}; округлённые={counts['rounded']}; "
        "частота блефа неизвестна."
    )


def bet_response_summary(record):
    """Diagnostic denominators stay independent of entry width and observed aggression."""
    rows = record.get("bet_responses", {}).get("responses", {})
    counts = {
        name: sum(row.get(name, 0) for row in rows.values())
        for name in ("opportunities", "fold", "call", "raise", "unknown")
    }
    total = counts["opportunities"]
    limit = "частота блефа и готовность платить с худшей рукой не доказаны"
    if not total:
        return "Диагностика ответов на ставки: наблюдений пока нет; " + limit + "."
    known = counts["fold"] + counts["call"] + counts["raise"]
    unsized = sum(
        row.get("opportunities", 0)
        for key, row in rows.items()
        if "|unknown_size|" in key
    )
    return (
        "Диагностика ответов на доказанные ставки (видимая выборка): "
        f"фолд={counts['fold']}/{known}; колл={counts['call']}/{known}; "
        f"рейз={counts['raise']}/{known}; известно={known}/{total}; "
        f"неизвестно={counts['unknown']}; без доказанного размера={unsized}/{total}; "
        "частота блефа неизвестна; готовность платить с худшей рукой не доказана."
    )


def summary(db):
    rows = sorted(db.items(), key=lambda kv: -kv[1].get("hands", 0))
    out = []
    for name, p in rows:
        h, seen = p.get("hands", 0), p.get("seen", 0)
        faced, aggr, calls = (
            p.get("cbet_faced", 0),
            p.get("post_aggr", 0),
            p.get("post_calls", 0),
        )
        rates = []
        for metric in ("vpip", "pfr"):
            count, unknown = sample_count(p, metric), unknown_count(p, metric)
            rate = f"{p[metric] / count:5.0%}" if count else "    -"
            rates.append(f"{metric.upper()}={rate} (n={count}, неизвестно={unknown})")
        vpip = "  ".join(rates)
        push = f"push={p.get('pushes', 0) / seen:4.0%}" if seen else "push=   -"
        fold = f"fold_cbet={p.get('cbet_folded', 0)}/{faced}"
        tag = " ".join(
            t for t in (kind(db, name), "pusher" if pusher(db, name) else None) if t
        )
        out.append(
            f"{name:12} hands={h:4}  {vpip}  seen={seen:4}  {push}  {fold}  aggr={aggr}/calls={calls}  {tag}"
        )
        out.append("  " + action_summary(p))
        out.append("  " + bet_response_summary(p))
    return "\n".join(out)
