"""River bluff with no pair after our called postflop bet, heads-up (agreed with the user 2026-11-16).

Pool answers to heads-up river bets 7-16 Nov (fold by badge, call by showdown): 41-60% pot folded 56%
(197 bets), more than 85% 64%, so half pot (needs 33%) earns most. Hands without a pair of ours
bluff; ace-high keeps its showdown check; stations and maniacs call, so they get no bluff."""

import unittest

from pokerbot.engine import decision_context
from pokerbot.poker import strategy as st

BB = 500


def river(hole, board, pot=8000, opponents=1, **ctx):
    context = dict(eff=50000, eff_low=None, villain=None, live_behind=0, bb=BB)
    context.update(earlier_bet_delivered=True)
    context.update(ctx)
    return st.postflop(hole, board, 0, pot, True, opponents, context)


class TestRiverBluff(unittest.TestCase):
    def test_real_missed_hands_bluff_half_pot(self):
        for hole, board in (
            (["Kd", "Jc"], ["3h", "9h", "9d", "2c", "5h"]),  # 10.11 00:16
            (["Qh", "Jh"], ["2s", "Ts", "9s", "2c", "6h"]),  # 10.11 17:24, -6.5 BB
            (["Qc", "Tc"], ["8h", "9s", "7d", "7c", "Kh"]),  # 13.11 15:47, -14.5 BB
        ):
            with self.subTest(hole=hole):
                action, why, size = river(hole, board)
                self.assertEqual((action, size), ("raise", 4000))
                self.assertIn(st.RIVER_BLUFF, why)

    def test_ace_high_and_pairs_keep_checking(self):
        for hole, board in (
            (
                ["Ad", "4d"],
                ["3c", "3h", "Qs", "7h", "Td"],
            ),  # 07.11 22:19, won +14.6 at showdown
            (["Ad", "4d"], ["8d", "5h", "Jd", "Th", "5s"]),  # 15.11 03:46
            (["Jd", "Tc"], ["Ks", "Th", "4c", "2d", "7s"]),  # middle pair
            (
                ["6d", "6c"],
                ["Ks", "Th", "4c", "2d", "7s"],
            ),  # pocket pair under the board
        ):
            with self.subTest(hole=hole, board=board):
                self.assertEqual(river(hole, board)[0], "check")

    def test_window_limits(self):
        hole, board = ["Qc", "Tc"], ["8h", "9s", "7d", "7c", "Kh"]
        for extra in (
            dict(villain="station"),
            dict(villain="maniac"),
            dict(earlier_bet_delivered=False),
            dict(raised_this_street=True),
            dict(opponents=2),
        ):
            with self.subTest(**{k: str(v) for k, v in extra.items()}):
                self.assertEqual(river(hole, board, **extra)[0], "check")

    def test_the_bluff_limit_binds(self):
        hole, board = ["Qc", "Tc"], ["8h", "9s", "7d", "7c", "Kh"]
        self.assertEqual(river(hole, board, eff=6000)[2], 3000)
        unknown = dict(eff=None, eff_low=None, hero_stack_low=100000)
        # A third of min(40 BB, our stack) = 6666 carries half of an 8000 pot, not of a 16000 one.
        self.assertEqual(river(hole, board, **unknown)[0], "raise")
        self.assertEqual(river(hole, board, pot=16000, **unknown)[0], "check")
        self.assertEqual(river(hole, board, eff=None, eff_low=None)[0], "check")


class TestEarlierBetDelivered(unittest.TestCase):
    def test_only_an_earlier_bet_of_this_board_that_stood_counts(self):
        board = ["8h", "9s", "7d", "7c", "Kh"]
        bet = {3: "raise", 4: "check"}
        self.assertTrue(
            decision_context._earlier_bet_delivered(tuple(board[:3]), board, bet)
        )
        self.assertTrue(
            decision_context._earlier_bet_delivered(
                tuple(board[:4]), board, {3: "raise", 4: "allin"}
            )
        )
        self.assertFalse(
            decision_context._earlier_bet_delivered(tuple(board), board, bet)
        )
        self.assertFalse(decision_context._earlier_bet_delivered(None, board, bet))
        self.assertFalse(
            decision_context._earlier_bet_delivered(("2c", "3d", "4h"), board, bet)
        )
        # Review 2026-11-16: our flop c-bet was raised and we called it.
        self.assertFalse(
            decision_context._earlier_bet_delivered(
                tuple(board[:3]), board, {3: "call", 4: "check"}
            )
        )


if __name__ == "__main__":
    unittest.main()
