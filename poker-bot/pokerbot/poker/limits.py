"""Amount checks and depth limits shared by the strategy rules."""

import math

from pokerbot.poker import ranges


def valid_amount(value: object, positive: bool = False) -> bool:
    return (
        isinstance(value, int)
        and not isinstance(value, bool)
        and value >= (1 if positive else 0)
    )


UNKNOWN_DEPTH_SHARE = 3

UNKNOWN_DEPTH_HEADROOM = 0.95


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


def unknown_depth_cap(bb, own):
    """A third of min(40 BB, our stack) for a bet into an unknown depth, or None if either is unread."""
    limit = one_pair_depth_limit(bb, own)
    return None if limit is None else limit // UNKNOWN_DEPTH_SHARE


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


CALL_OVER_STACK_MAX_SHARE = 0.05


def call_over_our_stack(ctx, call):
    """The call is above the stack we read: one of the two is misread (13 Nov: 114K read as 4)."""
    stack = ctx.get("hero_stack_low")
    return valid_amount(stack) and call > stack * (1 + CALL_OVER_STACK_MAX_SHARE)


def call_takes_our_stack(ctx, call, bb):
    """The call leaves less than a big blind of our own undisputed chips: nobody can raise us again,
    so the caps on repeated raises do not fold them (review 2026-12-25: the last 4 BB into 60). A
    stack merely within the pot is not enough: at 30 BB it let 8d7d pay the whole ladder."""
    behind = ctx.get("hero_stack_low")
    return (
        valid_amount(behind, positive=True)
        and not ctx.get("hero_stack_conflict")
        and not call_over_our_stack(ctx, call)
        and behind - call < bb
    )


def short_stack_upper(ctx, hole, board, opponents, before, call):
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


def finite(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)
