"""Bluff c-bet after a refused selective c-bet window (agreed 2026-11-15, narrowed by review).

In position on a dry unpaired Q+ flop the window checked 21 of 21 times on 13-15 Nov, while the pool
folded 78-94% to heads-up flop bets on such boards. The strategy's own bluff returns under bluff_limit
only after a full-history refusal for missing proofs, once per street, never with showdown value or
against an explicit all-in."""

import unittest

from pokerbot.poker import bluff_fallback, strategy

# 15.11 05:40 AsTd on the BTN, Qs-6d-8h, pot 5765, bb 500, villain behind at least 2836: the window
# refused (hand_ineligible, opponent_check_unproven, all_in_unknown, effective_bounds_unknown).
HOLE, BOARD = ["As", "Td"], ["Qs", "6d", "8h"]
RULE = strategy.postflop(
    HOLE, BOARD, 0, 5765, True, 1, dict(eff=None, eff_low=2836, bb=500, villain=None)
)
SPOT = dict(
    hole=HOLE,
    board=BOARD,
    refusal=[
        "hand_ineligible",
        "opponent_check_unproven",
        "all_in_unknown",
        "effective_bounds_unknown",
    ],
    table_only=False,
    opponents=1,
    attempted=False,
    checked=False,
    all_in=False,
    limit=strategy.bluff_limit(None, 2836, 500, 141000),
    bb=500,
    conflict_cap=strategy.unknown_depth_cap(500, 141000),
)


class TestBluffFallback(unittest.TestCase):
    def test_real_refused_window_restores_the_strategy_bluff(self):
        # Half the remembered 2836 (1418) is below the unknown-depth cap 6666, so since
        # 2026-11-18 that cap binds the executor; the strategy's own size stays 1418.
        self.assertEqual(RULE[0], "raise")
        self.assertIn(strategy.BLUFF_CBET, RULE[1])
        result = bluff_fallback.evaluate(RULE, **SPOT)
        self.assertEqual(
            (result["action"], result["amount"], result["max_amount"]),
            ("raise", 1418, 6666),
        )
        self.assertEqual(result["reasons"], ["money_unproven_bluff"])

    def test_refusals_keep_the_check(self):
        cases = {
            "not_bluff": dict(rule=("raise", "pair_top flop dry vs1 value", 2000)),
            "table_only_refusal": dict(table_only=True),
            # The window's own stack cap and unproven participation are not restorable.
            "refusal_not_restorable": dict(refusal=["amount_exceeds_cap"]),
            "cards_invalid": dict(hole=("As", "Td")),
            "street_outside": dict(board=["Qs", "6d", "8h", "3c"]),
            "not_heads_up": dict(opponents=2),
            "already_attempted": dict(attempted=True),
            "already_checked": dict(checked=True),
            "opponent_all_in": dict(all_in=True),
            # A pocket pair below the board keeps its showdown value.
            "showdown_value": dict(hole=["7s", "7h"]),
            "stack_limit_unknown": dict(limit=None),
            "below_minimum_bet": dict(limit=400),
        }
        for reason, change in cases.items():
            with self.subTest(reason=reason):
                rule = change.pop("rule", RULE)
                result = bluff_fallback.evaluate(rule, **dict(SPOT, **change))
                self.assertEqual(result["action"], "check")
                self.assertIn(reason, result["reasons"])
        participation = bluff_fallback.evaluate(
            RULE, **dict(SPOT, refusal=["participation_unknown"])
        )
        self.assertIn("refusal_not_restorable", participation["reasons"])

    def test_money_conflict_needs_the_whole_bet_inside_the_unknown_depth_cap(self):
        conflict = dict(SPOT, refusal=["money_conflict"], limit=50000)
        big = bluff_fallback.evaluate(("raise", RULE[1], 20000), **conflict)
        self.assertIn("conflict_over_cap", big["reasons"])
        small = bluff_fallback.evaluate(("raise", RULE[1], 4000), **conflict)
        self.assertEqual((small["action"], small["amount"]), ("raise", 4000))
        self.assertEqual(small["max_amount"], strategy.unknown_depth_cap(500, 141000))

    def test_a_paired_hole_card_is_showdown_value(self):
        result = bluff_fallback.evaluate(RULE, **dict(SPOT, hole=["8c", "9c"]))
        self.assertIn("showdown_value", result["reasons"])


if __name__ == "__main__":
    unittest.main()
