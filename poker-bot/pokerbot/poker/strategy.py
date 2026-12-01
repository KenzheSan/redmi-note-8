"""Decision rules. Cards are strings like 'Ah', 'Td'. Returns one of: fold, check, call, raise, allin."""

import math
from itertools import combinations
from typing import NamedTuple, Optional, Sequence

from pokerbot.poker import (
    amounts,
    four_bet,
    hand_codes,
    history_events,
    opponent_samples,
    postflop_history,
    ranges,
)


def valid_cards(hole: Sequence[str], board: Sequence[str]) -> bool:
    """Partial dealing frames and duplicate cards never represent a decision state."""
    if len(hole) != 2 or len(board) not in (0, 3, 4, 5):
        return False
    cards = list(hole) + list(board)
    return all(isinstance(c, str) and c in DECK for c in cards) and len(
        set(cards)
    ) == len(cards)


def valid_amount(value: object, positive: bool = False) -> bool:
    return (
        isinstance(value, int)
        and not isinstance(value, bool)
        and value >= (1 if positive else 0)
    )


# Ranges agreed with the user. OPEN_RAISE is our open/isolation range in every position (tight play);
# open_range() keeps the wider position charts as the model of how opponents open.
OPEN_RAISE = hand_codes.expand("AA-77, A8s+, KTs+, QTs+, JTs, ATo+, KQo")
# Paid entries stay excluded except the bounded 5-max limp window approved 2026-11-12.
EXCLUDED_SMALL_PAIRS = hand_codes.expand("66-22")
# Opponent range model only; our bounded limps use ranges.LIMP_COMPLETE_SB independently.
LIMP_CALL = hand_codes.expand("22+, 54s, 65s, 76s, 87s, 98s, T9s, JTs, QJs, KQs")
VS_BIG_RAISE = hand_codes.expand("QQ+, AKs, AKo")
# Agreed 2026-11-18: re-raised after our own raise, AA/KK go all-in at once instead of a 4-bet or
# a call of a big 3-bet (the pool 3-bets junk and calls almost any size). QQ/AK keep VS_BIG_RAISE.
SHOVE_VS_RERAISE = hand_codes.expand("AA, KK")
PREMIUM_CALL_ABOVE_BB = 15
# Agreed 2026-11-21: preflop any hand calls when the call is at most this share of the final pot
# (SB completes cost at least 10%, so they keep their own chart).
PREFLOP_CHEAP_CALL_PRICE = 0.08
# K/M labels print three significant digits: a shown Call may understate the payment by 1%.
CALL_LABEL_MAX_ERROR = 0.01
# Without the eligible pot a cheap preflop call needs this many Call totals behind (2026-11-21).
CHEAP_CALL_COVER_MULTIPLE = 2
# Half the pot plus 5%: "Pot: 15K" reads as its lower bound, so an exact half-pot bet must still fit.
PAIR_MID_MAX_POT_SHARE = 0.55
# Three-way a middle pair calls only a third of the pot plus 5% (agreed 2026-11-18): 13-18.11 its
# multiway calls of half-pot bets won 0 of 6 hands (-39 BB).
PAIR_MID_MULTIWAY_MAX_POT_SHARE = 0.35
# A raise after our multiway call folds one pair only above this price: a min-raise or a short
# all-in a few chips over keeps the usual cheap-call rules (review 2026-11-18).
MULTIWAY_RAISE_FOLD_MIN_PRICE = 0.15
# Top pair calls up to a pot-sized bet plus 5%: 09:54 AdJh on 9s-Jc-4c folded to 5500 into a pot read as 5450
# (agreed with the user).
PAIR_TOP_MAX_POT_SHARE = 1.05
# On the old board-height path (regulars, nits, unconfirmed opponents) air c-bets only on dry boards
# topped by this rank or higher (agreed with the user); since 2026-11-27 a confirmed unknown player and
# a station get the air c-bet on any dry flop (_heads_up_flop_cbet).
CBET_AIR_MIN_RANK = hand_codes.RV["Q"]
# Bluffs and semi-bluffs bet this share of the pot: see hu_bet_share and cbet_policy.
BLUFF_POT_SHARE = 0.75
# One heads-up flop/turn bet size per board, whatever the hand (agreed 2026-11-18): strong hands
# bet 1/2, top pair 2/3 and bluffs 3/4 on dry boards, so the size showed the hand backwards. A
# draw board keeps 3/4 for all of them (strong, pot-control top pair, bluffs).
DRY_BOARD_BET_SHARE = 2 / 3
# Marks the new air c-bet (agreed 2026-11-27): the loop asks the executor for the 90% size floor, so a
# smaller preset is cancelled instead of sent (review 2026-11-27).
AIR_CBET_FLOOR = " size floor"
# villain_diagnostics reasons of a confirmed player without a class (air c-bet, agreed 2026-11-27).
AIR_CBET_UNKNOWN_REASONS = ("too_few_known_hands", "unclassified_statistics")
# The heads-up river value bet matches top pair's thin value and the river bluff (agreed
# 2026-11-18): 13-18.11 the pool folded 14 of 16 strong 56-80% river bets and called or raised 8
# of 12 top-pair half-pot bets. A station/maniac keeps its 1.25 pot overbet: it pays and does not read.
RIVER_HU_VALUE_SHARE = 0.5
# Marks the decision for the executor, whose rounding must respect bluff_limit too. Opponent statistics
# recognize flop c-bets by the "c-bet" part.
BLUFF_CBET = " bluff c-bet"
# A call this cheap needs almost no equity: 11:07 AcKh folded 12600 into 504500 (2.4%) on 2h-4h-Qd for lack
# of a draw (agreed with the user 2026-11-07).
CHEAP_CALL_PRICE = 0.05
# Up to 8% the same hands call when the bet is not a raise of ours, no nit made it and no range model can
# judge the hand instead (cheap_equity_call keeps priority). A player behind is allowed as at 5%: K/M bet
# labels keep a caller "live" even after an all-in and a call, and a squeeze costs only this call. 13.11 20:44
# TsTc folded a 5730 all-in into 95650 (5.7%) on 3-7-8-3-Q, -55.9 BB (agreed with the user 2026-11-16).
CHEAP_CALL_WIDE_PRICE = 0.08
# A pair with one of our cards calls up to this price on any street, whether or not the range model knows
# the hand (agreed 2026-11-18, rule coverage audit: of showdown folds at most 10% a pair of ours would
# have won 5 of 7, no pair 0 of 9; under the current rules Td9h 16.11 and Jd9d 18.11 won, 99 and 86 lost).
# Not against a nit, not when the bet raises our own delivered bet, not as a second middle-pair call.
CHEAP_PAIR_CALL_PRICE = 0.10
# A tiny lead must not price a flopped straight like a tiny pot (AJ, 17.11 13:24).
# The raise increment charges 3/4 of the pot after our call; the old 3x floor stays.
STRONG_VALUE_RAISE_POT_SHARE = 0.75
STRONG_MULTIWAY_BET_SHARE = 0.75
STRONG_VALUE_RAISE_FLOOR = " pot floor"
# A flop/turn value raise over a bet needs the hand to be strong against the board, not only by
# category: under STRONG_RAISE_MIN_EQUITY by the range model with at least STRONG_RAISE_BEATEN_SHARE
# of unseen two-card hands already ahead, it calls instead (agreed 2026-11-23). 13-23.11: 51 strong
# raises over a bet won +1735 BB; the gate changes three - 23.11 KdTd on Ks-As-Ts (39%, 7.1%, -126.9
# BB vs QJ), 21.11 77 on Q-Q-Q-5 (54%, 7.8%, -128.5 vs JJ) and 17.11 43 on 4-7-7-7 (36%, +4.5).
STRONG_RAISE_MIN_EQUITY = 0.55
STRONG_RAISE_BEATEN_SHARE = 0.07
# Our blind reads as its lower bound (2.50K -> 2495), which adds 5 chips to the price: 11:17 KhQh folded in
# the SB at 20005 against the 4bb limit. One percent of a big blind absorbs that rounding (agreed 2026-11-07).
FACING_ROUND_BB = 0.01
# The slider may send up to this much above its target (actions.SLIDER_MAX_ERROR).
OPEN_SLIDER_ERROR = 0.05
# A turn draw this strong (flush plus straight draw) keeps betting after our flop c-bet.
COMBO_DRAW_OUTS = 12
# Heads-up flop draws call a cheap bet by two-card equity (~32-35% for 8-9 outs, ~45% for 12+, less
# when the turn brings another bet): a half-pot bet (25%) with 8-11 outs, up to 3/4 pot (30%) with
# 12+ (agreed with the user 2026-11-16; the pool folds to big bets and pays little when we hit).
FLOP_DRAW_CALL_MAX_PRICE = 0.26
FLOP_COMBO_DRAW_CALL_MAX_PRICE = 0.30
# Multiway the same prices pay a good draw (strategy.good_multiway_draw, agreed 2026-12-02): a flush
# draw with at most this many unseen higher cards of its suit (the nut or second nut draw).
MULTIWAY_DRAW_MAX_HIGHER = 1
# Contains " flop draw", so rule_report lists it before the heads-up row.
MULTIWAY_FLOP_DRAW = " multiway flop draw"
# Top pair or an overpair heads-up calls past the one-pair pot limit when its equity against the range
# model, less two standard errors, beats the price by this much: 15:24 KhKc folded at 76% for a 40% price
# to a fish's 3x-pot raise (agreed with the user 2026-10-26).
RANGE_CALL_MARGIN = 0.10
# Top pair facing a second bet after our flop call (agreed with the user 2026-11-15): 13-15 Nov, one pair
# that called the flop and met a turn bet again won 0 of 11 hands (-158 BB), while the same flop calls won
# 6 of 9 when the turn checked through. Shown flop+turn bettors held two pair or better 55% of the time.
# Only a bet up to this price is still paid: 13.11 19:59 JdTc paid 29 BB at 34% and folded the river.
SECOND_BARREL_MAX_PRICE = 0.20
# A station's or a regular's raise of our one-pair bet still folds above this price; a min-raise is paid
# (agreed 2026-11-18: 13:15 KsKh folded 2475 into 22450, a 10% price at 79% range equity). A raise to
# twice our half-pot bet costs 16.7% and keeps folding (16.11 02:07 ThTc paid that and lost 71 BB).
STATION_RAISE_CALL_MAX_PRICE = 0.15
# Top pair with a flush draw (9) or an open-ended straight draw (8) keeps its old calls (review 2026-11-15).
SECOND_BARREL_DRAW_OUTS = 8
# A river flush made with one card on a four-flush board calls a bet up to the pot when at most this many
# unseen higher flush cards beat it (agreed with the user 2026-11-15): the pool bet such rivers with flushes
# in 11 of 12 shown hands, often low ones; 13.11 14:28 QcJd folded a jack-high flush (only Ad/Kd above).
ONE_CARD_FLUSH_MAX_BEATEN = 2
# Low flush called a river raise at 33%: 96fe01b2a70c:6 (approved 2026-11-11).
RIVER_RAISE_NON_NUT_MAX_PRICE = 0.20
# Agreed 2026-11-22 (backlog 16): own two pair or trips/set (a set/trips only on a scary board, where
# it does not raise for value) folds to a raise of our delivered river bet when at least as many unseen
# combos beat it as worse strong hands could raise for value, on a flush/straight/paired board. The pool's river raises were two pair+ in 24 of 27
# showdowns; 13-22.11 replay: JJ, 62 and 82 calls (-119 BB) fold, no won call changes.
RIVER_RAISE_MADE_MAX_PRICE = 0.10
# Fewer beating combos than this (not counting quads/straight flushes) keep the old call.
RIVER_RAISE_MADE_MIN_BEATERS = 10
# Approved 2026-11-12: 27 river-raiser showdowns and Qc5d (paired board, price 20.457%).
# See docs/reports/2026-11-12-river-raise-one-pair-step0.md; unpaired boards keep cheaper calls.
RIVER_RAISE_ONE_PAIR_PAIRED_MAX_PRICE = 0.20
RIVER_RAISE_ONE_PAIR_UNPAIRED_MAX_PRICE = 0.30
# 2026-11-12: 3h3c raised a river full house to 1000 into 13250; use a pot-based floor.
RIVER_FULL_HOUSE_RAISE_POT_SHARE = 0.60
# 2026-11-12: AsAh paid 5630 after BL bet and TL call on Kd Qc 7h 5h Jd.
RIVER_OVERCALL_ONE_PAIR_MAX_PRICE = 0.10
# River middle pair calls a small bet: a quarter of the pot plus rounding (pot reads as its lower bound).
# 10:03 KdTc folded 10000 with 122500 shown after an ace fell (agreed with the user 2026-10-26).
PAIR_MID_RIVER_POT_SHARE = 0.27


def open_range(pos, size):
    """Opening range for a position; falls back to the user's chart when position is unknown."""
    if pos is None:
        return OPEN_RAISE
    table = ranges.OPEN_9MAX if size == 9 else ranges.OPEN_6MAX
    key = {"EP": "EP" if size == 9 else "UTG", "UTG": "UTG" if size != 9 else "EP"}.get(
        pos, pos
    )
    if key == "BB":
        return OPEN_RAISE
    return table.get(key, OPEN_RAISE)


def table_raise_size(iso_to, bb, pos, pot, limpers, ctx):
    """(raise_to, note): our open/isolation sized to the table read (agreed with the user 2026-11-16).

    ctx["table_read"] = {"vpip": average VPIP, "known": profiles counted, "nit": any nit among them}
    of the opponents still in the hand. A loose table (>= TABLE_LOOSE_VPIP, at least
    TABLE_READ_MIN_PLAYERS profiles, no nit) gets a pot-sized 3.5bb open from MP/CO/BTN, exactly the
    panel's Pot preset (review 2026-11-16: 4bb and 2.5bb have no preset and are too short for the
    slider, so a tighter-table size was dropped), and one big blind more over limpers, which the
    slider sends. An unread pot proves no limper count and keeps the size. Before that, an unopened
    pot with read["loose"] >= OPEN_LOOSE_BEHIND_MIN players left to act and no nit/reg among the
    profiled ones gets a 5bb open from MP/CO/BTN (agreed 2026-11-18), sent by the slider like the 5bb
    isolation."""
    read = ctx.get("table_read") or {}
    vpip, known = read.get("vpip"), read.get("known", 0)
    # Unopened pot: every opponent still holding cards acts after our open (agreed 2026-11-18).
    loose = read.get("loose", 0)
    if (
        pot
        and not limpers
        and pos in ("MP", "CO", "BTN")
        and isinstance(loose, int)
        and loose >= ranges.OPEN_LOOSE_BEHIND_MIN
        and not read.get("nit")
        and not read.get("reg")
    ):
        return ranges.OPEN_LOOSE_BEHIND_BB * bb, LOOSE_CALLERS
    if (
        not pot
        or not isinstance(vpip, (int, float))
        or not isinstance(known, int)
        or known < ranges.TABLE_READ_MIN_PLAYERS
        or vpip < ranges.TABLE_LOOSE_VPIP
        or read.get("nit")
    ):
        return iso_to, ""
    if limpers:
        return iso_to + bb, LOOSE_TABLE
    if pos in ("MP", "CO", "BTN"):
        return iso_to + bb // 2, LOOSE_TABLE
    return iso_to, ""


def sized_open(why, raise_to, bb):
    """Our open above 3bb sized by the table read (3.5bb loose table, 5bb loose callers), not an
    isolation over limpers: only such an open scales the later 3-bet answer (open_scale)."""
    if not valid_amount(bb, positive=True) or not valid_amount(raise_to, positive=True):
        return False
    return LOOSE_CALLERS in why or (LOOSE_TABLE in why and raise_to < 4 * bb)


def open_scale(facing, call, bb, open_to=None):
    """How much bigger our loose-table open was than 3bb, to keep the 3-bet answer unchanged.

    The 3-bet call limits were set against a 3bb open. Our 3.5bb loose-table open scales them; since
    2026-11-18 the delivered open target open_to (HandState.open_to: 3.5bb or the 5bb loose-callers
    open) does too, with room for the slider's overshoot. An isolation is never an open_to, so its
    answer stays as before. After our own 3-bet (a 4-bet to answer) or when an all-in caps our call
    cost (facing - call is then not our bet), the limits stay as before (reviews 2026-11-16)."""
    ours = facing - call
    base, loose = 3 * bb, 3 * bb + bb // 2
    top = loose + FACING_ROUND_BB * bb
    if valid_amount(open_to, positive=True):
        top = max(top, open_to * (1 + OPEN_SLIDER_ERROR) + FACING_ROUND_BB * bb)
    if base < ours <= top:
        return ours / base
    return 1.0


def preflop(hole, call, bb, pos=None, size=5, pot=0, ctx=None):
    """Returns (action, why, raise_to). raise_to is the total bet size in chips for 'raise'.

    ctx (optional): {"eff": effective stack in chips, "villain": "station" | "nit" | "maniac" | None,
    "pusher": the raiser shoves preflop often, "table_read": see table_raise_size}.
    """
    ctx = ctx or {}
    # Unknown bank: size against zero proven limpers, keeping the base 3bb raise.
    limpers = max(0, round((pot - 1.5 * bb) / bb)) if pot else 0
    iso_to, note = table_raise_size(
        ranges.iso_size(bb, limpers), bb, pos, pot, limpers, ctx
    )
    action, why, amount = _preflop(hole, call, bb, pos, size, pot, ctx, limpers, iso_to)
    if action == "fold":
        reason = preflop_fold_rescue(
            hand_codes.hand_code(*hole), call, bb, pos, pot, ctx
        )
        if reason is not None:
            return "call", why + reason, 0
    # Only an open or isolation carries the note: a 3-bet/4-bet/push of the same size does not.
    if (
        note
        and action == "raise"
        and amount == iso_to
        and not any(token in why for token in ("bet", "push", "reshove"))
    ):
        why += note
    return action, why, amount


def preflop_fold_rescue(code, call, bb, pos, pot, ctx):
    """Why a preflop fold becomes a call (agreed 2026-11-21), or None.

    Facing a raise, any hand calls at most PREFLOP_CHEAP_CALL_PRICE of the final pot: 19.11 15:19
    KsQc folded 485 into 10450 to a short re-shove the bot did not read as all-in. A short all-in
    (the badge on the proven biggest bet, owed amount from the frame's bets, tracking
    allin_call_values) of at most ranges.SHORT_ALLIN_CALL_MAX_BB is called with
    ranges.CALL_VS_SHORT_ALLIN whoever is behind, except against a nit and only with a known depth
    above the short-stack push/fold. Only folds change: raises and pushes keep priority; 22-66 stay
    out of paid pots and an unraised pot (an SB complete) keeps its chart (review 2026-11-21)."""
    if code in EXCLUDED_SMALL_PAIRS or not (
        valid_amount(call, positive=True) and valid_amount(pot, positive=True)
    ):
        return None
    # A raise is detected on the uncapped amounts: a side-pot ledger or our stack can cap call
    # below a blind (review 2026-11-21); the capped call still prices the odds.
    money = ctx.get("pots") or {}
    ledger_owed = money.get("street_call") if money.get("known") else None
    facing = max(
        [call]
        + [
            value
            for value in (ctx.get("shown_call"), ctx.get("street_call"), ledger_owed)
            if valid_amount(value, positive=True)
        ]
    )
    if facing <= bb and pos != "BB":
        return None
    price = call / (pot + call)
    # A nit's or a regular's preflop all-in is folded, also cheap or short (agreed 2026-11-29).
    if ctx.get("villain") in ("nit", "reg") and (
        ctx.get("villain_allin") or ctx.get("allin_badge_max")
    ):
        return None
    cheap = cheap_call_price(call, pot, ctx)
    if cheap is not None and cheap <= PREFLOP_CHEAP_CALL_PRICE:
        return f" cheap price{cheap:.0%}"
    depth = known_depth(ctx)
    # The limit is on what we owe, proven by the frame's bets: a capped Call (our stack, or a
    # side-pot ledger) hides a bigger shove. Only the badge on the proven biggest bet counts:
    # villain_allin compares displayed amounts, so a rounded tie passes it (review 2026-11-21).
    owed = ctx.get("owed_high")
    if (
        depth is not None
        and depth > ranges.SHORT_BB * bb
        and ctx.get("villain") != "nit"
        # eff/eff_low may rest on a conflicting stack read (review 2026-11-21).
        and not ctx.get("amount_conflict")
        and ctx.get("allin_badge_max") is True
        and valid_amount(owed, positive=True)
        # A Call above what the read bets can explain means a bet was missed.
        and call <= owed
        and owed <= (ranges.SHORT_ALLIN_CALL_MAX_BB + FACING_ROUND_BB) * bb
        and code in ranges.CALL_VS_SHORT_ALLIN
    ):
        return f" vs short allin price{price:.0%}"
    return None


def cheap_call_price(call, pot, ctx):
    """The price of a call by the pot we can win, or None when it cannot be proven.

    A call that may use our whole stack wins only the eligible pot (review 2026-11-21: 72o in the
    BB with 2bb left against a 20bb raise and two callers is 16%, not 3% of the whole pot). The
    ledger's eligible pot prices it when known. Otherwise our chips behind (our stack, or the
    effective depth less our chips already in front) must be at least CHEAP_CALL_COVER_MULTIPLE
    times the Call total's upper bound (label +1%, or owed_high when larger): the margin absorbs
    every K/M rounding of the total and of the chips in front (reviews 2026-11-21; the logged
    cheap calls had 17-60 times cover). A conflicting read of our stack proves no cover."""
    money = ctx.get("pots") or {}
    cost, eligible = money.get("call_cost"), money.get("eligible_pot_before_call")
    if (
        money.get("known")
        and valid_amount(cost, positive=True)
        and valid_amount(eligible, positive=True)
    ):
        return cost / (eligible + cost)
    # Conflicting amounts (our stack, a bet, the pot) may understate the price: only the ledger's
    # own eligible pot above can price the call then (review 2026-11-21).
    if ctx.get("hero_stack_conflict") or ctx.get("amount_conflict"):
        return None
    # The ledger disagrees with the Call shown: the button's price counts only inside the debt
    # the frame's bets prove (review 2026-11-21: a misread 100 for a 450 debt priced 7% for 26%;
    # 21.11 14:00 KhQd's 295 lay in the proven 281-299 while the ledger lagged the shove).
    if "call_mismatch" in (money.get("reasons") or ()):
        low, high = ctx.get("owed_low"), ctx.get("owed_high")
        # Bounds filled from the Call label cannot check that same label (review 2026-11-22).
        if ctx.get("owed_from_label") or not (
            valid_amount(low) and valid_amount(high) and low <= call <= high
        ):
            return None
    depth, shown = known_depth(ctx), ctx.get("shown_call")
    total = shown if valid_amount(shown, positive=True) and shown > call else call
    in_front = total - call
    behind = depth - in_front if depth is not None else None
    payment = total * (1 + CALL_LABEL_MAX_ERROR)
    if valid_amount(ctx.get("owed_high"), positive=True):
        payment = max(payment, ctx["owed_high"])
    covers = (ctx.get("hero_stack_low"), behind)
    if not any(
        valid_amount(v, positive=True) and v >= CHEAP_CALL_COVER_MULTIPLE * payment
        for v in covers
    ):
        return None
    return call / (pot + call)


def _preflop(hole, call, bb, pos, size, pot, ctx, limpers, iso_to):
    """The preflop rules with the open/isolation size already chosen."""
    code = hand_codes.hand_code(*hole)
    tag = f"{code} {pos or '?'}"
    eff = ctx.get("eff")
    facing = ctx.get("street_call", call)
    if ctx.get("aggressor") or ctx.get("limped_preflop"):
        if valid_amount(ctx.get("shown_call"), positive=True):
            facing = max(facing, ctx["shown_call"])
    if ctx.get("limped_preflop") and call > 0:
        # Our delivered complete already matched the BB: another payment faces a raise.
        facing = max(facing, bb + call)
    if code in EXCLUDED_SMALL_PAIRS:
        reason = limp_call_reason(code, call, facing, bb, pos, size, limpers, ctx)
        if reason is None:
            reason = bb_set_mine_reason(code, call, facing, bb, pos, size, pot, ctx)
        if reason is not None:
            return "call", tag + reason, 0
        return ("check" if call == 0 else "fold"), tag + " excluded small pair", 0
    behind = ctx.get("live_behind", 1)
    if (
        ctx.get("villain_allin")
        and ctx.get("hero_covers")
        # A nit's or a regular's all-in is strong: no call by price (agreed 2026-11-29); premiums
        # keep their own branches below.
        and ctx.get("villain") not in ("nit", "reg")
        # Premiums keep the existing isolation branches while anyone can still respond.
        and not (code in VS_BIG_RAISE and behind > 0)
        and valid_amount(call, positive=True)
        and valid_amount(pot, positive=True)
    ):
        chart = allin_call_chart(call / (pot + call), behind, call, bb, ctx)
        if code in chart:
            return "call", f"{tag} vs allin price{call / (pot + call):.0%}", 0
    unraised = facing == 0 or (facing <= bb and pos != "BB")

    # Short stack: push/fold. All-in with the push range, re-shove a raise only with premiums.
    if eff and eff <= ranges.SHORT_BB * bb:
        tag += f" short{eff // bb}bb"
        push = ranges.SHORT_PUSH_LATE if pos in ("BTN", "SB") else ranges.SHORT_PUSH
        if unraised:
            if code in push:
                return "allin", tag + " push", eff
            return ("check", tag, 0) if facing == 0 else ("fold", tag, 0)
        if ctx.get("pusher"):
            tag += " vs pusher"
        call_range = (
            ranges.SHORT_CALL_VS_PUSHER if ctx.get("pusher") else ranges.SHORT_CALL
        )
        return (
            ("allin", tag + " reshove", eff) if code in call_range else ("fold", tag, 0)
        )

    if size == 5 and pos in ("MP", "CO", "BTN", "SB", "BB"):
        return _preflop_5max(
            code, tag, facing, bb, pos, limpers, iso_to, ctx, pot, call=call
        )
    if facing == 0:  # big blind, nobody raised
        return ("raise", tag, iso_to) if code in OPEN_RAISE else ("check", tag, 0)
    # Unraised pot: open / isolate with the blue chart, else fold. In the big blind any call
    # means someone raised (a min-raise costs exactly 1bb more), so the BB goes to the raise branch.
    if unraised:
        if code in OPEN_RAISE:
            return "raise", tag, iso_to
        return "fold", tag, 0
    # Facing a raise. A nit's raise is respected: only premiums continue. Against a shove-sized raise a
    # premium calls: a re-raise there is an All-in the panel may not offer (agreed with the user).
    if code in VS_BIG_RAISE:
        if facing > PREMIUM_CALL_ABOVE_BB * bb:
            return "call", tag + " vs big raise", 0
        return "raise", tag + " 3bet", 3 * (facing + bb)
    if ctx.get("villain") == "nit":
        return "fold", tag + " vs nit", 0
    if facing > (4 + FACING_ROUND_BB) * bb:
        return "fold", tag, 0
    if pos == "BB" and code in ranges.BB_DEFEND:
        return "call", tag, 0
    return ("call", tag, 0) if code in OPEN_RAISE else ("fold", tag, 0)


ALLIN_PRICE_STEPS = (0.25, 0.33, 0.40, 0.50)


def allin_call_chart(price, behind, call, bb, ctx):
    """Hands that call a proven preflop all-in at this price, one row per number of players behind.

    The 10 Nov charts (25/33/40%, one step stricter with anyone behind) hold everywhere. Heads-up
    against the shover only, not short-stacked with someone behind, they gain the 2026-11-14
    extension: 77+/AJ+ (99+/AQ+ above 40 BB) up to the 50% price a heads-up shove always has, and
    TT-JJ at 40-50% with exactly one player behind. Two or more behind keep the old charts here;
    preflop_fold_rescue still calls a short all-in of at most 10 BB with 77+/AJ+/KQs (2026-11-21)."""
    old = (ranges.CALL_VS_ALLIN_25, ranges.CALL_VS_ALLIN_33, ranges.CALL_VS_ALLIN_40)
    step = next((i for i, bound in enumerate(ALLIN_PRICE_STEPS) if price <= bound), 4)
    shifted = step + int(behind > 0)
    chart = set(old[shifted]) if shifted < len(old) else set()
    opponents, eff = ctx.get("opponents"), ctx.get("eff")
    heads_up = isinstance(opponents, int) and opponents - behind == 1
    short = valid_amount(eff, positive=True) and eff <= ranges.SHORT_BB * bb
    if not heads_up or behind > 1 or (behind == 1 and short) or step >= 4:
        return chart
    extra = (
        ranges.CALL_VS_ALLIN_EXTRA
        if call <= ranges.ALLIN_EXTENSION_MAX_BB * bb
        else ranges.CALL_VS_ALLIN_EXTRA_DEEP
    )
    if behind == 0 and step >= 2:
        chart |= extra
    if behind == 1:
        chart |= extra if step <= 2 else ranges.CALL_VS_ALLIN_ONE_BEHIND
    return chart


# Reasons of limp_call_reason: a delivered Call with one of them marks the hand as limped (loop).
LIMP_CALL_REASONS = (" limp complete", " overlimp small pair", " overlimp suited")
# Wider BB defence (agreed 2026-12-02), one reason per branch so the journal can score each over
# distance. A delivered BB_SET_MINE Call arms the small-pair no-set guard (turn_execution).
BB_WIDE_SUITED = " bb wide suited"
BB_WIDE_OFFSUIT_HU = " bb wide offsuit hu"
BB_WIDE_HU_RAISE = " bb vs raise hu"
BB_SET_MINE = " bb set mine"


def limp_call_reason(code, call, facing, bb, pos, size, limpers, ctx):
    """A lower bound permits only the new cheap call, never a short-stack All-in."""
    if (
        size != 5
        or pos not in ("SB", "CO", "BTN")
        or limpers < 1
        or not valid_amount(call, positive=True)
        or not valid_amount(bb, positive=True)
        or call > bb
        or facing > bb
        or facing <= 0
        or ctx.get("villain") == "maniac"
        or ctx.get("aggressor")
        or ctx.get("limped_preflop")
    ):
        return None
    depth = ctx.get("eff")
    if depth is None:
        depth = ctx.get("eff_low")
    if not valid_amount(depth, positive=True) or depth <= ranges.SHORT_BB * bb:
        return None
    small_pair = code in EXCLUDED_SMALL_PAIRS
    # The SB complete keeps its own >12BB depth; the CO/BTN suited overlimp needs 20 calls.
    suited = pos in ("CO", "BTN") and code in ranges.OVERLIMP_SUITED
    # Sets and suited draws pay off only deep: both need 20 calls behind.
    if (small_pair or suited) and depth < ranges.LIMP_SET_MINE_DEPTH_MULTIPLE * call:
        return None
    if pos == "SB" and code in ranges.LIMP_COMPLETE_SB:
        return " limp complete"
    if pos in ("CO", "BTN") and small_pair:
        return " overlimp small pair"
    if suited:
        return " overlimp suited"
    return None


def bb_wide_blocked(bb, ctx):
    """Shared guards of the wider BB calls (review xhigh 2026-12-02), True when any fails.

    The frame proves one raise level (ctx single_raise, tracking.single_raise_level): after our own
    call a re-raise shows two. Not after our raise or limp, no all-in sign (the all-in price tables
    decide), no money conflict, no nit or regular anywhere in the hand (table_read sees every seat,
    the villain only the bet leader) and a known depth above push/fold."""
    read = ctx.get("table_read") or {}
    depth = known_depth(ctx)
    return bool(
        ctx.get("single_raise") is not True
        or ctx.get("aggressor")
        or ctx.get("limped_preflop")
        or ctx.get("villain") in ("nit", "reg")
        or read.get("nit")
        or read.get("reg")
        or ctx.get("villain_allin")
        or ctx.get("all_in_signal")
        or ctx.get("allin_badge_max")
        or ctx.get("amount_conflict")
        or ctx.get("hero_stack_conflict")
        or depth is None
        or depth <= ranges.SHORT_BB * bb
    )


def bb_set_mine_reason(code, call, facing, bb, pos, size, pot, ctx):
    """22-66 in the BB call one raise up to BB_SET_MINE_MAX_RAISE_BB to hit a set (2026-12-02).

    The guides set-mine small pairs deep against loose-passive players: 20 calls behind (eff, else
    eff_low) besides the shared guards (bb_wide_blocked). An unread pot never widens.
    Postflop the no-set guard checks or folds."""
    owed = max(call, facing) if valid_amount(call) and valid_amount(facing) else 0
    if (
        size != 5
        or pos != "BB"
        or code not in EXCLUDED_SMALL_PAIRS
        or not valid_amount(bb, positive=True)
        or not valid_amount(owed, positive=True)
        or not valid_amount(pot, positive=True)
        or owed + bb > (ranges.BB_SET_MINE_MAX_RAISE_BB + FACING_ROUND_BB) * bb
        or bb_wide_blocked(bb, ctx)
        or known_depth(ctx) < ranges.BB_SET_MINE_DEPTH_MULTIPLE * owed
    ):
        return None
    return BB_SET_MINE


def bb_wide_defend_reason(code, facing, raise_size, pot, bb, ctx):
    """Why the BB calls one raise with a hand outside its old charts (agreed 2026-12-02), or None.

    Suited hands play well multiway: they join BB_DEFEND wherever it applies (a small raise or a
    multiway price). Dominated offsuit hands call only heads-up: the pot itself shows no caller
    (not clamped by the seat count, which misses an unread card strip) and one opponent is in the
    hand. Heads-up against a 2.5-4bb raise BB_VS_RAISE_HU joins the narrow chart. An unread pot
    never widens; the shared guards are bb_wide_blocked."""
    if (
        not valid_amount(pot, positive=True)
        or not valid_amount(facing, positive=True)
        or not valid_amount(raise_size, positive=True)
        or bb_wide_blocked(bb, ctx)
    ):
        return None
    price = facing / (pot + facing)
    small = (
        raise_size <= ranges.BB_DEFEND_MAX_RAISE_BB * bb
        or price <= ranges.BB_DEFEND_MAX_PRICE
    )
    # Callers in raise sizes, as the squeeze counts them; dead blinds stay under one raise.
    callers = int((pot - raise_size - bb) / raise_size + 0.05)
    heads_up = callers <= 0 and ctx.get("opponents") == 1
    if small and code in ranges.BB_DEFEND_SUITED_WIDE:
        return BB_WIDE_SUITED
    if small and heads_up and code in ranges.BB_DEFEND_OFFSUIT_HU:
        return BB_WIDE_OFFSUIT_HU
    if (
        not small
        and heads_up
        and raise_size <= (ranges.BB_VS_RAISE_HU_MAX_RAISE_BB + FACING_ROUND_BB) * bb
        and code in ranges.BB_VS_RAISE_HU
    ):
        return BB_WIDE_HU_RAISE
    return None


def _preflop_5max(
    code, tag, facing, bb, pos, limpers, iso_to, ctx, pot=0, *, call=None
):
    """The agreed 5-max chart (2026-10-26); short stacks are handled before this."""
    if facing == 0:  # big blind, checked to: raise limpers with the MP range
        return (
            ("raise", tag, iso_to)
            if code in ranges.ISO_5MAX["BB"]
            else ("check", tag, 0)
        )
    if facing <= bb and pos != "BB":
        chart = ranges.OPEN_5MAX[pos] if limpers == 0 else ranges.ISO_5MAX[pos]
        if code in chart and code not in EXCLUDED_SMALL_PAIRS:
            return "raise", tag, iso_to
        reason = limp_call_reason(
            code, facing if call is None else call, facing, bb, pos, 5, limpers, ctx
        )
        return ("call", tag + reason, 0) if reason is not None else ("fold", tag, 0)
    aggressor = ctx.get("aggressor")
    posted = (
        0
        if aggressor or ctx.get("limped_preflop")
        else {"BB": bb, "SB": bb // 2}.get(pos, 0)
    )
    raise_size = facing + posted
    in_position = pos in ("CO", "BTN")
    base = (3 if in_position else 4) * raise_size
    # A squeeze adds one raise size per caller already in (agreed 2026-10-26): 14:21 AsAd in the BB
    # faced 7005 and three callers, SB included (pot 29950), and 3-bet 28020, now 49035. Callers are the
    # pot less the raise and our own blind, in raise sizes; dead blinds and a pot read at its lower bound
    # stay under one raise. Players still in the hand bound them from above (those behind us included).
    callers = 0
    if pot and not aggressor:
        callers = int((pot - raise_size - posted) / raise_size + 0.05)
        callers = max(0, min(callers, ctx.get("opponents", 1) - 1))
    three_bet = base + callers * raise_size
    # The squeeze part never takes a raise past half the stack (that would be an All-in path).
    eff = ctx.get("eff")
    if eff and three_bet > eff / 2:
        three_bet = max(base, int(eff // 2))
    if code in VS_BIG_RAISE:
        if aggressor and code in SHOVE_VS_RERAISE:
            shove = _reraise_shove(tag, ctx)
            if shove is not None:
                return shove
        if facing > PREMIUM_CALL_ABOVE_BB * bb:
            return "call", tag + " vs big raise", 0
        if aggressor:
            return _four_bet_size(tag, 3 * (facing + bb), ctx)
        evidence = four_bet.preflop_context(ctx.get("history_events", ()), bb)
        if (
            evidence
            and evidence["level"] == 2
            and not evidence["hero_raised"]
            and not evidence["closed"]
            and ctx.get("four_bet_current", True)
            and not four_bet.PREFLOP_CONFLICTS
            & set((ctx.get("pots") or {}).get("reasons", ()))
            and evidence["last"]["bounds"][0]
            <= facing + evidence["hero_bet"]
            <= evidence["last"]["bounds"][1]
        ):
            target = evidence["last"]["to"] * (22 if in_position else 25) // 10
            return _four_bet_size(tag, target, ctx)
        return "raise", tag + " 3bet", three_bet
    if ctx.get("villain") == "nit":
        return "fold", tag + " vs nit", 0
    limps = sb_late_three_bet_limpers(code, pos, call, bb, aggressor, ctx)
    if limps is not None:
        # Squeeze sizing: one more raise for each limper still to act behind (agreed 2026-11-29).
        # The size must fit half the known depth and of our stack, else the old fold: no new
        # all-in path (review 2026-11-29).
        size = base + limps * raise_size
        depth = known_depth(ctx)
        own = ctx.get("hero_stack_low")
        if (
            depth is not None
            and size <= depth / 2
            and (not valid_amount(own, positive=True) or size <= own / 2)
        ):
            line = SB_LATE_ISO_3BET if limps else SB_LATE_OPEN_3BET
            return "raise", tag + line, size
    if aggressor:
        reason = cheap_reraise_call(code, call, pot, bb, ctx)
        if reason is None:
            reason = unproven_cheap_reraise_call(call, pot, bb, ctx, code)
        if reason is not None:
            return "call", tag + reason, 0
    if facing > (4 + FACING_ROUND_BB) * bb:
        scale = (
            open_scale(facing, call, bb, ctx.get("hero_open_to")) if aggressor else 1.0
        )
        if (
            aggressor
            and in_position
            and code in ranges.VS_3BET_CALL
            and facing <= ranges.VS_3BET_CALL_MAX_BB * bb * scale
        ):
            return "call", tag + " vs 3bet", 0
        # A call that would leave less than two such calls behind belongs to the All-in decision instead.
        if (
            aggressor
            and ctx.get("villain") == "maniac"
            and code in ranges.VS_3BET_CALL_MANIAC
            and facing <= ranges.VS_3BET_CALL_MANIAC_MAX_BB * bb * scale
            and not (eff and facing > eff / 3)
        ):
            return "call", tag + " vs maniac 3bet", 0
        if not aggressor and big_raise_pair_call(
            code, raise_size, posted, bb, pot, ctx
        ):
            return "call", tag + " vs big raise pair", 0
        return "fold", tag, 0
    if not aggressor and pos in ("BTN", "SB", "BB") and code in ranges.THREE_BET_LATE:
        return "raise", tag + " 3bet", three_bet
    # A station calls 3-bets with worse, so more hands 3-bet for value against it (agreed 2026-10-26).
    # A maniac opens so wide that the same hands are ahead of his range (agreed with the user 2026-10-26).
    # An unknown player on these tables does too: 11:06 Ks2s paid a 3-bet to 157000 (agreed 2026-11-07).
    # Against an unknown player only AQs is left (agreed 2026-11-18): see ranges.THREE_BET_VS_UNKNOWN.
    villain = ctx.get("villain")
    value_3bets = (
        ranges.THREE_BET_VS_UNKNOWN if villain is None else ranges.THREE_BET_VS_STATION
    )
    if (
        not aggressor
        and villain in ("station", "maniac", None)
        and (
            code in value_3bets
            or (villain == "maniac" and code in ranges.THREE_BET_VS_MANIAC_PAIRS)
        )
    ):
        return "raise", f"{tag} 3bet vs {villain or 'unknown'}", three_bet
    if pos == "BB":
        # Callers already in make the price good enough for the wide chart: 10:27 Qh8h folded 10000
        # into 44950 (agreed with the user 2026-10-26). An unread pot (0) never widens it.
        price = facing / (pot + facing) if pot else 1.0
        calls = (
            ranges.BB_DEFEND
            if raise_size <= ranges.BB_DEFEND_MAX_RAISE_BB * bb
            or price <= ranges.BB_DEFEND_MAX_PRICE
            else ranges.BB_VS_RAISE
        )
        if price <= ranges.BB_DEFEND_CHEAP_PRICE:
            calls = calls | ranges.BB_DEFEND_CHEAP
    else:
        calls = ranges.CALL_IP_5MAX if in_position else ranges.CALL_OOP_5MAX
    if code in calls:
        return "call", tag, 0
    reason = (
        bb_wide_defend_reason(code, facing, raise_size, pot, bb, ctx)
        if pos == "BB"
        else None
    )
    return ("call", tag + reason, 0) if reason is not None else ("fold", tag, 0)


SB_LATE_OPEN_3BET = " 3bet vs late open"
SB_LATE_ISO_3BET = " 3bet vs late iso"


def sb_late_three_bet_limpers(code, pos, call, bb, aggressor, ctx):
    """The limpers still to act when the SB 3-bets AQo against a late open, or None.

    Agreed with the user 2026-11-29 (backlog item 12): regulars play the SB 3-bet-or-fold and
    3-bet AQo for value against a CO/BTN open; over limpers the isolation is as wide. The opener
    must be proven by the journal (ctx opener_position, decision_context.opener_position) in the
    mapping that also puts us in the SB (journal_position). The frame, every bet read, shows one
    raise level (single_raise) with exactly one bet on it, every other bet holds the big blind by
    its interval (the BB and the limps, bets_at_blind) and none lies between: a caller of the raise
    keeps the fold. The frame's top bet stays within SB_LATE_3BET_MAX_RAISE_BB and the Call label
    within the debt the bets prove (review 2026-11-29). A station or maniac keeps its own 26.10
    3-bet branch."""
    top, low, high = ctx.get("top_bet_high"), ctx.get("owed_low"), ctx.get("owed_high")
    at_blind = ctx.get("bets_at_blind")
    if (
        aggressor
        or pos != "SB"
        or code not in ranges.SB_LATE_3BET
        or ctx.get("villain") in ("station", "maniac")
        or ctx.get("opener_position") not in ("CO", "BTN")
        or ctx.get("journal_position") != "SB"
        or ctx.get("single_raise") is not True
        or ctx.get("bets_above_blind") != 1
        or ctx.get("bets_below_blind") != 0
        or not valid_amount(bb, positive=True)
        or not valid_amount(at_blind, positive=True)
        or not all(valid_amount(v) for v in (top, low, high, call))
        or not low <= call <= high
        or top > ranges.SB_LATE_3BET_MAX_RAISE_BB * bb
    ):
        return None
    return at_blind - 1


def big_raise_pair_call(code, raise_size, posted, bb, pot, ctx):
    """TT/JJ call one raise of at most ranges.BIG_RAISE_PAIR_MAX_BB (agreed 2026-11-21).

    The raise is the shown total when it is bigger than our price plus blind (after our own call
    the price is only the increment). One raise means everybody else put in at most a big blind:
    the pot less the raise and our blind stays within ranges.BIG_RAISE_OTHERS_MAX_BB, so a cold
    3-bet over an open never counts. The frame must also show one bet level above the big blind
    (ctx["single_raise"], tracking.single_raise_level): a 2bb open under a 6bb 3-bet fits the pot
    bound. A call above a third of the known depth is an All-in decision."""
    if (
        code not in ranges.BIG_RAISE_CALL_PAIRS
        or not valid_amount(pot, positive=True)
        or ctx.get("single_raise") is not True
        or ctx.get("amount_conflict")
    ):
        return False
    # The total is the frame's highest bet: a Call capped by our stack hides the full raise, and a
    # Call the bets cannot explain (9bb shown, 5.5bb the only raise) keeps the fold (review
    # 2026-11-21).
    total, shown = ctx.get("top_bet_high"), ctx.get("shown_call")
    if not valid_amount(total, positive=True) or raise_size > total:
        return False
    if valid_amount(shown, positive=True) and shown > total:
        return False
    if total > (ranges.BIG_RAISE_PAIR_MAX_BB + FACING_ROUND_BB) * bb:
        return False
    # The same bound on the frame's bets: a pot read short (750 with a 600 raise and a 600 call
    # on the table) must not hide a caller (review 2026-11-21).
    limit = (ranges.BIG_RAISE_OTHERS_MAX_BB + FACING_ROUND_BB) * bb
    others = ctx.get("other_bets_low")
    if pot - total - posted > limit or not valid_amount(others) or others > limit:
        return False
    depth = known_depth(ctx)
    return not (depth is not None and total > depth / 3)


def known_depth(ctx):
    """The read effective stack, else (only when unread) the remembered lower bound.

    A read eff, even an invalid one, is never replaced by eff_low (as _four_bet_size did)."""
    depth = ctx.get("eff") if ctx.get("eff") is not None else ctx.get("eff_low")
    return depth if valid_amount(depth, positive=True) else None


def _postflop_order(snapshot):
    """Seats in postflop acting order (left of the dealer first), or None if unknown."""
    order, dealer = snapshot.get("seat_order"), snapshot.get("dealer")
    if not order or dealer not in order:
        return None
    start = order.index(dealer) + 1
    return order[start:] + order[:start]


def _chips_behind(snapshots, seat):
    """Lowest chips the seat can hold behind now, from its last readable stack.

    A fresh raiser's stack is often hidden by its bet chips (13.11 23:33 BL raised to 2500 with
    no stack read): the last read stack minus everything bet since then bounds it from below."""
    if not snapshots:
        return None
    last = snapshots[-1].get("seats", {}).get(seat, {})
    current = amounts.bounds(last.get("bet"), last.get("bet_step", 1))
    if current is None:
        return None
    for snapshot in reversed(snapshots):
        record = snapshot.get("seats", {}).get(seat, {})
        stack = record.get("stack")
        if not valid_amount(stack, positive=True) or record.get("stack_conflict"):
            continue
        stack_bounds = amounts.bounds(stack, record.get("stack_step", 1))
        bet_then = amounts.bounds(record.get("bet"), record.get("bet_step", 1))
        if stack_bounds is None or bet_then is None:
            continue  # step 0 right after a raise: an earlier proven read still bounds it
        behind = stack_bounds[0] - (current[1] - bet_then[0])
        return behind if behind > 0 else None
    return None


def _single_reraise_evidence(ctx, call, bb):
    """The journal's proof that the price we face is exactly one opponent's re-raise of our
    first raise (no gap, conflict or stale frame), else None. Stack and seat order unchecked."""
    evidence = four_bet.preflop_context(ctx.get("history_events", ()), bb)
    if (
        not evidence
        or evidence["level"] != 2
        or evidence["raises"][0]["seat"] != "ME"
        or evidence["closed"]
        or not ctx.get("four_bet_current", True)
        or four_bet.PREFLOP_CONFLICTS & set((ctx.get("pots") or {}).get("reasons", ()))
        or not (
            evidence["last"]["bounds"][0]
            <= call + evidence["hero_bet"]
            <= evidence["last"]["bounds"][1]
        )
    ):
        return None
    return evidence


def reraise_of_our_open(ctx, call, bb):
    """Proof that exactly one opponent re-raised our open, with his chips behind and our position.

    Review 2026-11-14: `aggressor` alone also covers our 3-bet facing a 4-bet and a cold 4-bet
    after someone else's 3-bet. Any doubt (gap, conflict, stale frame, unread stack) is None."""
    evidence = _single_reraise_evidence(ctx, call, bb)
    if evidence is None:
        return None  # the price we face is not exactly this re-raise
    snapshots = [
        e for e in ctx.get("history_events", ()) if e.get("type") == "snapshot"
    ]
    snapshot = snapshots[-1] if snapshots else {}
    raiser = evidence["last"]["seat"]
    behind = _chips_behind(snapshots, raiser)
    order = _postflop_order(snapshot)
    if (
        behind is None
        or snapshot.get("seats", {}).get(raiser, {}).get("badge") == "allin"
        or order is None
        or "ME" not in order
        or raiser not in order
    ):
        return None
    return dict(behind=behind, in_position=order.index("ME") > order.index(raiser))


def cheap_reraise_call(code, call, pot, bb, ctx):
    """' vs cheap reraise price..' when a proven re-raise of our open is cheap enough, else None.

    Price = call / (pot + call). Any hand we opened up to 20%, the strong part up to 30% (suited
    broadways too when we act after the re-raiser), TT/JJ up to 40% (agreed 2026-11-14: 74 re-raises
    7-13 Nov, 57 folds, JJ folded 2bb at 11%). Players still to act behind us move every hand one
    tier stricter, as for all-in calls. Since 2026-11-16 light_reraise() widens heads-up re-raises of
    an unlimped open. Both we and the re-raiser keep 15 calls behind, except the strong hands
    (agreed 2026-11-22: 20.11 23:20 KcQc folded 2bb at 14% with 13.5 calls behind); a nit was
    folded before, an all-in keeps its own rules."""
    return _cheap_reraise(code, call, pot, bb, ctx)[0]


def _cheap_reraise(code, call, pot, bb, ctx):
    """(reason or None, the first refusing gate or None) of cheap_reraise_call."""
    if ctx.get("villain_allin"):
        return None, "villain_allin"
    if not valid_amount(call, positive=True) or not valid_amount(pot, positive=True):
        return None, "amounts"
    reraise = reraise_of_our_open(ctx, call, bb)
    if reraise is None:
        return None, "no_proven_reraise"
    depth = known_depth(ctx)
    if depth is None:
        return None, "depth_unknown"
    # Implied odds matter for hands that need to hit; the strong ones are paid by the price alone.
    strong = ranges.VS_CHEAP_RERAISE_STRONG | (
        ranges.VS_CHEAP_RERAISE_STRONG_IP if reraise["in_position"] else set()
    )
    need = ranges.VS_CHEAP_RERAISE_DEPTH_CALLS * call
    if code not in strong:
        if depth < need:
            return None, "depth_calls"
        if reraise["behind"] < need:
            return None, "raiser_behind_calls"
    price = call / (pot + call)
    tiers = (None, strong, ranges.VS_CHEAP_RERAISE_PAIRS)  # None: any hand we opened
    shift = int(ctx.get("live_behind", 1) > 0)
    for tier, bound in enumerate(ranges.VS_CHEAP_RERAISE_PRICES):
        if price > bound:
            continue
        index = tier + shift
        if index < len(tiers) and (tiers[index] is None or code in tiers[index]):
            return f" vs cheap reraise price{price:.0%}", None
    if light_reraise(code, price, reraise["in_position"], bb, ctx):
        return f" vs light reraise price{price:.0%}", None
    return None, "price_tier_behind" if shift else "price_tier"


# A re-raise of our raise that the journal cannot prove (gaps, unknown actions: 15 of 22 cheap folds
# 13-18.11) is still called when it is this cheap and small (agreed 2026-11-18: 18.11 15:03 KsJs folded
# 3245 into 12650, 20.4%; TT 9%, JJ 11%, KQo 13% folded the same way). 21%, not 20%: the price is
# measured from rounded labels and KsJs was 20.4%. The chip cap bounds the risk of an unknown depth.
UNPROVEN_RERAISE_MAX_PRICE = 0.21
UNPROVEN_RERAISE_MAX_BB = 10
# The opponent's total on the Call button over our own bet on the same frame: one re-raise of the pool
# stays under it (KsJs: 7250 over 4005, 1.8x), a 4-bet on top of a 3-bet is far above (9000 over 1500,
# 6x). This proves a single re-raise from the screen where the journal misses raises (review 2026-11-18).
UNPROVEN_RERAISE_MAX_MULTIPLE = 3.5


def unproven_cheap_reraise_call(call, pot, bb, ctx, code=None):
    """' vs cheap unproven reraise price..' for any hand we raised, else None: price up to
    UNPROVEN_RERAISE_MAX_PRICE, the call at most UNPROVEN_RERAISE_MAX_BB big blinds, not against an
    all-in (villain_allin or the engine's all_in_signal), a read live_behind of 0, and only when
    four_bet.preflop_context proves nothing. Review 2026-11-18: the shown total is at most
    UNPROVEN_RERAISE_MAX_MULTIPLE times our own bet on this frame (one re-raise, not a 4-bet), the
    journal shows our single raise with no raise before it and no later input of ours
    (_unproven_reraise_pot; with another caller in the pot only VS_CHEAP_RERAISE_STRONG hands,
    agreed 2026-11-18), a money conflict or a stale frame refuses as in the proven branch, and a
    read depth must still keep VS_CHEAP_RERAISE_DEPTH_CALLS such calls behind, except the strong
    hands (2026-11-22); a nit was folded before."""
    return _unproven_cheap_reraise(call, pot, bb, ctx, code)[0]


def _unproven_cheap_reraise(call, pot, bb, ctx, code):
    """(reason or None, the first refusing gate or None) of unproven_cheap_reraise_call."""
    events = ctx.get("history_events", ())
    shown = ctx.get("shown_call")
    hero_bet = shown - call if valid_amount(shown, positive=True) else None
    pot_kind = (
        _unproven_reraise_pot(events, bb, hero_bet)
        if valid_amount(hero_bet, positive=True)
        else None
    )
    # The journal can miss a caller the frame still shows (review 2026-11-18): heads-up needs
    # exactly one opponent on the last snapshot who matches our bet; anything else is multiway.
    if pot_kind == "heads-up" and _opponents_matching(events, hero_bet) != 1:
        pot_kind = "multiway"
    gates = (
        ("villain_allin", lambda: ctx.get("villain_allin")),
        # A visible badge or a ledger hint, even with the bet unread (review 2026-11-18).
        ("all_in_signal", lambda: ctx.get("all_in_signal")),
        (
            "amounts",
            lambda: (
                not (
                    valid_amount(call, positive=True)
                    and valid_amount(pot, positive=True)
                    and valid_amount(bb, positive=True)
                )
            ),
        ),
        ("call_above_cap", lambda: call > UNPROVEN_RERAISE_MAX_BB * bb),
        ("hero_bet_unread", lambda: hero_bet is None or hero_bet <= bb),
        (
            "not_single_reraise",
            lambda: shown > UNPROVEN_RERAISE_MAX_MULTIPLE * hero_bet,
        ),
        # Only where the journal proves nothing: a proven short or all-in re-raiser, a 4-bet and
        # players still to act keep cheap_reraise_call's answers; so does an invalid read depth.
        ("journal_proves", lambda: _journal_decides(ctx, call, bb, code)),
        ("live_behind", lambda: ctx.get("live_behind") != 0),
        ("stale_frame", lambda: not ctx.get("four_bet_current", True)),
        (
            "money_conflict",
            lambda: (
                four_bet.PREFLOP_CONFLICTS
                & set((ctx.get("pots") or {}).get("reasons", ()))
            ),
        ),
        ("pot_shape", lambda: pot_kind is None),
        (
            "multiway_not_strong",
            lambda: (
                pot_kind == "multiway" and code not in ranges.VS_CHEAP_RERAISE_STRONG
            ),
        ),
        (
            "invalid_eff",
            lambda: (
                ctx.get("eff") is not None
                and not valid_amount(ctx.get("eff"), positive=True)
            ),
        ),
    )
    for name, refuses in gates:
        if refuses():
            return None, name
    depth = known_depth(ctx)
    if (
        code not in ranges.VS_CHEAP_RERAISE_STRONG
        and depth is not None
        and depth < ranges.VS_CHEAP_RERAISE_DEPTH_CALLS * call
    ):
        return None, "depth_calls"
    price = call / (pot + call)
    if price > UNPROVEN_RERAISE_MAX_PRICE:
        return None, "price"
    return f" vs cheap unproven reraise price{price:.0%}", None


def _journal_decides(ctx, call, bb, code=None):
    """True when the proven branch owns the answer: the journal proves a 4-bet or any other
    raise sequence, or a single re-raise of ours with the re-raiser's stack and seat order read.
    A proven single re-raise whose re-raiser stack or order is unread falls back to the unproven
    call (hole 2, 2026-11-22), unless his badge shows all-in."""
    events = ctx.get("history_events", ())
    if four_bet.preflop_context(events, bb) is None:
        return False
    evidence = _single_reraise_evidence(ctx, call, bb)
    if evidence is None or reraise_of_our_open(ctx, call, bb) is not None:
        return True
    snapshots = [e for e in events if e.get("type") == "snapshot"]
    seats = (snapshots[-1].get("seats") or {}) if snapshots else {}
    raiser = evidence["last"]["seat"]
    if seats.get(raiser, {}).get("badge") == "allin":
        return True
    # A read stack of the re-raiser keeps the proven depth rule even with the seat order unread
    # (review 2026-11-22); the strong part needs no depth there either. The stack read on the
    # last frame is already what he has behind: a rounded bet beside it must not void it.
    record = seats.get(raiser, {})
    read = (
        amounts.bounds(record.get("stack"), record.get("stack_step", 1))
        if valid_amount(record.get("stack")) and not record.get("stack_conflict")
        else None
    )
    behind = read[0] if read is not None else _chips_behind(snapshots, raiser)
    return (
        behind is not None
        and code not in ranges.VS_CHEAP_RERAISE_STRONG
        and behind < ranges.VS_CHEAP_RERAISE_DEPTH_CALLS * call
    )


def cheap_reraise_diagnosis(hole, call, pot, bb, ctx):
    """Why each cheap re-raise call refused, for the decision journal (no decision of its own).
    The price is normalized as decide() does before preflop()."""
    code = hand_codes.hand_code(*hole)
    money = ctx.get("pots") or {}
    if money.get("required") and money.get("known"):
        ctx = dict(ctx, street_call=money.get("street_call", call))
        call, pot = money["call_cost"], money["eligible_pot_before_call"]
    return dict(
        proven=_cheap_reraise(code, call, pot, bb, ctx)[1],
        unproven=_unproven_cheap_reraise(call, pot, bb, ctx, code)[1],
    )


def _opponents_matching(events, hero_bet):
    """Opponents on the last snapshot still holding cards (or unread) whose bet reaches our own
    bet or is unread; None without a snapshot."""
    snapshots = [e for e in events if e.get("type") == "snapshot"]
    if not snapshots:
        return None
    count = 0
    for seat, rec in (snapshots[-1].get("seats") or {}).items():
        if seat == "ME" or rec.get("cards") is False or rec.get("badge") == "fold":
            continue
        bet = rec.get("bet")
        if not valid_amount(bet) or bet >= hero_bet * 0.99:
            count += 1
    return count


def _unproven_reraise_pot(events, bb, hero_bet):
    """'heads-up' or 'multiway' when the preflop journal shows our raise (its sent input and/or its
    action, once each), before it nobody raising or reaching more than the big blind (a call above
    it proves an earlier raise too), no later input or call of ours (the next raise would be at
    least a 4-bet; a contribution of ours above the blind before it, above our raise after it, or
    our current bet above our raise is such a call) and after it at most one raising seat (a recorded second raise is a 4-bet);
    else None. A contribution above the highest known total counts as that seat's raise.
    Multiway: another opponent called after our raise, by a call or by a contribution reaching our
    bet but not above the known total (or unread). Raises the journal missed are bounded by the shown size; our
    blind and partial contributions, folds and gaps are allowed (review 2026-11-18)."""
    ours, inputs, actions, raisers, callers = False, 0, 0, set(), set()
    level, our_to = hero_bet, None
    for event in events:
        if event.get("street") not in (None, "preflop"):
            break
        kind, action, to = event.get("type"), event.get("action"), event.get("to")
        seat = event.get("seat")
        if kind == "input_sent":
            if action == "open_raise_panel":
                continue
            if action != "raise":
                return None
            inputs += 1
            our_to = our_to or event.get("actual_to") or event.get("requested_to")
        elif kind != "action" or action == "fold":
            continue
        elif seat == "ME":
            if action == "contribution":
                # Our blind is allowed; more than it before our raise, or more than our raise
                # after it, is a call the journal did not classify (review 2026-11-18).
                limit = our_to if ours else bb
                if valid_amount(to) and valid_amount(limit) and to > limit * 1.01:
                    return None
                continue
            if action not in ("raise", "bet", "allin"):
                return None
            actions += 1
            our_to = to if valid_amount(to, positive=True) else our_to
        else:
            raised = action in ("raise", "bet", "allin")
            if not ours:
                if raised or not valid_amount(to) or to > bb:
                    return None
            elif raised or (valid_amount(to) and to > level):
                # A contribution above the highest known total is a raise the journal did not
                # classify (17.11 05:20: BL 4850 then 5540 over our 3010).
                raisers.add(seat)
                if len(raisers) > 1:
                    return None
                if valid_amount(to):
                    level = max(level, to)
            elif action == "call" or not valid_amount(to) or to >= hero_bet:
                callers.add(seat)
            continue
        if inputs > 1 or actions > 1:
            return None
        ours = True
    # Our bet on the current frame above our recorded raise: chips we added later (a call).
    if not ours or (valid_amount(our_to, positive=True) and hero_bet > our_to * 1.01):
        return None
    return "multiway" if callers - raisers else "heads-up"


def light_reraise(code, price, in_position, bb, ctx):
    """The pool's light re-raise of our unlimped open, heads-up, is called wider (agreed 2026-11-16).

    TT/JJ up to VS_LIGHT_RERAISE_PAIRS_PRICE with at most one player behind; AQs/AQo/AJs/KQs after the
    re-raiser with nobody behind up to VS_LIGHT_RERAISE_IP_PRICE. Review 2026-11-16: nobody may have
    called the re-raise (a caller keeps every price under a third, whatever the size), and our raise
    must be a proven open without limpers (a limp-reraise is usually strong, not the pool's light
    3-bet). The caller already proved a single re-raise of our open with the depth behind."""
    behind = ctx.get("live_behind")
    opponents = ctx.get("opponents")
    if (
        not isinstance(behind, int)
        or not isinstance(opponents, int)
        or opponents != behind + 1  # only the re-raiser and the players still to act
        or not _opened_unlimped(ctx.get("history_events", ()), bb)
    ):
        return False
    if code in ranges.VS_CHEAP_RERAISE_PAIRS:
        return (
            behind <= ranges.VS_LIGHT_RERAISE_MAX_BEHIND
            and price <= ranges.VS_LIGHT_RERAISE_PAIRS_PRICE
        )
    return (
        in_position
        and behind == 0
        and code in ranges.VS_LIGHT_RERAISE_IP
        and price <= ranges.VS_LIGHT_RERAISE_IP_PRICE
    )


def _opened_unlimped(events, bb):
    """Proof from the journal that nobody put in more than his blind before our first raise."""
    snapshots = [e for e in events if e.get("type") == "snapshot"]
    if not snapshots or not valid_amount(bb, positive=True):
        return False
    first = snapshots[0]
    posted = opponent_samples.posted_blinds(
        first.get("seat_order"), first.get("dealer"), bb
    )
    if posted is None:
        return False
    for event in events:
        if event.get("street") not in (None, "preflop"):
            return False
        kind = event.get("type")
        if (
            kind == "action"
            and event.get("seat") == "ME"
            and event.get("action") == "raise"
        ):
            return True
        if kind == "action" and event.get("action") in ("call", "raise", "bet"):
            return False
        if kind == "snapshot":
            for seat, record in (event.get("seats") or {}).items():
                if seat == "ME":
                    continue
                bet = amounts.bounds(record.get("bet"), record.get("bet_step", 1))
                if bet is None or bet[1] > posted.get(seat, 0):
                    return False
    return False


def _reraise_shove(tag, ctx):
    """AA/KK re-raised after our raise: All-in at the known depth, on the 4-bet branch's proof.

    The read eff, else the remembered eff_low (the agreed premium 4-bet exception); an unread
    depth, a stale frame or a money conflict keeps the old 4-bet/call, and so does a villain
    already all-in (his shove is only called)."""
    depth = known_depth(ctx)
    if (
        depth is None
        or ctx.get("villain_allin")
        or not ctx.get("four_bet_current", True)
        or four_bet.PREFLOP_CONFLICTS & set((ctx.get("pots") or {}).get("reasons", ()))
    ):
        return None
    return "allin", tag + " vs reraise shove", depth


def _four_bet_size(tag, target, ctx):
    """The agreed third-stack commitment applies only to premium 4-bets."""
    eff = known_depth(ctx)
    if (
        eff is not None
        and 3 * target >= eff
        and ctx.get("four_bet_current", True)
        and not four_bet.PREFLOP_CONFLICTS
        & set((ctx.get("pots") or {}).get("reasons", ()))
    ):
        return "allin", tag + " 4bet commit", eff
    return "raise", tag + " 4bet", target


def four_bet_flop(hole, board, call, pot, bb, aggressor, opponents, ctx):
    """Only a proven HU 4-bet pot with known SPR below one commits on the flop."""
    eff = ctx.get("eff")
    if not (
        len(board) == 3
        and aggressor
        and opponents == 1
        and valid_amount(eff, positive=True)
        and valid_amount(pot, positive=True)
        and ctx.get("four_bet_current", True)
    ):
        return None
    if four_bet.MONEY_CONFLICTS & set((ctx.get("pots") or {}).get("reasons", ())):
        return None
    shown = ctx.get("shown_call")
    to = shown if valid_amount(shown) and shown > call else call
    before = pot - to
    if before <= 0 or eff >= before:
        return None
    evidence = four_bet.preflop_context(ctx.get("history_events", ()), bb)
    if not evidence or evidence["level"] != 3 or evidence["last"]["seat"] != "ME":
        return None
    kind = classify(hole, board)
    value = kind in ("pair_top", "strong")
    if call > 0:
        return ("call", "4bet flop commit value", 0) if value else None
    ak_unpaired = (
        hand_codes.hand_code(*hole) in ("AKo", "AKs")
        and board_category(board) <= 1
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


# ---------- postflop ----------


def rank5(cards):
    """Category of best 5-card hand: 8 straight flush ... 0 high card, plus tiebreak list."""
    vals = sorted((hand_codes.RV[c[0]] for c in cards), reverse=True)
    suits = [c[1] for c in cards]
    flush = len(set(suits)) == 1
    uniq = sorted(set(vals), reverse=True)
    straight_hi = 0
    if len(uniq) == 5 and uniq[0] - uniq[4] == 4:
        straight_hi = uniq[0]
    elif uniq == [14, 5, 4, 3, 2]:
        straight_hi = 5
    counts = sorted(((vals.count(v), v) for v in set(vals)), reverse=True)
    shape = [c for c, _ in counts]
    order = [v for _, v in counts]
    if straight_hi and flush:
        return (8, [straight_hi])
    if shape == [4, 1]:
        return (7, order)
    if shape == [3, 2]:
        return (6, order)
    if flush:
        return (5, vals)
    if straight_hi:
        return (4, [straight_hi])
    if shape == [3, 1, 1]:
        return (3, order)
    if shape == [2, 2, 1]:
        return (2, order)
    if shape == [2, 1, 1, 1]:
        return (1, order)
    return (0, vals)


def best(cards):
    return (
        max(rank5(list(c)) for c in combinations(cards, 5)) if len(cards) >= 5 else None
    )


def board_category(board):
    """Category made by the board alone (pairs/trips; full eval when 5 cards)."""
    if len(board) >= 5:
        return best(board)[0]
    vals = [c[0] for c in board]
    shape = sorted((vals.count(v) for v in set(vals)), reverse=True)
    if shape and shape[0] == 4:
        return 7
    if shape and shape[0] == 3:
        return 3
    if shape[:2] == [2, 2]:
        return 2
    if shape and shape[0] == 2:
        return 1
    return 0


def high_flush_card(hole, board):
    """The existing A/K exception uses a hole card of the made flush's suit."""
    suit = max("hdcs", key=lambda s: sum(c[1] == s for c in hole + board))
    return any(h[1] == suit and hand_codes.RV[h[0]] >= 13 for h in hole)


def one_card_hand(hole, board, cat):
    """True if our best straight/flush is made with just one of our cards (board already has four to it),
    unless it's an ace- or king-high flush card, which is close to the nuts."""
    if len(board) < 4:
        return False
    full = best(hole + board)
    if not any(best(board + [h]) == full for h in hole):
        return False
    if cat == 5:
        if high_flush_card(hole, board):
            return False
    return True


def beats_board(board, made, bcat, board_best):
    """Two own pairs (unpaired board), or trips+ that beat what the board alone shows. On a full board
    a straight/flush/full house of the same category still counts if ours is higher (T-J on
    5-6-7-8-9), but a better kicker to trips/quads on board does not."""
    cat = made[0]
    outranks = cat > bcat or (
        len(board) >= 5 and cat == bcat and cat in (4, 5, 6, 8) and made > board_best
    )
    return (cat == 2 and bcat == 0) or (cat >= 3 and outranks)


def made_strong(hole, board, made, bcat, board_best):
    """classify() == "strong" from an already computed best hand (one place for the rule)."""
    if not beats_board(board, made, bcat, board_best):
        return False
    return not (made[0] in (4, 5) and one_card_hand(hole, board, made[0]))


def classify(hole, board):
    """Return 'strong', 'pair_top', 'draw', 'pair_mid' or 'weak'."""
    allc = hole + board
    cat = best(allc)[0] if len(allc) >= 5 else 0
    bcat = board_category(board)
    hv = [hand_codes.RV[c[0]] for c in hole]
    bv = sorted((hand_codes.RV[c[0]] for c in board), reverse=True)

    # Two own pairs or trips+ beating the board (beats_board, shared with river_raise_combos).
    if cat and beats_board(
        board, best(allc), bcat, best(board) if len(board) >= 5 else None
    ):
        if cat in (4, 5) and one_card_hand(hole, board, cat):
            return "pair_top"  # straight/flush on a 4-card board with one of our cards: medium strength
        return "strong"
    if hv[0] == hv[1] and hv[0] > bv[0]:
        return "pair_top"  # overpair
    if bv[0] in hv:
        return "pair_top"  # top pair

    if outs(hole, board) >= 8:
        return "draw"
    ranks = sorted(set(bv), reverse=True)
    second = ranks[1] if len(ranks) > 1 else 0
    if second and (second in hv or (hv[0] == hv[1] and hv[0] > second)):
        return (
            "pair_mid"  # second pair, or a pocket pair between the top two board ranks
        )
    return "weak"


DECK = [r + su for r in hand_codes.RANKS for su in "hdcs"]


def outs(hole, board):
    """Exact count of unseen cards that give us a straight or flush (or better) that beats what the board
    alone would show. Board-only draws, J-Q-K-A "open-enders" and the like count correctly by construction.
    0 on the river or before the flop."""
    if len(board) not in (3, 4):
        return 0
    now = best(hole + board)[0] if len(hole + board) >= 5 else 0
    if now >= 4:
        return 0  # already made
    seen = set(hole + board)
    n = 0
    for c in DECK:
        if c in seen:
            continue
        mine = best(hole + board + [c])
        if mine[0] < 4:
            continue
        nb = board + [c]
        if len(nb) >= 5 and best(nb) >= mine:
            continue  # the board itself makes it: everyone has it
        n += 1
    return n


def straight_flush_draw_outs(hole, board):
    """Unseen cards that complete our straight or flush (not a full house or quads from a pair)."""
    if len(board) not in (3, 4) or best(hole + board)[0] >= 4:
        return 0
    seen = set(hole + board)
    count = 0
    for c in DECK:
        if c in seen:
            continue
        mine = best(hole + board + [c])
        if mine[0] in (4, 5, 8) and (len(board) == 3 or best(board + [c]) < mine):
            count += 1
    return count


def draw_outs(hole, board, n_outs, opponents=1):
    """Discounted overcard outs only heads-up without a three-suited board."""
    if not n_outs:
        return 0
    if opponents != 1 or suits_on(board) >= 3:
        return n_outs
    top = max(hand_codes.RV[c[0]] for c in board)
    over = [c for c in hole if hand_codes.RV[c[0]] > top]
    paired = hole[0][0] == hole[1][0]
    return n_outs + (0 if paired else 2 * len(over))


# A bet into an unknown depth risks a third of the absolute one-pair limit, or of our smaller stack
# (agreed for one pair 2026-11-12, for bluffs 2026-11-14), and leaves room under it for the preset or
# slider to round up.
UNKNOWN_DEPTH_SHARE = 3
UNKNOWN_DEPTH_HEADROOM = 0.95
SEMI_BLUFF = " semi-bluff"
# Marks an open/isolation sized up for a loose table (strategy.table_raise_size).
LOOSE_TABLE = " loose table"
# Marks a 5bb open against two or more loose players left to act (strategy.table_raise_size).
LOOSE_CALLERS = " loose callers"
# Marks the one-pair All-in at a read SPR <= 1 (strategy.spr_commit_allin); policies keep it.
SPR_COMMIT = " spr commit"
# Marks the turn second barrel: the executor applies bluff_limit to its rounding (loop).
TURN_BARREL = " turn barrel"
TURN_PROBE = " turn probe semi-bluff"
# Marks the river bluff (strategy.river_bluff), capped by bluff_limit at the executor as well.
RIVER_BLUFF = " river bluff"
# The same half-pot river bluff after a turn both players checked (agreed with the user 2026-11-29):
# 13-28.11 the pool folded 72% to heads-up river bets of 30-70% pot after a checked turn (159 bets,
# a showdown counts as a call). It carries RIVER_BLUFF, so the executor caps it by bluff_limit too.
RIVER_DELAYED_BLUFF = RIVER_BLUFF + " after checked turn"
# A half-pot bluff on a scare turn heads-up (agreed with the user 2026-12-02, backlog item 4): the
# turn brings the third card of a suit or a new possible straight and we hold air against a confirmed
# unknown player. 13.11-02.12 the pool folded 65% to heads-up turn bets on such flush turns (150 bets)
# and 47% on straight turns (315), to our own such bets 76% (41); half pot needs 33%. The guides: no
# scare-card bluffs into calling stations. The executor caps it by bluff_limit (turn_policies).
TURN_SCARE_BLUFF = " turn scare bluff"
TURN_SCARE_POT_SHARE = 0.5
# The check when a scare bluff does not fit the depth: never the bet's reason, so a count of
# "turn scare bluff" in the journal sees only real bets (review xhigh 2026-12-02).
TURN_SCARE_REFUSED = " turn scare refused"
RIVER_BLUFF_POT_SHARE = 0.5
# A three-way flop draw (8+ outs) as the preflop raiser bets 2/3 pot (agreed with the user 2026-11-29):
# 25-29.11 the bot checked all seven; the pool folded both opponents 39% to a three-way flop bet of
# 2/3-3/4 pot (107 bets), our own such bets 50% (44). varied_lines checks every other hand and every
# hand with a maniac in (the user's choice: stations included). The executor applies bluff_limit.
MULTIWAY_DRAW = " multiway draw bet"
MULTIWAY_DRAW_POT_SHARE = 2 / 3
# After we called a preflop raise, a flop hit checks to the raiser who acts after us (agreed with the
# user 2026-11-17): 13 of 14 such raisers 7-17 Nov bet after our check, and the usual answers to a
# bet (a value raise with a strong hand, a call with a pair) follow (turn_policies._raiser_to_act).
CHECK_TO_RAISER = " check to raiser"


def paired_hole(hole, board):
    """A pocket pair or a hole card paired with the board: showdown value, never an air bluff."""
    return hole[0][0] == hole[1][0] or any(
        card[0] in {item[0] for item in board} for card in hole
    )


def depth_unknown(eff, eff_low, bb=None, own=None):
    """The bluff limit comes from the unknown-depth cap: no read eff, and no lower bound whose
    half is above that cap (bluff_limit). Without bb/own the bound alone counts as known."""
    if eff is not None:
        return False
    if eff_low is None:
        return True
    cap = unknown_depth_cap(bb, own)
    return (
        cap is not None and valid_amount(eff_low, positive=True) and eff_low // 2 <= cap
    )


def one_pair_depth_limit(bb, own):
    """min(40 BB, our stack): the absolute one-pair limit standing in for an unread depth."""
    if not (valid_amount(bb, positive=True) and valid_amount(own, positive=True)):
        return None
    return min(ranges.ONE_PAIR_MAX_BB * bb, own)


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
    limit = one_pair_depth_limit(bb, own)
    if limit is not None and valid_amount(eff_low, positive=True) and eff_low <= limit:
        return None
    return eff_low


def own_pair_bet_cap(eff, eff_low, bb, own):
    """The executor's final cap for a bet with our own one pair: half of limit_depth, or None.

    17.11 17:13 AsKh on Kd-2s-4c bet 1385 into 112500 to half of a remembered 4375 (2026-11-18)."""
    depth = limit_depth(
        eff if valid_amount(eff, positive=True) else None, eff_low, bb, own
    )
    if valid_amount(depth, positive=True) and depth >= 2:
        return depth // 2
    return None


def postflop_pair_size_cap(
    hole, board, pot_low, bb, stack_behind, aggressor, opponents, *, pot_upper
):
    """Limit an already selected free, ordinary one-pair bet (2026-11-25)."""
    if len(board) not in (3, 4) or not valid_amount(pot_low, positive=True):
        return None
    if not valid_amount(bb, positive=True):
        return None
    if (
        len(board) == 3
        and opponents == 1
        and aggressor
        and pot_low >= 20 * bb
        and valid_amount(stack_behind, positive=True)
        and valid_amount(pot_upper, positive=True)
        and stack_behind >= 2 * pot_upper
    ):
        divisor = 3
    elif opponents >= 2 and pot_low >= 10 * bb:
        divisor = 2
    else:
        return None
    if straight_flush_draw_outs(hole, board) >= 8:
        return None
    return pot_low // divisor


def unknown_depth_cap(bb, own):
    """A third of min(40 BB, our stack) for a bet into an unknown depth, or None if either is unread."""
    limit = one_pair_depth_limit(bb, own)
    return None if limit is None else limit // UNKNOWN_DEPTH_SHARE


# One pair's pot-control bet on the flop/turn (agreed with the user 2026-11-17). 37 shown callers of
# such bets held a worse pair 65% of the time and, on draw boards, a draw 30%: the pool pays, and
# small bets gave draws their price (QQ vs AhKh -55.6 BB at 1/2 then 1/3 pot). A draw board or a
# loose caller gets 3/4, an unknown opponent 2/3; a nit or a regular keeps the old half pot.
POT_CONTROL_SHARE_LOOSE = 0.75
POT_CONTROL_SHARE_UNKNOWN = 2 / 3
POT_CONTROL_SHARE_CAREFUL = 0.5


def draw_board(board):
    """A flop/turn where a flush or straight draw is likely: wet, two cards of one suit, or two
    ranks at most two apart (9-8-2 rainbow gives T7, JT and 76 a straight draw)."""
    if texture(board) == "wet":
        return True
    if len(board) >= 5:
        return False
    vals = {hand_codes.RV[c[0]] for c in board}
    if hand_codes.RV["A"] in vals:
        vals.add(1)  # A-3-9 gives 24 and 45 a wheel draw (review 2026-11-17)
    vals = sorted(vals)
    connected = any(b - a <= 2 for a, b in zip(vals, vals[1:]))
    return suits_on(board) == 2 or connected


def careful_villain(villain):
    """Opponents against whom one pair keeps the old half-pot, a-third-of-depth pot control."""
    return villain in ("nit", "reg")


def pot_control_share(board, villain):
    """The pot share of one pair's flop/turn bet against `villain` (see POT_CONTROL_SHARE_*)."""
    if careful_villain(villain):
        return POT_CONTROL_SHARE_CAREFUL
    if villain in ("station", "maniac") or draw_board(board):
        return POT_CONTROL_SHARE_LOOSE
    return POT_CONTROL_SHARE_UNKNOWN


def fits_unknown_depth(size, cap):
    """A bet into an unknown depth is made whole or not at all: the pool calls small bets."""
    return bool(cap) and size <= cap * UNKNOWN_DEPTH_HEADROOM


def bluff_limit(eff, eff_low, bb=None, own=None):
    """A bluff risks at most half the known stack. With the depth unknown, the unknown-depth cap
    applies (agreed 2026-11-14: six heads-up bluff c-bets checked on 13-14 Nov only for an unknown
    depth; the pool folded 4 of 7 to the 3/4-pot bluff). A remembered lower bound only says "at
    least": half of it counts only above that cap, so it never makes the limit tighter (2026-11-18)."""
    if depth_unknown(eff, eff_low, bb, own):
        return unknown_depth_cap(bb, own)
    known = eff if eff is not None else eff_low
    return known // 2 if valid_amount(known, positive=True) else None


def own_pair_card(hole, board):
    """A pocket pair, or one of our cards paired with the board."""
    ranks = [c[0] for c in hole]
    return ranks[0] == ranks[1] or any(r in {c[0] for c in board} for r in ranks)


def has_cheap_call_hand(hole, board):
    """A pair of any kind, or before the river a card above the whole board that can still pair."""
    ranks = [c[0] for c in hole]
    on_board = [c[0] for c in board]
    if ranks[0] == ranks[1] or any(r in on_board for r in ranks):
        return True
    top = max(hand_codes.RV[r] for r in on_board)
    return len(board) < 5 and any(hand_codes.RV[r] > top for r in ranks)


def draw_equity(outs_total, cards_to_come):
    """Rule of 2 and 4; with two cards to come anything above 8 outs counts one point less each."""
    if cards_to_come == 2:
        return (outs_total * 4 - max(outs_total - 8, 0)) / 100
    return outs_total * 2 / 100


def unbeatable(hole, board):
    """River: no two unseen cards beat our hand (ties allowed) - e.g. a Broadway board nobody can improve."""
    if len(board) != 5:
        return False
    ours = best(hole + board)
    seen = set(hole + board)
    rest = [c for c in DECK if c not in seen]
    for i, a in enumerate(rest):
        for b in rest[i + 1 :]:
            if best(board + [a, b]) > ours:
                return False
    return True


def weak_top_pair(hole, board):
    """One pair of the board's top rank whose kicker has two higher ranks off the board: AT on A-9-2."""
    top = max(hand_codes.RV[c[0]] for c in board)
    ranks = [hand_codes.RV[c[0]] for c in hole]
    if top not in ranks or ranks[0] == ranks[1] or best(hole + board)[0] >= 3:
        return False
    kicker = min(ranks) if max(ranks) == top else max(ranks)
    seen = {hand_codes.RV[c[0]] for c in board}
    return sum(r > kicker and r not in seen for r in range(2, 15)) >= 2


def is_overpair(hole, board):
    """A pocket pair above every board card."""
    return hole[0][0] == hole[1][0] and hand_codes.RV[hole[0][0]] > max(
        hand_codes.RV[c[0]] for c in board
    )


def low_paired_river(hole, board):
    """Overpair on a river whose only scare is one pair below the board's two highest ranks."""
    if len(board) != 5 or hole[0][0] != hole[1][0] or board_category(board) != 1:
        return False
    ranks = [hand_codes.RV[c[0]] for c in board]
    pair = next(r for r in ranks if ranks.count(r) == 2)
    return (
        hand_codes.RV[hole[0][0]] > max(ranks)
        and suits_on(board) < 3
        and not straighty(board, 4)
        and pair not in sorted(set(ranks), reverse=True)[:2]
    )


def suits_on(board):
    return max(sum(c[1] == s for c in board) for s in "hdcs") if board else 0


def straighty(board, need):
    """True if `need` board cards fit inside some five-rank window (straight-ish board)."""
    vals = {hand_codes.RV[c[0]] for c in board} | (
        {1} if any(c[0] == "A" for c in board) else set()
    )
    return any(len(vals & set(range(lo, lo + 5))) >= need for lo in range(1, 11))


def paired(board):
    """Two or more board cards of one rank."""
    return len({c[0] for c in board}) < len(board)


def texture(board):
    """'wet' (monotone, or two-tone/straight-ish and connected) or 'dry'."""
    if suits_on(board) >= 3:
        return "wet"
    if paired(board):
        return "dry"  # paired boards hit few hands
    if straighty(board, 3):
        return "wet"
    vals = sorted({hand_codes.RV[c[0]] for c in board})
    connected = any(b - a <= 2 for a, b in zip(vals, vals[1:]))
    return "wet" if suits_on(board) == 2 and connected else "dry"


def scary(board):
    """Board that makes one pair much worse: 3+ of a suit, four to a straight, or a paired river."""
    vals = [c[0] for c in board]
    paired_river = len(board) == 5 and len(set(vals)) < 5
    return suits_on(board) >= 3 or straighty(board, 4) or paired_river


def board_beats_made(hole, board):
    """Four of a suit without our flush, or four to a straight without our straight: one card in
    the opponent's hand beats our set or two pair (agreed 2026-11-18: 14:09 Qs4c bet trips 3/4 on
    4h-5h-4d-3h-7h into two players, was raised and lost 131 BB)."""
    made = best(hole + board)[0]
    return (suits_on(board) >= 4 and made < 5) or (straighty(board, 4) and made < 4)


def top_straight(hole, board):
    """Compare straight ranks even when an unseen pair also makes a flush."""
    ours = best(hole + board)
    seen = set(hole + board)
    rest = [c for c in DECK if c not in seen]
    top = True
    for a, b in combinations(rest, 2):
        vals = {hand_codes.RV[c[0]] for c in board + [a, b]}
        if 14 in vals:
            vals.add(1)
        if any(set(range(hi - 4, hi + 1)) <= vals for hi in range(ours[1][0] + 1, 15)):
            top = False
            break
    return top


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


def flush_beaten_by(hole, board):
    """Count distinct unseen higher flush-suit cards in winning flush/SF pairs."""
    ours = best(hole + board)
    if ours is None or ours[0] != 5:
        return 0
    suit = max("hdcs", key=lambda s: sum(c[1] == s for c in hole + board))
    high = max((hand_codes.RV[c[0]] for c in hole if c[1] == suit), default=0)
    seen = set(hole + board)
    rest = [c for c in DECK if c not in seen]
    higher = set()
    for a, b in combinations(rest, 2):
        theirs = best(board + [a, b])
        if theirs[0] in (5, 8) and theirs > ours:
            higher.update(
                c for c in (a, b) if c[1] == suit and hand_codes.RV[c[0]] > high
            )
    return len(higher)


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
    made = best(hole + board)
    if made[0] != 5 or made <= best(board) or suits_on(board) != 4:
        return None
    if not one_card_hand(hole, board, 5):
        return None
    beaten = flush_beaten_by(hole, board)
    return beaten if beaten <= ONE_CARD_FLUSH_MAX_BEATEN else None


def two_own_pairs(hole, board):
    """Both of our unpaired cards pair the board and make the two pairs we play: AK on A-K-3-3-2."""
    made = best(hole + board)
    ranks = {hand_codes.RV[h[0]] for h in hole}
    return (
        made is not None
        and made[0] == 2
        and len(ranks) == 2
        and set(made[1][:2]) == ranks
    )


def own_one_pair(hole, board):
    """A pair involving our cards, excluding two own pairs and board-only hands."""
    if len(board) not in (3, 4, 5) or classify(hole, board) not in (
        "pair_top",
        "pair_mid",
    ):
        return False
    made = best(hole + board)
    if made[0] > 2 or (len(board) == 5 and made <= best(board)):
        return False
    # classify() can call two own pairs "pair_top" when a lower pair is on the board.
    if made[0] == 2 and set(made[1][:2]) <= {hand_codes.RV[h[0]] for h in hole}:
        return False
    return hole[0][0] == hole[1][0] or any(h[0] == b[0] for h in hole for b in board)


def river_raise_board_beats_fold(hole, board, call, ctx):
    """A strong hand downgraded on a four-flush/four-straight river (board_beats_made) folds to any
    raise of our delivered bet, whoever raises and at any price (agreed 2026-11-18). It runs with
    the other river vetoes, before the equity call and the all-in equity fallback (review)."""
    if (
        len(board) != 5
        or call <= 0
        or not ctx.get("bet_delivered_this_street")
        or classify(hole, board) != "strong"
        or not board_beats_made(hole, board)
        or unbeatable(hole, board)
    ):
        return None
    return "fold", "strong river board beats strong raised", 0


def river_raise_one_pair_fold(hole, board, call, pot, ctx):
    """Veto expensive river raise calls with a pair made using our own cards."""
    if (
        len(board) != 5
        or call <= 0
        or ctx.get("villain") == "maniac"
        or not river_raise_source(ctx)
        or not own_one_pair(hole, board)
    ):
        return None
    is_paired = paired(board)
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


def _line_bettor(board, call, pot, ctx):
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


def river_pressure_one_pair_fold(hole, board, call, pot, bb, opponents, ctx):
    """On a dangerous river, respect a large lead after two paid bets or a second barrel."""
    if (
        len(board) != 5
        or opponents != 1
        or not valid_amount(bb, positive=True)
        or not valid_amount(pot, positive=True)
        or not valid_amount(call, positive=True)
        or call < 10 * bb
        or 100 * call < 24 * (pot + call)
        or ctx.get("villain") == "maniac"
    ):
        return None
    money = ctx.get("pots") or {}
    cost, owed = money.get("call_cost"), money.get("street_call")
    if (
        money.get("known")
        and valid_amount(cost)
        and (cost < call or (valid_amount(owed) and cost < owed))
    ):
        # The displayed wager may include chips that would be returned after a short Call.
        return None
    high = max(hand_codes.RV[card[0]] for card in board)
    paired_high = sum(hand_codes.RV[card[0]] == high for card in board) >= 2
    flush_completed = suits_on(board) >= 3 and suits_on(board[:4]) < 3
    if not (paired_high or flush_completed) or not own_one_pair(hole, board):
        return None
    bettor = _line_bettor(board, call, pot, ctx)
    if bettor is None:
        return None
    seat, label, (call_low, call_high), (_, pot_high) = bettor
    stack_low = ctx.get("hero_stack_low")
    if (
        (valid_amount(stack_low) and stack_low < call_high)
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
        or not own_one_pair(hole, board)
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
        or not river_raise_source(ctx)
        or classify(hole, board) != "strong"
    ):
        return None
    price = call / (pot + call) if pot + call else 1.0
    made = best(hole + board)[0]
    if price <= RIVER_RAISE_NON_NUT_MAX_PRICE or made not in (4, 5):
        return None
    reasons = []
    if made == 5 and flush_beaten_by(hole, board) >= 2:
        reasons.append("flush_low")
    if made == 4:
        if not top_straight(hole, board):
            reasons.append("straight_not_top")
        if suits_on(board) >= 3:
            reasons.append("flush_board")
    if paired(board):
        reasons.append("paired_board")
    if not reasons or unbeatable(hole, board):
        return None
    return "fold", f"river raise non-nut fold price{price:.0%} ({'|'.join(reasons)})", 0


def river_raise_combos(hole, board):
    """River: (combos that beat us, worse combos that are strong themselves) among unseen two-card
    hands. Quads and straight flushes are left out of the beaters on purpose: a full house is not
    folded to them (on a trips board that is up to 44 combos, all quads)."""
    ours = best(hole + board)
    board_best = best(board)
    seen = set(hole + board)
    rest = [c for c in DECK if c not in seen]
    better = worse = 0
    for a, b in combinations(rest, 2):
        theirs = best(board + [a, b])
        if theirs > ours:
            better += theirs[0] < 7
        elif (
            theirs[0] >= 2
            and theirs < ours
            and made_strong([a, b], board, theirs, board_best[0], board_best)
        ):
            worse += 1
    return better, worse


def beaten_share(hole, board):
    """Share of unseen two-card hands whose best hand already beats ours on this board."""
    ours = best(hole + board)
    seen = set(hole + board)
    rest = [c for c in DECK if c not in seen]
    pairs = list(combinations(rest, 2))
    ahead = sum(best(board + [a, b]) > ours for a, b in pairs)
    return ahead / len(pairs)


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
        or not valid_amount(pot, positive=True)
        or not valid_amount(call, positive=True)
        or not valid_amount(call_upper, positive=True)
        or 100 * call_upper > 35 * (pot + call_upper)
        or result.get("known") is not True
        or result.get("hole") != list(hole)
        or result.get("board") != list(board)
        or not _finite(equity)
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
        or not valid_amount(pot, positive=True)
        or not valid_amount(call, positive=True)
        or 5 * call < pot + call
        or 3 * call > pot + call
        or any(card[1] != hole[0][1] for card in [hole[1], *board[:3]])
        or board[3][1] == hole[0][1]
        or paired(board)
        or best(hole + board)[0] != 5
    ):
        return False
    bettor = _line_bettor(board, call, pot, ctx)
    if bettor is None:
        return False
    seat, label, (call_low, call_high), (pot_low, pot_high) = bettor
    if 4 * call_low < pot_high or 2 * call_high > pot_low:
        return False
    # An unpaired turn with three cards of our suit can only beat this flush with
    # another flush or straight flush. River-only unbeatable() cannot answer that.
    ours = best(hole + board)
    seen = set(hole + board)
    suited = [card for card in DECK if card[1] == hole[0][1] and card not in seen]
    if not any(best(board + [a, b]) > ours for a, b in combinations(suited, 2)):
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
        or not _finite(win)
        or win >= STRONG_RAISE_MIN_EQUITY
    ):
        return None
    share = beaten_share(hole, board)
    if share < STRONG_RAISE_BEATEN_SHARE:
        return None
    return f" weak strong raise eq{win:.0%} beaten{share:.1%}"


def river_raise_made_fold(hole, board, call, pot, ctx):
    """Veto the river call of a raise over our delivered bet with own two pair or trips/set when at
    least as many combos beat us as worse strong hands could raise (agreed 2026-11-22, backlog 16).
    Hands that postflop() raises a river bet with for value (full house+, trips+ on a non-scary
    board) are never folded: no raise-then-fold. The bet must be seen on the table: a dry-run or
    unconfirmed input sets bet_delivered_this_street without chips (review 2026-11-22)."""
    made = best(hole + board)[0] if len(board) == 5 else 0
    if (
        len(board) != 5
        or call <= 0
        or ctx.get("villain") == "maniac"
        or not ctx.get("bet_delivered_this_street")
        or not ctx.get("raised_this_street")
        or not history_events.hero_wagered(ctx.get("history_events", ()), "river")
        or classify(hole, board) != "strong"
        or made not in (2, 3)
        or (made == 3 and not scary(board))
    ):
        return None
    reasons = [
        name
        for name, threat in (
            ("flush_board", suits_on(board) >= 3),
            ("straight_board", straighty(board, 3)),
            ("paired_board", paired(board)),
        )
        if threat
    ]
    price = call / (pot + call) if pot + call else 1.0
    if not reasons or price <= RIVER_RAISE_MADE_MAX_PRICE:
        return None
    better, worse = river_raise_combos(hole, board)
    if better < RIVER_RAISE_MADE_MIN_BEATERS or better < worse:
        return None
    return (
        "fold",
        f"river raise made fold price{price:.1%} beaten{better} worse{worse}"
        f" ({'|'.join(reasons)})",
        0,
    )


def _river_fold_veto(hole, board, call, pot, ctx, *, check_made=True):
    """Apply the river vetoes in the same order for decide and postflop."""
    return (
        river_raise_one_pair_fold(hole, board, call, pot, ctx)
        or river_raise_non_nut_fold(hole, board, call, pot, ctx)
        or river_overcall_one_pair_fold(hole, board, call, pot, ctx)
        or river_raise_board_beats_fold(hole, board, call, ctx)
        or (river_raise_made_fold(hole, board, call, pot, ctx) if check_made else None)
    )


def one_card_straight(hole, board):
    """Describe a straight improved by one hole card, comparing only straight ranks.

    Enumerate unseen pairs as in unbeatable(), ignoring flush/full-house threats when
    finding the highest straight. A straight hidden beneath a flush still counts.
    """
    if len(board) not in (3, 4, 5):
        return None
    ours = best(hole + board)
    if ours[0] != 4 or not one_card_hand(hole, board, 4):
        return None
    if len(board) == 5 and ours <= best(board):
        return None
    top = top_straight(hole, board)
    flush, pair = suits_on(board) >= 3, paired(board)
    threat = (
        "flush+paired"
        if flush and pair
        else "flush"
        if flush
        else "paired"
        if pair
        else "none"
    )
    return dict(top=top, threat=threat, severe=suits_on(board) >= 4 or (flush and pair))


def _short_stack_upper(ctx, hole, board, opponents, before, call):
    """Only a state-bound upper limit can prove short depth when the observed stack is hidden."""
    upper = _proven_depth_upper(ctx, hole, board, opponents, call)
    return upper if upper is not None and upper <= before else None


def _proven_depth_upper(ctx, hole, board, opponents, call):
    """The state-bound upper limit of the effective stack before our call, when the stack is hidden."""
    proof = ctx.get("stack_bound")
    if not isinstance(proof, dict) or ctx.get("eff") is not None:
        return None
    upper, seats = proof.get("upper"), proof.get("opponents")
    low = ctx.get("eff_low")
    if (
        proof.get("known") is not True
        or not valid_amount(upper, positive=True)
        or not valid_amount(call, positive=True)
        or call > upper
        or (valid_amount(low, positive=True) and upper < low)
        or proof.get("hole") != list(hole)
        or proof.get("board") != list(board)
        or not isinstance(seats, (list, tuple))
        or len(seats) != opponents
        or len(set(seats)) != len(seats)
        or "ME" in seats
    ):
        return None
    return upper


# All-in call by equity (agreed with the user 2026-11-13). When our call leaves no betting behind, the hand
# realizes its whole equity, so price alone decides: 13.11 09:57 Ah6h folded 11000 into 33950 (24.5%)
# against a maniac with the range model at 44%. Only folds change; ordinary bets keep the hand rules.
ALLIN_CALL_MAX_PRICE = 0.25
# Margin over the price for the range model's own error.
ALLIN_EQUITY_MARGIN = 0.05
# Unknown model, flop: two overcards are six outs with two cards to come (about 24%).
ALLIN_OVERCARDS_MAX_PRICE = 0.20
ALLIN_OVERCARDS_MAX_OPPONENTS = 2


def _allin_proven(ctx, hole, board, opponents):
    """Every opponent has less than a big blind behind (call_bounds.raise_allin_proof)."""
    proof = ctx.get("raise_allin_proof")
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
    return valid_amount(ours, positive=True) and valid_amount(owed) and ours > owed


def _closes_betting(ctx, hole, board, opponents, pot, call, bb):
    """Our call leaves less than a big blind of effective stack behind: nobody can bet again."""
    eff = ctx.get("eff")
    if valid_amount(eff):
        depth = eff
    else:
        shown = ctx.get("shown_call")
        to = shown if valid_amount(shown, positive=True) and shown > call else call
        depth = _short_stack_upper(ctx, hole, board, opponents, max(pot - to, 0), call)
    return depth is not None and depth - call < bb


# Top pair or an overpair calls an all-in raise of our flop/turn bet by price (agreed with the user
# 2026-11-26). The pool's postflop all-in raises (416 showdowns 13-26.11): two pair or better 48%, one
# pair 39%, draws and air 12%; against them the four folds of 25-26.11 held 43-48% at prices 11-29%.
# A deep raise is still strength ("raised by station"): only a shove leaves no betting behind.
ALLIN_RAISE_PAIR_MAX_PRICE = 0.33
# Several all-in opponents: each range must be beaten, so the price limit is lower.
ALLIN_RAISE_PAIR_MULTIWAY_MAX_PRICE = 0.20


def _raised_our_bet(proof):
    """Our bet stands on the journal's decision frame and the shove is above it (review 2026-11-26:
    the delivery flag is also set after an unconfirmed input)."""
    ours, top = proof.get("hero_bet"), proof.get("top_bet")
    return (
        isinstance(ours, (list, tuple))
        and isinstance(top, (list, tuple))
        and len(ours) == len(top) == 2
        and all(valid_amount(x) for x in (*ours, *top))
        and ours[0] > 0
        and top[0] > ours[1]
    )


def allin_raise_pair_call(hole, board, call, pot, kind, villain, opponents, ctx):
    """The reason suffix of a top-pair call against an all-in raise of our bet, or None.

    Only per-seat evidence counts (call_bounds.raise_allin_proof): a cached or rounded eff, a lone
    badge or the Call label alone do not (review 2026-11-26). Every opponent's own profile is checked,
    our stack must cover the uncapped debt, and the price uses the larger of the label and the debt
    the seats' bets prove."""
    kinds = ctx.get("raise_allin_kinds")
    proof = ctx.get("raise_allin_proof")
    owed = ctx.get("owed_high")
    if (
        len(board) not in (3, 4)
        or kind != "pair_top"
        or villain in ("nit", "reg")
        or not isinstance(kinds, dict)
        or len(kinds) != opponents
        or any(k in ("nit", "reg", "unconfirmed") for k in kinds.values())
        or not ctx.get("hero_covers")
        or not _covers_debt(ctx)
        or ctx.get("amount_conflict")
        or not ctx.get("bet_delivered_this_street")
        or not _allin_proven(ctx, hole, board, opponents)
        or not _raised_our_bet(proof)
        or not valid_amount(call, positive=True)
        or not valid_amount(pot, positive=True)
    ):
        return None
    debt = max(call, owed)
    price = debt / (pot + debt)
    limit = (
        ALLIN_RAISE_PAIR_MAX_PRICE
        if opponents == 1
        else ALLIN_RAISE_PAIR_MULTIWAY_MAX_PRICE
    )
    if price > limit:
        return None
    # A known range model that does not beat the price keeps the old fold (as the pair_top range call);
    # with known money its error comes in chips (stderr_return) and is converted (review 2026-11-26).
    win = range_equity(ctx.get("equity"), hole, board, chip_error=True)
    if win is not None and win < price + RANGE_CALL_MARGIN:
        return None
    return f" allin raise call price{price:.0%}"


def allin_equity_call(hole, board, call, pot, bb, opponents, ctx):
    """Call an all-in whose price our equity clearly beats; None keeps the normal decision."""
    if (
        len(board) not in (3, 4, 5)
        or not valid_amount(call, positive=True)
        or not valid_amount(pot, positive=True)
        or not valid_amount(bb, positive=True)
    ):
        return None
    price = call / (pot + call)
    if price > ALLIN_CALL_MAX_PRICE or not _closes_betting(
        ctx, hole, board, opponents, pot, call, bb
    ):
        return None
    equity = ctx.get("equity") or {}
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
        and price <= ALLIN_OVERCARDS_MAX_PRICE
        and all(hand_codes.RV[c[0]] > top for c in hole)
    ):
        return "call", f"allin overcards price{price:.0%}", 0
    return None


# Cheap multiway flop/turn call by equity (agreed with the user 2026-11-14, narrowed by review). The
# multiway weak / middle-pair folds came before any price check: 14.11 13:52 KhJd on 4h-Jh-Qd folded 2000
# into 12450 (13.8%) with the range model at 26.8%. Heads-up flop/turn (flop float line), bigger bets,
# a raise behind us and models that did not see every opponent act keep the hand rules.
# The river joined, heads-up too (agreed with the user 2026-11-15): 15.11 06:32 TdTh on Ac-6d-Ah-9h-Js
# folded 1000 into 14750 (6%) at 42% against a bet and an overcall, and both showed Q4 and 88.
CHEAP_EQUITY_MAX_PRICE = 0.15
CHEAP_EQUITY_PRICE_MULTIPLE = 1.5


def _finite(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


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
        if _finite(chips) and _finite(eligible) and eligible > 0:
            error = chips / eligible
    if not (_finite(win) and _finite(error)) or error < 0:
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


def flush_draw_higher(hole, board):
    """Unseen ranks above our best card of a four-card flush draw (0 = the nut draw), else None."""
    for suit in "hdcs":
        mine = [hand_codes.RV[c[0]] for c in hole if c[1] == suit]
        if not mine or len(mine) + sum(c[1] == suit for c in board) != 4:
            continue
        seen = {hand_codes.RV[c[0]] for c in hole + board if c[1] == suit}
        return sum(r not in seen for r in range(max(mine) + 1, hand_codes.RV["A"] + 1))
    return None


def good_multiway_draw(hole, board, n_outs):
    """A draw worth the heads-up flop prices multiway (agreed with the user 2026-12-02).

    The guides call draws multiway and prefer nut draws: a lower flush draw that hits loses to a
    higher flush. Never on a paired flop, where a made draw loses to trips filling up (likelier
    multiway). On a monotone flop a higher flush may already be made: only the nut flush draw, even
    with 12+ outs (review xhigh 2026-12-02: 5c5h on 2c-Ac-3c). Elsewhere 12+ outs pass as a combo
    draw, a flush draw needs at most MULTIWAY_DRAW_MAX_HIGHER unseen higher cards of its suit and a
    plain straight draw passes."""
    if paired(board):
        return False
    higher = flush_draw_higher(hole, board)
    if suits_on(board) >= 3:
        return higher == 0
    if n_outs >= COMBO_DRAW_OUTS:
        return True
    return higher is None or higher <= MULTIWAY_DRAW_MAX_HIGHER


def flop_draw_call(hole, board, street, n_outs, price, opponents, villain, ctx):
    """' flop draw..' (multiway MULTIWAY_FLOP_DRAW) when a flop draw calls a cheap bet by its
    two-card equity, else None.

    7-16 Nov all 11 heads-up flop bets faced with 8+ outs were folded: the rule of two counts one
    card. The pool folds to big bets and pays little when we hit, so only cheap bets change: 8-11
    outs up to FLOP_DRAW_CALL_MAX_PRICE, 12+ up to FLOP_COMBO_DRAW_CALL_MAX_PRICE (agreed with the
    user 2026-11-16). Not against a raise of our bet or a nit; the one-pair limit stays the caller's.

    Multiway the same prices hold for a good draw (good_multiway_draw, agreed 2026-12-02): 13.11-02.12
    37 such bets were folded. Not against a nit anywhere in the hand (the range model's profiles or
    each seat's kind, raise_allin_kinds: the model is often missing), an all-in (side pots, nobody
    left to pay us), a money conflict or a raise behind after our own call this street (review xhigh
    2026-12-02). Players left to act are allowed (agreed): the price bounds a raise behind."""
    if (
        street != "flop"
        or opponents < 1
        or n_outs < SECOND_BARREL_DRAW_OUTS
        or villain == "nit"
        or ctx.get("bet_delivered_this_street")
    ):
        return None
    multiway = opponents > 1
    if multiway and (
        nit_in_hand(ctx)
        or "nit" in (ctx.get("raise_allin_kinds") or {}).values()
        or ctx.get("called_this_street")
        or ctx.get("villain_allin")
        or ctx.get("all_in_signal")
        or ctx.get("amount_conflict")
        or not good_multiway_draw(hole, board, n_outs)
    ):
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
        or not valid_amount(call, positive=True)
        or not valid_amount(before, positive=True)
        # "Up to the pot" with the pair_top tolerance: 17.11 00:50 bet 3000 into 2995.
        or call > before * PAIR_TOP_MAX_POT_SHARE
    ):
        return None
    size = call * SEMI_BLUFF_RAISE_MULTIPLE
    eff, eff_low = ctx.get("eff"), ctx.get("eff_low")
    limit = bluff_limit(eff, eff_low, ctx.get("bb"), ctx.get("hero_stack_low"))
    if not limit or size > limit:
        return None
    if depth_unknown(
        eff, eff_low, ctx.get("bb"), ctx.get("hero_stack_low")
    ) and not fits_unknown_depth(size, limit):
        return None
    return size


def hu_bet_share(board):
    """3/4 pot on a draw board, DRY_BOARD_BET_SHARE otherwise: one size for value and bluffs."""
    return BLUFF_POT_SHARE if draw_board(board) else DRY_BOARD_BET_SHARE


def bounded_bluff(why, size, marker, refusal, eff, bb, ctx):
    """A bluff of `size` within bluff_limit, or a check: never cut down into a called small bet.

    The pool calls small bets, so a bluff that does not fit the unknown-depth cap checks instead (a
    known depth still bets up to half of it). Shared by the flop c-bet, turn barrel/probe and river
    bluff; `refusal` names the check in the log."""
    limit = bluff_limit(eff, ctx.get("eff_low"), bb, ctx.get("hero_stack_low"))
    if not limit:
        return "check", why + refusal + " stack limit unknown", 0
    if depth_unknown(
        eff, ctx.get("eff_low"), bb, ctx.get("hero_stack_low")
    ) and not fits_unknown_depth(size, limit):
        return "check", why + refusal + " over unknown-depth cap", 0
    return "raise", why + marker, min(size, limit)


def _heads_up_flop_cbet(
    hole, board, pot, kind, tex, n_outs, why, ctx, *, bet, one_pair_size
):
    """Return a heads-up flop c-bet decision, or None if no rule applies."""
    has_something = kind in ("pair_top", "pair_scary", "draw") or n_outs >= 8
    if tex == "dry":
        villain = ctx.get("villain")
        board_top = max(hand_codes.RV[c[0]] for c in board)
        # Paired flops favour the preflop raiser even when low. An ace with two overcards
        # also c-bets a low dry board (AhKd on 9-9-3, 2026-10-26).
        high = board_top >= CBET_AIR_MIN_RANK or paired(board)
        hole_ranks = [hand_codes.RV[c[0]] for c in hole]
        overcards = hand_codes.RV["A"] in hole_ranks and min(hole_ranks) > board_top
        board_path = villain not in ("station", "maniac") and (
            high or has_something or overcards
        )
        # Middle pair bets for protection and thin value, including against a station (2026-10-26).
        if kind == "pair_mid" or (board_path and kind not in ("weak", "draw")):
            return "raise", why + " c-bet", one_pair_size(int(pot / 3))

        # The 2026-11-27 extension applies to air against a confirmed unclassified opponent
        # or a station without a high preflop raise rate. An all-in player can share the pot
        # even after their card backs disappear, so the extension checks the ledger too.
        air_cbet = (
            not board_path
            and kind == "weak"
            and not own_pair_card(hole, board)
            and not (ctx.get("pots") or {}).get("all_in")
            and (
                (villain == "station" and not ctx.get("villain_aggressive_preflop"))
                or (
                    villain is None
                    and ctx.get("villain_reason") in AIR_CBET_UNKNOWN_REASONS
                )
            )
        )
        if board_path or air_cbet:
            # A cancelled bet panel still counts as an attempt.
            if ctx.get("raised_this_street"):
                return "check", why + " bluff after attempt", 0
            size = int(pot * hu_bet_share(board))
            eff, bb = ctx.get("eff"), ctx.get("bb")
            marker = BLUFF_CBET
            if air_cbet:
                # Headroom keeps the executor from sending a smaller preset (2026-11-27).
                limit = bluff_limit(
                    eff, ctx.get("eff_low"), bb, ctx.get("hero_stack_low")
                )
                if limit and not fits_unknown_depth(size, limit):
                    return "check", why + " bluff cut by depth", 0
                marker += AIR_CBET_FLOOR
            return bounded_bluff(why, size, marker, " bluff", eff, bb, ctx)

    if not has_something:
        return None
    size = int(pot * 2 / 3)
    if own_one_pair(hole, board):
        size = one_pair_size(size)
    return bet(why + " c-bet", size)


def river_bluff(hole, board, kind, opponents, loose, ctx):
    """RIVER_BLUFF when heads-up we hold no pair of ours after a called postflop bet, or
    RIVER_DELAYED_BLUFF after a turn both players checked (2026-11-29, not against a regular); else None.

    Agreed with the user 2026-11-16: the pool folded 56% to heads-up river bets of 41-60% pot (197
    bets, call counted by showdown), and half pot needs 33%. Our earlier bet must have stood: a bet
    the opponent raised and we called is no line to bluff (ctx earlier_bet_delivered, set by the
    loop only when that street ended on our raise). Ace-high keeps its showdown check; stations and
    maniacs call; one attempt per street. On the river classify() never says "draw"."""
    if (
        len(board) != 5
        or opponents != 1
        or loose
        or kind != "weak"
        or ctx.get("raised_this_street")
        or paired_hole(hole, board)
        or "A" in (hole[0][0], hole[1][0])
    ):
        return None
    # Our last delivered bet must not be the three-way flop draw bet (review 2026-11-29).
    if ctx.get("earlier_bet_delivered") and not ctx.get("flop_multiway_draw"):
        return RIVER_BLUFF
    # Our last turn action was a check and the river came: the turn was checked through. Regulars
    # read river bluffs (pool notes), so the delayed line skips them (agreed 2026-11-29).
    if ctx.get("prev_street_action") == "check" and ctx.get("villain") != "reg":
        return RIVER_DELAYED_BLUFF
    return None


def good_barrel_card(board):
    """A turn above every flop card that makes no three-flush: it hits our raising range."""
    turn, flop = board[3], board[:3]
    return (
        hand_codes.RV[turn[0]] > max(hand_codes.RV[c[0]] for c in flop)
        and suits_on(board) < 3
    )


def scare_turn(board):
    """'flush' when the turn brings the third card of a suit, 'straight' when it first puts three
    board ranks inside one five-rank window; None otherwise, and off the turn."""
    if len(board) != 4:
        return None
    flop, card = board[:3], board[3]
    # A monotone flop already showed the flush: a straight card adds no scare to air (review xhigh).
    if suits_on(flop) >= 3:
        return None
    if sum(c[1] == card[1] for c in board) == 3:
        return "flush"
    if straighty(board, 3) and not straighty(flop, 3):
        return "straight"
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
        or n_outs >= SECOND_BARREL_DRAW_OUTS
        or ctx.get("villain") is not None
        or ctx.get("villain_reason") not in AIR_CBET_UNKNOWN_REASONS
        or ctx.get("raised_this_street")
        or ctx.get("flop_air_cbet")
        or ctx.get("flop_multiway_draw")
        or (ctx.get("flop_bet_delivered") and draw_board(board[:3]))
        or (ctx.get("pots") or {}).get("all_in")
        or paired_hole(hole, board)
        or "A" in (hole[0][0], hole[1][0])
        or scare_turn(board) is None
    ):
        return None
    return TURN_SCARE_BLUFF


def turn_barrel(board, kind, n_outs, prev, loose, ctx):
    """The turn second barrel after our called flop c-bet heads-up, or None (agreed 2026-11-16).

    7-16 Nov the bot checked 8+ outs on such turns in 8 hands and won none (-133.5 BB), and nothing on
    an overcard turn in 3 more (-38.5 BB); the pool folded to heads-up turn bets of 61-85% pot 13 of 15
    times. Draws barrel on any turn, hands without a draw only on a good card; made hands keep their
    rules, combo draws the 2/3 semi-bluff above. Stations and maniacs call: no barrel into them."""
    if (
        len(board) != 4
        or prev not in ("raise", "allin")
        or not ctx.get("flop_bet_delivered")
        # The three-way flop draw bet starts no heads-up barrel line (review 2026-11-29).
        or ctx.get("flop_multiway_draw")
        or ctx.get("raised_this_street")
        or loose
        or kind not in ("weak", "draw")
    ):
        return None
    if n_outs >= SECOND_BARREL_DRAW_OUTS:
        return TURN_BARREL + SEMI_BLUFF
    if good_barrel_card(board):
        return TURN_BARREL + " bluff"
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
        or n_outs < SECOND_BARREL_DRAW_OUTS
    ):
        return None
    return TURN_PROBE


def small_pair_limp_no_set(hole, board, call, ctx):
    """Only new paid 22--66 limps surrender without an own set or a made straight+."""
    if (
        not ctx.get("small_pair_limp")
        or not board
        or not valid_cards(hole, board)
        or not valid_amount(call)
        or hand_codes.hand_code(*hole) not in EXCLUDED_SMALL_PAIRS
    ):
        return None
    if any(card[0] == hole[0][0] for card in board) or best(hole + board)[0] >= 4:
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
        # One pair still checks to the raiser at a low SPR (17.11); the 18.11 one-pair shove waits
        # for his bet, which 13 of 14 raisers made.
        and SPR_COMMIT not in usual[1]
        and opponents == 1
        and not careful_villain(ctx.get("villain"))
        and valid_amount(bb, positive=True)
        and valid_amount(eff, positive=True)
        and bb <= eff <= pot
        and not (valid_amount(eff_low, positive=True) and eff_low < bb)
    )
    if kept or usual[0] == "check":
        # A usual check is not the rule's doing: no label, so audits count real changes only.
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
        and own_one_pair(hole, board)
        and not weak_top_pair(hole, board)
        and not careful_villain(ctx.get("villain"))
        and valid_amount(pot, positive=True)
        and valid_amount(bb, positive=True)
        and valid_amount(eff, positive=True)
        and bb <= eff <= pot
        and not (valid_amount(eff_low, positive=True) and eff_low < bb)
        # One attempt per street: the loop skips the c-bet/varied windows for this shove, so
        # their repeat guard does not apply (review 2026-11-18).
        and not ctx.get("raised_this_street")
    ):
        return None
    # The river needs our turn bet delivered and standing, not just attempted (review 2026-11-18).
    if len(board) == 5 and not ctx.get("turn_bet_delivered"):
        return None
    street = {3: "flop", 4: "turn", 5: "river"}[len(board)]
    return "allin", f"pair_top {street} vs1{SPR_COMMIT} value allin", eff


class _PostflopAssessment(NamedTuple):
    kind: str
    street: str
    texture: str
    n_outs: int
    straight: Optional[dict]
    why: str


def _assess_postflop(hole, board, opponents, villain):
    """Classify the observed hand once for both postflop decision paths."""
    kind = classify(hole, board)
    street = {3: "flop", 4: "turn", 5: "river"}.get(len(board), "?")
    tex = texture(board)
    n_outs = outs(hole, board)
    straight = one_card_straight(hole, board)
    if kind == "pair_top" and scary(board):
        kind = "pair_scary"
    if kind == "pair_mid" and scary(board):
        kind = "weak"
    if straight:
        kind = (
            "strong"
            if straight["top"] and straight["threat"] == "none"
            else "pair_scary"
        )
    # On such a river a strong hand plays like a scary-board pair: check, a bet up to half the
    # pot is paid, a raise folds (agreed 2026-11-18). Full houses and better are not affected.
    board_beats = (
        street == "river"
        and kind == "strong"
        and board_beats_made(hole, board)
        and not unbeatable(hole, board)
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
    veto = _river_fold_veto(
        hole, board, call, pot, ctx, check_made=not ctx.get("river_raise_made_checked")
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
        return _postflop_free(
            hole, board, pot, aggressor, opponents, ctx, assessment, bet
        )
    return _postflop_facing_bet(hole, board, call, pot, opponents, ctx, assessment, bet)


def _postflop_free(hole, board, pot, aggressor, opponents, ctx, assessment, bet):
    """Choose the first action when there is no bet to call."""
    kind, street, tex, n_outs, straight, why = assessment
    eff, villain, bb = ctx.get("eff"), ctx.get("villain"), ctx.get("bb")
    # One-pair caps may use a remembered lower bound; All-in decisions still need the read depth.
    cap_eff = eff if eff else ctx.get("eff_low")
    # Our own pair is bounded by limit_depth: a short lower bound counts as an unknown depth
    # (2026-11-18). Other bets keep cap_eff.
    pair_depth = limit_depth(
        eff if eff else None, ctx.get("eff_low"), bb, ctx.get("hero_stack_low")
    )
    # A maniac pays like a station (vasya calls shoves, agreed with the user 2026-10-26).
    loose = villain in ("station", "maniac")
    value_frac = 0.75 if loose else 0.5
    # Play-money tables are mostly loose: unknown opponents pay 3/4 on the flop/turn like stations. The river
    # keeps value_frac, since only made hands call there (agreed with the user).
    early_value_frac = 0.5 if villain == "nit" else 0.75

    def one_pair_size(size, *, bound_low_spr=True):
        """Ordinary one-pair value never shoves solely because of the remaining SPR."""
        below_bb = (
            valid_amount(bb, positive=True)
            and valid_amount(eff, positive=True)
            and eff < bb
        )
        pair = bound_low_spr and not below_bb and own_one_pair(hole, board)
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
        # Heads-up flop/turn value need not force a deep stack in immediately (17 Nov).
        # A read SPR <= 1 retains the old push; a lower bound never proves that commitment.
        # A preflop loose profile alone does not prove large postflop payments.
        # One size with top pair and bluffs: hu_bet_share (2/3 dry, 3/4 draw board; 18 Nov).
        # Multiway pots, the river and one-card straights keep their separate rules.
        if (
            opponents == 1
            and street in ("flop", "turn")
            and not straight
            and not (valid_amount(eff, positive=True) and eff <= pot)
        ):
            size = int(pot * hu_bet_share(board))
            if valid_amount(eff, positive=True):
                size = min(size, eff // 2)
            return bet(why + " value sized", size)
        # Loose callers pay a pot-sized bet as often as 3/4; a station gets a 1.25 pot river overbet.
        # Scary boards keep 3/4: there mostly better hands call (agreed with the user).
        # Multiway flop/turn value bets 3/4 like top pair and bluffs, so a pot-sized bet no longer
        # shows a set (agreed 2026-11-18; the pool folds 75% to bets above 80% pot, 50% at
        # 56-80%). A read eff below two pots keeps the pot-sized bet, which bet() turns into
        # the old All-in (review 2026-11-18: 3/4 there left a 0.25-0.5 SPR behind).
        # Heads-up the river bets RIVER_HU_VALUE_SHARE like top pair and the bluff, a scary
        # board included (agreed 2026-11-18); a station/maniac keeps the old sizes below. A
        # read eff below two pots keeps the old bet, which bet() turns into the All-in
        # (review 2026-11-18: half pot there left SPR 0.5 behind with the nuts).
        if (
            street == "river"
            and opponents == 1
            and not loose
            and not (valid_amount(eff, positive=True) and eff < 2 * pot)
        ):
            frac = RIVER_HU_VALUE_SHARE
        elif scary(board):
            frac = 0.75
        elif street == "river" and loose:
            frac = 1.25
        elif street in ("flop", "turn") and not (
            valid_amount(eff, positive=True) and eff < 2 * pot
        ):
            frac = STRONG_MULTIWAY_BET_SHARE
        else:
            frac = 1.0
        return bet(why + " value", int(pot * frac))
    commit = spr_commit_allin(hole, board, pot, opponents, kind, ctx)
    if commit is not None:
        return commit
    # The preflop raiser's calls soon mean a better kicker, and worse hands stop paying: 23:25 AdTs
    # bet 3/4 twice into AcQc on A-9-2-3 from the big blind (agreed with the user 2026-11-06).
    if (
        kind == "pair_top"
        and not aggressor
        and ctx.get("villain_raised_preflop")
        and weak_top_pair(hole, board)
    ):
        capped = why + " weak kicker vs raiser"
        if street == "river" or (street == "turn" and ctx.get("flop_bet_delivered")):
            return "check", capped, 0
        if street == "flop" and (opponents <= 2 or (opponents == 3 and tex == "dry")):
            return bet(capped, one_pair_size(int(pot / 3)))
        # The 2026-11-13 wet three-way bet is not for a weak kicker against the raiser.
        if opponents >= 3 and tex != "dry":
            return "check", capped, 0
    if kind == "pair_top" and opponents <= 2 and street != "river":
        return bet(why + " value", one_pair_size(int(pot * early_value_frac)))
    # Three loose callers still pay top pair: 10:02 KdTc on 2-Q-K checked flop and turn of a
    # 102500 pot (agreed with the user 2026-10-26). A wet board needs the bet even more: 13.11
    # 21:33 QdQc checked 9-8-3 and 9-8-3-2 four-way (agreed 2026-11-13; scary boards are pair_scary).
    # Where three board cards already make a straight (J-T-9, 3-6-2), only an overpair bets:
    # guides check top pair multiway there (agreed with the user 2026-11-13, variant 2).
    if (
        kind == "pair_top"
        and opponents == 3
        and street != "river"
        and (tex == "dry" or not straighty(board, 3) or is_overpair(hole, board))
    ):
        return bet(why + " value", one_pair_size(int(pot / 2)))
    # Two loose callers on the river still pay top pair: 13:25 JdTc checked a T river three-way
    # (agreed with the user 2026-10-26). A regular calls the river only with better (2026-10-26).
    if kind == "pair_top" and opponents <= 2 and villain != "reg":
        return bet(why + " thin value", one_pair_size(int(pot * value_frac)))
    # A low card pairing on the river is a blank for an overpair two-way: 13.11 21:34 QdQc
    # checked 9-8-3-2-2 at 80% (agreed with the user 2026-11-13). Heads-up checks since 2026-11-29
    # (rule below); multiway the villain type is unknown, so no reg/nit exception can apply.
    if (
        kind == "pair_scary"
        and street == "river"
        and opponents == 2
        and low_paired_river(hole, board)
    ):
        return bet(why + " low paired river thin value", one_pair_size(int(pot / 2)))
    # Heads-up one pair on a scary river checks; only a maniac still gets the thin half-pot bet
    # (agreed with the user 2026-11-29). The 2026-11-07 bet (10:51 Ac9d on A-7-7) was paid only by
    # better: 13-28.11 24 such bets outside maniacs, ahead at 1 of 8 showdowns after a call or raise,
    # ~221 BB of bets lost. Two own pairs are no one pair and keep the bet (29.11), except against a
    # nit or a regular, who still get the check (as before); a flush or straight board checks too.
    if (
        kind == "pair_scary"
        and street == "river"
        and opponents == 1
        and villain not in ("nit", "reg")
        and (villain == "maniac" or two_own_pairs(hole, board))
        and suits_on(board) < 3
        and not straighty(board, 4)
        and not (
            not aggressor
            and ctx.get("villain_raised_preflop")
            and weak_top_pair(hole, board)
        )
    ):
        return bet(why + " thin value", one_pair_size(int(pot / 2)))
    # A station pays a small river bet with ace-high and missed draws: thin value heads-up with
    # middle pair (scary boards already made it weak; agreed 2026-10-26).
    if (
        kind == "pair_mid"
        and street == "river"
        and opponents == 1
        and villain == "station"
    ):
        return bet(why + " thin value", one_pair_size(int(pot / 3)))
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
        # A three-flush flop: a one-card draw often faces a made flush (review 2026-11-29).
        and suits_on(board) < 3
        # An all-in player cannot fold, so "both fold" is gone (as the air c-bet; review 2026-11-29).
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
        # Agreed 2026-10-26: barrel a combo draw after our flop bet; after a checked flop, a
        # delayed c-bet with middle pair or a draw. Bluffs without equity stay checks.
        if (
            prev in ("raise", "allin")
            and n_outs >= COMBO_DRAW_OUTS
            and not ctx.get("flop_multiway_draw")
        ):
            size = one_pair_size(int(pot * 2 / 3), bound_low_spr=False)
            # A flop bluff into an unknown depth may be called: the barrel keeps its cap.
            if depth_unknown(
                eff, ctx.get("eff_low"), bb, ctx.get("hero_stack_low")
            ) and not fits_unknown_depth(
                size, unknown_depth_cap(bb, ctx.get("hero_stack_low"))
            ):
                return "check", why + SEMI_BLUFF + " over unknown-depth cap", 0
            return bet(why + SEMI_BLUFF, size)
        if prev == "check" and (kind in ("pair_mid", "draw") or n_outs >= 8):
            return bet(why + " delayed c-bet", one_pair_size(int(pot / 2)))
        barrel = turn_barrel(board, kind, n_outs, prev, loose, ctx)
        if barrel is not None:
            if (
                n_outs == 0
                and villain is None
                and ctx.get("flop_air_cbet")
                and draw_board(board[:3])
            ):
                return "check", why + " no second bluff after air c-bet", 0
            size = int(pot * hu_bet_share(board))
            return bounded_bluff(why, size, barrel, barrel, eff, bb, ctx)
    scare = turn_scare_bluff(hole, board, kind, n_outs, opponents, ctx)
    if scare is not None:
        size = int(pot * TURN_SCARE_POT_SHARE)
        # As the air c-bet: a bluff the depth cannot hold whole checks, never shrinks into a cheap
        # call against a nearly committed player (review xhigh 2026-12-02).
        limit = bluff_limit(eff, ctx.get("eff_low"), bb, ctx.get("hero_stack_low"))
        if limit and not fits_unknown_depth(size, limit):
            return "check", why + TURN_SCARE_REFUSED + " cut by depth", 0
        return bounded_bluff(why, size, scare, TURN_SCARE_REFUSED, eff, bb, ctx)
    return "check", why, 0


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
    if eff or not valid_amount(low, positive=True):
        return False
    if not valid_amount(own, positive=True) or low >= own:
        return False
    if not valid_amount(ctx.get("bb"), positive=True):
        return False
    if ctx.get("hero_stack_conflict") or ctx.get("amount_conflict"):
        return False
    return not (
        ctx.get("villain_allin")
        or ctx.get("raise_allin_proof")
        or ctx.get("all_in_signal")
    )


def _postflop_facing_bet(hole, board, call, pot, opponents, ctx, assessment, bet):
    """Respond to a wager using the call price, depth limits and hand strength."""
    kind, street, _, n_outs, straight, why = assessment
    eff, villain, bb = ctx.get("eff"), ctx.get("villain"), ctx.get("bb")
    cap_eff = eff if eff else ctx.get("eff_low")
    # The displayed pot already contains the bet we face: size limits compare against the pot before it,
    # while the price of a call is our share of the final pot.
    # Re-raises size from the opponent's total (the Call button), prices from our increment; the pot
    # before the bet removes that total, our own street bet stays in it.
    shown = ctx.get("shown_call")
    to = shown if valid_amount(shown, positive=True) and shown > call else call
    before = max(pot - to, 0)
    price = call / (pot + call) if pot + call else 1.0
    short_upper = _short_stack_upper(ctx, hole, board, opponents, before, call)
    committed = (eff is not None and eff <= before) or short_upper is not None
    if short_upper is not None:
        why += f" short stack upper{short_upper}"
    # One pair / draws: at most 1/3 of the stack and never more than ONE_PAIR_MAX_BB (deep stacks). If the
    # stack didn't read, only the absolute cap applies - be careful rather than unlimited.
    limit_chips = ranges.ONE_PAIR_MAX_BB * bb if bb else float("inf")
    # Up to CHEAP_PAIR_CALL_PRICE a third of a remembered lower bound does not block the call: the
    # price itself bounds the risk, the absolute cap stays, and a read eff keeps its third (agreed
    # 2026-11-18: 17.11 15:30 AsJc folded top pair, 1631 into 25350 (6%), to a 548 cap from eff_low
    # 1645). The 2026-11-09 rule stands: eff_low never lifts the cap of a dearer call.
    cheap_low = not eff and price <= CHEAP_PAIR_CALL_PRICE
    # One pair and draws: the opponent's lower bound no longer caps the call (agreed 2026-11-29).
    pair_limit_chips = limit_chips
    if cap_eff and not cheap_low:
        limit_chips = min(limit_chips, cap_eff / 3)
        if not lower_bound_lifts_call(eff, ctx):
            pair_limit_chips = limit_chips
    affordable = call <= limit_chips or committed
    draw_affordable = call <= pair_limit_chips or committed
    # An overpair defends a pot already bigger than the one-pair cap; top pair keeps the cap:
    # 12:59 AhAc folded 120000 into 175500 after our 3-bet (agreed with the user 2026-10-26).
    board_top = max(hand_codes.RV[c[0]] for c in board)
    overpair = hole[0][0] == hole[1][0] and hand_codes.RV[hole[0][0]] > board_top
    pair_affordable = draw_affordable or (overpair and call <= before)
    if kind == "strong":
        if street != "river":
            # One attempt per street: a repeat would escalate to All-in by itself or retry a failed
            # panel until the turn timer folds (agreed with the user 2026-11-06).
            if ctx.get("raised_this_street"):
                return "call", why + " no repeat raise", 0
            weak = weak_strong_raise(hole, board, ctx)
            if weak is not None:
                return "call", why + weak, 0
            if bottom_two_pair_call(hole, board, call, pot, opponents, ctx):
                return "call", why + " bottom two pair multiway", 0
            if non_nut_flush_turn_call(hole, board, call, pot, opponents, ctx):
                return "call", why + " non-nut flush after paid flop raise", 0
            size = max(3 * to, to + int((pot + call) * STRONG_VALUE_RAISE_POT_SHARE))
            marker = STRONG_VALUE_RAISE_FLOOR if size > 3 * to else ""
            return bet(why + " raise for value" + marker, size)
        # A raise of our river bet with two pair or a set/trips on a scary board may already have been
        # vetoed by river_raise_made_fold (agreed 2026-11-22).
        # River: amateurs rarely bluff, so raise only with a set or better (two pair just calls), never vs a
        # nit, on a scary board or against a re-raise of our own river raise (agreed with the user). A full
        # house or better is not scared of a paired or flushy board (agreed with the user).
        # The nuts made with our own cards raises at least 3/4 pot on any board and against a nit: 09:44
        # Ah7h nut flush called 10000 into 112500 on a "scary" three-heart board (agreed with the user
        # 2026-10-26). A board everyone shares is only a split and stays below. raised_this_street is
        # also set by a cancelled raise panel: re-raising then would retry until the turn timer folds.
        if (
            not ctx.get("raised_this_street")
            and unbeatable(hole, board)
            and best(hole + board) > best(board)
        ):
            return bet(
                why + " river nuts raise for value",
                max(int(to * 2.5), int(pot * 0.75)),
            )
        made = best(hole + board)[0]
        if (
            made >= 3
            and (made >= 6 or not scary(board))
            and villain != "nit"
            and not ctx.get("raised_this_street")
        ):
            size = int(to * 2.5)
            reason = why + " river raise for value"
            if made >= 6:
                target = max(size, int(pot * RIVER_FULL_HOUSE_RAISE_POT_SHARE))
                if target > size:
                    reason += " pot-sized"
                size = target
            return bet(reason, size)
        return "call", why, 0
    allin_raise = allin_raise_pair_call(
        hole, board, call, pot, kind, villain, opponents, ctx
    )
    if allin_raise is not None:
        return "call", why + allin_raise, 0
    # A covered all-in removes the one-pair cap unless it answers our delivered bet.
    if (
        ctx.get("villain_allin")
        and ctx.get("hero_covers")
        and not ctx.get("bet_delivered_this_street")
        and opponents == 1
        and villain != "nit"
        and valid_amount(call, positive=True)
        and valid_amount(pot, positive=True)
        and call <= before
        and kind == "pair_top"
        and (
            overpair
            or not weak_top_pair(hole, board)
            or villain in ("station", "maniac", None)
        )
    ):
        return "call", f"{why} vs allin price{price:.0%}", 0
    if street == "river" and unbeatable(hole, board):
        return "call", why + " unbeatable (at least a split)", 0
    flush_beaten = one_card_flush_beaten(hole, board, call, before, opponents, ctx)
    if flush_beaten is not None and affordable:
        return "call", why + f" one-card flush beaten by {flush_beaten}", 0
    # Planned from the flop: one pair that called there pays a second, bigger bet and then folds the
    # river (agreed 2026-11-15). Overpairs, two own pairs, pair plus a flush or open-ended draw, a
    # maniac, a committed stack and an all-in keep their own rules.
    made = best(hole + board)
    if (
        street == "turn"
        and kind in ("pair_top", "pair_scary")
        and not overpair
        and made[0] <= 2
        and not (
            made[0] == 2 and set(made[1][:2]) <= {hand_codes.RV[h[0]] for h in hole}
        )
        and straight_flush_draw_outs(hole, board) < SECOND_BARREL_DRAW_OUTS
        and villain != "maniac"
        and not committed
        and not ctx.get("villain_allin")
        and ctx.get("prev_street_action") == "call"
        and not ctx.get("bet_delivered_this_street")
        and price > SECOND_BARREL_MAX_PRICE
    ):
        return "fold", why + f" second barrel after flop call price{price:.0%}", 0
    # Multiway, a raise after our proven call on the same street shows two pair or better: one pair
    # folds (agreed 2026-11-18; 18.11 02:23 KcJc on Ks-4d-Ac paid 16305 more and lost to KK and AQ).
    # called_this_street: our sent Call reached its whole total on the table (tracking). Only own
    # one pair (no straight/flush), above a cheap price, not committed and not against an all-in;
    # a maniac keeps the old answers (review 2026-11-18).
    if (
        kind in ("pair_top", "pair_mid", "pair_scary")
        and opponents >= 2
        and villain != "maniac"
        and ctx.get("called_this_street")
        and own_one_pair(hole, board)
        and not straight
        and not committed
        and not ctx.get("villain_allin")
        and price > MULTIWAY_RAISE_FOLD_MIN_PRICE
    ):
        return "fold", why + " raised after our multiway call", 0
    # 18:54 KdTh on Ks-2h-Jd-8c paid a turn raise with only a weak top pair. The broad range model's
    # showdown equity is not a reason to stack off here (agreed with the user 2026-11-07).
    # A proven profitable closing call already took priority in decide().
    if (
        street == "turn"
        and kind in ("pair_top", "pair_scary")
        and villain is None
        and ctx.get("bet_delivered_this_street")
        and weak_top_pair(hole, board)
    ):
        return "fold", why + " weak kicker raised on turn", 0
    # A station that raises our bet almost always has two pair or better: one pair gives up (agreed with the user).
    # So does a strong regular (agreed with the user 2026-10-26). After a cancelled panel their bet is
    # not a raise of ours, so only a delivered bet counts (agreed with the user 2026-11-06).
    # A cheap raise of an overpair or a good-kicker top pair is paid by the ordinary pair_top calls
    # below (2026-11-18); a weak kicker keeps the fold (review 2026-11-18).
    if (
        kind in ("pair_top", "pair_scary")
        and villain in ("station", "reg")
        and ctx.get("bet_delivered_this_street")
        and (
            kind == "pair_scary"
            or price > STATION_RAISE_CALL_MAX_PRICE
            or (not overpair and weak_top_pair(hole, board))
        )
    ):
        return "fold", f"{why} raised by {villain}", 0
    # No pot limit here, so the lower bound keeps capping it (review high 2026-11-29).
    if kind == "pair_top" and opponents == 1 and affordable:
        win = range_equity(ctx.get("equity"), hole, board)
        if win is not None and win >= price + RANGE_CALL_MARGIN:
            return "call", why + f" range eq{win:.0%} price{price:.0%}", 0
    if kind == "pair_top":
        limit = before / 3 if villain == "nit" else before * PAIR_TOP_MAX_POT_SHARE
        if call <= limit and pair_affordable:
            return "call", why, 0
        return "fold", why + (" vs nit" if villain == "nit" else " too big"), 0
    if kind == "pair_scary" and call <= before / 2 and pair_affordable:
        return "call", why, 0
    if straight:
        return "fold", why + " too big", 0
    # A high VPIP does not prove weak turn bets: apply the unknown-player protection to stations too
    # (Ad7d, 4beb8d2eef5a:6; agreed 2026-11-09). A known maniac keeps the existing calls; since the
    # multiway bettor became the villain (2026-11-16) a nit's or a regular's bet is protected too.
    second_middle_barrel = (
        kind == "pair_mid"
        and street == "turn"
        and villain != "maniac"
        and ctx.get("prev_street_action") == "call"
    )
    # A first middle-pair call may pay up to half the pot plus K/M rounding heads-up, a third three-way.
    # A sufficient independent draw is evaluated below even after a previous middle-pair call.
    pair_mid_share = (
        PAIR_MID_MAX_POT_SHARE if opponents == 1 else PAIR_MID_MULTIWAY_MAX_POT_SHARE
    )
    if (
        kind == "pair_mid"
        and street != "river"
        and opponents <= 2
        and call <= before * pair_mid_share
        and draw_affordable
        and not second_middle_barrel
    ):
        return "call", why, 0
    if (
        kind == "pair_mid"
        and street == "river"
        and call <= before * PAIR_MID_RIVER_POT_SHARE
        and draw_affordable
    ):
        return "call", why + " small river bet", 0
    # A maniac bets without a hand (jit, vasya; agreed with the user 2026-10-26): heads-up, middle pair
    # catches a half-pot river bet, and ace-high floats a half-pot flop bet once.
    # 19:11 AsJh folded 45000 into 89500 on 6c-3h-5s to vasya.
    bluff_catch = (
        villain == "maniac"
        and opponents == 1
        and call <= before * PAIR_MID_MAX_POT_SHARE
    )
    # Middle pair is one pair: the lower bound does not cap it; the ace-high float keeps the cap
    # (review high 2026-11-29).
    if bluff_catch and draw_affordable and kind == "pair_mid" and street == "river":
        return "call", why + " bluff-catch", 0
    if (
        bluff_catch
        and affordable
        and kind == "weak"
        and street == "flop"
        and "A" in (hole[0][0], hole[1][0])
    ):
        return "call", why + " ace-high float", 0
    semi_bluff = semi_bluff_check_raise(
        street, kind, n_outs, call, before, opponents, villain, ctx
    )
    if semi_bluff is not None:
        return "raise", why + f" outs{n_outs}{SEMI_BLUFF_CHECK_RAISE}", semi_bluff
    # Rule of 2 one card at a time; calling all-in on the flop sees both turn and river.
    all_in_call = eff is not None and call >= eff
    cards_to_come = 2 if all_in_call and street == "flop" else 1
    draw_total = draw_outs(hole, board, n_outs, opponents)
    if (
        draw_total
        and price <= draw_equity(draw_total, cards_to_come)
        and draw_affordable
    ):
        return "call", why + f" draw{draw_total} price{int(price * 100)}%", 0
    flop_draw = flop_draw_call(
        hole, board, street, n_outs, price, opponents, villain, ctx
    )
    if flop_draw is not None and draw_affordable:
        return "call", why + flop_draw, 0
    if price <= CHEAP_CALL_PRICE and affordable and has_cheap_call_hand(hole, board):
        return "call", why + f" cheap price{price:.1%}", 0
    # The 2026-11-09 second middle-pair call protection, judged by the unmodified class: a scary
    # board turns pair_mid into weak (review 2026-11-18: Jd9c on Ks-Jc-2s-7s after a flop call).
    # It guards every cheap call below, which the cheap eff_low cap can now reach.
    second_middle_pair = second_middle_barrel or (
        classify(hole, board) == "pair_mid"
        and street == "turn"
        and villain != "maniac"
        and ctx.get("prev_street_action") == "call"
    )
    cheap_equity = (
        cheap_equity_call(hole, board, price, opponents, ctx)
        if affordable and not second_middle_pair
        else None
    )
    if cheap_equity is not None:
        return "call", why + cheap_equity, 0
    if (
        price <= CHEAP_CALL_WIDE_PRICE
        and affordable
        and not second_middle_pair
        and has_cheap_call_hand(hole, board)
        and not ctx.get("bet_delivered_this_street")
        and villain != "nit"
        and not (ctx.get("equity") or {}).get("known")
    ):
        return "call", why + f" cheap wide price{price:.1%}", 0
    # After the older cheap calls, which keep their reasons.
    if (
        price <= CHEAP_PAIR_CALL_PRICE
        and affordable
        and not second_middle_pair
        and own_pair_card(hole, board)
        and villain != "nit"
        and not nit_in_hand(ctx)
        and not ctx.get("bet_delivered_this_street")
    ):
        return "call", why + f" cheap pair price{price:.1%}", 0
    return (
        "fold",
        why + (" second barrel after flop call" if second_middle_barrel else ""),
        0,
    )


def range_equity(result, hole, board, *, chip_error=False):
    """Our equity against the range model less two standard errors, or None. Only when every opponent's
    range already applied a bet or call on this street and skipped none: without that it is close to
    random hands (10:27 AhJc's 43.9% had no villain action)."""
    if not result or len(board) not in (3, 4, 5):
        return None
    street = {3: "flop", 4: "turn", 5: "river"}[len(board)]
    seen = result.get("assumptions") or {}
    if not seen or any(
        a.get("skipped")
        or not any(e.get("street") == street for e in a.get("actions") or ())
        for a in seen.values()
    ):
        return None
    return _model_low(result, hole, board, chip_error=chip_error)


def would_bet_first(hole, board, aggressor, opponents, ctx=None):
    """True if we'd bet when checked to (used to avoid pre-selecting Check/Fold)."""
    action, _, _ = postflop(hole, board, 0, 100, aggressor, opponents, ctx)
    return action in ("raise", "allin")


def sub_bb_check(action, call, eff, bb):
    """Avoid a stalled panel for less than one blind (34e284e52fb0:2)."""
    if (
        call == 0
        and action in ("raise", "allin")
        and valid_amount(eff)
        and valid_amount(bb, positive=True)
        and eff < bb
    ):
        return "check", f"sub_bb_opponent check eff={eff}", 0
    return None


def decide(
    hole, board, call, pot, bb, pos=None, size=5, aggressor=False, opponents=1, ctx=None
):
    """Returns (action, why, raise_to)."""
    preflop_pot_unknown = not board and pot is None
    if not valid_cards(hole, board) or not all(
        (
            valid_amount(call),
            valid_amount(pot) or preflop_pot_unknown,
            valid_amount(bb, positive=True),
        )
    ):
        return (
            ("check" if valid_amount(call) and call == 0 else "fold"),
            "invalid_observation",
            0,
        )
    ctx = dict(ctx or {})
    proposal = ctx.get("flop_float") or {}
    # Bind to the observed frame before eligible-pot normalization changes its price.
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
    # Rounded K/M stacks rarely prove side pots. An unknown split falls back to the displayed price and
    # pot under the normal hand rules instead of folding everything, AA included (agreed with the user).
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
    veto = _river_fold_veto(hole, board, call, pot, ctx)
    if veto is not None:
        return veto
    # The baseline postflop() below gets this ctx: skip the second combo count there.
    ctx["river_raise_made_checked"] = True
    veto = river_pressure_one_pair_fold(hole, board, call, pot, bb, opponents, ctx)
    if veto is not None:
        return veto
    equity = ctx.get("equity")
    # A proven equity estimate decides a required call; an unknown one falls back to the hand rules.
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
        ctx["aggressor"] = (
            aggressor  # our own prior aggression selects the existing 4-bet branch
        )
        ctx["opponents"] = opponents  # an upper bound on callers for squeeze sizing
        return preflop(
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
        and baseline[0] == "fold"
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
    if code in EXCLUDED_SMALL_PAIRS:
        return size == 5 and pos in ("SB", "CO", "BTN", "BB")
    keep = VS_BIG_RAISE | OPEN_RAISE
    if size == 5:
        keep |= ranges.OPEN_5MAX.get(pos, frozenset()) | ranges.ISO_5MAX.get(pos, set())
        keep |= ranges.CALL_IP_5MAX | ranges.BB_VS_RAISE
        if pos == "SB":
            keep |= ranges.LIMP_COMPLETE_SB
        if pos in ("CO", "BTN"):
            keep |= ranges.OVERLIMP_SUITED
    # Short-stack push/re-shove hands stay playable unless we know the stack is deep.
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
    if unbeatable(hole, board):
        return False  # river nobody can beat (e.g. Broadway board): postflop() calls for the split
    return classify(hole, board) == "weak" and outs(hole, board) == 0
