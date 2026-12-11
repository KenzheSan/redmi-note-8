"""Second barrel on the turn after our called flop c-bet, heads-up (agreed with the user 2026-11-16).

7-16 Nov the bot checked such turns with 8+ outs in 8 hands and won none (-133.5 BB), and with nothing on
an overcard turn in 3 more (-38.5 BB). The pool folded to heads-up turn bets of 61-85% pot in 13 of 15
answers (87%), our own 61-85% turn bets 6 of 6. Guides barrel draws and overcard turns and check bricks;
stations and maniacs call, so they get no barrel.

Since 2026-12-11 (agreed) only draws barrel: 13 Nov - 11 Dec the pool folded to 34% of our 168 second
bets of 60%+ pot where 43% is needed, and to none of the eight barrels."""

import unittest

from pokerbot.poker import strategy as st

BB = 500
DELIVERED = dict(prev_street_action="raise", flop_bet_delivered=True)


def turn(hole, board, pot=6000, **ctx):
    context = dict(eff=50000, eff_low=None, villain=None, live_behind=0, bb=BB)
    context.update(DELIVERED)
    context.update(ctx)
    return st.postflop(hole, board, 0, pot, True, 1, context)


class TestTurnBarrel(unittest.TestCase):
    def test_real_checked_draws_now_barrel(self):
        for hole, board in (
            (["Ah", "9h"], ["Qs", "4h", "Th", "6s"]),
            (["9s", "8s"], ["6s", "Jc", "7h", "9h"]),
            (["Qc", "Tc"], ["8h", "9s", "7d", "7c"]),
            (["Ah", "Tc"], ["Kc", "8c", "2c", "Ks"]),
            (["Ad", "4d"], ["8d", "5h", "Jd", "Th"]),
            (["Ah", "9h"], ["7d", "8d", "6s", "Kc"]),
        ):
            with self.subTest(hole=hole, board=board):
                action, why, size = turn(hole, board)
                self.assertEqual((action, size), ("raise", 4500))
                self.assertIn(st.TURN_BARREL, why)

    def test_real_overcard_turns_check_without_a_draw(self):
        for hole, board in (
            (["Ac", "Jc"], ["8c", "7d", "2h", "Td"]),
            (["As", "Ts"], ["6s", "3h", "6h", "9c"]),
            (["As", "2s"], ["Tc", "9h", "Td", "Qs"]),
        ):
            with self.subTest(hole=hole, board=board):
                action, why, size = turn(hole, board)
                self.assertEqual((action, size), ("check", 0))
                self.assertTrue(why.endswith(st.NO_SECOND_BLUFF), why)
                self.assertNotIn(st.TURN_BARREL, why)

    def test_real_ak_on_a_paired_flop_checks_the_queen(self):
        action, why, _ = turn(
            ["Ac", "Ks"],
            ["9c", "9d", "7d", "Qc"],
            14850,
            bb=1000,
            eff=None,
            hero_stack_low=181500,
        )
        self.assertEqual(action, "check")
        self.assertTrue(why.endswith(st.NO_SECOND_BLUFF), why)

    def test_real_a4_checks_the_queen_and_barrels_with_a_flush_draw(self):
        hole, flop = ["Ad", "4d"], ["3d", "7h", "8s"]
        for air in (False, True):
            with self.subTest(air=air):
                context = dict(eff=38950, flop_air_cbet=air)
                self.assertEqual(
                    turn(hole, flop + ["Qs"], 15550, **context)[0], "check"
                )
                self.assertEqual(
                    turn(hole, flop + ["Qd"], 15550, **context)[0], "raise"
                )

    def test_a_refused_second_bluff_does_not_become_a_scare_card_bluff(self):
        reason = next(iter(st.AIR_CBET_UNKNOWN_REASONS))
        hole, board = ["Kh", "4s"], ["2c", "7d", "Th", "Js"]
        action, why, _ = turn(hole, board, villain_reason=reason)
        self.assertEqual(action, "check")
        self.assertTrue(why.endswith(st.NO_SECOND_BLUFF), why)

    def test_bricks_pairs_and_flush_cards_keep_checking_air(self):
        for hole, board in (
            (["As", "Jd"], ["Qh", "8c", "2d", "7c"]),
            (["Ad", "Qd"], ["Jh", "3h", "3c", "Jd"]),
            (
                ["Kd", "3c"],
                ["9h", "8h", "2c", "Th"],
            ),
        ):
            with self.subTest(hole=hole, board=board):
                self.assertEqual(turn(hole, board)[0], "check")

    def test_middle_pair_keeps_its_showdown_check(self):
        self.assertEqual(turn(["Jd", "Tc"], ["Ks", "Th", "4c", "2d"])[0], "check")

    def test_a_middle_pair_second_barrel_is_protected_against_a_nit_bettor(self):
        hole, board = ["Jd", "Tc"], ["Ks", "Th", "4c", "2d"]
        ctx = dict(bb=BB, eff=50000, prev_street_action="call")
        for villain, expected in (("nit", "fold"), ("reg", "fold"), (None, "fold")):
            with self.subTest(villain=villain):
                action = st.postflop(
                    hole, board, 2000, 8000, False, 2, dict(ctx, villain=villain)
                )[0]
                self.assertEqual(action, expected)

    def test_window_limits(self):
        hole, board = ["Ah", "9h"], ["Qs", "4h", "Th", "6s"]
        for extra in (
            dict(villain="station"),
            dict(villain="maniac"),
            dict(flop_bet_delivered=False),
            dict(raised_this_street=True),
        ):
            with self.subTest(**extra):
                self.assertEqual(turn(hole, board, **extra)[0], "check")
        self.assertEqual(
            st.postflop(
                hole, board, 0, 6000, True, 2, dict(bb=BB, eff=50000, **DELIVERED)
            )[0],
            "check",
        )
        self.assertEqual(
            st.postflop(
                hole, board, 0, 6000, False, 1, dict(bb=BB, eff=50000, **DELIVERED)
            )[0],
            "check",
        )

    def test_a_checked_flop_keeps_the_old_delayed_c_bet(self):
        hole = ["Ah", "9h"]
        action, why, _ = turn(
            hole, ["Qs", "4h", "Th", "6s"], prev_street_action="check"
        )
        self.assertIn("delayed c-bet", why)
        self.assertNotIn(st.TURN_BARREL, why)
        board = ["8c", "7d", "2h", "Td"]
        self.assertEqual(
            turn(["Ac", "Jc"], board, prev_street_action="check")[0], "check"
        )

    def test_the_bluff_limit_binds_and_never_shrinks_the_bet(self):
        hole, board = ["Ah", "9h"], ["Qs", "4h", "Th", "6s"]
        self.assertEqual(turn(hole, board, eff=12000)[2], 4500)
        self.assertEqual(turn(hole, board, eff=8000)[2], 4000)
        unknown = dict(eff=None, eff_low=None, hero_stack_low=100000)
        self.assertEqual(turn(hole, board, **unknown)[:1], ("raise",))
        self.assertEqual(turn(hole, board, pot=9000, **unknown)[0], "check")
        self.assertEqual(turn(hole, board, eff=None, eff_low=None)[0], "check")

    def test_combo_draws_keep_the_old_semi_bluff(self):
        action, why, size = turn(["Ac", "8c"], ["Qc", "Jc", "Jh", "Ts"])
        self.assertEqual((action, size), ("raise", 4000))
        self.assertNotIn(st.TURN_BARREL, why)


if __name__ == "__main__":
    unittest.main()
