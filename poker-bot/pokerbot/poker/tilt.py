"""Recent big preflop raises of each opponent: a player on tilt (agreed 2026-12-29).

The statistics of a whole history hide this evening's tilt, so one session keeps the last TILT_HANDS
hands of every confirmed label; the state wears off by itself and is never saved."""

from collections import Counter

from pokerbot.poker import history_events, limits, players

TILT_HANDS = 15

TILT_RAISES = 2

TILT_RAISE_BB = 15

RAISE_STEP = 1.5

SAME_BET_TOLERANCE = 1.01


def big_raisers(events):
    """Opponents' seats that raised preflop to at least TILT_RAISE_BB, RAISE_STEP times every bet before.

    A smaller step may be a rounded call. Equal contributions of one frame do not show who raised. A bet
    first read already standing has no action of its own (859f169a35eb:19, 03cb4a2c16cb:13): the
    snapshots raise the price too, and a call is never a raise."""
    bb = next((e.get("bb") for e in events if e.get("type") == "hand_start"), None)
    if not limits.valid_amount(bb, positive=True):
        return set()
    ordered = [
        e for e in history_events.ordered_wagers(events) if e.get("street") == "preflop"
    ]
    wagers = [
        e
        for e in ordered
        if e.get("type") == "action" and limits.valid_amount(e.get("to"), positive=True)
    ]
    found, top = set(), 0
    for event in ordered:
        if event.get("type") == "snapshot":
            top = max(top, _standing_bet(event))
            continue
        if event.get("type") != "action" or not limits.valid_amount(
            event.get("to"), positive=True
        ):
            continue
        if (
            event["seat"] != "ME"
            and event.get("action") != "call"
            and event["to"] >= max(TILT_RAISE_BB * bb, RAISE_STEP * top)
            and not _matched_in_frame(event, wagers)
        ):
            found.add(event["seat"])
        top = max(top, event["to"])
    return found


def _standing_bet(snapshot):
    """The highest bet read on the frame."""
    bets = [(rec or {}).get("bet") for rec in (snapshot.get("seats") or {}).values()]
    return max((bet for bet in bets if limits.valid_amount(bet)), default=0)


def _matched_in_frame(event, wagers):
    """Another seat reached an unclassified contribution's amount in the same frame."""
    return event.get("action") == "contribution" and any(
        other["seat"] != event["seat"]
        and other.get("frame") == event.get("frame")
        and other["to"] * SAME_BET_TOLERANCE >= event["to"]
        for other in wagers
    )


def preflop_identities(events):
    """{seat: identity} by the labels read before the flop: at showdown the combination covers the label
    (review 2026-12-29). A seat with two labels and a label on two seats prove nobody."""
    seen = {}
    for event in events:
        if event.get("type") not in ("hand_start", "snapshot"):
            continue
        if event.get("street") != "preflop":
            continue
        for seat, rec in (event.get("players") or event.get("seats") or {}).items():
            identity = players.profile_id((rec or {}).get("label"))
            if seat != "ME" and identity:
                seen.setdefault(seat, set()).add(identity)
    owners = Counter(identity for found in seen.values() for identity in found)
    return {
        seat: identity
        for seat, found in seen.items()
        if len(found) == 1
        for identity in found
        if owners[identity] == 1
    }


def record(recent, events, identities):
    """Add one finished hand to `recent`, {identity: whether each of the last hands had a big raise}."""
    raisers = big_raisers(events)
    for seat, identity in identities.items():
        if seat != "ME" and identity:
            hands = recent.get(identity, ()) + (seat in raisers,)
            recent[identity] = hands[-TILT_HANDS:]


def tilting(recent, identity):
    """Whether this player made TILT_RAISES big raises in the last TILT_HANDS hands with us."""
    return sum(recent.get(identity, ())) >= TILT_RAISES
