"""Heads-up flop draws call a cheap bet by two-card equity (agreed with the user 2026-11-16).

7-16 Nov the bot folded all 11 heads-up flop bets it faced with 8+ outs: the rule of two counts one
card only. The pool folds to big bets and pays little when we hit, so implied odds are thin and only
cheap bets change: 8-11 outs call up to 26% of the final pot (half-pot bets), 12+ outs up to 30% (3/4 pot)."""

import unittest

from pokerbot.poker import strategy as st


def flop(hole, board, call, pot, bb, opponents=1, **ctx):
    context = dict(eff=None, eff_low=None, villain=None, live_behind=0, bb=bb)
    context.update(ctx)
    return st.postflop(hole, board, call, pot, False, opponents, context)


class TestFlopDrawCall(unittest.TestCase):
    def test_real_cheap_folds_now_call(self):
        for hole, board, call, pot, bb in (
            (
                ["Ad", "2d"],
                ["6d", "4d", "8h"],
                28900,
                86850,
                5000,
            ),  # 07.11 21:51, 25.0%
            (
                ["Qd", "Jh"],
                ["6d", "2d", "8d"],
                22500,
                67450,
                5000,
            ),  # 11.11 11:22, 25.0%
            (
                ["Ks", "9h"],
                ["Th", "6h", "Qh"],
                10000,
                24950,
                5000,
            ),  # 09.11 21:56, 12 outs, 28.6%
            (
                ["Kd", "Qd"],
                ["Td", "8d", "As"],
                1560,
                4695,
                200,
            ),  # 12.11 10:09, 12 outs, 24.9%
            (
                ["5h", "5c"],
                ["2c", "Ac", "3c"],
                1000,
                2495,
                500,
            ),  # 15.11 14:12, 12 outs, 28.6%
        ):
            with self.subTest(hole=hole):
                action, why, _ = flop(hole, board, call, pot, bb)
                self.assertEqual(action, "call")
                self.assertIn("flop draw", why)

    def test_real_dearer_bets_keep_folding(self):
        for hole, board, call, pot, bb in (
            (["Ah", "7s"], ["6s", "9s", "Qs"], 6150, 16050, 5000),  # 27.7% with 9 outs
            (["Td", "9d"], ["2h", "Jh", "Qh"], 3800, 7605, 200),  # pot-sized, 33%
            (["Qc", "9c"], ["As", "Kc", "7c"], 4420, 8915, 500),  # pot-sized, 33%
            (["Ah", "8h"], ["4h", "2h", "5d"], 40200, 52650, 500),  # 12 outs at 43%
        ):
            with self.subTest(hole=hole):
                self.assertEqual(flop(hole, board, call, pot, bb)[0], "fold")

    def test_a_pot_sized_bet_folds_even_with_twelve_outs(self):
        # Review 2026-11-16: 0.34 let K-Q-d-d on T-8-A call a pot bet (33%); the limit is 3/4 pot.
        self.assertEqual(
            flop(["Kd", "Qd"], ["Td", "8d", "As"], 6000, 12000, 500)[0], "fold"
        )
        self.assertEqual(
            flop(["Kd", "Qd"], ["Td", "8d", "As"], 4500, 10500, 500)[0], "call"
        )

    def test_window_limits(self):
        hole, board, call, pot, bb = (
            ["Ad", "2d"],
            ["6d", "4d", "8h"],
            28900,
            86850,
            5000,
        )
        for extra in (dict(villain="nit"), dict(bet_delivered_this_street=True)):
            with self.subTest(**extra):
                self.assertNotIn(
                    "flop draw", flop(hole, board, call, pot, bb, **extra)[1]
                )
        # Multiway the nut flush draw takes the 2026-12-02 rule (tests/test_multiway_flop_draw_call.py).
        self.assertIn(
            st.MULTIWAY_FLOP_DRAW, flop(hole, board, call, pot, bb, opponents=2)[1]
        )
        turn = flop(hole, board + ["Kc"], call, pot, bb)
        self.assertNotIn("flop draw", turn[1])
        # Above the one-pair limit (40 BB here) the call stays unaffordable.
        self.assertEqual(flop(hole, board, 210000, 630000, 5000)[0], "fold")


if __name__ == "__main__":
    unittest.main()
