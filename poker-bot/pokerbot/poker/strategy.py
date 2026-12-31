"""Decision rules. Cards are strings like 'Ah', 'Td'. Returns one of: fold, check, call, raise, allin."""

import math
from typing import NamedTuple, Optional

from pokerbot.poker import (
    facing_bet,
    four_bet,
    hand_codes,
    hand_eval,
    history_events,
    limits,
    postflop_history,
    preflop,
    ranges,
)

LIMP_CALL = hand_codes.expand("22+, 54s, 65s, 76s, 87s, 98s, T9s, JTs, QJs, KQs")
CBET_AIR_MIN_RANK = hand_codes.RV["Q"]
BLUFF_POT_SHARE = 0.75
DRY_BOARD_BET_SHARE = 2 / 3
AIR_CBET_FLOOR = " size floor"

WET_AIR_CBET = " wet board air"

WET_AIR_CBET_POT_SHARE = 2 / 3
AIR_CBET_UNKNOWN_REASONS = preflop.UNKNOWN_REASONS
RIVER_HU_VALUE_SHARE = 0.5
RIVER_LOOSE_VALUE_SHARE = 1.25
RIVER_STRAIGHT_BOARD_VALUE_SHARE = 0.5
BLUFF_CBET = " bluff c-bet"
STRONG_MULTIWAY_BET_SHARE = 0.75
STRONG_PAIR_MIN_OPPONENTS = 4
RIVER_RAISE_NON_NUT_MAX_PRICE = 0.20
RIVER_RAISE_MADE_MAX_PRICE = 0.10
RIVER_RAISE_MADE_MIN_BEATERS = 10
RIVER_RAISE_ONE_PAIR_PAIRED_MAX_PRICE = 0.20
RIVER_RAISE_ONE_PAIR_UNPAIRED_MAX_PRICE = 0.30
RIVER_OVERCALL_ONE_PAIR_MAX_PRICE = 0.10
FLUSH_TURN_RAISE_FOLD = "flush turn raise fold"
FLUSH_TURN_RAISE_MAX_PRICE = {
    hand_eval.TWO_PAIR_RANK: 0.20,
    hand_eval.TRIPS_RANK: 0.30,
    hand_eval.STRAIGHT_RANK: 0.20,
}
RIVER_RAISE_BEATEN_FOLD = " river raise beaten fold"
RIVER_RAISE_BEATEN_FOLD_SHARE = 0.15
RIVER_RAISE_BEATEN_FOLD_MAX_PRICE = 0.20


def open_range(pos, size):
    """Opening range for a position; falls back to the user's chart when position is unknown."""
    if pos is None:
        return preflop.OPEN_RAISE
    table = ranges.OPEN_9MAX if size == 9 else ranges.OPEN_6MAX
    key = {"EP": "EP" if size == 9 else "UTG", "UTG": "UTG" if size != 9 else "EP"}.get(
        pos, pos
    )
    if key == "BB":
        return preflop.OPEN_RAISE
    return table.get(key, preflop.OPEN_RAISE)


def sized_open(why, raise_to, bb):
    """Our open above 3bb sized by the table read (3.5bb loose table, 5bb loose callers), not an
    isolation over limpers: only such an open scales the later 3-bet answer (open_scale)."""
    if not limits.valid_amount(bb, positive=True) or not limits.valid_amount(
        raise_to, positive=True
    ):
        return False
    return preflop.LOOSE_CALLERS in why or (
        preflop.LOOSE_TABLE in why and raise_to < 4 * bb
    )


LIMP_CALL_REASONS = (
    preflop.LIMP_COMPLETE,
    " overlimp small pair",
    " overlimp suited",
    preflop.LIMP_EDGE,
)


def four_bet_flop(hole, board, call, pot, bb, aggressor, opponents, ctx):
    """Only a proven HU 4-bet pot with known SPR below one commits on the flop."""
    eff = ctx.get("eff")
    if not (
        len(board) == 3
        and aggressor
        and opponents == 1
        and limits.valid_amount(eff, positive=True)
        and limits.valid_amount(pot, positive=True)
        and ctx.get("four_bet_current", True)
    ):
        return None
    if four_bet.MONEY_CONFLICTS & set((ctx.get("pots") or {}).get("reasons", ())):
        return None
    shown = ctx.get("shown_call")
    to = shown if limits.valid_amount(shown) and shown > call else call
    before = pot - to
    if before <= 0 or eff >= before:
        return None
    evidence = four_bet.preflop_context(ctx.get("history_events", ()), bb)
    if not evidence or evidence["level"] != 3 or evidence["last"]["seat"] != "ME":
        return None
    kind = hand_eval.classify(hole, board)
    value = kind in ("pair_top", "strong")
    if call > 0:
        return ("call", "4bet flop commit value", 0) if value else None
    ak_unpaired = (
        hand_codes.hand_code(*hole) in ("AKo", "AKs")
        and hand_eval.board_category(board) <= 1
        and not {c[0] for c in hole} & {c[0] for c in board}
    )
    if not (value or ak_unpaired):
        return None
    acted = any(
        e.get("street") == "flop"
        and (
            e.get("type") == "input_sent"
            and e.get("action") in ("check", "raise", "allin", "open_raise_panel")
            or e.get("type") == "action"
            and e.get("seat") == "ME"
            and e.get("action") in ("check", "bet", "raise", "call")
        )
        for e in ctx.get("history_events", ())
    )
    if ctx.get("raised_this_street") or ctx.get("checked_this_street") or acted:
        return "check", "4bet flop commit no repeat", 0
    return "allin", "4bet flop commit " + ("value" if value else "AK"), eff


SEMI_BLUFF = " semi-bluff"
SPR_COMMIT = " spr commit"
TURN_BARREL = " turn barrel"
NO_SECOND_BLUFF = " no second bluff"
TURN_PROBE = " turn probe semi-bluff"
RIVER_BLUFF = " river bluff"
RIVER_DELAYED_BLUFF = RIVER_BLUFF + " after checked turn"
TURN_SCARE_BLUFF = " turn scare bluff"
TURN_SCARE_POT_SHARE = 0.5
TURN_SCARE_REFUSED = " turn scare refused"
RIVER_BLUFF_POT_SHARE = 0.5
MULTIWAY_DRAW = " multiway draw bet"
MULTIWAY_DRAW_POT_SHARE = 2 / 3
FLOAT_FIRST_CALLS = (
    facing_bet.SMALL_BET_CALL,
    facing_bet.RAISED_POT_CALL,
    facing_bet.RERAISED_POT_CALL,
)
SECOND_PAIR_BET = " second pair value"
SECOND_PAIR_BET_POT_SHARE = 0.5
CHECK_TO_RAISER = " check to raiser"
SHORT_STACK_COMMIT = SPR_COMMIT + " short stack"
SHORT_STACK_POT_SHARE = 3
NOT_VALUE_MARKERS = (
    BLUFF_CBET,
    SEMI_BLUFF,
    TURN_BARREL,
    TURN_PROBE,
    TURN_SCARE_BLUFF,
    RIVER_BLUFF,
    MULTIWAY_DRAW,
)


def limit_depth(eff, eff_low, bb=None, own=None):
    """The depth a limit may use: the read eff, else eff_low only above the absolute limit.

    eff_low only says "at least": 13-18.11 a short lower bound shrank 13 of 17 top-pair bets below
    30% of the pot (1385 into 112500), and with depth read from every frame it would check value
    bets and fold cheap calls. A bound at or below min(40 BB, our stack) counts as an unknown depth,
    so no limit is tighter than the unknown-depth one (agreed 2026-11-18). With that limit unread
    the bound alone still counts. A read eff, even an invalid one, is never replaced."""
    if eff is not None:
        return eff
    if eff_low is None:
        return None
    limit = limits.one_pair_depth_limit(bb, own)
    if (
        limit is not None
        and limits.valid_amount(eff_low, positive=True)
        and eff_low <= limit
    ):
        return None
    return eff_low


def own_pair_bet_cap(eff, eff_low, bb, own):
    """The executor's final cap for a bet with our own one pair: half of limit_depth, or None.

    17.11 17:13 AsKh on Kd-2s-4c bet 1385 into 112500 to half of a remembered 4375 (2026-11-18)."""
    depth = limit_depth(
        eff if limits.valid_amount(eff, positive=True) else None, eff_low, bb, own
    )
    if limits.valid_amount(depth, positive=True) and depth >= 2:
        return depth // 2
    return None


def postflop_pair_size_cap(
    hole, board, pot_low, bb, stack_behind, aggressor, opponents, *, pot_upper
):
    """Limit an already selected free, ordinary one-pair bet (2026-11-25)."""
    if len(board) not in (3, 4) or not limits.valid_amount(pot_low, positive=True):
        return None
    if not limits.valid_amount(bb, positive=True):
        return None
    if (
        len(board) == 3
        and opponents == 1
        and aggressor
        and pot_low >= 20 * bb
        and limits.valid_amount(stack_behind, positive=True)
        and limits.valid_amount(pot_upper, positive=True)
        and stack_behind >= 2 * pot_upper
    ):
        divisor = 3
    elif opponents >= 2 and pot_low >= 10 * bb:
        divisor = 2
    else:
        return None
    if hand_eval.straight_flush_draw_outs(hole, board) >= 8:
        return None
    return pot_low // divisor


POT_CONTROL_SHARE_LOOSE = 0.75
POT_CONTROL_SHARE_UNKNOWN = 2 / 3
POT_CONTROL_SHARE_CAREFUL = 0.5


def careful_villain(villain):
    """Opponents against whom one pair keeps the old half-pot, a-third-of-depth pot control."""
    return villain in ("nit", "reg")


def pot_control_share(board, villain):
    """The pot share of one pair's flop/turn bet against `villain` (see POT_CONTROL_SHARE_*)."""
    if careful_villain(villain):
        return POT_CONTROL_SHARE_CAREFUL
    if villain in ("station", "maniac") or hand_eval.draw_board(board):
        return POT_CONTROL_SHARE_LOOSE
    return POT_CONTROL_SHARE_UNKNOWN


def board_beats_hand(hole, board, villain):
    """board_beats_made, or trips on the board without our full house except against a maniac,
    who bets and raises wide (agreed 2026-12-19)."""
    return hand_eval.board_beats_made(hole, board) or (
        villain != "maniac" and hand_eval.trips_board_beats_made(hole, board)
    )


def river_raise_board_beats_fold(hole, board, call, ctx):
    """A strong hand downgraded on a four-flush/four-straight/trips river (board_beats_hand) folds to any
    raise of our delivered bet, whoever raises and at any price (agreed 2026-11-18). It runs with
    the other river vetoes, before the equity call and the all-in equity fallback (review)."""
    if (
        len(board) != 5
        or call <= 0
        or not ctx.get("bet_delivered_this_street")
        or hand_eval.classify(hole, board) != "strong"
        or not board_beats_hand(hole, board, ctx.get("villain"))
        or hand_eval.unbeatable(hole, board)
    ):
        return None
    return "fold", "strong river board beats strong raised", 0


def river_raise_one_pair_fold(hole, board, call, pot, ctx):
    """Veto expensive river raise calls with a pair made using our own cards."""
    if (
        len(board) != 5
        or call <= 0
        or ctx.get("villain") == "maniac"
        or not facing_bet.river_raise_source(ctx)
        or not hand_eval.own_one_pair(hole, board)
    ):
        return None
    is_paired = hand_eval.paired(board)
    limit = (
        RIVER_RAISE_ONE_PAIR_PAIRED_MAX_PRICE
        if is_paired
        else RIVER_RAISE_ONE_PAIR_UNPAIRED_MAX_PRICE
    )
    price = call / (pot + call) if pot + call else 1.0
    if price <= limit:
        return None
    reason = "paired_board" if is_paired else "unpaired"
    return "fold", f"river raise one-pair fold price{price:.0%} ({reason})", 0


def river_pressure_one_pair_fold(hole, board, call, pot, bb, opponents, ctx):
    """On a dangerous river, respect a large lead after two paid bets or a second barrel."""
    if (
        len(board) != 5
        or opponents != 1
        or not limits.valid_amount(bb, positive=True)
        or not limits.valid_amount(pot, positive=True)
        or not limits.valid_amount(call, positive=True)
        or call < 10 * bb
        or 100 * call < 24 * (pot + call)
        or ctx.get("villain") == "maniac"
    ):
        return None
    money = ctx.get("pots") or {}
    cost, owed = money.get("call_cost"), money.get("street_call")
    if (
        money.get("known")
        and limits.valid_amount(cost)
        and (cost < call or (limits.valid_amount(owed) and cost < owed))
    ):
        return None
    high = max(hand_codes.RV[card[0]] for card in board)
    paired_high = sum(hand_codes.RV[card[0]] == high for card in board) >= 2
    flush_completed = (
        hand_eval.suits_on(board) >= 3 and hand_eval.suits_on(board[:4]) < 3
    )
    if not (paired_high or flush_completed) or not hand_eval.own_one_pair(hole, board):
        return None
    bettor = facing_bet.line_bettor(board, call, pot, ctx)
    if bettor is None:
        return None
    seat, label, (call_low, call_high), (_, pot_high) = bettor
    stack_low = ctx.get("hero_stack_low")
    if (
        (limits.valid_amount(stack_low) and stack_low < call_high)
        or call_low < 10 * bb
        or 100 * call_low < 24 * (pot_high + call_low)
    ):
        return None
    events = ctx["history_events"]
    if postflop_history.matched_wager(
        events, board[:4], board, seat, label, seat, "bet"
    ):
        line = "turn and river bets"
    elif postflop_history.matched_wager(
        events, board[:4], board, seat, label, "ME", "opening"
    ) and postflop_history.matched_wager(
        events, board[:3], board[:4], seat, label, "ME", "opening"
    ):
        line = "lead after two calls"
    else:
        return None
    return "fold", f"river one-pair pressure ({line})", 0


def river_overcall_one_pair_fold(hole, board, call, pot, ctx):
    """Veto an expensive one-pair overcall after a proven opponent bet and call."""
    if (
        len(board) != 5
        or call <= 0
        or ctx.get("villain") == "maniac"
        or not hand_eval.own_one_pair(hole, board)
        or not history_events.bet_call_before_hero(
            ctx.get("history_events", ()), "river"
        )
    ):
        return None
    price = call / (pot + call) if pot + call else 1.0
    if price <= RIVER_OVERCALL_ONE_PAIR_MAX_PRICE:
        return None
    return "fold", f"river overcall one-pair fold price{price:.0%}", 0


def river_raise_non_nut_fold(hole, board, call, pot, ctx):
    """Veto only expensive river calls with a strong, vulnerable straight/flush."""
    if (
        len(board) != 5
        or call <= 0
        or ctx.get("villain") == "maniac"
        or not facing_bet.river_raise_source(ctx)
        or hand_eval.classify(hole, board) != "strong"
    ):
        return None
    price = call / (pot + call) if pot + call else 1.0
    made = hand_eval.best(hole + board)[0]
    if price <= RIVER_RAISE_NON_NUT_MAX_PRICE or made not in (4, 5):
        return None
    reasons = []
    if made == 5 and hand_eval.flush_beaten_by(hole, board) >= 2:
        reasons.append("flush_low")
    if made == 4:
        if not hand_eval.top_straight(hole, board):
            reasons.append("straight_not_top")
        if hand_eval.suits_on(board) >= 3:
            reasons.append("flush_board")
    if hand_eval.paired(board):
        reasons.append("paired_board")
    if not reasons or hand_eval.unbeatable(hole, board):
        return None
    return "fold", f"river raise non-nut fold price{price:.0%} ({'|'.join(reasons)})", 0


def river_raise_made_fold(hole, board, call, pot, ctx):
    """Veto the river call of a raise over our delivered bet with own two pair or trips/set when at
    least as many combos beat us as worse strong hands could raise (agreed 2026-11-22, backlog 16).
    Hands that postflop() raises a river bet with for value (full house+, trips+ on a non-scary
    board) are never folded: no raise-then-fold. A low full house only calls a river bet since
    2026-12-02 (facing_bet.river_low_full_house) and is not folded either. The bet must be seen on the table: a dry-run or
    unconfirmed input sets bet_delivered_this_street without chips (review 2026-11-22)."""
    made = hand_eval.best(hole + board)[0] if len(board) == 5 else 0
    if (
        len(board) != 5
        or call <= 0
        or ctx.get("villain") == "maniac"
        or not ctx.get("bet_delivered_this_street")
        or not ctx.get("raised_this_street")
        or not history_events.hero_wagered(ctx.get("history_events", ()), "river")
        or hand_eval.classify(hole, board) != "strong"
        or made not in (2, 3)
        or (made == 3 and not hand_eval.scary(board))
    ):
        return None
    reasons = [
        name
        for name, threat in (
            ("flush_board", hand_eval.suits_on(board) >= 3),
            ("straight_board", hand_eval.straighty(board, 3)),
            ("paired_board", hand_eval.paired(board)),
        )
        if threat
    ]
    price = call / (pot + call) if pot + call else 1.0
    if not reasons or price <= RIVER_RAISE_MADE_MAX_PRICE:
        return None
    better, worse = hand_eval.river_raise_combos(hole, board)
    if better < RIVER_RAISE_MADE_MIN_BEATERS or better < worse:
        return None
    return (
        "fold",
        f"river raise made fold price{price:.1%} beaten{better} worse{worse}"
        f" ({'|'.join(reasons)})",
        0,
    )


def _river_matched_price(call, pot, ctx):
    """Our call price against the pot we can win: the part of a raise above our bet plus our stack
    goes back to the raiser, so it is neither in the pot nor in our call."""
    risk = call
    stack = ctx.get("hero_stack_low")
    if limits.valid_amount(stack, positive=True):
        risk = min(call, stack)
    ours, shown = ctx.get("hero_bet_low"), ctx.get("shown_call")
    excess = 0
    if limits.valid_amount(ours) and limits.valid_amount(shown, positive=True):
        excess = max(max(shown, ours + call) - ours - risk, 0)
    contested = pot - excess
    return risk / (contested + risk) if contested + risk > 0 else 1.0


def _river_stack_committed(hole, board, call, pot, opponents, ctx):
    """The same 'committed' test the facing-bet rules use: the stack behind fits the pot before the bet."""
    eff, shown = ctx.get("eff"), ctx.get("shown_call")
    to = shown if limits.valid_amount(shown, positive=True) and shown > call else call
    before = max(pot - to, 0)
    if eff is not None and eff <= before:
        return True
    return (
        limits.short_stack_upper(ctx, hole, board, opponents, before, call) is not None
    )


def river_raise_beaten_fold(hole, board, call, pot, opponents, ctx):
    """Fold a river full house that at least RIVER_RAISE_BEATEN_FOLD_SHARE of unseen hands already beat
    to one opponent's raise of our opening bet above RIVER_RAISE_BEATEN_FOLD_MAX_PRICE (agreed with
    the user 2026-12-23): the pool's river raises are value and are paid mostly by the hands that beat
    us (2-2 on K-K-Q-2-Q paid 55 BB to K-6). Our opening bet must be seen on the table, so a dry-run or
    unconfirmed bet and our own raise of their bet keep the old line, as do a maniac, a station and a
    committed stack."""
    if (
        len(board) != 5
        or call <= 0
        or opponents != 1
        or ctx.get("villain") in ("maniac", "station")
        or not ctx.get("bet_delivered_this_street")
        or not history_events.hero_opening_bet(ctx.get("history_events", ()), "river")
    ):
        return None
    ours = hand_eval.best(hole + board)
    if ours[0] != 6 or ours <= hand_eval.best(board):
        return None
    price = _river_matched_price(call, pot, ctx)
    if price <= RIVER_RAISE_BEATEN_FOLD_MAX_PRICE:
        return None
    share = hand_eval.beaten_share(hole, board)
    if share < RIVER_RAISE_BEATEN_FOLD_SHARE:
        return None
    if _river_stack_committed(hole, board, call, pot, opponents, ctx):
        return None
    return (
        "fold",
        f"{RIVER_RAISE_BEATEN_FOLD} price{price:.0%} beaten{share:.1%}",
        0,
    )


def flush_turn_raise_fold(hole, board, call, pot, opponents, ctx):
    """Fold two pair, a set or a straight to a raise of our bet or call above FLUSH_TURN_RAISE_MAX_PRICE on a
    turn with four cards of one suit (agreed 2026-12-28): against two pair or better plus 5% of the
    weaker hands they win about 19%, 33% and 20%. Not against a maniac, as on the river; a station's
    raise is strength. It runs with the river vetoes, before the equity call. No chips of ours on the
    table (an unconfirmed input, a dry-run) mean a first bet, not a raise."""
    if (
        call <= 0
        or ctx.get("villain") == "maniac"
        or not (ctx.get("bet_delivered_this_street") or ctx.get("called_this_street"))
        or ctx.get("hero_bet_low") == 0
        or not hand_eval.flush_turn_beats_made(hole, board)
    ):
        return None
    limit = FLUSH_TURN_RAISE_MAX_PRICE.get(hand_eval.best(hole + board)[0])
    price = _contested_price(call, pot, opponents, ctx)
    if limit is None or price <= limit:
        return None
    return "fold", f"{FLUSH_TURN_RAISE_FOLD} price{price:.0%}", 0


def _made_hand_fold_veto(hole, board, call, pot, ctx, opponents, *, check_made=True):
    """Apply the turn and river vetoes in the same order for decide and postflop."""
    return (
        flush_turn_raise_fold(hole, board, call, pot, opponents, ctx)
        or river_raise_one_pair_fold(hole, board, call, pot, ctx)
        or river_raise_non_nut_fold(hole, board, call, pot, ctx)
        or river_overcall_one_pair_fold(hole, board, call, pot, ctx)
        or river_raise_board_beats_fold(hole, board, call, ctx)
        or river_raise_beaten_fold(hole, board, call, pot, opponents, ctx)
        or (river_raise_made_fold(hole, board, call, pot, ctx) if check_made else None)
    )


ALLIN_CALL_MAX_PRICE = 0.25
ALLIN_EQUITY_MARGIN = 0.05
ALLIN_OVERCARDS_MAX_PRICE = 0.20
ALLIN_OVERCARDS_MAX_OPPONENTS = 2


def _closes_betting(ctx, hole, board, opponents, pot, call, bb):
    """Our call leaves less than a big blind of effective stack behind: nobody can bet again.

    eff and stack_bound count the chips already bet on this street, so our own bet there goes in
    with the call (agreed 2026-12-24): AhKh 24.12 folded at 16% to an All-in raise of our c-bet, as
    our 36.6K bet looked like chips behind. An unread or disputed bet is not subtracted."""
    eff = ctx.get("eff")
    if limits.valid_amount(eff):
        depth = eff
    else:
        shown = ctx.get("shown_call")
        to = (
            shown
            if limits.valid_amount(shown, positive=True) and shown > call
            else call
        )
        depth = limits.short_stack_upper(
            ctx, hole, board, opponents, max(pot - to, 0), call
        )
    own = ctx.get("hero_bet_low")
    if ctx.get("amount_conflict") or not limits.valid_amount(own):
        own = 0
    return depth is not None and depth - own - call < bb


STREET_CALL_LIMIT = "third call on the street"
STREET_CALLS_MAX = 2


def street_call_limit_fold(hole, board, call, pot, bb, opponents, ctx):
    """Fold one pair, a draw or nothing to a raise after STREET_CALLS_MAX of our calls on this street
    (agreed 2026-12-25): raised in turn by small steps, each price is cheap and a top pair paid up to
    120 BB. A shove as the biggest bet, opponents who are all all-in, a call that closes the betting
    (on the river with nobody left behind too) or takes our last chips, a committed stack and a river hand nobody beats keep their rules; an old all-in with a live
    side pot does not (review 2026-12-25)."""
    all_in = set((ctx.get("pots") or {}).get("all_in") or ())
    seats = set(ctx.get("opponent_seats") or ())
    last_call = (
        len(board) == 5
        and ctx.get("live_behind") == 0
        and ctx.get("owed_high") is not None
    )
    if (
        len(board) not in (3, 4, 5)
        or not limits.valid_amount(call, positive=True)
        or (ctx.get("calls_this_street") or 0) < STREET_CALLS_MAX
        or ctx.get("villain_allin")
        or ctx.get("allin_badge_max")
        or ctx.get("top_bet_allin")
        or (seats and seats <= all_in)
        or last_call
        or limits.call_takes_our_stack(ctx, call, bb)
        or not (
            hand_eval.own_one_pair(hole, board)
            or hand_eval.classify(hole, board) in ("draw", "weak")
        )
        or (
            not limits.call_over_our_stack(ctx, call)
            and (
                _closes_betting(ctx, hole, board, opponents, pot, call, bb)
                or _river_stack_committed(hole, board, call, pot, opponents, ctx)
            )
        )
        or hand_eval.unbeatable(hole, board)
    ):
        return None
    return "fold", f"{STREET_CALL_LIMIT} price{call / (pot + call):.0%}", 0


def _contested_price(call, pot, opponents, ctx):
    """Our call price against the pot we can win: what each seat bet above our call goes back.

    owed_by_seat holds each seat's debt before the cap by our stack; its rounding only raises the
    price. Without it every opponent counts as the top bet. A known eligible pot is already trimmed."""
    money = ctx.get("pots") or {}
    if money.get("required") and money.get("known"):
        return call / (pot + call)
    debts, top = ctx.get("owed_by_seat"), ctx.get("owed_high")
    if debts is None:
        debts = {n: top for n in range(opponents)} if limits.valid_amount(top) else {}
    returned = sum(max(debt - call, 0) for debt in debts.values())
    contested = max(pot - returned, 0)
    return call / (contested + call)


def _own_stack_doubtful(call, ctx):
    """Our stack reads conflict, or the call is above the stack we read: one of them is wrong."""
    return bool(ctx.get("hero_stack_conflict")) or limits.call_over_our_stack(ctx, call)


def _raise_call_refused(ctx, hole, board, opponents):
    """An all-in raise of our bet that the odds alone must not call (review 2026-12-24): a nit, a
    regular or an unconfirmed raiser, an unknown debt, or a read eff that raise_allin_proof does
    not confirm (one misread stack turns an ordinary raise into an all-in). The All-in badge is enough
    only for a single opponent: it says nothing about a third player's stack."""
    return (
        facing_bet.raiser_refused(ctx, opponents)
        or not limits.valid_amount(ctx.get("owed_high"), positive=True)
        or (
            limits.valid_amount(ctx.get("eff"))
            and not (opponents == 1 and ctx.get("villain_allin"))
            and not facing_bet.allin_proven(ctx, hole, board, opponents)
        )
    )


def allin_equity_call(hole, board, call, pot, bb, opponents, ctx):
    """Call an all-in whose price our equity clearly beats; None keeps the normal decision.

    Against a raise of our bet the model must have applied that street's action (range_equity) and
    beat the price by RANGE_CALL_MARGIN; against several opponents every hand keeps the 26.11 cap."""
    if (
        len(board) not in (3, 4, 5)
        or not limits.valid_amount(call, positive=True)
        or not limits.valid_amount(pot, positive=True)
        or not limits.valid_amount(bb, positive=True)
        or not facing_bet.equity_can_authorize_call(ctx)
        or _own_stack_doubtful(call, ctx)
    ):
        return None
    raised = facing_bet.our_chips_raised(ctx)
    if raised and _raise_call_refused(ctx, hole, board, opponents):
        return None
    price = _contested_price(call, pot, opponents, ctx)
    if price > ALLIN_CALL_MAX_PRICE or not _closes_betting(
        ctx, hole, board, opponents, pot, call, bb
    ):
        return None
    if (
        raised
        and opponents > 1
        and price > facing_bet.ALLIN_RAISE_PAIR_MULTIWAY_MAX_PRICE
    ):
        return None
    equity = ctx.get("equity") or {}
    if raised and equity.get("known") is True:
        win = facing_bet.range_equity(equity, hole, board, chip_error=True)
        if win is not None and win >= price + facing_bet.RANGE_CALL_MARGIN:
            return "call", f"allin equity{win:.0%} price{price:.0%}", 0
        return None
    value = equity.get("equity")
    if (
        equity.get("known") is True
        and equity.get("hole", hole) == hole
        and equity.get("board", board) == board
        and isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
    ):
        if value >= price + ALLIN_EQUITY_MARGIN:
            return "call", f"allin equity{value:.0%} price{price:.0%}", 0
        return None
    top = max(hand_codes.RV[c[0]] for c in board)
    if (
        len(board) == 3
        and opponents <= ALLIN_OVERCARDS_MAX_OPPONENTS
        and not facing_bet.participants_unknown(equity)
        and price <= ALLIN_OVERCARDS_MAX_PRICE
        and all(hand_codes.RV[c[0]] > top for c in hole)
    ):
        return "call", f"allin overcards price{price:.0%}", 0
    return None


def hu_bet_share(board):
    """3/4 pot on a draw board, DRY_BOARD_BET_SHARE otherwise: one size for value and bluffs."""
    return BLUFF_POT_SHARE if hand_eval.draw_board(board) else DRY_BOARD_BET_SHARE


def bounded_bluff(why, size, marker, refusal, eff, bb, ctx):
    """A bluff of `size` within bluff_limit, or a check: never cut down into a called small bet.

    The pool calls small bets, so a bluff that does not fit the unknown-depth cap checks instead (a
    known depth still bets up to half of it). Shared by the flop c-bet, turn barrel/probe and river
    bluff; `refusal` names the check in the log."""
    limit = limits.bluff_limit(eff, ctx.get("eff_low"), bb, ctx.get("hero_stack_low"))
    if not limit:
        return "check", why + refusal + " stack limit unknown", 0
    if limits.depth_unknown(
        eff, ctx.get("eff_low"), bb, ctx.get("hero_stack_low")
    ) and not limits.fits_unknown_depth(size, limit):
        return "check", why + refusal + " over unknown-depth cap", 0
    return "raise", why + marker, min(size, limit)


def _confirmed_unknown(ctx):
    """A confirmed player without a class yet: no station, maniac, nit or regular, no unread label."""
    return (
        ctx.get("villain") is None
        and ctx.get("villain_reason") in AIR_CBET_UNKNOWN_REASONS
    )


def _air_cbet(why, size, marker, ctx):
    """An air c-bet of the full size, or a check when it does not fit under the bluff limit."""
    eff, bb = ctx.get("eff"), ctx.get("bb")
    limit = limits.bluff_limit(eff, ctx.get("eff_low"), bb, ctx.get("hero_stack_low"))
    if limit and not limits.fits_unknown_depth(size, limit):
        return "check", why + " bluff cut by depth", 0
    marker = BLUFF_CBET + AIR_CBET_FLOOR + marker
    return bounded_bluff(why, size, marker, " bluff", eff, bb, ctx)


def _wet_air_cbet(hole, board, pot, kind, why, ctx):
    """Air on a wet flop with a queen or higher bets WET_AIR_CBET_POT_SHARE against a confirmed unknown
    player, else None (agreed 2026-12-29: 33 of 60 such bets folded, 42% needed)."""
    if (
        kind != "weak"
        or max(hand_codes.RV[c[0]] for c in board) < CBET_AIR_MIN_RANK
        or hand_eval.own_pair_card(hole, board)
        or (ctx.get("pots") or {}).get("all_in")
        or not _confirmed_unknown(ctx)
    ):
        return None
    if ctx.get("raised_this_street"):
        return "check", why + " bluff after attempt", 0
    return _air_cbet(why, int(pot * WET_AIR_CBET_POT_SHARE), WET_AIR_CBET, ctx)


def second_pair_opponents(opponents, ctx):
    """Every opponent is confirmed, shows no sign of an all-in and is neither a regular nor a nit: the players a
    second pair bets into (agreed 2026-12-30)."""
    kinds = ctx.get("live_opponents")
    return (
        isinstance(kinds, dict)
        and len(kinds) == opponents
        and not any(kind in ("reg", "nit", "unconfirmed") for kind in kinds.values())
        and not (ctx.get("pots") or {}).get("all_in")
        and not ctx.get("all_in_signal")
    )


def _second_pair_bet(board, kind, tex, aggressor, opponents, ctx):
    """A second pair bets a calm flop into two opponents, or one on a flop texture() calls wet (agreed
    2026-12-30). A dry flop heads-up keeps its own c-bet. Never on three cards of a suit or of a
    straight."""
    return (
        aggressor
        and len(board) == 3
        and kind == "pair_mid"
        and (opponents == 2 or (opponents == 1 and tex == "wet"))
        and hand_eval.suits_on(board) < 3
        and not hand_eval.straighty(board, 3)
        and second_pair_opponents(opponents, ctx)
        and not ctx.get("raised_this_street")
    )


def _heads_up_flop_cbet(
    hole, board, pot, kind, tex, n_outs, why, ctx, *, bet, one_pair_size
):
    """Return a heads-up flop c-bet decision, or None if no rule applies."""
    has_something = kind in ("pair_top", "pair_scary", "draw") or n_outs >= 8
    if tex == "dry":
        villain = ctx.get("villain")
        board_top = max(hand_codes.RV[c[0]] for c in board)
        high = board_top >= CBET_AIR_MIN_RANK or hand_eval.paired(board)
        hole_ranks = [hand_codes.RV[c[0]] for c in hole]
        overcards = hand_codes.RV["A"] in hole_ranks and min(hole_ranks) > board_top
        board_path = villain not in ("station", "maniac") and (
            high or has_something or overcards
        )
        if kind == "pair_mid" or (board_path and kind not in ("weak", "draw")):
            return "raise", why + " c-bet", one_pair_size(int(pot / 3))

        air_cbet = (
            not board_path
            and kind == "weak"
            and not hand_eval.own_pair_card(hole, board)
            and not (ctx.get("pots") or {}).get("all_in")
            and (
                (villain == "station" and not ctx.get("villain_aggressive_preflop"))
                or _confirmed_unknown(ctx)
            )
        )
        if board_path or air_cbet:
            if ctx.get("raised_this_street"):
                return "check", why + " bluff after attempt", 0
            size = int(pot * hu_bet_share(board))
            if air_cbet:
                return _air_cbet(why, size, "", ctx)
            eff, bb = ctx.get("eff"), ctx.get("bb")
            return bounded_bluff(why, size, BLUFF_CBET, " bluff", eff, bb, ctx)

    if not has_something:
        return _wet_air_cbet(hole, board, pot, kind, why, ctx) if tex == "wet" else None
    size = int(pot * 2 / 3)
    if hand_eval.own_one_pair(hole, board):
        size = one_pair_size(size)
    return bet(why + " c-bet", size)


def river_bluff(hole, board, kind, opponents, loose, ctx):
    """RIVER_BLUFF when heads-up we hold no pair of ours after a called postflop bet, or
    RIVER_DELAYED_BLUFF after a turn both players checked (2026-11-29, not against a regular); else None.

    Agreed with the user 2026-11-16: the pool folded 56% to heads-up river bets of 41-60% pot (197
    bets, call counted by showdown), and half pot needs 33%. Our earlier bet must have stood: a bet
    the opponent raised and we called is no line to bluff (ctx earlier_bet_delivered, set by the
    loop only when that street ended on our raise). Ace-high keeps its showdown check; stations and
    maniacs call; one attempt per street. On the river classify() never says "draw". No bluff after
    the opponent called both our flop and turn bets (agreed 2026-12-19: such bluffs lost all three
    hands 13.11-19.12, -139.6 BB)."""
    if (
        len(board) != 5
        or opponents != 1
        or loose
        or kind != "weak"
        or ctx.get("raised_this_street")
        or ctx.get("flop_turn_bets_called")
        or hand_eval.paired_hole(hole, board)
        or "A" in (hole[0][0], hole[1][0])
    ):
        return None
    if ctx.get("earlier_bet_delivered") and not ctx.get("flop_multiway_draw"):
        return RIVER_BLUFF
    if ctx.get("prev_street_action") == "check" and ctx.get("villain") != "reg":
        return RIVER_DELAYED_BLUFF
    return None


def turn_scare_bluff(hole, board, kind, n_outs, opponents, ctx):
    """TURN_SCARE_BLUFF on a free scare turn heads-up, or None (agreed with the user 2026-12-02).

    Air only: weak under SECOND_BARREL_DRAW_OUTS (draws keep the barrel and probe), no pair of ours,
    no ace (it keeps its showdown check, the user's choice). Only a confirmed unknown player, as the
    air c-bet (AIR_CBET_UNKNOWN_REASONS): stations, maniacs, nits, regulars and unread or unconfirmed
    identities keep the check. Not after our air c-bet or three-way draw bet on the flop, nor after
    any bet of ours called on a draw flop (the caller holds something, maybe the draw that just came
    in; review xhigh 2026-12-02), not into an all-in, one attempt per street."""
    if (
        len(board) != 4
        or opponents != 1
        or kind != "weak"
        or n_outs >= facing_bet.SECOND_BARREL_DRAW_OUTS
        or ctx.get("villain") is not None
        or ctx.get("villain_reason") not in AIR_CBET_UNKNOWN_REASONS
        or ctx.get("raised_this_street")
        or ctx.get("flop_air_cbet")
        or ctx.get("flop_multiway_draw")
        or (ctx.get("flop_bet_delivered") and hand_eval.draw_board(board[:3]))
        or (ctx.get("pots") or {}).get("all_in")
        or hand_eval.paired_hole(hole, board)
        or "A" in (hole[0][0], hole[1][0])
        or hand_eval.scare_turn(board) is None
    ):
        return None
    return TURN_SCARE_BLUFF


def turn_barrel(board, kind, n_outs, prev, loose, ctx):
    """The turn second barrel after our called flop c-bet heads-up, or None (agreed 2026-11-16).

    7-16 Nov the bot checked 8+ outs on such turns in 8 hands and won none (-133.5 BB), and nothing on
    an overcard turn in 3 more (-38.5 BB); the pool folded to heads-up turn bets of 61-85% pot 13 of 15
    times. Draws barrel on any turn; made hands keep their rules, combo draws the 2/3 semi-bluff above.
    Stations and maniacs call: no barrel into them. Since 2026-12-11 a good card without a draw is
    NO_SECOND_BLUFF, a check that no other turn bluff replaces: the pool folded to 34% of 168 of our
    second bets of 60%+ pot where 43% is needed."""
    if (
        len(board) != 4
        or prev not in ("raise", "allin")
        or not ctx.get("flop_bet_delivered")
        or ctx.get("flop_multiway_draw")
        or ctx.get("raised_this_street")
        or loose
        or kind not in ("weak", "draw")
    ):
        return None
    if n_outs >= facing_bet.SECOND_BARREL_DRAW_OUTS:
        return TURN_BARREL + SEMI_BLUFF
    if hand_eval.good_barrel_card(board):
        return NO_SECOND_BLUFF
    return None


def turn_probe(board, kind, n_outs, aggressor, opponents, loose, ctx):
    """A turn semi-bluff after a checked flop without preflop initiative, or None.

    Agreed 2026-11-16: nine eligible 8+ out draws checked 7-16 Nov (three won, -1.4 BB).
    Only weak/draw hands change; stations and maniacs keep their checks. The caller requires a
    free action and sizes through bounded_bluff, including its refusal to shrink at unknown depth.
    """
    if (
        len(board) != 4
        or opponents != 1
        or aggressor
        or ctx.get("prev_street_action") != "check"
        or ctx.get("raised_this_street")
        or loose
        or kind not in ("weak", "draw")
        or n_outs < facing_bet.SECOND_BARREL_DRAW_OUTS
    ):
        return None
    return TURN_PROBE


def small_pair_limp_no_set(hole, board, call, ctx):
    """Only new paid 22--66 limps surrender without an own set or a made straight+."""
    if (
        not ctx.get("small_pair_limp")
        or not board
        or not hand_eval.valid_cards(hole, board)
        or not limits.valid_amount(call)
        or hand_codes.hand_code(*hole) not in preflop.EXCLUDED_SMALL_PAIRS
    ):
        return None
    if (
        any(card[0] == hole[0][0] for card in board)
        or hand_eval.best(hole + board)[0] >= 4
    ):
        return None
    return ("check" if call == 0 else "fold"), "small pair limp no set", 0


def check_to_raiser(hole, board, pot, aggressor, opponents, ctx, why):
    """A free flop after we called a preflop raise: check to the raiser acting after us.

    An independently selected strong value All-in may still play at a read short depth.
    An ordinary one-pair size is bounded even at low SPR and checks to the raiser.
    Any other bet the usual rules would make, a capped 1/3 pot included, stays a check."""
    usual = postflop(
        hole, board, 0, pot, aggressor, opponents, dict(ctx, raiser_to_act=False)
    )
    eff, eff_low, bb = ctx.get("eff"), ctx.get("eff_low"), ctx.get("bb")
    kept = (
        usual[0] == "allin"
        and "value" in usual[1].split()
        and SPR_COMMIT not in usual[1]
        and opponents == 1
        and not careful_villain(ctx.get("villain"))
        and limits.valid_amount(bb, positive=True)
        and limits.valid_amount(eff, positive=True)
        and bb <= eff <= pot
        and not (limits.valid_amount(eff_low, positive=True) and eff_low < bb)
    )
    if kept or usual[0] == "check":
        return usual
    return "check", why + CHECK_TO_RAISER, 0


def spr_commit_allin(hole, board, pot, opponents, kind, ctx):
    """Heads-up top pair with a good kicker or an overpair at a read SPR <= 1 shoves (agreed
    2026-11-18). 13-18.11 one pair bet at SPR <= 2 on the flop/turn won 12 of 12 (+348 BB) while
    capped at half the stack; the 18.11 user hand AA on J-5-4 shoved 78 BB and got Jx and Q4 to call.
    The flop and turn need only the free action; the river finishes the plan after our delivered
    turn bet (turn_bet_delivered), since a half-pot bet at SPR 1-2 leaves SPR <= 1 behind.
    Never on the eff_low lower bound, below a big blind, or against a nit/regular."""
    eff, bb, eff_low = ctx.get("eff"), ctx.get("bb"), ctx.get("eff_low")
    if not (
        kind == "pair_top"
        and opponents == 1
        and hand_eval.own_one_pair(hole, board)
        and not hand_eval.weak_top_pair(hole, board)
        and not careful_villain(ctx.get("villain"))
        and limits.valid_amount(pot, positive=True)
        and limits.valid_amount(bb, positive=True)
        and limits.valid_amount(eff, positive=True)
        and bb <= eff <= pot
        and not (limits.valid_amount(eff_low, positive=True) and eff_low < bb)
        and not ctx.get("raised_this_street")
    ):
        return None
    if len(board) == 5 and not ctx.get("turn_bet_delivered"):
        return None
    street = {3: "flop", 4: "turn", 5: "river"}[len(board)]
    return "allin", f"pair_top {street} vs1{SPR_COMMIT} value allin", eff


def short_stack_commit(hole, board, pot, kind, ctx, decision):
    """Turn our free value bet with one pair or better into an All-in when the only live opponent's
    read stack is at most a third of the pot (agreed with the user 2026-12-05, handoff item 4).

    The one-pair caps (half the depth, a third of eff) bet 1033 of the 3265 left in Q♠Q♦ 05.12 and a
    third to a half of such stacks with K♠J♥ 26.11, Q♠J♠ 28.11 and Q♣T♣ 30.11: at that price the
    opponent pays any size. live_opponents holds every in-hand seat except one proven all-in on this
    frame (tracking.live_opponents) with its kind; without it nothing changes. Not against a nit or a
    regular, below a big blind of eff, with eff_low unknown or below a big blind (review 2026-12-05:
    a remembered eff is only an upper bound), with an amount, own stack or Pot label conflict on the
    frame, after our raise on this street, or for a bluff,
    a semi-bluff or a check. The reason carries SPR_COMMIT, so later policies keep the shove and
    check_to_raiser keeps its check."""
    action, why, _ = decision
    live = ctx.get("live_opponents")
    eff, bb, eff_low = ctx.get("eff"), ctx.get("bb"), ctx.get("eff_low")
    if not (
        action == "raise"
        and len(board) in (3, 4, 5)
        and (kind == "strong" or hand_eval.own_one_pair(hole, board))
        and not any(marker in why for marker in NOT_VALUE_MARKERS)
        and isinstance(live, dict)
        and len(live) == 1
        and not any(careful_villain(k) for k in live.values())
        and not careful_villain(ctx.get("villain"))
        and limits.valid_amount(pot, positive=True)
        and limits.valid_amount(bb, positive=True)
        and limits.valid_amount(eff, positive=True)
        and SHORT_STACK_POT_SHARE * eff <= pot
        and limits.valid_amount(eff_low, positive=True)
        and bb <= min(eff, eff_low)
        and not ctx.get("amount_conflict")
        and not ctx.get("hero_stack_conflict")
        and not ctx.get("pot_conflict")
        and not ctx.get("raised_this_street")
    ):
        return decision
    return "allin", f"{why}{SHORT_STACK_COMMIT} allin", eff


class _PostflopAssessment(NamedTuple):
    kind: str
    street: str
    texture: str
    n_outs: int
    straight: Optional[dict]
    why: str


def _assess_postflop(hole, board, opponents, villain):
    """Classify the observed hand once for both postflop decision paths."""
    kind = hand_eval.classify(hole, board)
    street = {3: "flop", 4: "turn", 5: "river"}.get(len(board), "?")
    tex = hand_eval.texture(board)
    n_outs = hand_eval.outs(hole, board)
    straight = hand_eval.one_card_straight(hole, board)
    if kind == "pair_top" and hand_eval.scary(board):
        kind = "pair_scary"
    if kind == "pair_mid" and hand_eval.scary(board):
        kind = "weak"
    if straight:
        kind = (
            "strong"
            if straight["top"] and straight["threat"] == "none"
            else "pair_scary"
        )
    board_beats = (
        street == "river"
        and kind == "strong"
        and board_beats_hand(hole, board, villain)
        and not hand_eval.unbeatable(hole, board)
    )
    if board_beats:
        kind = "pair_scary"
    why = (
        f"{kind} {street} {tex} vs{opponents}"
        + (f" outs{n_outs}" if n_outs else "")
        + (f" {villain}" if villain else "")
        + (" board beats strong" if board_beats else "")
    )
    if straight:
        level = "top" if straight["top"] else "low"
        why += f" one-card straight {level} threat={straight['threat']}"
    return _PostflopAssessment(kind, street, tex, n_outs, straight, why)


def postflop(hole, board, call, pot, aggressor=False, opponents=1, ctx=None):
    """Returns (action, why, bet_to). bet_to is the bet/raise size in chips.

    ctx (optional): {"eff": effective stack behind in chips, "villain": "station" | "nit" | "maniac" | None,
    "eff_low": a proven lower bound of that stack when badges hide it}.
    """
    ctx = ctx or {}
    veto = small_pair_limp_no_set(hole, board, call, ctx)
    if veto is not None:
        return veto
    veto = _made_hand_fold_veto(
        hole,
        board,
        call,
        pot,
        ctx,
        opponents,
        check_made=not ctx.get("river_raise_made_checked"),
    )
    if veto is not None:
        return veto
    eff = ctx.get("eff")
    assessment = _assess_postflop(hole, board, opponents, ctx.get("villain"))

    def bet(reason, size):
        """A bet/raise of `size`; anything above half the stack goes All-in instead."""
        if eff and size > eff / 2:
            return "allin", reason + " allin", eff
        return "raise", reason, size

    if call == 0:
        return short_stack_commit(
            hole,
            board,
            pot,
            assessment.kind,
            ctx,
            _postflop_free(
                hole, board, pot, aggressor, opponents, ctx, assessment, bet
            ),
        )
    return facing_bet.respond(hole, board, call, pot, opponents, ctx, assessment, bet)


def _postflop_free(hole, board, pot, aggressor, opponents, ctx, assessment, bet):
    """Choose the first action when there is no bet to call."""
    kind, street, tex, n_outs, straight, why = assessment
    eff, villain, bb = ctx.get("eff"), ctx.get("villain"), ctx.get("bb")
    cap_eff = eff if eff else ctx.get("eff_low")
    pair_depth = limit_depth(
        eff if eff else None, ctx.get("eff_low"), bb, ctx.get("hero_stack_low")
    )
    loose = villain in ("station", "maniac")
    value_frac = 0.75 if loose else 0.5
    early_value_frac = 0.5 if villain == "nit" else 0.75

    def one_pair_size(size, *, bound_low_spr=True):
        """Ordinary one-pair value never shoves solely because of the remaining SPR."""
        below_bb = (
            limits.valid_amount(bb, positive=True)
            and limits.valid_amount(eff, positive=True)
            and eff < bb
        )
        pair = bound_low_spr and not below_bb and hand_eval.own_one_pair(hole, board)
        depth = pair_depth if pair else cap_eff
        if depth and (depth > pot or pair):
            return min(size, depth // 2)
        return size

    if ctx.get("raiser_to_act") and street == "flop":
        return check_to_raiser(hole, board, pot, aggressor, opponents, ctx, why)
    if straight and kind != "strong":
        if straight["severe"]:
            return "check", why, 0
        frac = 0.5 if straight["top"] or straight["threat"] == "none" else 0.4
        return bet(why + " value", one_pair_size(int(pot * frac)))
    if kind == "strong":
        if (
            opponents == 1
            and street in ("flop", "turn")
            and not straight
            and not (limits.valid_amount(eff, positive=True) and eff <= pot)
        ):
            size = int(pot * hu_bet_share(board))
            if limits.valid_amount(eff, positive=True):
                size = min(size, eff // 2)
            return bet(why + " value sized", size)
        if (
            street == "river"
            and opponents == 1
            and not loose
            and not (limits.valid_amount(eff, positive=True) and eff < 2 * pot)
        ):
            frac = RIVER_HU_VALUE_SHARE
        elif hand_eval.scary(board):
            frac = 0.75
        elif street == "river" and loose:
            if hand_eval.straight_board_below_straight(hole, board) and not (
                limits.valid_amount(eff, positive=True) and eff <= pot
            ):
                size = int(pot * RIVER_STRAIGHT_BOARD_VALUE_SHARE)
                if limits.valid_amount(bb, positive=True):
                    size = max(size, bb)
                return bet(why + " value", size)
            frac = RIVER_LOOSE_VALUE_SHARE
        elif street in ("flop", "turn") and not (
            limits.valid_amount(eff, positive=True) and eff < 2 * pot
        ):
            frac = STRONG_MULTIWAY_BET_SHARE
        else:
            frac = 1.0
        return bet(why + " value", int(pot * frac))
    commit = spr_commit_allin(hole, board, pot, opponents, kind, ctx)
    if commit is not None:
        return commit
    if (
        kind == "pair_top"
        and not aggressor
        and ctx.get("villain_raised_preflop")
        and hand_eval.weak_top_pair(hole, board)
    ):
        capped = why + " weak kicker vs raiser"
        if street == "river" or (street == "turn" and ctx.get("flop_bet_delivered")):
            return "check", capped, 0
        if street == "flop" and (opponents <= 2 or (opponents == 3 and tex == "dry")):
            return bet(capped, one_pair_size(int(pot / 3)))
        if opponents >= 3 and tex != "dry":
            return "check", capped, 0
    if kind == "pair_top" and opponents <= 2 and street != "river":
        return bet(why + " value", one_pair_size(int(pot * early_value_frac)))
    no_board_straight = not hand_eval.straighty(board, 3) or hand_eval.is_overpair(
        hole, board
    )
    if (
        kind == "pair_top"
        and street != "river"
        and (
            (opponents == 3 and (tex == "dry" or no_board_straight))
            or (
                opponents >= STRONG_PAIR_MIN_OPPONENTS
                and no_board_straight
                and hand_eval.strong_one_pair(hole, board)
            )
        )
    ):
        return bet(why + " value", one_pair_size(int(pot / 2)))
    if kind == "pair_top" and opponents <= 2 and villain != "reg":
        return bet(why + " thin value", one_pair_size(int(pot * value_frac)))
    if (
        kind == "pair_scary"
        and street == "river"
        and opponents == 2
        and hand_eval.low_paired_river(hole, board)
    ):
        return bet(why + " low paired river thin value", one_pair_size(int(pot / 2)))
    if (
        kind == "pair_scary"
        and street == "river"
        and opponents == 1
        and villain not in ("nit", "reg")
        and (villain == "maniac" or hand_eval.two_own_pairs(hole, board))
        and hand_eval.suits_on(board) < 3
        and not hand_eval.straighty(board, 4)
        and not (
            not aggressor
            and ctx.get("villain_raised_preflop")
            and hand_eval.weak_top_pair(hole, board)
        )
    ):
        return bet(why + " thin value", one_pair_size(int(pot / 2)))
    if (
        kind == "pair_mid"
        and street == "river"
        and opponents == 1
        and villain == "station"
    ):
        return bet(why + " thin value", one_pair_size(int(pot / 3)))
    if _second_pair_bet(board, kind, tex, aggressor, opponents, ctx):
        size = one_pair_size(int(pot * SECOND_PAIR_BET_POT_SHARE))
        return bet(why + SECOND_PAIR_BET, size)
    if aggressor and street == "flop" and opponents == 1:
        cbet = _heads_up_flop_cbet(
            hole,
            board,
            pot,
            kind,
            tex,
            n_outs,
            why,
            ctx,
            bet=bet,
            one_pair_size=one_pair_size,
        )
        if cbet is not None:
            return cbet
    if (
        aggressor
        and street == "flop"
        and opponents == 2
        and kind == "draw"
        and n_outs >= 8
        and not ctx.get("raised_this_street")
        and hand_eval.suits_on(board) < 3
        and not (ctx.get("pots") or {}).get("all_in")
    ):
        size = int(pot * MULTIWAY_DRAW_POT_SHARE)
        return bounded_bluff(why, size, MULTIWAY_DRAW, " multiway draw", eff, bb, ctx)
    bluff = river_bluff(hole, board, kind, opponents, loose, ctx)
    if bluff is not None:
        size = int(pot * RIVER_BLUFF_POT_SHARE)
        return bounded_bluff(why, size, bluff, bluff, eff, bb, ctx)
    probe = turn_probe(board, kind, n_outs, aggressor, opponents, loose, ctx)
    if probe is not None:
        size = int(pot * hu_bet_share(board))
        return bounded_bluff(why, size, probe, probe, eff, bb, ctx)
    prev = ctx.get("prev_street_action")
    if aggressor and street == "turn" and opponents == 1:
        if (
            prev in ("raise", "allin")
            and n_outs >= facing_bet.COMBO_DRAW_OUTS
            and not ctx.get("flop_multiway_draw")
        ):
            size = one_pair_size(int(pot * 2 / 3), bound_low_spr=False)
            if limits.depth_unknown(
                eff, ctx.get("eff_low"), bb, ctx.get("hero_stack_low")
            ) and not limits.fits_unknown_depth(
                size, limits.unknown_depth_cap(bb, ctx.get("hero_stack_low"))
            ):
                return "check", why + SEMI_BLUFF + " over unknown-depth cap", 0
            return bet(why + SEMI_BLUFF, size)
        if prev == "check" and (kind in ("pair_mid", "draw") or n_outs >= 8):
            return bet(why + " delayed c-bet", one_pair_size(int(pot / 2)))
        barrel = turn_barrel(board, kind, n_outs, prev, loose, ctx)
        if barrel is not None:
            if barrel == NO_SECOND_BLUFF:
                return "check", why + barrel, 0
            size = int(pot * hu_bet_share(board))
            return bounded_bluff(why, size, barrel, barrel, eff, bb, ctx)
    scare = turn_scare_bluff(hole, board, kind, n_outs, opponents, ctx)
    if scare is not None:
        size = int(pot * TURN_SCARE_POT_SHARE)
        limit = limits.bluff_limit(
            eff, ctx.get("eff_low"), bb, ctx.get("hero_stack_low")
        )
        if limit and not limits.fits_unknown_depth(size, limit):
            return "check", why + TURN_SCARE_REFUSED + " cut by depth", 0
        return bounded_bluff(why, size, scare, TURN_SCARE_REFUSED, eff, bb, ctx)
    return "check", why, 0


def would_bet_first(hole, board, aggressor, opponents, ctx=None):
    """True if we'd bet when checked to (used to avoid pre-selecting Check/Fold)."""
    action, _, _ = postflop(hole, board, 0, 100, aggressor, opponents, ctx)
    return action in ("raise", "allin")


def sub_bb_check(action, call, eff, bb):
    """Avoid a stalled panel for less than one blind (34e284e52fb0:2)."""
    if (
        call == 0
        and action in ("raise", "allin")
        and limits.valid_amount(eff)
        and limits.valid_amount(bb, positive=True)
        and eff < bb
    ):
        return "check", f"sub_bb_opponent check eff={eff}", 0
    return None


def decide(
    hole, board, call, pot, bb, pos=None, size=5, aggressor=False, opponents=1, ctx=None
):
    """Returns (action, why, raise_to)."""
    preflop_pot_unknown = not board and pot is None
    if not hand_eval.valid_cards(hole, board) or not all(
        (
            limits.valid_amount(call),
            limits.valid_amount(pot) or preflop_pot_unknown,
            limits.valid_amount(bb, positive=True),
        )
    ):
        return (
            ("check" if limits.valid_amount(call) and call == 0 else "fold"),
            "invalid_observation",
            0,
        )
    ctx = dict(ctx or {})
    proposal = ctx.get("flop_float") or {}
    bound = all(
        proposal.get(key) == value
        for key, value in (
            ("hole", hole),
            ("board", board),
            ("call", call),
            ("pot", pot),
            ("bb", bb),
        )
    )
    money = ctx.get("pots")
    money_known = bool(money and money.get("required") and money.get("known"))
    if money_known:
        ctx["street_call"] = money.get("street_call", call)
        call, pot = money["call_cost"], money["eligible_pot_before_call"]
    veto = small_pair_limp_no_set(hole, board, call, ctx)
    if veto is not None:
        return veto
    commit = four_bet_flop(hole, board, call, pot, bb, aggressor, opponents, ctx)
    if commit is not None:
        return sub_bb_check(commit[0], call, ctx.get("eff"), bb) or commit
    veto = _made_hand_fold_veto(hole, board, call, pot, ctx, opponents)
    if veto is not None:
        return veto
    ctx["river_raise_made_checked"] = True
    veto = street_call_limit_fold(hole, board, call, pot, bb, opponents, ctx)
    if veto is not None:
        return veto
    veto = river_pressure_one_pair_fold(hole, board, call, pot, bb, opponents, ctx)
    if veto is not None:
        return veto
    equity = ctx.get("equity")
    if (
        len(board) in (3, 4, 5)
        and equity
        and equity.get("required")
        and equity.get("known")
        and call > 0
    ):
        ev, error = equity.get("call_ev"), equity.get("stderr_return")
        expected_cost = (
            money.get("call_cost", call) if money and money.get("known") else call
        )
        valid = (
            equity.get("known")
            and all(
                isinstance(x, (int, float))
                and not isinstance(x, bool)
                and math.isfinite(x)
                for x in (ev, error)
            )
            and error >= 0
            and equity.get("call_cost") == expected_cost
            and equity.get("hole", hole) == hole
            and equity.get("board", board) == board
        )
        if valid:
            action = "call" if ev > 2 * error else "fold"
            return action, f"equity EV={ev:.1f} margin={2 * error:.1f}", 0
    if len(board) == 0:
        ctx["aggressor"] = aggressor
        ctx["opponents"] = opponents
        return preflop.preflop(
            hole, call, bb, pos, size, pot or 0, dict(ctx, opponents=opponents)
        )
    if (
        bound
        and proposal.get("line") == "guard"
        and proposal.get("action") in ("check", "fold")
    ):
        return proposal["action"], f"{proposal['version']} {proposal['reason']}", 0
    baseline = postflop(
        hole, board, call, pot or 0, aggressor, opponents, dict(ctx or {}, bb=bb)
    )
    if (
        bound
        and proposal.get("line") == "entry"
        and proposal.get("action") == "call"
        and (baseline[0] == "fold" or any(m in baseline[1] for m in FLOAT_FIRST_CALLS))
        and len(board) == 3
        and opponents == 1
        and aggressor
        and 0 < call <= 2 * bb
        and 4 * call <= pot
    ):
        return "call", f"{proposal['version']} {proposal['pattern']}", 0
    if baseline[0] == "fold":
        allin = allin_equity_call(hole, board, call, pot, bb, opponents, ctx)
        if allin is not None:
            return allin[0], baseline[1] + " " + allin[1], 0
    return sub_bb_check(baseline[0], call, ctx.get("eff"), bb) or baseline


def playable_preflop(hole, pos, size, eff=None, bb=None):
    """Could this hand continue in any spot? This helper never authorizes an input."""
    code = hand_codes.hand_code(*hole)
    if code in preflop.EXCLUDED_SMALL_PAIRS:
        return size == 5 and pos in ("SB", "CO", "BTN", "BB")
    keep = preflop.VS_BIG_RAISE | preflop.OPEN_RAISE
    if size == 5:
        keep |= ranges.OPEN_5MAX.get(pos, frozenset()) | ranges.ISO_5MAX.get(pos, set())
        keep |= ranges.CALL_IP_5MAX | ranges.BB_VS_RAISE
        if pos == "SB":
            keep |= ranges.LIMP_COMPLETE_SB
        if pos in ("CO", "BTN"):
            keep |= ranges.OVERLIMP_SUITED | ranges.OVERLIMP_EDGE[pos]
    if not (eff and bb and eff > ranges.SHORT_BB * bb):
        keep |= ranges.SHORT_PUSH_LATE | ranges.SHORT_CALL
    if pos == "BB":
        keep |= ranges.BB_DEFEND | ranges.BB_DEFEND_CHEAP
        keep |= (
            ranges.BB_DEFEND_SUITED_WIDE
            | ranges.BB_DEFEND_OFFSUIT_HU
            | ranges.BB_VS_RAISE_HU
        )
    return code in keep


def pre_check_fold(hole, board, pos, size, aggressor=False, opponents=1, ctx=None):
    """True when we already know we'd only check or fold this street."""
    if not board:
        ctx = ctx or {}
        return not playable_preflop(hole, pos, size, ctx.get("eff"), ctx.get("bb"))
    if would_bet_first(hole, board, aggressor, opponents, ctx):
        return False
    if hand_eval.unbeatable(hole, board):
        return False
    return (
        hand_eval.classify(hole, board) == "weak" and hand_eval.outs(hole, board) == 0
    )
