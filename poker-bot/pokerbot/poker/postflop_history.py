"""Read local postflop betting lines from accepted snapshots and wager events."""

from pokerbot.poker import amounts, history_events, players


def _bet(record):
    step = record.get("bet_step", 1)
    if record.get("bet_conflict") or (step == 1 and record.get("bet_exact") is False):
        return None
    return amounts.bounds(record.get("bet"), step)


def _money_conflicted(snapshot):
    return bool(
        snapshot.get("pot_conflict")
        or (snapshot.get("amount_recovery") or {}).get("conflicts")
    )


def _pot(snapshot):
    if _money_conflicted(snapshot):
        return None
    return amounts.bounds(snapshot.get("pot"), snapshot.get("pot_step", 1))


def _overlaps(a, b):
    return a is not None and b is not None and max(a[0], b[0]) <= min(a[1], b[1])


def _live_pair(snapshot, villain, label):
    seats = snapshot.get("seats", {})
    return (
        players.unique_labels(seats).get(villain) == label
        and seats.get("ME", {}).get("cards") is True
        and seats[villain].get("cards") is True
        and not snapshot.get("all_in")
        and seats[villain].get("badge") != "allin"
    )


def _heads_up(snapshot, villain, label):
    return _live_pair(snapshot, villain, label) and all(
        record.get("cards") is not True
        for seat, record in snapshot["seats"].items()
        if seat not in ("ME", villain)
    )


def _identity_known(events, villain, label):
    # Like HandHistory, retain ambiguity or a replacement through the rest of the hand.
    for event in events:
        kind = event.get("type")
        if kind == "gap" and event.get("reason") == "player_changed":
            if event.get("seat") == villain or villain in (event.get("seats") or ()):
                return False
        if kind in ("hand_start", "snapshot"):
            seats = event.get("players" if kind == "hand_start" else "seats") or {}
            if label in players.duplicate_labels(seats):
                return False
    return True


def _frames(events, board):
    return {
        event["frame"]: event
        for event in events
        if event.get("type") == "snapshot"
        and event.get("board") == board
        and event.get("frame") is not None
    }


def _observed_wager(event, frames, villain, label, seat, kind):
    """Bind an action to its frame and keep the displayed wager's precision."""
    if (
        event.get("type") != "action"
        or event.get("seat") != seat
        or event.get("action") != kind
        or event.get("certainty") not in ("observed", "inferred")
    ):
        return None
    snapshot = frames.get(event.get("frame"))
    if (
        snapshot is None
        or snapshot.get("street") != event.get("street")
        or _money_conflicted(snapshot)
        or not _live_pair(snapshot, villain, label)
    ):
        return None
    bet = _bet(snapshot["seats"][seat])
    if _overlaps(bet, amounts.bounds(event.get("to"), 1)):
        return bet
    return None


def _line_gap(event, villain):
    if event.get("type") == "identity_unavailable" or (
        event.get("type") == "gap"
        and event.get("reason")
        in (
            "player_changed",
            "ambiguous_actions",
            "cards_disappeared",
            "seat_joined",
            "seat_left",
            "seat_missing",
            "skipped_street",
        )
    ):
        seats = event.get("seats") or [event.get("seat")]
        return any(seat in (None, "ME", villain) for seat in seats)
    return False


def _wager_before(events, frames, villain, label, seat, kind, bet, unordered=()):
    for event in reversed(events):
        if _line_gap(event, villain):
            return False
        if event.get("frame") not in unordered and _overlaps(
            bet, _observed_wager(event, frames, villain, label, seat, kind)
        ):
            return True
    return False


def facing_bettor(events, board, call, pot, *, profile_ids=None):
    """Identify a first bet from the only live opponent at this decision."""
    snapshot = next(
        (event for event in reversed(events) if event.get("type") == "snapshot"), {}
    )
    if snapshot.get("board") != board or snapshot.get("actor") != "ME":
        return None
    seats = snapshot.get("seats", {})
    frames = _frames(events, board)
    for seat, label in players.unique_labels(seats).items():
        # HandHistory can revoke a profile on an animation frame with no snapshot.
        if profile_ids is not None and profile_ids.get(seat) != players.profile_id(
            label
        ):
            continue
        if not _heads_up(snapshot, seat, label) or not _identity_known(
            events, seat, label
        ):
            continue
        bet, observed_pot = _bet(seats[seat]), _pot(snapshot)
        if (
            _bet(seats["ME"]) == (0, 0)
            and _overlaps(bet, (call, call))
            and _overlaps(observed_pot, (pot, pot))
            and _wager_before(events, frames, seat, label, seat, "bet", bet)
        ):
            return seat, label, bet, observed_pot
    return None


def _continuous(events, villain, label, caller=None, *, heads_up=True):
    same_players = _heads_up if heads_up else _live_pair
    for event in events:
        if event.get("type") == "snapshot":
            if not same_players(event, villain, label):
                return False
        elif _line_gap(event, villain):
            return False
        elif (
            caller is not None
            and event.get("type") == "action"
            and event.get("seat") == caller
            and event.get("action") in ("bet", "raise", "fold")
        ):
            return False
    return True


def _explicit_match(events, end, frames, villain, label, owner, caller, kind):
    """A recorded Call and equal visible wagers establish settlement on that street."""
    for index, event in enumerate(events[:end]):
        if event.get("type") != "action" or event.get("action") != "call":
            continue
        call = _observed_wager(event, frames, villain, label, caller, "call")
        if call is None:
            continue
        paid = frames[event["frame"]]
        to = _bet(paid["seats"][owner])
        if not to or not to[0] or not _overlaps(to, call):
            continue
        matched = (max(to[0], call[0]), min(to[1], call[1]))
        street = paid["street"]
        unordered = history_events._unordered_wager_frames(events[:end], street)
        if event["frame"] in unordered or not _continuous(
            events[index + 1 : end], villain, label, caller, heads_up=False
        ):
            continue
        wager_kind = "bet" if kind == "opening" else kind
        if _wager_before(
            events[:index],
            frames,
            villain,
            label,
            owner,
            wager_kind,
            matched,
            unordered,
        ):
            return True
    return False


def _opening_pot(events, board, owner, caller):
    """Find the first readable pot while the new street is still unbet."""
    for event in events:
        if event.get("type") == "action" and event.get("action") in (
            "bet",
            "raise",
            "call",
            "contribution",
            "allin",
        ):
            return None
        if event.get("type") != "snapshot":
            continue
        if event.get("board") != board or _money_conflicted(event):
            return None
        if any(_bet(event["seats"][seat]) != (0, 0) for seat in (owner, caller)):
            return None
        pot = _pot(event)
        if pot is not None:
            return pot
    return None


def matched_wager(events, board, next_board, villain, label, owner, kind):
    """Prove a paid wager from an explicit Call or a balanced pot transition.

    The other seat need not have a classified Call. If both players stay in and the pot
    carries to the next board, the unpaid portion must fit the observed increase.
    """
    caller = villain if owner == "ME" else "ME"
    events = list(history_events.ordered_wagers(events))
    frames = _frames(events, board)
    for end, settled in enumerate(events):
        if settled.get("type") != "snapshot" or settled.get("board") != next_board:
            continue
        if _explicit_match(events, end, frames, villain, label, owner, caller, kind):
            return _continuous(events[end:], villain, label, heads_up=False)
        if not _continuous(events[end:], villain, label):
            return False
        end_pot = _opening_pot(events[end:], next_board, owner, caller)
        if end_pot is None:
            return False
        for start in range(end - 1, -1, -1):
            offer = events[start]
            if (
                offer.get("type") != "snapshot"
                or offer.get("board") != board
                or offer.get("actor") != caller
                or not _heads_up(offer, villain, label)
            ):
                continue
            seats = offer["seats"]
            wager, paid, pot = _bet(seats[owner]), _bet(seats[caller]), _pot(offer)
            # Earlier blind/third-party chips may be in the pot, but no other seat can be
            # contributing an unread new wager while this match is observed.
            if (
                not wager
                or not paid
                or not pot
                or wager[0] <= paid[1]
                or (kind != "raise" and paid != (0, 0))
                or not _continuous(events[start + 1 : end], villain, label, caller)
            ):
                continue
            if kind != "opening" and not _wager_before(
                events[:start], frames, villain, label, owner, kind, wager
            ):
                continue
            if _overlaps(
                end_pot, (pot[0] + wager[0] - paid[1], pot[1] + wager[1] - paid[0])
            ):
                return True
        return False
    return False
