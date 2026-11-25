"""Agreed 2026-11-23: a flop/turn value raise of a strong hand over a bet becomes a call when the
range model gives it under 55% and at least 7% of unseen hands already beat it. Real hands from
the journal 13-23.11 (audit of 51 strong raises over a bet, +1735 BB in total)."""

import unittest

from pokerbot.poker import strategy


def equity(hole, board, value, known=True):
    return {
        "known": known,
        "hole": hole.split(),
        "board": board.split(),
        "equity": value,
    }


def act(hole, board, call, pot, opponents, eq, **ctx):
    if eq is not None:
        ctx["equity"] = equity(hole, board, eq) if isinstance(eq, float) else eq
    return strategy.postflop(
        hole.split(), board.split(), call, pot, False, opponents, ctx
    )


class BeatenShareTest(unittest.TestCase):
    def test_share_of_unseen_hands_that_beat_us_now(self):
        # KdTd on Ks-As-Ts: any two spades, QJ, AK, AT, AA, KK, TT already beat two pair.
        share = strategy.beaten_share(["Kd", "Td"], ["Ks", "As", "Ts"])
        self.assertAlmostEqual(share, 0.071, places=3)
        # JcTc on 8h-Js-Ts: only Q9, 97, JJ, TT, 88, J8, T8... a much smaller part.
        share = strategy.beaten_share(["Jc", "Tc"], ["8h", "Js", "Ts"])
        self.assertAlmostEqual(share, 0.034, places=3)


class StrongRaiseGateTest(unittest.TestCase):
    def test_real_lost_raises_now_call(self):
        for hole, board, call, pot, opp, eq, ctx in (
            # 23.11 10:08 -126.9 BB: raised a donk bet three-way, lost to QJ.
            ("Kd Td", "Ks As Ts", 6500, 12950, 3, 0.391, dict(eff_low=60951, bb=500)),
            # 21.11 18:56 -128.5 BB: raised a station's turn bet, lost to JJ.
            (
                "7s 7d",
                "Qd Qh Qc 5h",
                13700,
                50950,
                2,
                0.540,
                dict(villain="station", bb=200),
            ),
            # 17.11 00:39 +4.5 BB: sevens full of fours on a trips board, raised three-way.
            (
                "4s 3c",
                "4h 7c 7d 7s",
                2000,
                5995,
                3,
                0.360,
                dict(eff=144500, eff_low=144500, bb=1000),
            ),
        ):
            with self.subTest(hole=hole, board=board):
                action, why, size = act(hole, board, call, pot, opp, eq, **ctx)
                self.assertEqual(action, "call")
                self.assertEqual(size, 0)
                self.assertIn("weak strong raise", why)

    def test_profitable_raises_keep_raising(self):
        for hole, board, call, pot, opp, eq, ctx in (
            # 22.11 15:46 +165 BB: equity 52% but only 3.4% of hands beat us.
            ("Jc Tc", "8h Js Ts", 3500, 6995, 3, 0.523, dict(eff_low=24350, bb=200)),
            # 16.11 02:32 +33.9 BB: equity 53%, 5.5% beat us.
            (
                "3c 2s",
                "6s 2c Qd 3s",
                1250,
                3745,
                4,
                0.533,
                dict(eff=78650, eff_low=78650, bb=500),
            ),
            # 20.11 19:35 +227 BB: equity 59% on a flush board.
            (
                "Tc 9c",
                "2s 9s 6d Ts",
                5300,
                15850,
                2,
                0.594,
                dict(villain="station", eff_low=39901, bb=200),
            ),
            # 20.11 18:03 +51.5 BB: equity 60%.
            ("Qh 9h", "Qc 6h 9c", 500, 1995, 4, 0.600, dict(eff_low=46450, bb=200)),
            # 18.11 14:28 +247.1 BB: top set.
            ("Jh Jd", "7s 3c Jc", 6000, 17950, 3, 0.818, dict(eff_low=97950, bb=500)),
        ):
            with self.subTest(hole=hole, board=board):
                action, why, _ = act(hole, board, call, pot, opp, eq, **ctx)
                self.assertIn(action, ("raise", "allin"))
                self.assertIn("raise for value", why)

    def test_lower_two_pair_from_november_15_now_calls(self):
        # 15.11 12:56: bottom two versus four, equity 49.1%, call price 25%.
        action, why, _ = act(
            "Jc 2c",
            "Jd 2d As",
            1250,
            3745,
            4,
            0.491,
            eff=93550,
            eff_low=93550,
            bb=500,
        )
        self.assertEqual(action, "call")
        self.assertIn("bottom two pair", why)

    def test_unknown_or_foreign_equity_keeps_the_raise(self):
        hole, board = "Kd Td", "Ks As Ts"
        for eq in (
            None,
            equity(hole, board, 0.391, known=False),
            equity(hole, "Ks As 2h", 0.391),  # another board
            equity("Kd 9d", board, 0.391),  # other cards
            equity(hole, board, float("nan")),
        ):
            with self.subTest(eq=eq):
                action, why, _ = act(
                    hole, board, 6500, 12950, 3, eq, eff_low=60951, bb=500
                )
                self.assertEqual(action, "raise")
                self.assertIn("raise for value", why)

    def test_turn_of_the_same_hand_is_out_of_scope(self):
        # 23.11 10:08:32: equity 65% heads-up - the gate does not apply (agreed limitation).
        action, why, _ = act(
            "Kd Td", "Ks As Ts 2h", 24300, 72950, 1, 0.654, eff_low=40801, bb=500
        )
        self.assertIn(action, ("raise", "allin"))
        self.assertNotIn("weak strong raise", why)

    def test_river_keeps_its_own_rules(self):
        # The river raises only trips+ on a non-scary board; the gate is flop/turn only.
        action, why, _ = act(
            "Jh Jd", "7s 3c Jc 2h 9d", 2000, 6000, 1, 0.40, eff_low=100000, bb=500
        )
        self.assertEqual(action, "raise")
        self.assertNotIn("weak strong raise", why)

    def test_no_bet_keeps_the_value_bet(self):
        # The gate answers a bet; leading out with the same hand is unchanged.
        action, why, _ = act(
            "Kd Td", "Ks As Ts", 0, 12950, 3, 0.391, eff_low=60951, bb=500
        )
        self.assertEqual(action, "raise")
        self.assertNotIn("weak strong raise", why)


if __name__ == "__main__":
    unittest.main()
