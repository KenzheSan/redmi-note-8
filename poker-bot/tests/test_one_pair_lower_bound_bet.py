"""A remembered lower depth bound never shrinks a one-pair value bet (agreed 2026-11-18).

eff_low only says the opponent has at least that much. 13-18.11 a short bound cut 13 of 17
top-pair bets below 30% of the pot (17:13 1385 into 112500) and could check where the bet fell
under a big blind. The read eff still bounds the bet; a lower bound may only raise the
absolute limit min(40 BB, our stack) that an unknown depth gets."""

import unittest

from pokerbot.poker import strategy

HOLE, BOARD = ["Ad", "Kd"], ["Ks", "8h", "2d", "7c"]


def turn_bet(**ctx):
    base = dict(bb=500, hero_stack_low=60000, villain="station")
    base.update(ctx)
    return strategy.postflop(HOLE, BOARD, 0, 9000, True, 1, base)


class TestLowerBoundBet(unittest.TestCase):
    def test_a_short_lower_bound_keeps_the_unknown_depth_size(self):
        unknown = turn_bet()
        bounded = turn_bet(eff_low=1066)
        self.assertEqual(
            unknown, ("raise", "pair_top turn dry vs1 station value", 6750)
        )
        self.assertEqual(bounded, unknown)  # was 533, half of the bound

    def test_a_read_short_eff_keeps_its_own_rules(self):
        # A read eff of 4000 into 9000 is unchanged: the read depth, not the limit, decides.
        self.assertEqual(turn_bet(eff=4000, eff_low=4000)[0], "allin")

    def test_with_our_stack_unread_the_bound_alone_still_bounds(self):
        self.assertEqual(turn_bet(eff_low=11000, hero_stack_low=None)[2], 5500)


class TestRealHands(unittest.TestCase):
    def test_aks_17_13_final_cap(self):
        # 17.11 17:13 AsKh on Kd-2s-4c, three opponents, pot 112500, BB 1000, eff_low 4375:
        # the executor cut the bet to 1385. Our stack read (scene value) gives the 40 BB limit.
        self.assertIsNone(strategy.own_pair_bet_cap(None, 4375, 1000, 300000))
        self.assertEqual(strategy.own_pair_bet_cap(None, 4375, None, None), 2187)
        self.assertEqual(strategy.own_pair_bet_cap(9000, 4375, 1000, 300000), 4500)

    def test_aqs_15_11_19_17_keeps_its_bet_with_a_short_bound(self):
        # 15.11 19:17 AcQs on 6c-6h-As heads-up, pot 9485, BB 500: the depth replay remembers
        # eff_low 1066, which would cap the bet at 533 and check it under the BB.
        hole, board = ["Ac", "Qs"], ["6c", "6h", "As"]
        ctx = dict(bb=500, hero_stack_low=60000)
        unknown = strategy.postflop(hole, board, 0, 9485, True, 1, ctx)
        bounded = strategy.postflop(
            hole, board, 0, 9485, True, 1, dict(ctx, eff_low=1066)
        )
        self.assertEqual(unknown[0], "raise")
        self.assertEqual(bounded, unknown)
        self.assertIsNone(strategy.own_pair_bet_cap(None, 1066, 500, 60000))


if __name__ == "__main__":
    unittest.main()
