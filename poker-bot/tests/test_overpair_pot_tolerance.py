"""An overpair calls a bet up to the pot before it plus the 5% rounding tolerance (agreed 2026-12-18).

K♠K♣ on J♠6♣8♥ folded a pot-sized 27.3K bet into a 54.6K pot (hand 8c4127fdc30b:32): the lower bound of the
rounded pot left 27 250 before the bet, 50 chips under the call.
"""

import unittest

from pokerbot.poker import facing_bet, strategy

BOARD = ["Js", "6c", "8h"]
BEFORE = 27250


def decide(call, hole=("Ks", "Kc"), **changes):
    ctx = dict(
        owed_low=call,
        owed_high=call,
        shown_call=call,
        hero_stack_low=83750,
        hero_covers=True,
        villain=None,
        eff=None,
        eff_low=None,
    )
    ctx.update(changes)
    return strategy.decide(
        list(hole), BOARD, call, BEFORE + call, 500, "BTN", 5, False, 1, ctx
    )


class OverpairPotToleranceTest(unittest.TestCase):
    def test_real_kk_calls_a_pot_sized_bet_read_from_rounded_amounts(self):
        action, why, _ = decide(27300)
        self.assertEqual((action, why), ("call", "pair_top flop dry vs1"))

    def test_bet_above_the_tolerance_keeps_folding(self):
        action, why, _ = decide(28700)
        self.assertEqual((action, why), ("fold", "pair_top flop dry vs1 too big"))

    def test_top_pair_above_the_one_pair_cap_keeps_folding(self):
        action, why, _ = decide(27300, hole=("Jh", "Ac"))
        self.assertEqual((action, why), ("fold", "pair_top flop dry vs1 too big"))

    def test_nit_keeps_folding(self):
        self.assertEqual(decide(27300, villain="nit")[0], "fold")

    def test_cheap_raise_limit_uses_the_same_tolerance(self):
        terms = dict(pair_limit=20000, committed=False, overpair=True, before=BEFORE)
        self.assertTrue(facing_bet._pair_affordable(27300, terms))
        self.assertFalse(facing_bet._pair_affordable(28700, terms))
        self.assertFalse(
            facing_bet._pair_affordable(27300, dict(terms, overpair=False))
        )


if __name__ == "__main__":
    unittest.main()
