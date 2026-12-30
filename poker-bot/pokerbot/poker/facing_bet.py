"""Postflop answers to a bet: raises with strong hands, all-in calls, one-pair folds and calls, draws and cheap calls."""

from collections import Counter
from itertools import combinations

from pokerbot.poker import (
    hand_codes,
    hand_eval,
    history_events,
    limits,
    postflop_history,
    pots,
    ranges,
)

PAIR_MID_MAX_POT_SHARE = 0.55

PAIR_MID_MULTIWAY_MAX_POT_SHARE = 0.35

MULTIWAY_RAISE_FOLD_MIN_PRICE = 0.15

PAIR_TOP_MAX_POT_SHARE = 1.05

CHEAP_CALL_PRICE = 0.05

CHEAP_CALL_WIDE_PRICE = 0.08

CHEAP_PAIR_CALL_PRICE = 0.10

STRONG_VALUE_RAISE_POT_SHARE = 0.75

STRONG_VALUE_RAISE_FLOOR = " pot floor"

STRONG_RAISE_MIN_EQUITY = 0.55

STRONG_RAISE_BEATEN_SHARE = 0.07

HOLE_CARDS = 2

FLUSH_TURN_NO_RAISE = " flush turn no raise"

COMBO_DRAW_OUTS = 12

FLOP_DRAW_CALL_MAX_PRICE = 0.26

FLOP_COMBO_DRAW_CALL_MAX_PRICE = 0.30

MULTIWAY_DRAW_MAX_HIGHER = 1

REFUSED_DRAW_OUT_PRICE = 0.02

MULTIWAY_FLOP_DRAW = " multiway flop draw"

RANGE_CALL_MARGIN = 0.10

SECOND_BARREL_MAX_PRICE = 0.20

SECOND_BARREL_CALL_MAX_PRICE = 0.26

SECOND_BARREL_CALL_MAX_BB = 15

SECOND_BARREL_CALL = " second barrel call"

LAST_CHIPS_TOP_POT_SHARE = 1.25

LAST_CHIPS_TOP_MAX_BB = 20

LAST_CHIPS_FLOP_MAX_BB = 50

LAST_CHIPS_FLOP_MAX_PRICE = 0.43

LAST_CHIPS_FLOP_KICKER = hand_codes.RV["J"]

LAST_CHIPS_PAIR_DRAW_MAX_BB = 20

LAST_CHIPS_PAIR_DRAW_MAX_PRICE = 0.36

LAST_CHIPS_MIDDLE_MAX_PRICE = 0.34

LAST_CHIPS_MIDDLE_RIVER_MAX_PRICE = 0.26

LAST_CHIPS_MIDDLE_MAX_BB = 10

LAST_CHIPS_CALL = " last chips call"

SMALL_BET_CALL_MAX_PRICE = 0.16

SMALL_BET_CALL_MAX_BB = 4

SMALL_BET_CALL = " small bet call"

RERAISED_POT_CALL = " reraised pot call"

RAISED_POT_CALL = " raised pot call"

RERAISED_POT_RIVER_MAX_PRICE = 0.10

RERAISED_POT_RIVER_MAX_BB = 4

PAIR_DRAW_CALL_MAX_PRICE = 0.26

PAIR_DRAW_CALL_MAX_BB = 15

PAIR_DRAW_MIN_OUTS = 8

PAIR_DRAW_MAX_HIGHER = 2

PAIR_DRAW_CALL = " pair draw call"

CHECKED_RIVER_TOP_POT_SHARE = 1.05

CHECKED_RIVER_SECOND_POT_SHARE = 0.7

CHECKED_RIVER_MAX_BB = 12

CHECKED_RIVER_CALL = " checked river call"

STATION_RAISE_CALL_MAX_PRICE = 0.15

CHEAP_RAISE_CALL = " cheap raise call"

SECOND_BARREL_DRAW_OUTS = 8

ONE_CARD_FLUSH_MAX_BEATEN = 2

RIVER_FULL_HOUSE_RAISE_POT_SHARE = 0.60

RIVER_LOW_FULL_HOUSE = " river low full house"

RIVER_LOW_FULL_HOUSE_BEATEN_SHARE = 0.07

RIVER_TRIPS_BOARD_FOLD = " river trips board fold"

RIVER_TRIPS_BOARD_FOLD_BEATEN_SHARE = 0.15

RIVER_TRIPS_BOARD_FOLD_POT_SHARE = 0.5

RIVER_TRIPS_BOARD_KEEP_CALL = ("maniac", "station")

PAIR_MID_RIVER_POT_SHARE = 0.27

SHORT_DEPTH_OWN = " short depth own stack"

SHORT_DEPTH_ALLIN = " short depth badge allin"

SMALL_BET_RAISE = " small bet raise"

SMALL_BET_MAX_POT_SHARE = 3

SMALL_BET_RAISE_POT_SHARE = 2 / 3

SMALL_BET_RAISE_MAX_OPPONENTS = 3

SMALL_BET_RAISE_KICKER = hand_codes.RV["K"]

SMALL_BET_RAISE_FLOP_KICKER = hand_codes.RV["J"]


def draw_outs(hole, board, n_outs, opponents=1):
    """Outs that win when they come. Discounted overcard outs count only heads-up without a three-suited
    board or trips on it (agreed 2026-12-28: Kh9h on 2s-2h-2d)."""
    n_outs -= hand_eval.beaten_outs(hole, board)
    if n_outs <= 0:
        return 0
    if (
        opponents != 1
        or hand_eval.suits_on(board) >= 3
        or hand_eval.board_category(board) == hand_eval.TRIPS_RANK
    ):
        return n_outs
    top = max(hand_codes.RV[c[0]] for c in board)
    over = [c for c in hole if hand_codes.RV[c[0]] > top]
    paired = hole[0][0] == hole[1][0]
    return n_outs + (0 if paired else 2 * len(over))


def draw_equity(outs_total, board, cards_to_come):
    """Exact chance to hit one of the outs with the next one or two of the unseen cards."""
    unseen = len(hand_eval.DECK) - HOLE_CARDS - len(board)
    if cards_to_come == 2:
        missed = (unseen - outs_total) * (unseen - 1 - outs_total)
        return 1 - missed / (unseen * (unseen - 1))
    return outs_total / unseen


def low_one_card_flush_draw(hole, board):
    """Three of a suit on the board and more than MULTIWAY_DRAW_MAX_HIGHER unseen cards above our one."""
    higher = hand_eval.flush_draw_higher(hole, board)
    return (
        hand_eval.suits_on(board) >= 3
        and higher is not None
        and higher > MULTIWAY_DRAW_MAX_HIGHER
    )


def bare_low_flush_draw(hole, board, n_outs):
    """A low one-card flush draw and nothing else: no pair, no card above the board, under 12 outs."""
    return (
        n_outs < COMBO_DRAW_OUTS
        and low_one_card_flush_draw(hole, board)
        and not hand_eval.own_pair_card(hole, board)
        and max(hand_codes.RV[c[0]] for c in hole)
        < max(hand_codes.RV[c[0]] for c in board)
    )


def draw_call_price(hole, board, n_outs, draw_total, opponents, villain, ctx):
    """Highest price a draw pays for one card. A draw that flop_draw_barred or good_multiway_draw refuses
    keeps 2% per out on the flop and the turn (agreed 2026-12-28): Qc8c on Tc-Td-Jc and 5c5h on 2c-Ac-3c
    fold at 25% multiway, JdTd on Kd-5h-9d folds at 25% to a nit. So does a low one-card flush draw
    heads-up: 5h4c on Kc-Qc-9c-2d wins 17% against a pair or better."""
    refused = (
        flop_draw_barred(opponents, villain, ctx)
        or low_one_card_flush_draw(hole, board)
        or (
            opponents > 1
            and n_outs >= SECOND_BARREL_DRAW_OUTS
            and not good_multiway_draw(hole, board, n_outs)
        )
    )
    if refused:
        return draw_total * REFUSED_DRAW_OUT_PRICE
    return draw_equity(draw_total, board, 1)


def river_raise_source(ctx):
    """Only delivered aggression, a prior call, or ordered history proves a raise."""
    if ctx.get("bet_delivered_this_street"):
        return "bet_delivered_this_street"
    if history_events.paid_call_before_increase(
        ctx.get("history_events", ()), "river", ctx.get("shown_call")
    ):
        return "observed_call_price_increase"
    if history_events.raise_after_bet(ctx.get("history_events", ()), "river"):
        return "history_bet_raise"
    return None


def one_card_flush_beaten(hole, board, call, before, opponents, ctx):
    """How many unseen higher flush cards beat our one-card river flush, when the agreed call applies
    (2026-11-15), else None: heads-up, nobody behind, a bet up to the pot that is not a raise after our
    bet or call, not a nit, exactly four board cards of the suit and our card improving the board."""
    if (
        len(board) != 5
        or call <= 0
        or opponents != 1
        or ctx.get("live_behind") != 0
        or ctx.get("villain") == "nit"
        or call > before * PAIR_TOP_MAX_POT_SHARE
        or river_raise_source(ctx)
    ):
        return None
    made = hand_eval.best(hole + board)
    if made[0] != 5 or made <= hand_eval.best(board) or hand_eval.suits_on(board) != 4:
        return None
    if not hand_eval.one_card_hand(hole, board, 5):
        return None
    beaten = hand_eval.flush_beaten_by(hole, board)
    return beaten if beaten <= ONE_CARD_FLUSH_MAX_BEATEN else None


def line_bettor(board, call, pot, ctx):
    if (
        ctx.get("four_bet_current") is False
        or ctx.get("bet_delivered_this_street")
        or ctx.get("all_in_signal")
        or ctx.get("villain_allin")
        or (ctx.get("pots") or {}).get("required")
    ):
        return None
    return postflop_history.facing_bettor(
        ctx.get("history_events", ()),
        board,
        call,
        pot,
        profile_ids=ctx.get("history_profile_ids"),
    )


def bottom_two_pair_call(hole, board, call, pot, opponents, ctx):
    """Flat the first bet with bottom two on a crowded flop and modest equity."""
    result = ctx.get("equity") or {}
    equity = result.get("equity")
    call_upper = ctx.get("call_upper", call)
    if (
        len(board) != 3
        or opponents < 3
        or ctx.get("all_in_signal")
        or ctx.get("villain_allin")
        or (ctx.get("pots") or {}).get("required")
        or not limits.valid_amount(pot, positive=True)
        or not limits.valid_amount(call, positive=True)
        or not limits.valid_amount(call_upper, positive=True)
        or 100 * call_upper > 35 * (pot + call_upper)
        or result.get("known") is not True
        or result.get("hole") != list(hole)
        or result.get("board") != list(board)
        or not limits.finite(equity)
        or not 0 <= equity < STRONG_RAISE_MIN_EQUITY
    ):
        return False
    ranks = sorted({hand_codes.RV[card[0]] for card in board})
    return len(ranks) == 3 and {hand_codes.RV[card[0]] for card in hole} == set(
        ranks[:2]
    )


def non_nut_flush_turn_call(hole, board, call, pot, opponents, ctx):
    """Call a turn lead after our monotone-flop raise was paid, with a non-nut flush."""
    if (
        len(board) != 4
        or opponents != 1
        or not limits.valid_amount(pot, positive=True)
        or not limits.valid_amount(call, positive=True)
        or 5 * call < pot + call
        or 3 * call > pot + call
        or any(card[1] != hole[0][1] for card in [hole[1], *board[:3]])
        or board[3][1] == hole[0][1]
        or hand_eval.paired(board)
        or hand_eval.best(hole + board)[0] != 5
    ):
        return False
    bettor = line_bettor(board, call, pot, ctx)
    if bettor is None:
        return False
    seat, label, (call_low, call_high), (pot_low, pot_high) = bettor
    if 4 * call_low < pot_high or 2 * call_high > pot_low:
        return False
    ours = hand_eval.best(hole + board)
    seen = set(hole + board)
    suited = [
        card for card in hand_eval.DECK if card[1] == hole[0][1] and card not in seen
    ]
    if not any(
        hand_eval.best(board + [a, b]) > ours for a, b in combinations(suited, 2)
    ):
        return False
    return postflop_history.matched_wager(
        ctx["history_events"], board[:3], board, seat, label, "ME", "raise"
    )


def weak_strong_raise(hole, board, ctx):
    """' weak strong raise..' when a flop/turn strong hand facing a bet should call instead of
    raising (agreed 2026-11-23), else None. Only a known model result for these very cards and
    board counts: an unknown equity keeps the raise."""
    result = ctx.get("equity") or {}
    win = result.get("equity")
    if (
        len(board) not in (3, 4)
        or result.get("known") is not True
        or result.get("hole") != list(hole)
        or result.get("board") != list(board)
        or not limits.finite(win)
        or win >= STRONG_RAISE_MIN_EQUITY
    ):
        return None
    share = hand_eval.beaten_share(hole, board)
    if share < STRONG_RAISE_BEATEN_SHARE:
        return None
    return f" weak strong raise eq{win:.0%} beaten{share:.1%}"


def river_low_full_house(hole, board, villain):
    """' river low full house beaten..' when a river full house facing a bet calls instead of
    raising (agreed with the user 2026-12-02), else None. Only our own full house, above what the
    board plays, that at least RIVER_LOW_FULL_HOUSE_BEATEN_SHARE of unseen hands already beat: the
    pool's river bets on paired boards are often a higher full house and a raise is paid mostly by
    those. A maniac keeps the raise."""
    if len(board) != 5 or villain == "maniac":
        return None
    ours = hand_eval.best(hole + board)
    if ours[0] != 6 or ours <= hand_eval.best(board):
        return None
    share = hand_eval.beaten_share(hole, board)
    if share < RIVER_LOW_FULL_HOUSE_BEATEN_SHARE:
        return None
    return f"{RIVER_LOW_FULL_HOUSE} beaten{share:.1%}"


def river_trips_board_fold(hole, board, call, ctx, terms):
    """' river trips board fold beaten..' when our river full house is made off trips on the board
    and an opponent's own bet of at least half the pot meets it (agreed with the user 2026-12-19):
    without the fourth card the hand beats only bluffs and smaller pairs, and the pool's big river
    bets there are value (5-5 on J-J-J-A-5 paid 73 BB to A-J). A maniac or a station, a raise of
    our bet, our raise this street or a committed stack keep the old line."""
    if (
        len(board) != 5
        or terms["villain"] in RIVER_TRIPS_BOARD_KEEP_CALL
        or terms["committed"]
        or ctx.get("bet_delivered_this_street")
        or ctx.get("raised_this_street")
        or call < terms["before"] * RIVER_TRIPS_BOARD_FOLD_POT_SHARE
    ):
        return None
    counts = Counter(card[0] for card in board)
    trips = [rank for rank, n in counts.items() if n == 3]
    if not trips or trips[0] in (hole[0][0], hole[1][0]):
        return None
    ours = hand_eval.best(hole + board)
    if ours[0] != 6 or ours <= hand_eval.best(board):
        return None
    share = hand_eval.beaten_share(hole, board)
    if share < RIVER_TRIPS_BOARD_FOLD_BEATEN_SHARE:
        return None
    return f"{RIVER_TRIPS_BOARD_FOLD} beaten{share:.1%}"


def allin_proven(ctx, hole, board, opponents, bystanders=False):
    """Every opponent has less than a big blind behind (call_bounds.raise_allin_proof).

    A proof that stands only on a player's all-in before this street counts with `bystanders`: the
    user agreed to it for allin_raise_pair_call alone (2026-12-26)."""
    proof = ctx.get("raise_allin_proof")
    if isinstance(proof, dict) and proof.get("needs_bystanders") and not bystanders:
        return False
    return (
        isinstance(proof, dict)
        and proof.get("known") is True
        and proof.get("hole") == list(hole)
        and proof.get("board") == list(board)
        and isinstance(proof.get("opponents"), (list, tuple))
        and len(set(proof["opponents"])) == len(proof["opponents"]) == opponents
    )


def _covers_debt(ctx):
    """Our stack's lower bound covers the uncapped debt's upper bound (tracking.allin_call_values):
    a Call capped by our stack hides a bigger shove whose chips we cannot win (review 2026-11-26)."""
    ours, owed = ctx.get("hero_stack_low"), ctx.get("owed_high")
    return (
        limits.valid_amount(ours, positive=True)
        and limits.valid_amount(owed)
        and ours > owed
    )


ALLIN_RAISE_PAIR_MAX_PRICE = 0.33

ALLIN_RAISE_PAIR_MULTIWAY_MAX_PRICE = 0.20

ALLIN_RAISE_OVERPAIR_MAX_PRICE = 0.45


def _raised_our_bet(proof):
    """Our bet stands on the journal's decision frame and the shove is above it (review 2026-11-26:
    the delivery flag is also set after an unconfirmed input)."""
    ours, top = proof.get("hero_bet"), proof.get("top_bet")
    return (
        isinstance(ours, (list, tuple))
        and isinstance(top, (list, tuple))
        and len(ours) == len(top) == 2
        and all(limits.valid_amount(x) for x in (*ours, *top))
        and ours[0] > 0
        and top[0] > ours[1]
    )


def participants_unknown(equity):
    """An incomplete roster invalidates fallbacks that rely on the visible opponents."""
    return "participants_unknown" in (equity.get("reasons") or ())


def equity_can_authorize_call(ctx):
    """Late card backs prove participation but leave the hero's eligible pot unknown."""
    reasons = (ctx.get("equity") or {}).get("money_reasons") or ()
    pot_reasons = (ctx.get("pots") or {}).get("reasons") or ()
    return pots.LATE_CARD_READ not in reasons and pots.LATE_CARD_READ not in pot_reasons


def our_chips_raised(ctx):
    """Our chips already stand on this street, so the bet we face is a raise. The frame proves it
    without the session flags, which a restart or a raise that became a Call leaves empty."""
    return bool(
        ctx.get("bet_delivered_this_street")
        or limits.valid_amount(ctx.get("hero_bet_low"), positive=True)
    )


def raiser_refused(ctx, opponents):
    """A nit, a regular or an unconfirmed player in the hand, or an incomplete list of kinds."""
    kinds = ctx.get("raise_allin_kinds")
    return (
        ctx.get("villain") in ("nit", "reg")
        or not isinstance(kinds, dict)
        or len(kinds) != opponents
        or any(kind in ("nit", "reg", "unconfirmed") for kind in kinds.values())
    )


def allin_raise_pair_call(hole, board, call, pot, kind, villain, opponents, ctx):
    """The reason suffix of a top-pair call against an all-in raise of our bet, or None.

    Only per-seat evidence counts (call_bounds.raise_allin_proof): a cached or rounded eff, a lone
    badge or the Call label alone do not (review 2026-11-26). Every opponent's own profile is checked,
    our stack must cover the uncapped debt, and the price uses the larger of the label and the debt
    the seats' bets prove. Heads-up an overpair also calls above a third up to
    ALLIN_RAISE_OVERPAIR_MAX_PRICE, only when the range model saw this shove (_model_saw_the_shove) and
    gives at least the price plus RANGE_CALL_MARGIN (agreed with the user 2026-12-18). A player all-in
    since an earlier street is not a second live opponent: the limit stays a third (2026-12-26)."""
    proof = ctx.get("raise_allin_proof")
    owed = ctx.get("owed_high")
    if (
        len(board) not in (3, 4)
        or kind != "pair_top"
        or villain in ("nit", "reg")
        or raiser_refused(ctx, opponents)
        or not ctx.get("hero_covers")
        or not _covers_debt(ctx)
        or ctx.get("amount_conflict")
        or not ctx.get("bet_delivered_this_street")
        or not allin_proven(ctx, hole, board, opponents, bystanders=True)
        or not _raised_our_bet(proof)
        or not limits.valid_amount(call, positive=True)
        or not limits.valid_amount(pot, positive=True)
    ):
        return None
    debt = max(call, owed)
    price = debt / (pot + debt)
    limit = (
        ALLIN_RAISE_PAIR_MAX_PRICE
        if opponents - len(proof.get("bystanders") or ()) == 1
        else ALLIN_RAISE_PAIR_MULTIWAY_MAX_PRICE
    )
    win = range_equity(
        ctx.get("equity"),
        hole,
        board,
        chip_error=True,
        finished=proof.get("bystanders") or (),
    )
    if win is not None and win < price + RANGE_CALL_MARGIN:
        return None
    if price <= limit:
        return f" allin raise call price{price:.0%}"
    if (
        opponents == 1
        and win is not None
        and equity_can_authorize_call(ctx)
        and price <= ALLIN_RAISE_OVERPAIR_MAX_PRICE
        and hand_eval.is_overpair(hole, board)
        and _model_saw_the_shove(ctx, board, proof)
    ):
        return f" allin raise call price{price:.0%} overpair eq{win:.0%}"
    return None


AGGRESSIVE_INPUTS = ("raise", "allin")

AGGRESSIVE_ACTIONS = ("bet", "raise", "allin")

STREET_START_MISSED = "street_started_before_capture"


def _model_saw_the_shove(ctx, board, proof):
    """The range model applied the proven shover's raise, and that raise is the shove itself: on this
    street our only input is one aggressive input decided with nothing to call, no opponent bets or
    raises before it, and after it only that seat raises, once, recorded at the proven top bet, so our
    bet was still the highest when he shoved (review 2026-12-18: a raise the model applied earlier on
    the street, a shove recorded only as a contribution, a bet shown on the street's first frame or a
    third player's raise must not price a call above a third). A street whose start the journal missed
    or our aggression recorded as a raise, not a bet, refuses too."""
    street = {3: "flop", 4: "turn", 5: "river"}.get(len(board))
    seats = proof.get("opponents") or ()
    top = proof.get("top_bet")
    if len(seats) != 1 or not isinstance(top, (list, tuple)) or len(top) != 2:
        return False
    seat = seats[0]
    assumption = ((ctx.get("equity") or {}).get("assumptions") or {}).get(seat)
    if not isinstance(assumption, dict) or not any(
        e.get("street") == street and e.get("action") in AGGRESSIVE_INPUTS
        for e in assumption.get("actions") or ()
    ):
        return False
    inputs, raises, decided_free = 0, [], None
    for event in ctx.get("history_events") or ():
        if event.get("street") != street:
            continue
        kind, action = event.get("type"), event.get("action")
        if kind == "gap" and event.get("reason") == STREET_START_MISSED:
            return False
        if kind == "decision" and not inputs:
            decided_free = event.get("call") == 0
        elif kind == "input_sent" and action != "open_raise_panel":
            if action not in AGGRESSIVE_INPUTS or not decided_free:
                return False
            inputs += 1
        elif kind == "action" and action in AGGRESSIVE_ACTIONS:
            if event.get("seat") == "ME" and action != "bet":
                return False
            if event.get("seat") in (None, "ME"):
                continue
            if not inputs or event.get("seat") != seat:
                return False
            raises.append(event.get("to"))
    return (
        inputs == 1
        and len(raises) == 1
        and limits.valid_amount(raises[0])
        and top[0] <= raises[0] <= top[1]
    )


COMMITTED_RAISE_ALLIN = " committed raise allin"
COMMITTED_RAISE_CALL = " committed raise call after attempt"


def committed_raise_allin(hole, board, call, pot, kind, villain, opponents, ctx):
    """(action, reason suffix, amount) when heads-up flop top pair with a good kicker or an overpair
    shoves over a raise of our bet, else None (agreed with the user 2026-12-02, backlog 28).

    After our call at most the pot after the call may be left behind (SPR <= 1): 13.11-02.12 such
    raises were folded as "raised by station"/"too big" or called with the rest left for the turn. The
    depth is the effective total's upper bound from this street's reads (call_bounds.street_depth_upper),
    also the target; a read eff or eff_low above it is a contradiction. At least a BB must stay behind
    by the lower bound, and the pot after the call is the smaller of the labels and the bound from the
    unbet frame and the bets (review 2026-12-02). A range model that saw the raise must give the equity a
    called shove needs plus RANGE_CALL_MARGIN, as in the 26.11 rule (agreed 2026-12-02); without such a
    model the pool's raising range decides. Not against a nit, a regular or an unconfirmed seat,
    with a money conflict, any all-in sign (the 26.11 all-in raise rule decides) or without our bet
    standing under the raise. One attempt per street: after an All-in the executor could not send, the
    same spot calls the price instead of reopening the panel until the turn timer acts. A second
    opponent proven all-in since an earlier street does not make the pot multiway (2026-12-26)."""
    proof = ctx.get("depth_upper")
    kinds = ctx.get("raise_allin_kinds")
    bystanders = (proof or {}).get("bystanders") or ()
    if (
        len(board) != 3
        or kind != "pair_top"
        or opponents - len(bystanders) != 1
        or not hand_eval.own_one_pair(hole, board)
        or hand_eval.weak_top_pair(hole, board)
        or villain in ("nit", "reg")
        or not isinstance(kinds, dict)
        or len(kinds) != opponents
        or any(k in ("nit", "reg", "unconfirmed") for k in kinds.values())
        or not ctx.get("bet_delivered_this_street")
        or ctx.get("amount_conflict")
        or ctx.get("hero_stack_conflict")
        or ctx.get("villain_allin")
        or ctx.get("raise_allin_proof")
        or (ctx.get("all_in_signal") and not bystanders)
        or not limits.valid_amount(call, positive=True)
        or not limits.valid_amount(pot, positive=True)
        or not limits.valid_amount(ctx.get("bb"), positive=True)
        or not _depth_proven(proof, hole, board, opponents)
        or not _raised_our_bet(proof)
    ):
        return None
    upper = proof["upper"]
    if any(
        limits.valid_amount(ctx.get(key), positive=True) and ctx[key] > upper
        for key in ("eff", "eff_low")
    ):
        return None
    lower, pot_low = proof.get("lower"), proof.get("pot_low")
    if not limits.valid_amount(lower, positive=True) or not limits.valid_amount(
        pot_low, positive=True
    ):
        return None
    top, ours = proof["top_bet"], proof["hero_bet"]
    behind = upper - top[0]
    paid = min(call, top[0] - ours[1])
    room = min(pot, pot_low) + paid
    if lower - top[1] < ctx["bb"] or behind > room:
        return None
    win = range_equity(
        ctx.get("equity"), hole, board, chip_error=True, finished=bystanders
    )
    if (
        win is not None
        and win < (paid + behind) / (room + 2 * behind) + RANGE_CALL_MARGIN
    ):
        return None
    if ctx.get("allin_attempted_this_street"):
        return "call", COMMITTED_RAISE_CALL, 0
    return "allin", f"{COMMITTED_RAISE_ALLIN} spr{behind / room:.2f}", upper


def _depth_proven(proof, hole, board, opponents):
    """A street_depth_upper proof of these cards, this board and these opponents."""
    return (
        isinstance(proof, dict)
        and proof.get("known") is True
        and proof.get("hole") == list(hole)
        and proof.get("board") == list(board)
        and isinstance(proof.get("opponents"), (list, tuple))
        and len(set(proof["opponents"])) == len(proof["opponents"]) == opponents
        and limits.valid_amount(proof.get("upper"), positive=True)
    )


CHEAP_EQUITY_MAX_PRICE = 0.15

CHEAP_EQUITY_PRICE_MULTIPLE = 1.5


def _model_low(result, hole, board, *, chip_error=False):
    """The range model's equity for these cards less two standard errors, or None. A known-money result
    has no stderr_equity; with chip_error its chip error is converted by the eligible pot."""
    if not result or result.get("known") is not True:
        return None
    if result.get("hole") != list(hole) or result.get("board") != list(board):
        return None
    win, error = result.get("equity"), result.get("stderr_equity")
    if error is None and chip_error:
        chips, eligible = (
            result.get("stderr_return"),
            result.get("eligible_pot_after_call"),
        )
        if limits.finite(chips) and limits.finite(eligible) and eligible > 0:
            error = chips / eligible
    if not (limits.finite(win) and limits.finite(error)) or error < 0:
        return None
    return win - 2 * error


def _model_saw_every_opponent(result, street, opponents):
    """One assumption per opponent on the table, none skipped, each with an applied action and at
    least one acting on this street: otherwise part of the range is close to random hands."""
    seen = result.get("assumptions") or {}
    if len(seen) != opponents:
        return False
    if any(a.get("skipped") or not a.get("actions") for a in seen.values()):
        return False
    return any(
        e.get("street") == street for a in seen.values() for e in a.get("actions") or ()
    )


def cheap_equity_call(hole, board, price, opponents, ctx):
    """' cheap equity..' when our equity less two standard errors is at least 1.5x a cheap price and
    our call closes the betting, else None: multiway on the flop/turn, any number of opponents on the
    river. Never against a nit or a raise of our own bet; an unknown or partial model keeps the fold."""
    if (
        len(board) not in (3, 4, 5)
        or opponents < (2 if len(board) < 5 else 1)
        or price > CHEAP_EQUITY_MAX_PRICE
        or not equity_can_authorize_call(ctx)
        or ctx.get("live_behind") != 0
        or ctx.get("villain") == "nit"
        or ctx.get("bet_delivered_this_street")
    ):
        return None
    result = ctx.get("equity") or {}
    street = {3: "flop", 4: "turn", 5: "river"}[len(board)]
    if not _model_saw_every_opponent(result, street, opponents) or any(
        a.get("profile") == "nit" for a in result["assumptions"].values()
    ):
        return None
    low = _model_low(result, hole, board, chip_error=True)
    if low is None or low < CHEAP_EQUITY_PRICE_MULTIPLE * price:
        return None
    return f" cheap equity{low:.0%} price{price:.0%}"


def nit_in_hand(ctx):
    """A nit among the range model's opponent profiles: multiway a tied bettor leaves villain None
    (review 2026-11-18)."""
    assumptions = (ctx.get("equity") or {}).get("assumptions") or {}
    return any(
        isinstance(a, dict) and a.get("profile") == "nit" for a in assumptions.values()
    )


def good_multiway_draw(hole, board, n_outs):
    """A draw worth the heads-up flop prices multiway (agreed with the user 2026-12-02).

    The guides call draws multiway and prefer nut draws: a lower flush draw that hits loses to a
    higher flush. Never on a paired flop, where a made draw loses to trips filling up (likelier
    multiway). On a monotone flop a higher flush may already be made: only the nut flush draw, even
    with 12+ outs (review xhigh 2026-12-02: 5c5h on 2c-Ac-3c). Elsewhere 12+ outs pass as a combo
    draw, a flush draw needs at most MULTIWAY_DRAW_MAX_HIGHER unseen higher cards of its suit and a
    plain straight draw passes."""
    if hand_eval.paired(board):
        return False
    higher = hand_eval.flush_draw_higher(hole, board)
    if hand_eval.suits_on(board) >= 3:
        return higher == 0
    if n_outs >= COMBO_DRAW_OUTS:
        return True
    return higher is None or higher <= MULTIWAY_DRAW_MAX_HIGHER


def flop_draw_barred(opponents, villain, ctx):
    """A nit, a raise of our bet and, multiway, an all-in, a money conflict or a raise after our call:
    the draw gets neither the flop draw prices nor the exact odds."""
    if villain == "nit" or ctx.get("bet_delivered_this_street"):
        return True
    return opponents > 1 and bool(
        nit_in_hand(ctx)
        or "nit" in (ctx.get("raise_allin_kinds") or {}).values()
        or ctx.get("called_this_street")
        or ctx.get("villain_allin")
        or ctx.get("all_in_signal")
        or ctx.get("amount_conflict")
    )


def flop_draw_call(hole, board, street, n_outs, price, opponents, villain, ctx):
    """' flop draw..' (multiway MULTIWAY_FLOP_DRAW) when a flop draw calls a cheap bet by its
    two-card equity, else None.

    7-16 Nov all 11 heads-up flop bets faced with 8+ outs were folded: the rule of two counts one
    card. The pool folds to big bets and pays little when we hit, so only cheap bets change: 8-11
    outs up to FLOP_DRAW_CALL_MAX_PRICE, 12+ up to FLOP_COMBO_DRAW_CALL_MAX_PRICE (agreed with the
    user 2026-11-16). Not against a raise of our bet or a nit, nor with a bare_low_flush_draw (2026-12-28:
    5h4c on Kc-Qc-9c wins 27% before any later bet); the one-pair limit stays the caller's.

    Multiway the same prices hold for a good draw (good_multiway_draw, agreed 2026-12-02): 13.11-02.12
    37 such bets were folded. Not against a nit anywhere in the hand (the range model's profiles or
    each seat's kind, raise_allin_kinds: the model is often missing), an all-in (side pots, nobody
    left to pay us), a money conflict or a raise behind after our own call this street (review xhigh
    2026-12-02). Players left to act are allowed (agreed): the price bounds a raise behind."""
    if (
        street != "flop"
        or opponents < 1
        or n_outs < SECOND_BARREL_DRAW_OUTS
        or flop_draw_barred(opponents, villain, ctx)
        or bare_low_flush_draw(hole, board, n_outs)
    ):
        return None
    multiway = opponents > 1
    if multiway and not good_multiway_draw(hole, board, n_outs):
        return None
    limit = (
        FLOP_COMBO_DRAW_CALL_MAX_PRICE
        if n_outs >= COMBO_DRAW_OUTS
        else FLOP_DRAW_CALL_MAX_PRICE
    )
    if price > limit:
        return None
    marker = MULTIWAY_FLOP_DRAW if multiway else " flop draw"
    return f"{marker}{n_outs} price{price:.0%}"


SEMI_BLUFF_CHECK_RAISE = " semi-bluff check-raise"

SEMI_BLUFF_RAISE_MULTIPLE = 3

SEMI_BLUFF_EXCLUDED = ("station", "nit", "reg")


def semi_bluff_check_raise(street, kind, n_outs, call, before, opponents, villain, ctx):
    """Raise-to size when a heads-up flop combo draw raises a bet after our own check, else None.

    Agreed with the user 2026-11-18: 13-18.11 both such draws (12 outs) were folded, and our
    check-raises held only sets, so a check-raise was always the nuts. The bet must be at most the
    pot (5% tolerance); three times the bet must fit bluff_limit (an unknown depth: the whole raise inside the
    unknown-depth cap). Not against a station (calls), a nit or a regular (their bet is strength),
    not against an all-in, and once per street."""
    if (
        street != "flop"
        or opponents != 1
        or kind != "draw"
        or n_outs < COMBO_DRAW_OUTS
        or villain in SEMI_BLUFF_EXCLUDED
        or not ctx.get("checked_this_street")
        or ctx.get("raised_this_street")
        or ctx.get("bet_delivered_this_street")
        or ctx.get("villain_allin")
        or not limits.valid_amount(call, positive=True)
        or not limits.valid_amount(before, positive=True)
        or call > before * PAIR_TOP_MAX_POT_SHARE
    ):
        return None
    size = call * SEMI_BLUFF_RAISE_MULTIPLE
    eff, eff_low = ctx.get("eff"), ctx.get("eff_low")
    limit = limits.bluff_limit(eff, eff_low, ctx.get("bb"), ctx.get("hero_stack_low"))
    if not limit or size > limit:
        return None
    if limits.depth_unknown(
        eff, eff_low, ctx.get("bb"), ctx.get("hero_stack_low")
    ) and not limits.fits_unknown_depth(size, limit):
        return None
    return size


def lower_bound_lifts_call(eff, ctx):
    """True when the opponent's lower bound must not cap a one-pair or draw call (agreed 2026-11-29).

    With eff unread, a third of eff_low made "at least X" stricter than knowing nothing (the absolute
    ONE_PAIR_MAX_BB cap): 13-29.11 it folded 26 one-pair/draw calls, ahead in 4 of the 9 shown down at
    prices of 11-34% (A♣J♣ 25.11). The user chose to drop it for these calls. It stays when the bound
    is our own stack (remembered_depth_low = min(our total, villain): then it is the real effective
    stack), when our stack or the BB is unread (no 40 BB cap then) or any amount conflicts, and with
    any all-in sign in the hand: the journal writes villain_allin False by default even with unread
    bets, so the bet we face may be the all-in (the 10.11/26.11 all-in rules decide; reviews
    2026-11-29, the user chose this simple guard)."""
    low, own = ctx.get("eff_low"), ctx.get("hero_stack_low")
    if eff or not limits.valid_amount(low, positive=True):
        return False
    if not limits.valid_amount(own, positive=True) or low >= own:
        return False
    if not limits.valid_amount(ctx.get("bb"), positive=True):
        return False
    if ctx.get("hero_stack_conflict") or ctx.get("amount_conflict"):
        return False
    return not (
        ctx.get("villain_allin")
        or ctx.get("raise_allin_proof")
        or ctx.get("all_in_signal")
    )


def respond(hole, board, call, pot, opponents, ctx, assessment, bet):
    """Respond to a wager using the call price, depth limits and hand strength."""
    terms = _facing_terms(hole, board, call, pot, opponents, ctx, assessment)
    reraise = river_nuts_reraise(hole, board, call, opponents, ctx, terms)
    if reraise is not None:
        return reraise
    if terms["kind"] == "strong":
        return _facing_strong(hole, board, call, pot, opponents, ctx, terms, bet)
    for group in (
        _facing_allin,
        _facing_committed_raise,
        _facing_made_hand_calls,
        _facing_one_pair_folds,
        _facing_one_pair_calls_or_raise,
        _facing_middle_pair,
        _facing_draws,
        _facing_cheap_calls,
        _facing_pair_draw,
    ):
        decision = group(hole, board, call, pot, opponents, ctx, terms)
        if decision is not None:
            break
    if decision is None or decision[0] == "fold":
        checked = checked_river_call(hole, board, call, pot, opponents, ctx, terms)
        if checked is not None:
            return "call", terms["why"] + checked, 0
        raised = raised_pot_call(hole, board, call, pot, opponents, ctx, terms)
        if raised is not None:
            return "call", terms["why"] + raised, 0
    if decision is not None:
        return _with_short_depth(decision, terms)
    second = " second barrel after flop call" if terms["second_middle_barrel"] else ""
    return "fold", terms["why"] + second, 0


def _with_short_depth(decision, terms):
    """Name short_depth_limit in the reason of a call above the old cap."""
    action, why, amount = decision
    if action != "call" or terms["short_depth"] is None:
        return decision
    return action, why + terms["short_depth"], amount


def short_depth_limit(kind, street, call, before, ctx):
    """(call cap, marker) replacing a third of eff_low for a top pair or a draw, else None
    (agreed 2026-12-24).

    A third of a short stack folded the cheapest calls: our own 9 BB with 15 outs at 16% (9d8d
    23.12) and top pair top kicker against a badge All-in, capped by the rest of a third player
    (AsKc 24.12). Our whole stack at most the pot before the bet caps the call at that stack; a
    badge All-in on the top bet that we cover caps it at ONE_PAIR_MAX_BB. The debt the frame's bets
    prove (owed_high) must fit the cap, so no side pot lies above our chips, and a label below owed_low
    is a misread price. Flop and turn only, with eff unread and no money conflict; the price limits of
    top pairs and draws stay. A top pair with our chips already in front on this street keeps the old
    cap: a raise of our bet belongs to allin_raise_pair_call."""
    own, bb, owed = ctx.get("hero_stack_low"), ctx.get("bb"), ctx.get("owed_high")
    owed_low = ctx.get("owed_low")
    if (
        kind not in ("pair_top", "draw")
        or (kind == "pair_top" and our_chips_raised(ctx))
        or street not in ("flop", "turn")
        or ctx.get("eff")
        or not limits.valid_amount(own, positive=True)
        or not limits.valid_amount(bb, positive=True)
        or not limits.valid_amount(owed, positive=True)
        or call > owed
        or (limits.valid_amount(owed_low) and call < owed_low)
        or ctx.get("amount_conflict")
        or ctx.get("hero_stack_conflict")
        or ctx.get("pot_conflict")
    ):
        return None
    if own <= before and owed <= own:
        return own, SHORT_DEPTH_OWN
    cap = ranges.ONE_PAIR_MAX_BB * bb
    if (
        ctx.get("villain_allin")
        and ctx.get("allin_badge_max") is True
        and ctx.get("hero_covers") is True
        and owed <= cap
    ):
        return cap, SHORT_DEPTH_ALLIN
    return None


def _facing_terms(hole, board, call, pot, opponents, ctx, assessment):
    """Price, pot before the bet, depth limits and hand facts shared by the facing-bet rules."""
    kind, street, _, n_outs, straight, why = assessment
    eff, villain, bb = ctx.get("eff"), ctx.get("villain"), ctx.get("bb")
    cap_eff = eff if eff else ctx.get("eff_low")
    shown = ctx.get("shown_call")
    to = shown if limits.valid_amount(shown, positive=True) and shown > call else call
    before = max(pot - to, 0)
    price = call / (pot + call) if pot + call else 1.0
    short_upper = limits.short_stack_upper(ctx, hole, board, opponents, before, call)
    committed = (eff is not None and eff <= before) or short_upper is not None
    if short_upper is not None:
        why += f" short stack upper{short_upper}"
    limit_chips = ranges.ONE_PAIR_MAX_BB * bb if bb else float("inf")
    cheap_low = not eff and price <= CHEAP_PAIR_CALL_PRICE
    pair_limit_chips = limit_chips
    if cap_eff and not cheap_low:
        limit_chips = min(limit_chips, cap_eff / 3)
        if not lower_bound_lifts_call(eff, ctx):
            pair_limit_chips = limit_chips
    draw_affordable = call <= pair_limit_chips or committed
    lifted = short_depth_limit(kind, street, call, before, ctx)
    short_depth = None
    if not draw_affordable and lifted is not None and call <= lifted[0]:
        draw_affordable, short_depth = True, lifted[1]
    board_top = max(hand_codes.RV[c[0]] for c in board)
    overpair = hole[0][0] == hole[1][0] and hand_codes.RV[hole[0][0]] > board_top
    return dict(
        kind=kind,
        street=street,
        n_outs=n_outs,
        straight=straight,
        why=why,
        eff=eff,
        villain=villain,
        to=to,
        before=before,
        price=price,
        committed=committed,
        affordable=call <= limit_chips or committed,
        draw_affordable=draw_affordable,
        overpair=overpair,
        pair_limit=pair_limit_chips,
        short_depth=short_depth,
        pair_affordable=draw_affordable or _overpair_within_pot(call, overpair, before),
        second_middle_barrel=(
            kind == "pair_mid"
            and street == "turn"
            and ctx.get("prev_street_action") == "call"
        ),
    )


def _facing_strong(hole, board, call, pot, opponents, ctx, terms, bet):
    """A strong hand raises for value or calls."""
    why, to = terms["why"], terms["to"]
    if terms["street"] != "river":
        if ctx.get("raised_this_street"):
            return "call", why + " no repeat raise", 0
        weak = weak_strong_raise(hole, board, ctx)
        if weak is not None:
            return "call", why + weak, 0
        if bottom_two_pair_call(hole, board, call, pot, opponents, ctx):
            return "call", why + " bottom two pair multiway", 0
        if non_nut_flush_turn_call(hole, board, call, pot, opponents, ctx):
            return "call", why + " non-nut flush after paid flop raise", 0
        if hand_eval.flush_turn_beats_made(hole, board):
            return "call", why + FLUSH_TURN_NO_RAISE, 0
        size = max(3 * to, to + int((pot + call) * STRONG_VALUE_RAISE_POT_SHARE))
        marker = STRONG_VALUE_RAISE_FLOOR if size > 3 * to else ""
        return bet(why + " raise for value" + marker, size)
    if (
        not ctx.get("raised_this_street")
        and hand_eval.unbeatable(hole, board)
        and hand_eval.best(hole + board) > hand_eval.best(board)
    ):
        return bet(
            why + " river nuts raise for value",
            max(int(to * 2.5), int(pot * 0.75)),
        )
    trips_fold = river_trips_board_fold(hole, board, call, ctx, terms)
    if trips_fold is not None:
        return "fold", why + trips_fold, 0
    made = hand_eval.best(hole + board)[0]
    if (
        made >= 3
        and (made >= 6 or not hand_eval.scary(board))
        and terms["villain"] != "nit"
        and not ctx.get("raised_this_street")
    ):
        low = river_low_full_house(hole, board, terms["villain"])
        if low is not None:
            return "call", why + low, 0
        size = int(to * 2.5)
        reason = why + " river raise for value"
        if made >= 6:
            target = max(size, int(pot * RIVER_FULL_HOUSE_RAISE_POT_SHARE))
            if target > size:
                reason += " pot-sized"
            size = target
        return bet(reason, size)
    return "call", why, 0


RIVER_NUTS_RERAISE_ALLIN = " river nuts reraise allin"
RIVER_NUTS_RERAISE_CALL = " river nuts reraise call after attempt"


def river_nuts_reraise(hole, board, call, opponents, ctx, terms):
    """All-in over a raise of our delivered river bet with the absolute nuts (agreed 2026-12-05).

    No two unseen cards beat the hand and it improves on the board, so the All-in risks at most a
    split, and a fold of the raiser wins the same pot as our Call. Checked before the strength
    classes: a kicker to board quads is the nuts outside 'strong'. The frame's bets must prove the
    raise: a positive debt (owed_low..owed_high) that holds the Call price. The target is our whole proven
    stack plus our bet: the panel's Max covers a shorter raiser, its All-in a deeper one, so the
    raiser's own stack may stay unread. One opponent, our stack and bet read, no money conflict and
    no all-in sign (raise_allin_proof included); our total must top the raise. One attempt per
    street, then the Call; the executor keeps the Call when the panel cannot open (call_fallback)."""
    if not (
        ctx.get("raised_this_street")
        and ctx.get("bet_delivered_this_street")
        and hand_eval.unbeatable(hole, board)
        and hand_eval.best(hole + board) > hand_eval.best(board)
    ):
        return None
    stack, ours = ctx.get("hero_stack_low"), ctx.get("hero_bet_low")
    low, high = ctx.get("owed_low"), ctx.get("owed_high")
    if (
        opponents != 1
        or ctx.get("villain_allin")
        or ctx.get("all_in_signal")
        or ctx.get("raise_allin_proof")
        or ctx.get("amount_conflict")
        or ctx.get("hero_stack_conflict")
        or not limits.valid_amount(call, positive=True)
        or not limits.valid_amount(stack, positive=True)
        or not limits.valid_amount(ours, positive=True)
        or not limits.valid_amount(low, positive=True)
        or not limits.valid_amount(high, positive=True)
        or not low <= call <= high
        or stack + ours <= terms["to"]
    ):
        return None
    if ctx.get("allin_attempted_this_street"):
        return "call", terms["why"] + RIVER_NUTS_RERAISE_CALL, 0
    return "allin", terms["why"] + RIVER_NUTS_RERAISE_ALLIN, stack + ours


def _left_for_good(record):
    """The seat is empty on the last snapshot, or its player holds no cards, shows no all-in badge and
    has chips: a new player. One missed frame of a live opponent also looks like a departure."""
    if not record or all(
        record.get(field) is None for field in ("cards", "badge", "bet", "stack")
    ):
        return True
    return (
        record.get("cards") is False
        and record.get("badge") != "allin"
        and limits.valid_amount(record.get("stack"), positive=True)
    )


def _second_opponent_known(ctx):
    """The range model or the pots name an opponent besides the lone one we count."""
    money = ctx.get("pots") or {}
    others = set(money.get("all_in") or ()) - {"ME", *ctx["raise_allin_kinds"]}
    return bool(others or (ctx.get("equity") or {}).get("roster_conflict"))


def _third_player_possible(ctx):
    """An unknown roster in which some seat is not explained by a fold, a departure or a seating after
    the deal (agreed 2026-12-29). A departure must be _left_for_good. Without a snapshot nothing is
    explained."""
    if not participants_unknown(ctx.get("equity") or {}):
        return False
    events = ctx.get("history_events") or ()
    seats = next(
        (e.get("seats", {}) for e in reversed(events) if e.get("type") == "snapshot"),
        None,
    )
    if seats is None:
        return True
    held = history_events.held_seats(events)
    explained = {"ME", *ctx["raise_allin_kinds"]}
    explained |= {seat for seat, rec in seats.items() if rec.get("badge") == "fold"}
    for event in events:
        seat, reason = event.get("seat"), event.get("reason")
        if (
            (event.get("type") == "action" and event.get("action") == "fold")
            or (
                event.get("type") == "gap"
                and reason == "seat_left"
                and _left_for_good(seats.get(seat))
            )
            or (
                event.get("type") == "gap"
                and reason == "seat_joined"
                and seat not in held
            )
        ):
            explained.add(seat)
    return bool((held | seats.keys()) - explained)


def _proven_debt(call, opponents, ctx):
    """The upper bound of a lone opponent's bet, or None when a call may not be widened: a
    raise of our chips, a nit, a regular or an unconfirmed player, a possible third player, unread or
    disputed amounts (agreed 2026-12-29)."""
    owed = ctx.get("owed_high")
    if (
        opponents != 1
        or our_chips_raised(ctx)
        or raiser_refused(ctx, opponents)
        or _second_opponent_known(ctx)
        or _third_player_possible(ctx)
        or not limits.valid_amount(ctx.get("bb"), positive=True)
        or not limits.valid_amount(owed, positive=True)
        or ctx.get("amount_conflict")
        or ctx.get("hero_stack_conflict")
        or ctx.get("pot_conflict")
    ):
        return None
    return max(call, owed)


def last_chips_call(hole, board, call, pot, opponents, ctx, terms):
    """The reason suffix of a one-pair call against a lone opponent's last chips, or None (agreed
    2026-12-29, the flop limits 2026-12-30).

    Our stack must cover the debt, and the badge must stand on the top bet; on the flop a proof that he
    has less than a big blind behind (allin_proven) is enough. A range model that saw the bet and gives
    less than the price plus RANGE_CALL_MARGIN keeps the old decision."""
    debt = _proven_debt(call, opponents, ctx)
    if debt is None or not ctx.get("hero_covers") or not _covers_debt(ctx):
        return None
    price = debt / (pot + debt)
    badge = bool(ctx.get("villain_allin")) and ctx.get("allin_badge_max") is True
    if not (badge and _last_chips_fit(debt, price, ctx["bb"], terms)) and not (
        (badge or allin_proven(ctx, hole, board, opponents))
        and _flop_last_chips_fit(hole, board, debt, price, ctx["bb"], terms)
    ):
        return None
    win = range_equity(ctx.get("equity"), hole, board, chip_error=True)
    if win is not None and win < price + RANGE_CALL_MARGIN:
        return None
    return f"{LAST_CHIPS_CALL} price{price:.0%}"


def _last_chips_fit(debt, price, bb, terms):
    """Top pair and an overpair pay up to LAST_CHIPS_TOP_POT_SHARE of the pot before the bet, a middle
    pair by the price."""
    if terms["kind"] == "pair_top":
        return (
            debt <= LAST_CHIPS_TOP_MAX_BB * bb
            and debt <= terms["before"] * LAST_CHIPS_TOP_POT_SHARE
        )
    highest = (
        LAST_CHIPS_MIDDLE_RIVER_MAX_PRICE
        if terms["street"] == "river"
        else LAST_CHIPS_MIDDLE_MAX_PRICE
    )
    return (
        terms["kind"] == "pair_mid"
        and debt <= LAST_CHIPS_MIDDLE_MAX_BB * bb
        and price <= highest
    )


def _flop_last_chips_fit(hole, board, debt, price, bb, terms):
    """On the flop an overpair and top pair with a LAST_CHIPS_FLOP_KICKER or better pay more: against
    146 shown shoves of 20-60 big blinds they won 75% and 69% (agreed 2026-12-30). A lower pair with a
    flush draw has its own limits."""
    if terms["street"] != "flop":
        return False
    if terms["kind"] == "draw":
        return (
            debt <= LAST_CHIPS_PAIR_DRAW_MAX_BB * bb
            and price <= LAST_CHIPS_PAIR_DRAW_MAX_PRICE
            and _pair_with_flush_draw(hole, board)
        )
    return (
        terms["kind"] == "pair_top"
        and debt <= LAST_CHIPS_FLOP_MAX_BB * bb
        and price <= LAST_CHIPS_FLOP_MAX_PRICE
        and _strong_top_pair(hole, board, LAST_CHIPS_FLOP_KICKER)
    )


def _pair_with_flush_draw(hole, board):
    """A hole card paired with the board and both hole cards in a four-card flush draw."""
    return (
        hand_eval.own_pair_card(hole, board)
        and hand_eval.suits_on(board) == 2
        and hand_eval.flush_draw_higher(hole, board) is not None
    )


def second_barrel_max_price(hole, board, call, pot, opponents, ctx, kind):
    """The highest price top pair pays for a second barrel: SECOND_BARREL_CALL_MAX_PRICE for a proven
    heads-up bet up to SECOND_BARREL_CALL_MAX_BB, else SECOND_BARREL_MAX_PRICE (agreed 2026-12-29). A
    range model below the price plus RANGE_CALL_MARGIN keeps the lower limit."""
    debt = _proven_debt(call, opponents, ctx) if kind == "pair_top" else None
    if debt is None:
        return SECOND_BARREL_MAX_PRICE
    price = debt / (pot + debt)
    win = range_equity(ctx.get("equity"), hole, board, chip_error=True)
    if (
        debt > SECOND_BARREL_CALL_MAX_BB * ctx["bb"]
        or price > SECOND_BARREL_CALL_MAX_PRICE
        or (win is not None and win < price + RANGE_CALL_MARGIN)
    ):
        return SECOND_BARREL_MAX_PRICE
    return SECOND_BARREL_CALL_MAX_PRICE


def _facing_allin(hole, board, call, pot, opponents, ctx, terms):
    """Calls of an all-in: top pair against a raise of our bet or a covered all-in."""
    kind, villain, why = terms["kind"], terms["villain"], terms["why"]
    allin_raise = allin_raise_pair_call(
        hole, board, call, pot, kind, villain, opponents, ctx
    )
    if allin_raise is not None:
        return "call", why + allin_raise, 0
    if (
        ctx.get("villain_allin")
        and ctx.get("hero_covers")
        and not ctx.get("bet_delivered_this_street")
        and opponents == 1
        and villain != "nit"
        and limits.valid_amount(call, positive=True)
        and limits.valid_amount(pot, positive=True)
        and call <= terms["before"]
        and kind == "pair_top"
        and (
            terms["overpair"]
            or not hand_eval.weak_top_pair(hole, board)
            or villain in ("station", "maniac", None)
        )
    ):
        return "call", f"{why} vs allin price{terms['price']:.0%}", 0
    last_chips = last_chips_call(hole, board, call, pot, opponents, ctx, terms)
    if last_chips is not None:
        return "call", why + last_chips, 0
    return None


def _facing_committed_raise(hole, board, call, pot, opponents, ctx, terms):
    """Top pair shoves over a raise of our flop bet when the chips left fit into the pot."""
    shove = committed_raise_allin(
        hole, board, call, pot, terms["kind"], terms["villain"], opponents, ctx
    )
    if shove is None:
        return None
    action, suffix, amount = shove
    return action, terms["why"] + suffix, amount


def _facing_made_hand_calls(hole, board, call, pot, opponents, ctx, terms):
    """River nuts on board and a one-card flush that only a few hands beat."""
    why = terms["why"]
    if terms["street"] == "river" and hand_eval.unbeatable(hole, board):
        return "call", why + " unbeatable (at least a split)", 0
    flush_beaten = one_card_flush_beaten(
        hole, board, call, terms["before"], opponents, ctx
    )
    if flush_beaten is not None and terms["affordable"]:
        return "call", why + f" one-card flush beaten by {flush_beaten}", 0
    return None


def _dear_second_barrel(hole, board, ctx, terms):
    """One pair that called the flop faces a turn bet above SECOND_BARREL_MAX_PRICE without a draw."""
    made = hand_eval.best(hole + board)
    return (
        terms["street"] == "turn"
        and terms["kind"] in ("pair_top", "pair_scary")
        and not terms["overpair"]
        and made[0] <= 2
        and not (
            made[0] == 2 and set(made[1][:2]) <= {hand_codes.RV[h[0]] for h in hole}
        )
        and hand_eval.straight_flush_draw_outs(hole, board) < SECOND_BARREL_DRAW_OUTS
        and terms["villain"] != "maniac"
        and not terms["committed"]
        and not ctx.get("villain_allin")
        and ctx.get("prev_street_action") == "call"
        and not ctx.get("bet_delivered_this_street")
        and terms["price"] > SECOND_BARREL_MAX_PRICE
    )


def _facing_one_pair_folds(hole, board, call, pot, opponents, ctx, terms):
    """One pair folds to a second barrel, a raise behind our call or a raise of our bet."""
    kind, villain, why = terms["kind"], terms["villain"], terms["why"]
    price = terms["price"]
    if _dear_second_barrel(hole, board, ctx, terms) and price > second_barrel_max_price(
        hole, board, call, pot, opponents, ctx, kind
    ):
        return "fold", why + f" second barrel after flop call price{price:.0%}", 0
    if (
        kind in ("pair_top", "pair_mid", "pair_scary")
        and opponents >= 2
        and villain != "maniac"
        and ctx.get("called_this_street")
        and hand_eval.own_one_pair(hole, board)
        and not terms["straight"]
        and not terms["committed"]
        and not ctx.get("villain_allin")
        and price > MULTIWAY_RAISE_FOLD_MIN_PRICE
    ):
        return "fold", why + " raised after our multiway call", 0
    reason = _raise_fold_reason(hole, board, ctx, terms)
    if reason is None:
        return None
    cheap = cheap_raise_call(hole, board, call, pot, villain, ctx)
    if cheap is not None and _pair_affordable(ctx["owed_high"], terms):
        return (
            "call",
            why + CHEAP_RAISE_CALL + f" price{cheap:.1%} instead of" + reason,
            0,
        )
    return "fold", why + reason, 0


def _pair_affordable(amount, terms):
    """The one-pair limit of _facing_terms for another amount: the pair cap, a committed stack or an
    overpair within the pot before the bet plus the rounding tolerance."""
    return (
        amount <= terms["pair_limit"]
        or terms["committed"]
        or _overpair_within_pot(amount, terms["overpair"], terms["before"])
    )


def _overpair_within_pot(amount, overpair, before):
    """An overpair pays above the one-pair cap up to the pot before the bet plus the rounding tolerance
    of PAIR_TOP_MAX_POT_SHARE (agreed 2026-12-18)."""
    return overpair and amount <= before * PAIR_TOP_MAX_POT_SHARE


def _raise_fold_reason(hole, board, ctx, terms):
    """Why one pair folds to a raise of our bet: a weak kicker on the turn, a station's or a regular's
    raise."""
    kind, villain = terms["kind"], terms["villain"]
    if kind not in ("pair_top", "pair_scary") or not ctx.get(
        "bet_delivered_this_street"
    ):
        return None
    if (
        terms["street"] == "turn"
        and villain is None
        and hand_eval.weak_top_pair(hole, board)
    ):
        return " weak kicker raised on turn"
    if villain in ("station", "reg") and (
        kind == "pair_scary"
        or terms["price"] > STATION_RAISE_CALL_MAX_PRICE
        or (not terms["overpair"] and hand_eval.weak_top_pair(hole, board))
    ):
        return f" raised by {villain}"
    return None


def cheap_raise_call(hole, board, call, pot, villain, ctx):
    """The price of a one-pair call against a raise of our bet when it is cheap, or None (2026-12-04).

    The frame must show the raise: our bet above zero and every bettor strictly above it (hero_bet_low,
    owed_low). The Call label must lie within the debt the frame's bets prove (owed_low..owed_high)
    and the price uses its upper bound, so a misread label cannot make a big raise look cheap; the
    caller checks the one-pair cap against that bound too. Every seat with a bet on the frame needs
    its own profile (raise_allin_kinds holds only seats whose cards are read), and none of them may
    be a regular or a nit. Unread bets, disputed amounts and a range model that applied this street's
    raise and puts us below the price plus RANGE_CALL_MARGIN keep the fold (reviews 2026-12-04). Only a
    pair: a one-card straight or flush, which pair_scary also holds, keeps its fold."""
    kinds, bettors = ctx.get("raise_allin_kinds"), ctx.get("bettors")
    low, high = ctx.get("owed_low"), ctx.get("owed_high")
    if (
        hand_eval.best(hole + board)[0] > 2
        or villain in ("reg", "nit")
        or not isinstance(kinds, dict)
        or not isinstance(bettors, (list, tuple))
        or not bettors
        or any(seat not in kinds for seat in bettors)
        or any(kind in ("reg", "nit") for kind in kinds.values())
        or ctx.get("amount_conflict")
        or not limits.valid_amount(ctx.get("hero_bet_low"), positive=True)
        or not limits.valid_amount(low, positive=True)
        or not limits.valid_amount(high, positive=True)
        or not limits.valid_amount(call, positive=True)
        or not limits.valid_amount(pot, positive=True)
        or not low <= call <= high
    ):
        return None
    price = high / (pot + high)
    if price > CHEAP_PAIR_CALL_PRICE:
        return None
    result = ctx.get("equity")
    if _model_saw_raise(result, board):
        win = range_equity(result, hole, board, chip_error=True)
        if win is not None and win < price + RANGE_CALL_MARGIN:
            return None
    return price


def _model_saw_raise(result, board):
    """Whether the range model applied a raise or an all-in on this street."""
    street = {3: "flop", 4: "turn", 5: "river"}.get(len(board))
    assumptions = (result or {}).get("assumptions") or {}
    return any(
        e.get("street") == street and e.get("action") in ("raise", "allin")
        for a in assumptions.values()
        if isinstance(a, dict)
        for e in a.get("actions") or ()
    )


def small_bet_raise(hole, board, call, pot, opponents, ctx, terms):
    """(action, reason, amount) raising a bet of at most a third of the pot to two thirds of the pot
    after our call, else None (agreed with the user 2026-12-05, handoff items 1 and 4).

    A♥K♣ 05.12 on 2♣8♥K♥ only called Molo's 1000 into 11 450 three times and Molo showed K♠7♦;
    13.11-05.12 the pool folded 55% to a raise of a small bet and called 31%. Only the flop and the
    turn, top pair with an A/K kicker (J+ on the flop) or an overpair on a board without three of a suit, four to a
    straight (pair_top) or a pair, one to three opponents, each with a confirmed kind on this
    frame (raise_allin_kinds) and none a nit or a regular. Only the first
    bet we face on the street, proven on this frame (_small_bet_frame); not after our bet, raise or
    call, nor after a proven raise between opponents; no amount or Pot label conflict (reviews
    2026-12-05). An all-in sign or side pots keep the call unless the all-in is a third player's from an
    earlier street (bystander_allin). Kicker Q/J, bets of one big blind and
    the bystander were added with the user 2026-12-26: AA and AJs only called 2 BB into 17-21. A Q/J
    kicker needs more than half the pot behind the raise (_depth_limit) and calls on the turn, where two pair or better paid 13 of 18 raises. It only replaces a call (_facing_one_pair_calls_or_raise). The raise itself
    is sized on the current pot. With eff read a raise that would leave at most half the pot after
    it behind is an All-in (eff and a known eff_low at least a big blind, review 2026-12-05); with
    eff unread the raise must fit small_bet_raise_limit, which also caps the executor."""
    kinds, bb = ctx.get("raise_allin_kinds"), ctx.get("bb")
    to = terms["to"]
    street = {3: "flop", 4: "turn"}.get(len(board))
    if (
        street is None
        or terms["kind"] != "pair_top"
        or not _strong_top_pair(hole, board, _small_bet_kicker(street))
        or hand_eval.paired(board)
        or not 1 <= opponents <= SMALL_BET_RAISE_MAX_OPPONENTS
        or terms["villain"] in ("nit", "reg")
        or not isinstance(kinds, dict)
        or len(kinds) != opponents
        or any(k in ("nit", "reg", "unconfirmed") for k in kinds.values())
        or nit_in_hand(ctx)
        or not _small_bet_frame(call, pot, ctx)
        or ctx.get("raised_this_street")
        or ctx.get("bet_delivered_this_street")
        or ctx.get("called_this_street")
        or _all_in_stops_raise(ctx)
        or ctx.get("amount_conflict")
        or ctx.get("hero_stack_conflict")
        or ctx.get("pot_conflict")
        or history_events.raise_after_bet(ctx.get("history_events", ()), street)
        or not limits.valid_amount(bb, positive=True)
    ):
        return None
    size = to + int((pot + call) * SMALL_BET_RAISE_POT_SHARE)
    reason = terms["why"] + SMALL_BET_RAISE
    eff, eff_low = ctx.get("eff"), ctx.get("eff_low")
    after = pot + call + size - to
    cap = small_bet_raise_limit(hole, board, call, pot, ctx)
    if cap is not None and size > cap:
        return None
    if limits.valid_amount(eff, positive=True):
        if eff - size > after // 2:
            return "raise", reason, size
        if not limits.valid_amount(eff_low, positive=True) or min(eff, eff_low) < bb:
            return None
        return "allin", reason + " allin", eff
    return "raise", reason, size


def _depth_limit(call, pot, to, ctx):
    """The largest raise that leaves more than half the pot after it behind in our stack and in the
    shortest bettor's (tracking.bettor_depth); zero when either is unread (reviews 2026-12-26)."""
    depths = [ctx.get("hero_stack_low"), ctx.get("bettor_depth")]
    if limits.valid_amount(ctx.get("eff"), positive=True):
        depths.append(ctx["eff"])
    if not all(limits.valid_amount(depth) for depth in depths):
        return 0
    return max(0, (2 * min(depths) - (pot + call - to) - 1) // 3)


def _all_in_stops_raise(ctx):
    """An all-in that small_bet_raise cannot place: any sign of one except a third player's from an
    earlier street, proven on this frame (tracking.bystander_allin)."""
    if ctx.get("villain_allin") or ctx.get("top_bet_allin"):
        return True
    signal = ctx.get("all_in_signal") or (ctx.get("pots") or {}).get("required")
    return bool(signal) and ctx.get("bystander_allin") is not True


def _one_bet_level(bettors, ctx):
    """Every bettor's bet is the same first bet: above a big blind, or all of them one big blind."""
    if ctx.get("bets_below_blind") != 0:
        return False
    at_blind = ctx.get("bets_at_blind")
    if at_blind == 0:
        return ctx.get("single_raise") is True
    return at_blind == len(bettors) and ctx.get("bets_above_blind") == 0


def _small_bet_frame(call, pot, ctx):
    """This frame proves one first bet of at most a third of the pot before it (reviews 2026-12-05).

    Our own bet on the frame is zero (hero_bet_low) and every opponent's bet is one level
    (_one_bet_level): after the flop a bet of one big blind raised by another seat is a second
    level that single_raise, built for the blinds, does not see. The Call price lies within the debt the frame's bets prove (owed_low..owed_high), and the
    upper bound of the top bet stays within a third of the pot (its lower bound when rounded) less
    every bettor's bet at that bound."""
    bettors, top = ctx.get("bettors"), ctx.get("top_bet_high")
    low, high = ctx.get("owed_low"), ctx.get("owed_high")
    return (
        isinstance(bettors, (list, tuple))
        and bool(bettors)
        and _one_bet_level(bettors, ctx)
        and ctx.get("hero_bet_low") == 0
        and limits.valid_amount(call, positive=True)
        and limits.valid_amount(pot, positive=True)
        and limits.valid_amount(low, positive=True)
        and limits.valid_amount(high, positive=True)
        and low <= call <= high
        and limits.valid_amount(top, positive=True)
        and SMALL_BET_MAX_POT_SHARE * top <= pot - top * len(bettors)
    )


def _facing_one_pair_calls_or_raise(hole, board, call, pot, opponents, ctx, terms):
    """The one-pair call, raised by small_bet_raise only where the call stands: a bet above the
    one-pair call limit stays a fold (review 2026-12-05)."""
    decision = _facing_one_pair_calls(hole, board, call, pot, opponents, ctx, terms)
    if decision is None or decision[0] != "call":
        return decision
    if _dear_second_barrel(hole, board, ctx, terms):
        return "call", decision[1] + SECOND_BARREL_CALL, 0
    raised = small_bet_raise(hole, board, call, pot, opponents, ctx, terms)
    return decision if raised is None else raised


def small_bet_raise_limit(hole, board, call, pot, ctx):
    """The hard cap of small_bet_raise for the rule and the executor, or None without one.

    With eff unread it is min(40 BB, our stack), zero when that is unread, and a Q/J kicker keeps
    _depth_limit too. A raise panel without the slider may pick a preset up to 150% of the target
    (review 2026-12-05), so the cap the target was checked against goes to the executor."""
    caps = []
    if not limits.valid_amount(ctx.get("eff"), positive=True):
        own = ctx.get("hero_stack_low")
        caps.append(limits.one_pair_depth_limit(ctx.get("bb"), own) or 0)
    if not _strong_top_pair(hole, board, SMALL_BET_RAISE_KICKER):
        shown = ctx.get("shown_call")
        to = shown if limits.valid_amount(shown, positive=True) else call
        caps.append(_depth_limit(call, pot, max(to, call), ctx))
    return min(caps) if caps else None


def _small_bet_kicker(street):
    """The lowest kicker top pair raises a small bet with on this street."""
    return SMALL_BET_RAISE_FLOP_KICKER if street == "flop" else SMALL_BET_RAISE_KICKER


def _strong_top_pair(hole, board, lowest_kicker):
    """An overpair, or one pair of the board's top rank with at least the given kicker."""
    if not hand_eval.own_one_pair(hole, board):
        return False
    if hand_eval.is_overpair(hole, board):
        return True
    top = max(hand_codes.RV[c[0]] for c in board)
    ranks = [hand_codes.RV[c[0]] for c in hole]
    if ranks[0] == ranks[1] or top not in ranks:
        return False
    kicker = min(ranks) if max(ranks) == top else max(ranks)
    return kicker >= lowest_kicker


def _facing_one_pair_calls(hole, board, call, pot, opponents, ctx, terms):
    """Top pair and a scary-board pair call within their pot limits; a straight folds above them."""
    kind, villain, why = terms["kind"], terms["villain"], terms["why"]
    before, price = terms["before"], terms["price"]
    if (
        kind == "pair_top"
        and opponents == 1
        and terms["affordable"]
        and equity_can_authorize_call(ctx)
    ):
        win = range_equity(ctx.get("equity"), hole, board)
        if win is not None and win >= price + RANGE_CALL_MARGIN:
            return "call", why + f" range eq{win:.0%} price{price:.0%}", 0
    if kind == "pair_top":
        limit = before / 3 if villain == "nit" else before * PAIR_TOP_MAX_POT_SHARE
        if call <= limit and terms["pair_affordable"]:
            return "call", why, 0
        return "fold", why + (" vs nit" if villain == "nit" else " too big"), 0
    if kind == "pair_scary" and call <= before / 2 and terms["pair_affordable"]:
        return "call", why, 0
    if terms["straight"]:
        return "fold", why + " too big", 0
    return None


def _facing_middle_pair(hole, board, call, pot, opponents, ctx, terms):
    """Middle pair calls within its pot share; against a maniac it catches river bluffs. A raise of our
    second-pair flop bet is called only at the price of cheap_raise_call (agreed 2026-12-30)."""
    kind, street, why = terms["kind"], terms["street"], terms["why"]
    before, draw_affordable = terms["before"], terms["draw_affordable"]
    pair_mid_share = (
        PAIR_MID_MAX_POT_SHARE if opponents == 1 else PAIR_MID_MULTIWAY_MAX_POT_SHARE
    )
    if (
        kind == "pair_mid"
        and street != "river"
        and opponents <= 2
        and call <= before * pair_mid_share
        and draw_affordable
        and not terms["second_middle_barrel"]
    ):
        if not (ctx.get("second_pair_bet") and our_chips_raised(ctx)):
            return "call", why, 0
        cheap = cheap_raise_call(hole, board, call, pot, terms["villain"], ctx)
        if cheap is not None and _pair_affordable(ctx["owed_high"], terms):
            return "call", why + CHEAP_RAISE_CALL + f" price{cheap:.1%}", 0
    if (
        kind == "pair_mid"
        and street == "river"
        and call <= before * PAIR_MID_RIVER_POT_SHARE
        and draw_affordable
    ):
        return "call", why + " small river bet", 0
    if (
        terms["villain"] == "maniac"
        and opponents == 1
        and call <= before * PAIR_MID_MAX_POT_SHARE
        and draw_affordable
        and kind == "pair_mid"
        and street == "river"
    ):
        return "call", why + " bluff-catch", 0
    return None


def _facing_draws(hole, board, call, pot, opponents, ctx, terms):
    """A combo draw check-raises; draws call by their exact odds or the flop draw prices."""
    street, n_outs, villain, why = (
        terms["street"],
        terms["n_outs"],
        terms["villain"],
        terms["why"],
    )
    eff, price, draw_affordable = terms["eff"], terms["price"], terms["draw_affordable"]
    semi_bluff = semi_bluff_check_raise(
        street, terms["kind"], n_outs, call, terms["before"], opponents, villain, ctx
    )
    if semi_bluff is not None:
        return "raise", why + f" outs{n_outs}{SEMI_BLUFF_CHECK_RAISE}", semi_bluff
    all_in_call = eff is not None and call >= eff
    draw_total = draw_outs(hole, board, n_outs, opponents)
    if all_in_call and street == "flop":
        max_price = draw_equity(draw_total, board, 2)
    else:
        max_price = draw_call_price(
            hole, board, n_outs, draw_total, opponents, villain, ctx
        )
    if draw_total and price <= max_price and draw_affordable:
        return "call", why + f" draw{draw_total} price{int(price * 100)}%", 0
    clean_outs = n_outs - hand_eval.beaten_outs(hole, board)
    flop_draw = flop_draw_call(
        hole, board, street, clean_outs, price, opponents, villain, ctx
    )
    if flop_draw is not None and draw_affordable:
        return "call", why + flop_draw, 0
    return None


def _small_bet_hand(hole, board, terms):
    """Two overcards or an ace above the flop, or a middle pair facing a second barrel on the turn."""
    if terms["street"] == "turn":
        return terms["second_middle_barrel"]
    if terms["street"] != "flop" or terms["kind"] != "weak":
        return False
    ours = [hand_codes.RV[c[0]] for c in hole]
    top = max(hand_codes.RV[c[0]] for c in board)
    return min(ours) > top or max(ours) == hand_codes.RV["A"] > top


def small_bet_call(hole, board, call, pot, opponents, ctx, terms):
    """The reason suffix of a call against a lone opponent's small bet, or None (agreed 2026-12-29).

    The debt's upper bound must cost at most SMALL_BET_CALL_MAX_PRICE and SMALL_BET_CALL_MAX_BB; a range
    model that saw the bet and gives less than the price plus RANGE_CALL_MARGIN keeps the fold. Never
    against a maniac (agreed 2026-12-18)."""
    debt = _proven_debt(call, opponents, ctx)
    if debt is None or not _small_bet_hand(hole, board, terms):
        return None
    if "maniac" in (ctx.get("villain"), *ctx["raise_allin_kinds"].values()):
        return None
    price = debt / (pot + debt)
    win = range_equity(ctx.get("equity"), hole, board, chip_error=True)
    if (
        price > SMALL_BET_CALL_MAX_PRICE
        or debt > SMALL_BET_CALL_MAX_BB * ctx["bb"]
        or (win is not None and win < price + RANGE_CALL_MARGIN)
    ):
        return None
    return f"{SMALL_BET_CALL} price{price:.0%}"


def _facing_cheap_calls(hole, board, call, pot, opponents, ctx, terms):
    """Cheap calls by price, range equity or our own pair card."""
    villain, why, price, affordable = (
        terms["villain"],
        terms["why"],
        terms["price"],
        terms["affordable"],
    )
    if (
        price <= CHEAP_CALL_PRICE
        and affordable
        and hand_eval.has_cheap_call_hand(hole, board)
    ):
        return "call", why + f" cheap price{price:.1%}", 0
    second_middle_pair = terms["second_middle_barrel"] or (
        hand_eval.classify(hole, board) == "pair_mid"
        and terms["street"] == "turn"
        and ctx.get("prev_street_action") == "call"
    )
    cheap_equity = (
        cheap_equity_call(hole, board, price, opponents, ctx)
        if affordable and not second_middle_pair
        else None
    )
    if cheap_equity is not None:
        return "call", why + cheap_equity, 0
    model = ctx.get("equity") or {}
    if (
        price <= CHEAP_CALL_WIDE_PRICE
        and affordable
        and not second_middle_pair
        and hand_eval.has_cheap_call_hand(hole, board)
        and not ctx.get("bet_delivered_this_street")
        and villain != "nit"
        and not model.get("known")
        and not participants_unknown(model)
    ):
        return "call", why + f" cheap wide price{price:.1%}", 0
    if (
        price <= CHEAP_PAIR_CALL_PRICE
        and affordable
        and not second_middle_pair
        and hand_eval.own_pair_card(hole, board)
        and villain != "nit"
        and not nit_in_hand(ctx)
        and not ctx.get("bet_delivered_this_street")
    ):
        return "call", why + f" cheap pair price{price:.1%}", 0
    small_bet = small_bet_call(hole, board, call, pot, opponents, ctx, terms)
    return None if small_bet is None else ("call", why + small_bet, 0)


def _high_pair(hole, board):
    """A pocket pair above the board's second rank, or a hole card paired with one of its two highest."""
    ranks = sorted({hand_codes.RV[c[0]] for c in board}, reverse=True)[:2]
    ours = [hand_codes.RV[c[0]] for c in hole]
    if ours[0] == ours[1]:
        return ours[0] > ranks[-1]
    return any(rank in ranks for rank in ours)


def _pair_draw_outs(hole, board):
    """Straight and flush outs beside a pair, without full houses and beaten straights; 0 for a one-card
    flush draw with more than PAIR_DRAW_MAX_HIGHER unseen higher cards."""
    higher = hand_eval.flush_draw_higher(hole, board)
    one_card = hand_eval.suits_on(board) >= 3
    if one_card and higher is not None and higher > PAIR_DRAW_MAX_HIGHER:
        return 0
    return hand_eval.straight_flush_draw_outs(hole, board) - hand_eval.beaten_outs(
        hole, board
    )


def _facing_pair_draw(hole, board, call, pot, opponents, ctx, terms):
    """A high pair with a draw calls a lone opponent's turn bet up to half the pot (agreed 2026-12-29).

    The pair's showdown value and the draw pay together what neither pays alone. The debt's upper bound
    must cost at most PAIR_DRAW_CALL_MAX_PRICE and PAIR_DRAW_CALL_MAX_BB, _pair_draw_outs must reach
    PAIR_DRAW_MIN_OUTS, and a range model below the price plus RANGE_CALL_MARGIN keeps the fold."""
    debt = _proven_debt(call, opponents, ctx)
    if debt is None or terms["street"] != "turn" or not _high_pair(hole, board):
        return None
    if _pair_draw_outs(hole, board) < PAIR_DRAW_MIN_OUTS:
        return None
    price = debt / (pot + debt)
    win = range_equity(ctx.get("equity"), hole, board, chip_error=True)
    if (
        price > PAIR_DRAW_CALL_MAX_PRICE
        or debt > PAIR_DRAW_CALL_MAX_BB * ctx["bb"]
        or (win is not None and win < price + RANGE_CALL_MARGIN)
    ):
        return None
    return "call", terms["why"] + f"{PAIR_DRAW_CALL} price{price:.0%}", 0


def _top_pair(hole, board):
    """A hole card paired with the board's highest rank, or a pocket pair above it."""
    top = max(hand_codes.RV[c[0]] for c in board)
    ours = [hand_codes.RV[c[0]] for c in hole]
    return top in ours or (ours[0] == ours[1] and ours[0] > top)


def checked_river_call(hole, board, call, pot, opponents, ctx, terms):
    """The reason suffix of a call on the river after our checks on the turn and the river, or None
    (agreed 2026-12-29).

    The pool bets worse hands into two checks. Top pair or an overpair pays up to the pot, a second pair
    up to CHECKED_RIVER_SECOND_POT_SHARE of it, both within CHECKED_RIVER_MAX_BB by the debt's upper
    bound. Four cards to a flush or a straight and a range model below the price plus
    RANGE_CALL_MARGIN keep the fold."""
    debt = _proven_debt(call, opponents, ctx)
    if (
        debt is None
        or terms["street"] != "river"
        or ctx.get("prev_street_action") != "check"
        or not ctx.get("checked_this_street")
        or not hand_eval.own_one_pair(hole, board)
        or not _high_pair(hole, board)
        or hand_eval.board_beats_made(hole, board)
    ):
        return None
    top = _top_pair(hole, board)
    share = CHECKED_RIVER_TOP_POT_SHARE if top else CHECKED_RIVER_SECOND_POT_SHARE
    price = debt / (pot + debt)
    win = range_equity(ctx.get("equity"), hole, board, chip_error=True)
    if (
        debt > share * terms["before"]
        or debt > CHECKED_RIVER_MAX_BB * ctx["bb"]
        or (win is not None and win < price + RANGE_CALL_MARGIN)
    ):
        return None
    return f"{CHECKED_RIVER_CALL} price{price:.0%}"


def _next_card_chance(hole, board):
    """The chance that the next card pairs one of our two overcards or completes our draw; 0 without two
    overcards, on three cards of a suit or four to a straight."""
    top = max(hand_codes.RV[c[0]] for c in board)
    if min(hand_codes.RV[c[0]] for c in hole) <= top or hand_eval.scary(board):
        return 0.0
    ranks = {c[0] for c in hole}
    seen = {*hole, *board}
    unseen = [c for c in hand_eval.DECK if c not in seen]
    good = set(hand_eval.out_cards(hole, board))
    good |= {c for c in unseen if c[0] in ranks}
    return len(good) / len(unseen)


def _cheap_showdown_hand(hole, board):
    """Two overcards or an ace above the river board, without four cards to a flush or a straight."""
    top = max(hand_codes.RV[c[0]] for c in board)
    ours = [hand_codes.RV[c[0]] for c in hole]
    high = min(ours) > top or max(ours) == hand_codes.RV["A"] > top
    return high and not hand_eval.board_beats_made(hole, board)


def _reraised_pot_max_price(hole, board, debt, bb):
    """The dearest price of raised_pot_call: the next card's chance, on the river a cheap showdown."""
    if len(board) < 5:
        return _next_card_chance(hole, board)
    if debt > RERAISED_POT_RIVER_MAX_BB * bb or not _cheap_showdown_hand(hole, board):
        return 0.0
    return RERAISED_POT_RIVER_MAX_PRICE


def _bettor_unconfirmed(kinds, bettors):
    """A bettor whose label or cards are unread may be a nit; without the bettors every opponent is one."""
    return any(
        kinds.get(seat, "unconfirmed") == "unconfirmed" for seat in bettors or kinds
    )


def raised_pot_call(hole, board, call, pot, opponents, ctx, terms):
    """The reason suffix of a cheap call after our preflop raise, or None (agreed 2026-12-30).

    Against any number of opponents, a maniac and a regular included. On the flop and the turn the debt's
    upper bound must cost no more than _next_card_chance: the call pays without seeing the river. On the
    river, only after our own 3-bet or 4-bet, it buys a cheap showdown. A nit, an unconfirmed bettor, an
    unclear roster, a raise of our chips and disputed amounts keep the fold, as does a range model below
    the price, before the river plus RANGE_CALL_MARGIN."""
    kinds = ctx.get("raise_allin_kinds")
    owed = ctx.get("owed_high")
    reraised = ctx.get("reraised_preflop") is True
    if (
        not (reraised or ctx.get("raised_preflop") is True)
        or (terms["street"] == "river" and not reraised)
        or terms["kind"] != "weak"
        or our_chips_raised(ctx)
        or not isinstance(kinds, dict)
        or len(kinds) != opponents
        or "nit" in (ctx.get("villain"), *kinds.values())
        or _bettor_unconfirmed(kinds, ctx.get("bettors"))
        or _second_opponent_known(ctx)
        or _third_player_possible(ctx)
        or not limits.valid_amount(ctx.get("bb"), positive=True)
        or not limits.valid_amount(owed, positive=True)
        or ctx.get("amount_conflict")
        or ctx.get("hero_stack_conflict")
        or ctx.get("pot_conflict")
    ):
        return None
    debt = max(call, owed)
    price = debt / (pot + debt)
    margin = 0 if terms["street"] == "river" else RANGE_CALL_MARGIN
    win = range_equity(ctx.get("equity"), hole, board, chip_error=True)
    if price > _reraised_pot_max_price(hole, board, debt, ctx["bb"]) or (
        win is not None and win < price + margin
    ):
        return None
    marker = RERAISED_POT_CALL if reraised else RAISED_POT_CALL
    return f"{marker} price{price:.0%}"


def range_equity(result, hole, board, *, chip_error=False, finished=()):
    """Our equity against the range model less two standard errors, or None. Only when every opponent's
    range already applied a bet or call on this street and skipped none: without that it is close to
    random hands (10:27 AhJc's 43.9% had no villain action). Seats in `finished`, all-in before this
    street, cannot act on it (review 2026-12-26)."""
    if not result or len(board) not in (3, 4, 5):
        return None
    street = {3: "flop", 4: "turn", 5: "river"}[len(board)]
    seen = result.get("assumptions") or {}
    if not seen or any(
        a.get("skipped")
        or not any(e.get("street") == street for e in a.get("actions") or ())
        for seat, a in seen.items()
        if seat not in finished
    ):
        return None
    return _model_low(result, hole, board, chip_error=chip_error)
