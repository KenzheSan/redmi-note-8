"""Preflop decisions: opens, calls and raises by the hand charts, all-in prices and the agreed preflop rules."""

from pokerbot.poker import (
    amounts,
    facing_bet,
    four_bet,
    hand_codes,
    limits,
    opponent_samples,
    ranges,
)

OPEN_RAISE = ranges.OPEN_CORE

EXCLUDED_SMALL_PAIRS = hand_codes.expand("66-22")

VS_BIG_RAISE = hand_codes.expand("QQ+, AKs, AKo")

SHOVE_VS_RERAISE = hand_codes.expand("AA, KK")

PREMIUM_CALL_ABOVE_BB = 15

AK = hand_codes.expand("AKs, AKo")

AK_SHOVE = " vs big raise AK shove"

AK_REG_FOLD = " AK vs deep reg allin"

AK_SHOVE_MAX_RAISE_BB = 40

AK_SHOVE_LIMITS_BB = {"station": 150, "maniac": 150, None: 100}

AK_REG_ALLIN_MAX_BB = 100

AMBIGUOUS_OPPONENT = "ambiguous_opponent"

UNKNOWN_REASONS = ("too_few_known_hands", "unclassified_statistics")

PREFLOP_CHEAP_CALL_PRICE = 0.08

CALL_LABEL_MAX_ERROR = 0.01

CHEAP_CALL_COVER_MULTIPLE = 2

FACING_ROUND_BB = 0.01

OPEN_SLIDER_ERROR = 0.05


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


OPEN_VARIATION_MAX = 0.2

OPEN_VARIATION_STEPS_PER_BB = 10

OPEN_VARIATION_ROOM = 4


OPEN_VARIATION_KEEP = (" 3bet", " 4bet")


def varied_open_to(
    raise_to, share, bb, shown, stack_low, depth, *, why="", street_call=None
):
    """Our raise into an unraised preflop pot grown by share * OPEN_VARIATION_MAX (agreed 2026-12-13).

    shown is the Call label (the whole bet to match) and street_call the journal's level when read:
    either above one big blind means a raised pot, and a 3-bet or 4-bet reason (a 3-bet over a
    limp, 66127a33e409:80) keeps its size too; the planned size stays. The growth is rounded down
    to a tenth of a big blind, so the size is never below the plan. The grown size fits OPEN_VARIATION_ROOM times in our read stack and the
    read depth: any preset or slider amount the panel picks near it stays under half of both, so
    neither the panel's Max nor the All-in and depth rules see it (27 of 614 opens 07-13.12 keep the
    plan). An unread stack or depth (2 of 617) or a share outside [0, 1) keeps the plan too
    (reviews 2026-12-13)."""
    if (
        not limits.valid_amount(raise_to, positive=True)
        or not limits.valid_amount(bb, positive=True)
        or not limits.valid_amount(shown)
        or shown > bb
        or (limits.valid_amount(street_call) and street_call > bb)
        or any(marker in why for marker in OPEN_VARIATION_KEEP)
        or not limits.valid_amount(stack_low, positive=True)
        or not limits.valid_amount(depth, positive=True)
        or not isinstance(share, float)
        or not 0.0 <= share < 1.0
    ):
        return raise_to
    step = max(1, bb // OPEN_VARIATION_STEPS_PER_BB)
    grown = raise_to + int(raise_to * OPEN_VARIATION_MAX * share) // step * step
    if OPEN_VARIATION_ROOM * grown > min(stack_low, depth):
        return raise_to
    return grown


def is_reraise(why):
    """Our raise with this reason was a 3-bet or a 4-bet (facing_bet.raised_pot_call)."""
    return "3bet" in why or "4bet" in why


def open_scale(facing, call, bb, open_to=None, varied=None, ctx=None):
    """How much bigger our loose-table open was than 3bb, to keep the 3-bet answer unchanged.

    The 3-bet call limits were set against a 3bb open. Our 3.5bb loose-table open scales them; since
    2026-11-18 the delivered open target open_to (HandState.open_to: 3.5bb or the 5bb loose-callers
    open) does too, with room for the slider's overshoot. An isolation is never an open_to, so its
    answer stays as before. After our own 3-bet (a 4-bet to answer) or when an all-in caps our call
    cost (facing - call is then not our bet), the limits stay as before (reviews 2026-11-16).
    varied = (planned, low, high) of a grown open (varied_open_to; low/high bound the amount the
    panel delivered): our bet within the slider error of those bounds reads as the planned open, so
    the answer stays the planned open's whether a preset or the slider sent it (2026-12-13). A
    call the ledger caps below the debt (ctx["pots"]) leaves facing - call above our bet, so it is
    never read as the planned open."""
    ours = _planned_bet(facing - call, None if _call_capped(ctx) else varied)
    base, loose = 3 * bb, 3 * bb + bb // 2
    top = loose + FACING_ROUND_BB * bb
    if limits.valid_amount(open_to, positive=True):
        top = max(top, open_to * (1 + OPEN_SLIDER_ERROR) + FACING_ROUND_BB * bb)
    if base < ours <= top:
        return ours / base
    return 1.0


def _call_capped(ctx):
    """The ledger proves our call costs less than the debt (our stack caps an all-in)."""
    money = (ctx or {}).get("pots") or {}
    cost, owed = money.get("call_cost"), money.get("street_call")
    return bool(
        money.get("known")
        and limits.valid_amount(cost)
        and limits.valid_amount(owed)
        and cost < owed
    )


def _planned_bet(ours, varied):
    """Our bet read as the planned open when it is the grown one the panel delivered."""
    if not isinstance(varied, tuple) or len(varied) != 3:
        return ours
    planned, low, high = varied
    if not (
        all(limits.valid_amount(v, positive=True) for v in varied)
        and low * (1 - OPEN_SLIDER_ERROR) <= ours <= high * (1 + OPEN_SLIDER_ERROR)
    ):
        return ours
    return planned


def preflop(hole, call, bb, pos=None, size=5, pot=0, ctx=None):
    """Returns (action, why, raise_to). raise_to is the total bet size in chips for 'raise'.

    ctx (optional): {"eff": effective stack in chips, "villain": "station" | "nit" | "maniac" | None,
    "pusher": the raiser shoves preflop often, "table_read": see table_raise_size}.
    The table-read open size and the fold rescue are 5-max rules; a 9-max table keeps the tight
    branch (agreed 2026-12-02).
    """
    ctx = ctx or {}
    limpers = max(0, round((pot - 1.5 * bb) / bb)) if pot else 0
    iso_to, note = ranges.iso_size(bb, limpers), ""
    if size == 5:
        iso_to, note = table_raise_size(iso_to, bb, pos, pot, limpers, ctx)
    action, why, amount = _preflop(hole, call, bb, pos, size, pot, ctx, limpers, iso_to)
    if action == "raise" and amount <= (called_level(call, bb, ctx) or 0):
        action, amount = "call", 0
    if action == "fold" and size == 5:
        reason = preflop_fold_rescue(
            hand_codes.hand_code(*hole), call, bb, pos, pot, ctx
        )
        if reason is None:
            reason = tilt_call(hand_codes.hand_code(*hole), call, bb, pot, ctx)
        if reason is not None:
            return "call", why + reason, 0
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
    out of paid pots and an unraised pot (an SB complete) keeps its chart (review 2026-11-21). A bet
    raised above the cap after our call is cheap at every step, so there it is not a
    reason (_over_called_cap, agreed 2026-12-25)."""
    if code in EXCLUDED_SMALL_PAIRS or not (
        limits.valid_amount(call, positive=True)
        and limits.valid_amount(pot, positive=True)
    ):
        return None
    money = ctx.get("pots") or {}
    ledger_owed = money.get("street_call") if money.get("known") else None
    facing = max(
        [call]
        + [
            value
            for value in (ctx.get("shown_call"), ctx.get("street_call"), ledger_owed)
            if limits.valid_amount(value, positive=True)
        ]
    )
    if facing <= bb and pos != "BB":
        return None
    price = call / (pot + call)
    if ctx.get("villain") in ("nit", "reg") and (
        ctx.get("villain_allin") or ctx.get("allin_badge_max")
    ):
        return None
    cheap = cheap_call_price(call, pot, ctx)
    ladder = _over_called_cap(code, call, pot, bb, ctx)
    if cheap is not None and cheap <= PREFLOP_CHEAP_CALL_PRICE and not ladder:
        return f" cheap price{cheap:.0%}"
    depth = known_depth(ctx)
    owed = ctx.get("owed_high")
    if (
        depth is not None
        and depth > ranges.SHORT_BB * bb
        and ctx.get("villain") != "nit"
        and not ctx.get("amount_conflict")
        and ctx.get("allin_badge_max") is True
        and limits.valid_amount(owed, positive=True)
        and call <= owed
        and owed <= (ranges.SHORT_ALLIN_CALL_MAX_BB + FACING_ROUND_BB) * bb
        and code in ranges.CALL_VS_SHORT_ALLIN
    ):
        return f" vs short allin price{price:.0%}"
    return None


TILT_CALL = " vs tilt"

TILT_CALL_MAX_PRICE = 0.47

TILT_CALL_MAX_BB = 50


def tilt_call(code, call, bb, pot, ctx):
    """The reason suffix of a call against the big raise of an opponent on tilt, or None (agreed
    2026-12-29).

    He alone must hold the top bet, with at most one more opponent still to answer it; nobody may be a
    nit, a regular or unconfirmed. The debt's upper bound must stay within TILT_CALL_MAX_BB and
    TILT_CALL_MAX_PRICE and below our stack: the call is never our all-in. A short stack keeps its
    push/fold and a bet raised after our call keeps its cap. A third player known to be all-in splits
    the pot the label prices, so he keeps the fold (review 2026-12-29)."""
    raiser = _top_bettor(ctx)
    if (
        code not in ranges.CALL_VS_TILT
        or not _tilt_money_proven(call, bb, pot, ctx)
        or facing_bet.raiser_refused(ctx, ctx.get("opponents"))
        or ctx["opponents"] > 2
        or ctx.get("live_behind") not in (0, 1)
        or raiser not in (ctx.get("tilting_seats") or ())
        or set((ctx.get("pots") or {}).get("all_in") or ()) - {"ME", raiser}
        or _over_called_cap(code, call, pot, bb, ctx)
    ):
        return None
    debt, depth = ctx["owed_high"], known_depth(ctx)
    price = debt / (pot + debt)
    if (
        debt > TILT_CALL_MAX_BB * bb
        or price > TILT_CALL_MAX_PRICE
        or (depth is not None and depth <= ranges.SHORT_BB * bb)
    ):
        return None
    return f"{TILT_CALL} price{price:.0%}"


def _tilt_money_proven(call, bb, pot, ctx):
    """The label lies inside the debt read from the bets, our stack exceeds it, no read conflicts."""
    low, high = ctx.get("owed_low"), ctx.get("owed_high")
    own = ctx.get("hero_stack_low")
    return (
        all(limits.valid_amount(v, positive=True) for v in (call, bb, pot, high, own))
        and limits.valid_amount(low)
        and low <= call <= high < own
        and not ctx.get("owed_from_label")
        and not any(
            ctx.get(name)
            for name in ("amount_conflict", "hero_stack_conflict", "pot_conflict")
        )
    )


def _top_bettor(ctx):
    """The only seat at the highest bet, or None when another one matched it."""
    owed = ctx.get("owed_by_seat")
    if not isinstance(owed, dict) or not owed:
        return None
    top = max(owed.values())
    seats = [seat for seat, debt in owed.items() if debt * SAME_BET_TOLERANCE >= top]
    return seats[0] if len(seats) == 1 else None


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
        and limits.valid_amount(cost, positive=True)
        and limits.valid_amount(eligible, positive=True)
    ):
        return cost / (eligible + cost)
    if ctx.get("hero_stack_conflict") or ctx.get("amount_conflict"):
        return None
    if "call_mismatch" in (money.get("reasons") or ()):
        low, high = ctx.get("owed_low"), ctx.get("owed_high")
        if ctx.get("owed_from_label") or not (
            limits.valid_amount(low)
            and limits.valid_amount(high)
            and low <= call <= high
        ):
            return None
    depth, shown = known_depth(ctx), ctx.get("shown_call")
    total = (
        shown if limits.valid_amount(shown, positive=True) and shown > call else call
    )
    in_front = total - call
    behind = depth - in_front if depth is not None else None
    payment = total * (1 + CALL_LABEL_MAX_ERROR)
    if limits.valid_amount(ctx.get("owed_high"), positive=True):
        payment = max(payment, ctx["owed_high"])
    covers = (ctx.get("hero_stack_low"), behind)
    if not any(
        limits.valid_amount(v, positive=True)
        and v >= CHEAP_CALL_COVER_MULTIPLE * payment
        for v in covers
    ):
        return None
    return call / (pot + call)


def called_level(call, bb, ctx):
    """The whole bet we face when it was raised after our own preflop call, else None.

    The bot sent a preflop Call and the label grew since (called_preflop), more than a blind of ours
    stands on the frame and we are not the raiser: a lost tap, an unconfirmed raise of ours or a
    restart is no proof of a call. The price of such a bet is only the increment, so two players
    raising in turn by 2 BB looked like a cheap raise each time (agreed 2026-12-25). An unread own bet is the Call label less the increment."""
    shown, ours = ctx.get("shown_call"), ctx.get("hero_bet_low")
    if (
        ctx.get("aggressor")
        or not ctx.get("called_preflop")
        or not limits.valid_amount(shown, positive=True)
        or not limits.valid_amount(call, positive=True)
        or not limits.valid_amount(bb, positive=True)
    ):
        return None
    if not limits.valid_amount(ours):
        ours = shown - max(call, ctx.get("street_call") or 0)
    return shown if ours > bb and shown > ours else None


def _all_in_lifts_cap(call, pot, ctx):
    """The biggest bet is an all-in, so its owner cannot raise again. With bets unread on the frame
    any all-in sign counts, for a cheap price only and never against a nit or a regular."""
    if any(ctx.get(k) for k in ("top_bet_allin", "villain_allin", "allin_badge_max")):
        return True
    if (
        not ctx.get("all_in_signal")
        or ctx.get("owed_high") is not None
        or ctx.get("villain") in ("nit", "reg")
        or not limits.valid_amount(pot, positive=True)
    ):
        return False
    price = cheap_call_price(call, pot, ctx)
    return price is not None and price <= PREFLOP_CHEAP_CALL_PRICE


def _over_called_cap(code, call, pot, bb, ctx):
    """A hand below QQ/AK folds a bet raised after its call above CALLED_RERAISE_MAX_BB in total;
    TT/JJ keep the cap of a direct raise. An all-in and a call for our last chips keep
    their own rules (review 2026-12-25), as does a short effective stack unless
    our own stack is misread."""
    level, eff = called_level(call, bb, ctx), ctx.get("eff")
    short = (
        limits.valid_amount(eff, positive=True)
        and eff <= ranges.SHORT_BB * bb
        and not limits.call_over_our_stack(ctx, call)
    )
    if (
        level is None
        or code in VS_BIG_RAISE
        or short
        or limits.call_takes_our_stack(ctx, call, bb)
        or _all_in_lifts_cap(call, pot, ctx)
    ):
        return False
    cap = (
        ranges.BIG_RAISE_PAIR_MAX_BB
        if code in ranges.BIG_RAISE_CALL_PAIRS
        else ranges.CALLED_RERAISE_MAX_BB
    )
    return level > (cap + FACING_ROUND_BB) * bb


def _preflop(hole, call, bb, pos, size, pot, ctx, limpers, iso_to):
    """The preflop rules with the open/isolation size already chosen."""
    code = hand_codes.hand_code(*hole)
    tag = f"{code} {pos or '?'}"
    eff = ctx.get("eff")
    facing = ctx.get("street_call", call)
    if ctx.get("aggressor") or ctx.get("limped_preflop"):
        if limits.valid_amount(ctx.get("shown_call"), positive=True):
            facing = max(facing, ctx["shown_call"])
    if ctx.get("limped_preflop") and call > 0:
        facing = max(facing, bb + call)
    level = called_level(call, bb, ctx)
    over_cap = _over_called_cap(code, call, pot, bb, ctx)
    if level is not None and code in VS_BIG_RAISE:
        facing = max(facing, level - {"BB": bb, "SB": bb // 2}.get(pos, 0))
    if code in EXCLUDED_SMALL_PAIRS:
        reason = limp_call_reason(code, call, facing, bb, pos, size, limpers, ctx)
        if reason is None:
            reason = bb_set_mine_reason(code, call, facing, bb, pos, size, pot, ctx)
        if reason is not None and not over_cap:
            return "call", tag + reason, 0
        return ("check" if call == 0 else "fold"), tag + " excluded small pair", 0
    behind = ctx.get("live_behind", 1)
    if (
        ctx.get("villain_allin")
        and ctx.get("hero_covers")
        and ctx.get("villain") not in ("nit", "reg")
        and not (code in VS_BIG_RAISE and behind > 0)
        and limits.valid_amount(call, positive=True)
        and limits.valid_amount(pot, positive=True)
    ):
        price = call / (pot + call)
        chart = allin_call_chart(price, behind, call, bb, ctx)
        if code in chart:
            return "call", f"{tag} vs allin price{price:.0%}", 0
        if allin_behind_call(code, price, behind, call, bb, size, ctx):
            return "call", f"{tag}{ALLIN_BEHIND_CALL} price{price:.0%}", 0
    unraised = facing == 0 or (facing <= bb and pos != "BB")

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

    if over_cap:
        return "fold", tag + RERAISED_AFTER_CALL, 0
    if size == 5 and pos in ("MP", "CO", "BTN", "SB", "BB"):
        return _preflop_5max(
            code, tag, facing, bb, pos, limpers, iso_to, ctx, pot, call=call
        )
    if facing == 0:
        return ("raise", tag, iso_to) if code in OPEN_RAISE else ("check", tag, 0)
    if unraised:
        if code in OPEN_RAISE:
            return "raise", tag, iso_to
        return "fold", tag, 0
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
    short = limits.valid_amount(eff, positive=True) and eff <= ranges.SHORT_BB * bb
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


ALLIN_BEHIND_CALL = " vs allin behind"


def allin_behind_call(code, price, behind, call, bb, size, ctx):
    """True when a 5-seat proven all-in is called with players behind (agreed 2026-12-04).

    Only the shover is in the pot (opponents - live_behind == 1) and 1-3 players are still to act:
    99-JJ/AQs call up to 50%, 88/AQo/AJs up to ALLIN_BEHIND_CHEAP_PRICE. The pool's shows and
    overcalls behind a shove make these calls profitable. The frame must prove it (review
    2026-12-04): no seat behind already paid the shove (behind_unpaid), the Call label lies inside
    the debt by the frame's bets and not derived from the label itself, every seat kind is known
    with no nit or regular, no money conflict and a known depth above push/fold. The price is the
    worse of the label's and the highest debt over the least pot the Pot label and the frame's bets
    allow (pot_floor), and our stack must exceed that highest debt (hero_stack_low)."""
    opponents = ctx.get("opponents")
    kinds = ctx.get("raise_allin_kinds")
    owed_low, owed_high = ctx.get("owed_low"), ctx.get("owed_high")
    floor, stack = ctx.get("pot_floor"), ctx.get("hero_stack_low")
    depth = known_depth(ctx)
    if (
        size != 5
        or behind < 1
        or not isinstance(opponents, int)
        or opponents - behind != 1
        or ctx.get("behind_unpaid") is not True
        or ctx.get("amount_conflict")
        or ctx.get("owed_from_label")
        or not limits.valid_amount(owed_low)
        or not limits.valid_amount(owed_high)
        or not owed_low <= call <= owed_high
        or not limits.valid_amount(floor, positive=True)
        or not limits.valid_amount(stack, positive=True)
        or stack <= owed_high
        or not isinstance(kinds, dict)
        or any(kind in ("nit", "reg") for kind in kinds.values())
        or depth is None
        or depth <= ranges.SHORT_BB * bb
    ):
        return False
    price = max(price, owed_high / (floor + owed_high))
    if price > ALLIN_PRICE_STEPS[-1]:
        return False
    if code in ranges.CALL_VS_ALLIN_BEHIND:
        return True
    return (
        price <= ranges.ALLIN_BEHIND_CHEAP_PRICE
        and code in ranges.CALL_VS_ALLIN_BEHIND_CHEAP
    )


BB_WIDE_SUITED = " bb wide suited"

BB_WIDE_OFFSUIT_HU = " bb wide offsuit hu"

BB_WIDE_HU_RAISE = " bb vs raise hu"

BB_SET_MINE = " bb set mine"

BB_PAIR_CHECK = " pair check over limpers"

BIG_THREE_BET = " 3bet big"

LIMP_EDGE = " overlimp edge"

LIMP_COMPLETE = " limp complete"


def limp_call_reason(code, call, facing, bb, pos, size, limpers, ctx):
    """A lower bound permits only the new cheap call, never a short-stack All-in."""
    if (
        size != 5
        or pos not in ("SB", "CO", "BTN")
        or limpers < 1
        or not limits.valid_amount(call, positive=True)
        or not limits.valid_amount(bb, positive=True)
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
    if not limits.valid_amount(depth, positive=True) or depth <= ranges.SHORT_BB * bb:
        return None
    small_pair = code in EXCLUDED_SMALL_PAIRS
    edge = code in ranges.OVERLIMP_EDGE.get(pos, ())
    suited = pos in ("CO", "BTN") and (code in ranges.OVERLIMP_SUITED or edge)
    if (small_pair or suited) and depth < ranges.LIMP_SET_MINE_DEPTH_MULTIPLE * call:
        return None
    if pos == "SB" and code in ranges.LIMP_COMPLETE_SB:
        return LIMP_COMPLETE
    if pos in ("CO", "BTN") and small_pair:
        return " overlimp small pair"
    if edge:
        return LIMP_EDGE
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
    owed = (
        max(call, facing)
        if limits.valid_amount(call) and limits.valid_amount(facing)
        else 0
    )
    if (
        size != 5
        or pos != "BB"
        or code not in EXCLUDED_SMALL_PAIRS
        or not limits.valid_amount(bb, positive=True)
        or not limits.valid_amount(owed, positive=True)
        or not limits.valid_amount(pot, positive=True)
        or owed + bb > (ranges.BB_SET_MINE_MAX_RAISE_BB + FACING_ROUND_BB) * bb
        or bb_wide_blocked(bb, ctx)
        or known_depth(ctx) < ranges.BB_SET_MINE_DEPTH_MULTIPLE * owed
    ):
        return None
    return BB_SET_MINE


def bb_wide_defend_reason(code, facing, raise_size, pot, bb, ctx):
    """Why the BB calls one raise with a hand outside its old charts (agreed 2026-12-02), or None.

    K5s-K8s and Q8s (since 2026-12-11 the only suited hands) join BB_DEFEND wherever it applies (a
    small raise or a multiway price). Dominated offsuit hands call only heads-up: the pot itself
    shows no caller (not clamped by the seat count, which misses an unread card strip) and one
    opponent is in the hand. Heads-up against a 2.5-4bb raise BB_VS_RAISE_HU joins the narrow chart. An unread pot
    never widens; the shared guards are bb_wide_blocked."""
    if (
        not limits.valid_amount(pot, positive=True)
        or not limits.valid_amount(facing, positive=True)
        or not limits.valid_amount(raise_size, positive=True)
        or bb_wide_blocked(bb, ctx)
    ):
        return None
    price = facing / (pot + facing)
    small = (
        raise_size <= ranges.BB_DEFEND_MAX_RAISE_BB * bb
        or price <= ranges.BB_DEFEND_MAX_PRICE
    )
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


def bb_pair_check(code, pot, bb):
    """77-99 in the free big blind check unless the read pot shows a single entrant (2026-12-11).

    Two entrants make it three big blinds (a limper and the SB), one at most two and a half."""
    one_entrant = (
        limits.valid_amount(pot, positive=True)
        and pot < ranges.BB_CHECK_PAIRS_MIN_POT_BB * bb
    )
    return code in ranges.BB_CHECK_PAIRS and not one_entrant


def bigger_three_bet_limit(ctx):
    """The hard ceiling on an increased 3-bet, also used by the raise executor."""
    stacks = (known_depth(ctx), ctx.get("hero_stack_low"))
    return min(
        (stack // 2 for stack in stacks if limits.valid_amount(stack, positive=True)),
        default=None,
    )


def bigger_three_bet(three_bet, raise_size, ctx):
    """One raise size more for the premium in-position 3-bet (2026-12-11): the pool hardly folds.

    At most half the known stack, never below the old size; a regular at the table keeps it."""
    if ctx.get("regular_seated") or ctx.get("villain") == "reg":
        return three_bet
    bigger = three_bet + raise_size
    cap = bigger_three_bet_limit(ctx)
    if cap is not None:
        bigger = min(bigger, cap)
    return max(three_bet, bigger)


def _proven_reraise(evidence, owed, ctx):
    """The journal proves exactly one re-raise of someone else's raise at the price we owe."""
    return bool(
        evidence
        and evidence["level"] == 2
        and not evidence["hero_raised"]
        and not evidence["closed"]
        and ctx.get("four_bet_current", True)
        and not four_bet.PREFLOP_CONFLICTS
        & set((ctx.get("pots") or {}).get("reasons", ()))
        and evidence["last"]["bounds"][0]
        <= owed + evidence["hero_bet"]
        <= evidence["last"]["bounds"][1]
    )


def _preflop_5max(
    code, tag, facing, bb, pos, limpers, iso_to, ctx, pot=0, *, call=None
):
    """The agreed 5-max chart (2026-10-26); short stacks are handled before this."""
    if facing == 0:
        if pos == "BB" and bb_pair_check(code, pot, bb):
            return "check", tag + BB_PAIR_CHECK, 0
        chart = ranges.ISO_5MAX["BB"]
        if pos in ("MP", "CO", "BTN"):
            chart = chart & ranges.OPEN_CORE
        return ("raise", tag, iso_to) if code in chart else ("check", tag, 0)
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
    callers = 0
    if pot and not aggressor:
        callers = int((pot - raise_size - posted) / raise_size + 0.05)
        callers = max(0, min(callers, ctx.get("opponents", 1) - 1))
    three_bet = base + callers * raise_size
    eff = ctx.get("eff")
    if eff and three_bet > eff / 2:
        three_bet = max(base, int(eff // 2))
    if code in VS_BIG_RAISE:
        if aggressor and code in SHOVE_VS_RERAISE:
            shove = _reraise_shove(tag, ctx)
            if shove is not None:
                return shove
        evidence = None
        if not aggressor:
            evidence = four_bet.preflop_context(ctx.get("history_events", ()), bb)
            owed = facing
            if called_level(call, bb, ctx) is not None:
                owed = ctx.get("street_call", call)
            if owed <= PREMIUM_CALL_ABOVE_BB * bb and _proven_reraise(
                evidence, owed, ctx
            ):
                target = evidence["last"]["to"] * (22 if in_position else 25) // 10
                return _four_bet_size(tag, target, ctx)
        if facing > PREMIUM_CALL_ABOVE_BB * bb:
            return _premium_vs_big_raise(code, tag, call, facing, bb, ctx)
        if aggressor:
            return _four_bet_size(tag, 3 * (facing + bb), ctx)
        raise_bounds = ctx.get("single_raise_bounds", (raise_size, raise_size))
        if (
            in_position
            and ctx.get("single_raise") is True
            and (evidence is None or evidence["level"] <= 1)
            and ctx.get("allow_bigger_three_bet", True)
            and raise_bounds is not None
            and raise_bounds[1] <= ranges.BIG_THREE_BET_MAX_RAISE_BB * bb
        ):
            bigger = bigger_three_bet(three_bet, raise_size, ctx)
            if bigger > three_bet:
                return "raise", tag + BIG_THREE_BET, bigger
        return "raise", tag + " 3bet", three_bet
    if ctx.get("villain") == "nit" or (aggressor and _nit_reraised(ctx)):
        return "fold", tag + " vs nit", 0
    limps = sb_late_three_bet_limpers(code, pos, call, bb, aggressor, ctx)
    if limps is not None:
        size = base + limps * raise_size
        depth = known_depth(ctx)
        own = ctx.get("hero_stack_low")
        if (
            depth is not None
            and size <= depth / 2
            and (not limits.valid_amount(own, positive=True) or size <= own / 2)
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
            open_scale(
                facing,
                call,
                bb,
                ctx.get("hero_open_to"),
                ctx.get("hero_open_varied"),
                ctx,
            )
            if aggressor
            else 1.0
        )
        if (
            aggressor
            and in_position
            and code in ranges.VS_3BET_CALL
            and facing <= ranges.VS_3BET_CALL_MAX_BB * bb * scale
        ):
            return "call", tag + " vs 3bet", 0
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
    villain = ctx.get("villain")
    value_3bets = {
        "station": ranges.THREE_BET_VS_STATION,
        "maniac": ranges.THREE_BET_VS_MANIAC,
    }.get(villain, ranges.THREE_BET_VS_UNKNOWN)
    if (
        not aggressor
        and villain in ("station", "maniac", None)
        and (
            code in value_3bets
            or (villain == "maniac" and code in ranges.THREE_BET_VS_MANIAC_PAIRS)
        )
    ):
        return "raise", f"{tag} 3bet vs {villain or 'unknown'}", three_bet
    if not aggressor and villain == "station" and code in ranges.CALL_VS_STATION:
        return "call", tag + STATION_CALL, 0
    if pos == "BB":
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

STATION_CALL = " station call"


def sb_late_three_bet_limpers(code, pos, call, bb, aggressor, ctx):
    """The limpers still to act when the SB 3-bets AQo against a late open, or None.

    Agreed with the user 2026-11-29 (backlog item 12): regulars play the SB 3-bet-or-fold and
    3-bet AQo for value against a CO/BTN open; over limpers the isolation is as wide. The opener
    must be proven by the journal (ctx opener_position, decision_context.opener_position) in the
    mapping that also puts us in the SB (journal_position). The frame, every bet read, shows one
    raise level (single_raise) with exactly one bet on it, every other bet holds the big blind by
    its interval (the BB and the limps, bets_at_blind) and none lies between: a caller of the raise
    keeps the fold. The frame's top bet stays within SB_LATE_3BET_MAX_RAISE_BB and the Call label
    within the debt the bets prove (review 2026-11-29). A maniac keeps its own 26.10 3-bet
    branch and a station is called (STATION_CALL, agreed 2026-12-05)."""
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
        or not limits.valid_amount(bb, positive=True)
        or not limits.valid_amount(at_blind, positive=True)
        or not all(limits.valid_amount(v) for v in (top, low, high, call))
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
        or not limits.valid_amount(pot, positive=True)
        or ctx.get("single_raise") is not True
        or ctx.get("amount_conflict")
    ):
        return False
    total, shown = ctx.get("top_bet_high"), ctx.get("shown_call")
    if not limits.valid_amount(total, positive=True) or raise_size > total:
        return False
    if limits.valid_amount(shown, positive=True) and shown > total:
        return False
    if total > (ranges.BIG_RAISE_PAIR_MAX_BB + FACING_ROUND_BB) * bb:
        return False
    limit = (ranges.BIG_RAISE_OTHERS_MAX_BB + FACING_ROUND_BB) * bb
    others = ctx.get("other_bets_low")
    if (
        pot - total - posted > limit
        or not limits.valid_amount(others)
        or others > limit
    ):
        return False
    depth = known_depth(ctx)
    return not (depth is not None and total > depth / 3)


def known_depth(ctx):
    """The read effective stack, else (only when unread) the remembered lower bound.

    A read eff, even an invalid one, is never replaced by eff_low (as _four_bet_size did)."""
    depth = ctx.get("eff") if ctx.get("eff") is not None else ctx.get("eff_low")
    return depth if limits.valid_amount(depth, positive=True) else None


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
        if not limits.valid_amount(stack, positive=True) or record.get(
            "stack_conflict"
        ):
            continue
        stack_bounds = amounts.bounds(stack, record.get("stack_step", 1))
        bet_then = amounts.bounds(record.get("bet"), record.get("bet_step", 1))
        if stack_bounds is None or bet_then is None:
            continue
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
        return None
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


def _nit_reraised(ctx):
    """A nit may have re-raised us when equal bets hide the raiser from ctx["villain"] (review
    2026-12-26). A raiser seen alone on top keeps the villain rules, whatever his kind here.

    The raiser is the frame's closing_raiser or the journal's matched_raiser; when neither names him,
    any nit in the hand may be the one."""
    if ctx.get("villain_reason") != AMBIGUOUS_OPPONENT:
        return False
    kinds = ctx.get("preflop_kinds") or {}
    seat, matched = ctx.get("closing_raiser"), ctx.get("matched_raiser")
    if kinds.get(seat) == "nit" or (matched and matched["kind"] == "nit"):
        return True
    return not (seat or matched) and "nit" in kinds.values()


def _round_closed(ctx, bb):
    """Our call ends the round of one re-raise: everyone paid closing_raiser, who keeps proven chips
    behind (an all-in may show no badge) and nobody may hide a raise of his own (a 4-bet)."""
    raiser = ctx.get("closing_raiser")
    snapshots = [
        e for e in ctx.get("history_events", ()) if e.get("type") == "snapshot"
    ]
    if raiser is None or not snapshots:
        return False
    record = snapshots[-1].get("seats", {}).get(raiser) or {}
    return (
        record.get("stack") != 0
        and _chips_behind(snapshots, raiser) is not None
        and not four_bet.several_raisers(snapshots, bb)
    )


def _cheap_reraise(code, call, pot, bb, ctx):
    """(reason or None, the first refusing gate or None) of cheap_reraise_call."""
    if ctx.get("villain_allin"):
        return None, "villain_allin"
    if not limits.valid_amount(call, positive=True) or not limits.valid_amount(
        pot, positive=True
    ):
        return None, "amounts"
    reraise = reraise_of_our_open(ctx, call, bb)
    if reraise is None:
        return None, "no_proven_reraise"
    depth = known_depth(ctx)
    if depth is None:
        return None, "depth_unknown"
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
    tiers = (None, strong, ranges.VS_CHEAP_RERAISE_PAIRS)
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


UNPROVEN_RERAISE_MAX_PRICE = 0.21

UNPROVEN_RERAISE_MAX_BB = 10

UNPROVEN_RERAISE_MAX_MULTIPLE = 3.5

RERAISE_BEHIND_MAX_PRICE = 0.20

RERAISE_BEHIND_CALL = " vs small reraise behind"

UNREAD_ALLIN_MAX_PRICE = 0.30

UNREAD_ALLIN_CALL = " vs unread allin"

SAME_BET_TOLERANCE = 1.01


def _strong_reraise_allowed(code, call, ctx):
    """A strong hand may call past an unread all-in or a player behind (agreed 2026-12-29): everyone in
    the hand is known and none is a nit or a regular, and our stack covers the call."""
    own = ctx.get("hero_stack_low")
    return (
        code in ranges.VS_CHEAP_RERAISE_STRONG
        and not facing_bet.raiser_refused(ctx, ctx.get("opponents"))
        and limits.valid_amount(own, positive=True)
        and own > call
    )


def unproven_cheap_reraise_call(call, pot, bb, ctx, code=None):
    """' vs cheap unproven reraise price..' for any hand we raised, else None: price up to
    UNPROVEN_RERAISE_MAX_PRICE, the call at most UNPROVEN_RERAISE_MAX_BB big blinds, not against an
    all-in (villain_allin or the engine's all_in_signal), a read live_behind of 0 or a proven
    _round_closed (everyone counted behind already paid, 2026-12-26), and only when
    four_bet.preflop_context proves nothing. Review 2026-11-18: the shown total is at most
    UNPROVEN_RERAISE_MAX_MULTIPLE times our own bet on this frame (one re-raise, not a 4-bet), the
    journal shows our single raise with no raise before it and no later input of ours
    (_unproven_reraise_pot; with another caller in the pot only VS_CHEAP_RERAISE_STRONG hands,
    agreed 2026-11-18), a money conflict or a stale frame refuses as in the proven branch, and a
    read depth must still keep VS_CHEAP_RERAISE_DEPTH_CALLS such calls behind, except the strong
    hands (2026-11-22); a nit was folded before. Since 2026-12-29 _strong_reraise_allowed hands also
    call a lone opponent's all-in with an unread bet up to UNREAD_ALLIN_MAX_PRICE, and up to
    RERAISE_BEHIND_MAX_PRICE with a player still behind. A possible second raiser on the snapshots,
    also one who folded an unread bet since, refuses every branch (four_bet.several_raisers)."""
    return _unproven_cheap_reraise(call, pot, bb, ctx, code)[0]


def _unread_allin_badge(ctx):
    """The lone opponent shows the all-in badge on the last snapshot and his bet is unread."""
    kinds = ctx.get("raise_allin_kinds")
    snapshots = [
        e for e in ctx.get("history_events", ()) if e.get("type") == "snapshot"
    ]
    if not isinstance(kinds, dict) or len(kinds) != 1 or not snapshots:
        return False
    record = snapshots[-1].get("seats", {}).get(next(iter(kinds))) or {}
    return record.get("badge") == "allin" and not limits.valid_amount(record.get("bet"))


def _snapshots_with_our_raise(events):
    """The snapshots; after our raise a frame with our bet unread takes it from the next frame that
    reads it, else a caller of the raise looks like its author (backlog 94, 2026-12-30). A frame before
    our raise stays as read: a bet seen there is an opponent's own raise."""
    snapshots, waiting, raised = [], [], False
    for event in events:
        if event.get("type") != "snapshot":
            raised = raised or _our_raise(event)
            continue
        ours = (event.get("seats") or {}).get("ME") or {}
        snapshots.append(event)
        if limits.valid_amount(ours.get("bet")):
            for index in waiting:
                snapshots[index] = _with_our_bet(snapshots[index], ours)
            waiting = []
        elif raised:
            waiting.append(len(snapshots) - 1)
    return snapshots


def _our_raise(event):
    """Our raise as a sent input or as a journal action."""
    sent = event.get("type") == "input_sent"
    acted = event.get("type") == "action" and event.get("seat") == "ME"
    return (sent or acted) and event.get("action") in ("raise", "allin")


def _with_our_bet(snapshot, read):
    """The snapshot with our bet and its rounding step from another frame."""
    seats = snapshot.get("seats") or {}
    ours = dict(
        seats.get("ME") or {}, bet=read["bet"], bet_step=read.get("bet_step", 1)
    )
    return dict(snapshot, seats=dict(seats, ME=ours))


def _unproven_cheap_reraise(call, pot, bb, ctx, code):
    """(reason or None, the first refusing gate or None) of unproven_cheap_reraise_call."""
    events = ctx.get("history_events", ())
    shown = ctx.get("shown_call")
    hero_bet = shown - call if limits.valid_amount(shown, positive=True) else None
    pot_kind = (
        _unproven_reraise_pot(events, bb, hero_bet)
        if limits.valid_amount(hero_bet, positive=True)
        and limits.valid_amount(bb, positive=True)
        else None
    )
    if pot_kind == "heads-up" and _opponents_matching(events, hero_bet) != 1:
        pot_kind = "multiway"
    widened = _strong_reraise_allowed(code, call, ctx)
    unread_allin = (
        widened
        and bool(ctx.get("all_in_signal"))
        and ctx.get("opponents") == 1
        and ctx.get("live_behind") == 0
        and _unread_allin_badge(ctx)
    )
    closed = ctx.get("live_behind") == 0 or _round_closed(ctx, bb)
    behind = widened and not closed and ctx.get("live_behind") is not None
    gates = (
        ("villain_allin", lambda: ctx.get("villain_allin")),
        ("all_in_signal", lambda: ctx.get("all_in_signal") and not unread_allin),
        (
            "amounts",
            lambda: (
                not (
                    limits.valid_amount(call, positive=True)
                    and limits.valid_amount(pot, positive=True)
                    and limits.valid_amount(bb, positive=True)
                )
            ),
        ),
        ("call_above_cap", lambda: call > UNPROVEN_RERAISE_MAX_BB * bb),
        ("hero_bet_unread", lambda: hero_bet is None or hero_bet <= bb),
        (
            "not_single_reraise",
            lambda: shown > UNPROVEN_RERAISE_MAX_MULTIPLE * hero_bet,
        ),
        ("journal_proves", lambda: _journal_decides(ctx, call, bb, code)),
        ("live_behind", lambda: not closed and not behind),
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
            "several_raisers",
            lambda: four_bet.several_raisers(_snapshots_with_our_raise(events), bb),
        ),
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
                and not limits.valid_amount(ctx.get("eff"), positive=True)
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
    highest, reason = UNPROVEN_RERAISE_MAX_PRICE, " vs cheap unproven reraise"
    if unread_allin:
        highest, reason = UNREAD_ALLIN_MAX_PRICE, UNREAD_ALLIN_CALL
    elif behind:
        highest, reason = RERAISE_BEHIND_MAX_PRICE, RERAISE_BEHIND_CALL
    if price > highest:
        return None, "price"
    return f"{reason} price{price:.0%}", None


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
    record = seats.get(raiser, {})
    read = (
        amounts.bounds(record.get("stack"), record.get("stack_step", 1))
        if limits.valid_amount(record.get("stack")) and not record.get("stack_conflict")
        else None
    )
    behind = read[0] if read is not None else _chips_behind(snapshots, raiser)
    return (
        behind is not None
        and code not in ranges.VS_CHEAP_RERAISE_STRONG
        and behind < ranges.VS_CHEAP_RERAISE_DEPTH_CALLS * call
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
        if not limits.valid_amount(bet) or bet >= hero_bet * 0.99:
            count += 1
    return count


def _unproven_reraise_pot(events, bb, hero_bet):
    """'heads-up' or 'multiway' when the preflop journal shows our raise (its sent input and/or its
    action, once each), before it nobody raising or reaching more than the big blind (a call above
    it proves an earlier raise too), no later input or call of ours (the next raise would be at
    least a 4-bet; a contribution of ours above the blind before it, above our raise after it, or
    our current bet above our raise is such a call) and after it at most one raising seat (a recorded second raise is a 4-bet);
    else None. A contribution above the highest known total counts as that seat's raise;
    a rounded label within SAME_BET_TOLERANCE of our bet matches it (2026-12-29: 3 000 against 2 995).
    Multiway: another opponent called after our raise, by a call or by a contribution reaching our
    bet but not above the known total (or unread). Raises the journal missed are bounded by the shown size; our
    blind and partial contributions, folds and gaps are allowed (review 2026-11-18)."""
    ours, inputs, actions, raisers, callers = False, 0, 0, set(), set()
    level, our_to = hero_bet * SAME_BET_TOLERANCE, None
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
                limit = our_to if ours else bb
                if (
                    limits.valid_amount(to)
                    and limits.valid_amount(limit)
                    and to > limit * SAME_BET_TOLERANCE
                ):
                    return None
                continue
            if action not in ("raise", "bet", "allin"):
                return None
            actions += 1
            our_to = to if limits.valid_amount(to, positive=True) else our_to
        else:
            raised = action in ("raise", "bet", "allin")
            if not ours:
                if raised or not limits.valid_amount(to) or to > bb:
                    return None
            elif raised or (limits.valid_amount(to) and to > level):
                raisers.add(seat)
                if len(raisers) > 1:
                    return None
                if limits.valid_amount(to):
                    level = max(level, to)
            elif action == "call" or not limits.valid_amount(to) or to >= hero_bet:
                callers.add(seat)
            continue
        if inputs > 1 or actions > 1:
            return None
        ours = True
    if not ours or (
        limits.valid_amount(our_to, positive=True)
        and hero_bet > our_to * SAME_BET_TOLERANCE
    ):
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
        or opponents != behind + 1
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
    if not snapshots or not limits.valid_amount(bb, positive=True):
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


def _shove_depth(ctx):
    """The depth for a premium preflop All-in on the 4-bet branch's proof, else None.

    The read eff, else the remembered eff_low (the agreed premium 4-bet exception). An unread depth, a
    stale frame, a money conflict or a villain already all-in (his shove is only called) gives None."""
    if (
        ctx.get("villain_allin")
        or not ctx.get("four_bet_current", True)
        or four_bet.PREFLOP_CONFLICTS & set((ctx.get("pots") or {}).get("reasons", ()))
    ):
        return None
    return known_depth(ctx)


def _reraise_shove(tag, ctx):
    """AA/KK re-raised after our raise: All-in at the known depth, else the old 4-bet/call."""
    depth = _shove_depth(ctx)
    return None if depth is None else ("allin", tag + " vs reraise shove", depth)


def _ak_shove_limit(ctx, four_bet_faced):
    """The deepest stack in big blinds AK shoves here, or None: the strictest player in the hand decides.

    A regular, a nit or an unconfirmed player anywhere in the hand, a raiser who almost never raises and
    an unknown raiser's 4-bet over our 3-bet are only called. A caller who matched the raise leaves no
    single leader: the raiser is then the journal's (ctx["matched_raiser"])."""
    raiser, opponents = ctx.get("villain"), ctx.get("opponents")
    passive = ctx.get("villain_passive_preflop")
    identified = raiser is not None or ctx.get("villain_reason") in UNKNOWN_REASONS
    matched = ctx.get("matched_raiser")
    if not identified and matched:
        raiser, passive, identified = matched["kind"], matched["passive"], True
    if not identified or passive or (raiser is None and four_bet_faced):
        return None
    others = ctx.get("preflop_kinds") or {}
    if opponents != 1 and len(others) != opponents:
        return None
    kinds = [raiser, *others.values()]
    limits_bb = [AK_SHOVE_LIMITS_BB.get(kind) for kind in kinds]
    return None if None in limits_bb else min(limits_bb)


def _ak_shove(tag, facing, bb, ctx):
    """AK over one player's raise of 15-40bb with chips behind (agreed 2026-12-22), or None.

    Called AK folded most flops and lost the call; the pool folds to 1 of 77 clear re-raises, so this
    is for value. The proven ceiling, not eff_low alone, keeps a deeper stack out."""
    depth = _shove_depth(ctx)
    if depth is None or ctx.get("all_in_signal"):
        return None
    proof = four_bet.lone_raise(
        ctx.get("history_events", ()),
        bb,
        ctx.get("opponents"),
        bool(ctx.get("aggressor")),
    )
    limit = proof and _ak_shove_limit(ctx, proof["four_bet"])
    if limit is None:
        return None
    raise_to = max(facing, ctx.get("shown_call") or 0, proof["raise_to"])
    if (
        raise_to > AK_SHOVE_MAX_RAISE_BB * bb
        or not raise_to < depth <= proof["ceiling"] <= limit * bb
    ):
        return None
    return "allin", tag + AK_SHOVE, depth


def _tight_allin(ctx):
    """A regular's or a nit's all-in: seen on the frame, or the only opponent under any all-in sign."""
    return ctx.get("tight_allin") or (
        ctx.get("villain") in ("nit", "reg")
        and (
            ctx.get("villain_allin")
            or (ctx.get("opponents") == 1 and ctx.get("all_in_signal"))
        )
    )


def _premium_vs_big_raise(code, tag, call, facing, bb, ctx):
    """QQ+/AK against a raise above PREMIUM_CALL_ABOVE_BB: a call except the two 5-max AK rules."""
    if code in AK:
        if (
            _tight_allin(ctx)
            and limits.valid_amount(call, positive=True)
            and call > AK_REG_ALLIN_MAX_BB * bb
        ):
            return "fold", tag + AK_REG_FOLD, 0
        shove = _ak_shove(tag, facing, bb, ctx)
        if shove is not None:
            return shove
    return "call", tag + " vs big raise", 0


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


RERAISED_AFTER_CALL = " reraised after our call"

LOOSE_TABLE = " loose table"

LOOSE_CALLERS = " loose callers"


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
