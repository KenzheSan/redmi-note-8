"""Second barrel on the turn after our called flop c-bet, heads-up (agreed with the user 2026-11-16).

7-16 Nov the bot checked such turns with 8+ outs in 8 hands and won none (-133.5 BB), and with nothing on
an overcard turn in 3 more (-38.5 BB). The pool folded to heads-up turn bets of 61-85% pot in 13 of 15
answers (87%), our own 61-85% turn bets 6 of 6. Guides barrel draws and overcard turns and check bricks;
stations and maniacs call, so they get no barrel."""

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
            (["Ah", "9h"], ["Qs", "4h", "Th", "6s"]),  # 10.11 10:54, -21.2 BB
            (["9s", "8s"], ["6s", "Jc", "7h", "9h"]),  # 10.11 21:40, -35.3 BB
            (["Qc", "Tc"], ["8h", "9s", "7d", "7c"]),  # 13.11 15:47, -14.5 BB
            (["Ah", "Tc"], ["Kc", "8c", "2c", "Ks"]),  # 14.11 01:24, -15.6 BB
            (["Ad", "4d"], ["8d", "5h", "Jd", "Th"]),  # 15.11 03:46, -11.0 BB
            (["Ah", "9h"], ["7d", "8d", "6s", "Kc"]),  # 16.11 03:21, -12.4 BB
        ):
            with self.subTest(hole=hole, board=board):
                action, why, size = turn(hole, board)
                self.assertEqual((action, size), ("raise", 4500))
                self.assertIn(st.TURN_BARREL, why)

    def test_real_overcard_turns_barrel_with_nothing(self):
        for hole, board in (
            (["Ac", "Jc"], ["8c", "7d", "2h", "Td"]),  # 11.11 17:48, -8.0 BB
            (["As", "Ts"], ["6s", "3h", "6h", "9c"]),  # 13.11 23:19, -16.5 BB
            (["As", "2s"], ["Tc", "9h", "Td", "Qs"]),  # 15.11 21:07, -14.0 BB
        ):
            with self.subTest(hole=hole, board=board):
                action, why, _ = turn(hole, board)
                self.assertEqual(action, "raise")
                self.assertIn("bluff", why)

    def test_air_cbet_on_connected_low_flop_does_not_barrel_without_a_draw(self):
        # 27.11 16:17:04, a5fa7d940f03:4: new 4,706 c-bet was called, then 11,662 with air.
        hole, board = ["Ad", "4d"], ["3d", "7h", "8s", "Qs"]
        context = dict(eff=38950, flop_air_cbet=True)
        self.assertEqual(turn(hole, board, 15550, **context)[0], "check")
        self.assertEqual(turn(hole, board, 15550, eff=38950)[0], "raise")
        self.assertEqual(turn(hole, board[:3] + ["Qd"], 15550, **context)[0], "raise")

    def test_bricks_pairs_and_flush_cards_keep_checking_air(self):
        for hole, board in (
            (["As", "Jd"], ["Qh", "8c", "2d", "7c"]),  # 09.11 16:20 brick
            (["Ad", "Qd"], ["Jh", "3h", "3c", "Jd"]),  # 09.11 15:10 pairs the board
            (
                ["Kd", "3c"],
                ["9h", "8h", "2c", "Th"],
            ),  # an overcard that makes three hearts
        ):
            with self.subTest(hole=hole, board=board):
                self.assertEqual(turn(hole, board)[0], "check")

    def test_middle_pair_keeps_its_showdown_check(self):
        self.assertEqual(turn(["Jd", "Tc"], ["Ks", "Th", "4c", "2d"])[0], "check")

    def test_a_middle_pair_second_barrel_is_protected_against_a_nit_bettor(self):
        # Review 2026-11-16: the multiway bettor is now the villain; a nit's turn bet must not turn
        # the middle-pair protection off (only a maniac keeps the old calls).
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
        # Nothing on an overcard after a checked flop stays a check, as before.
        board = ["8c", "7d", "2h", "Td"]
        self.assertEqual(
            turn(["Ac", "Jc"], board, prev_street_action="check")[0], "check"
        )

    def test_the_bluff_limit_binds_and_never_shrinks_the_bet(self):
        hole, board = ["Ah", "9h"], ["Qs", "4h", "Th", "6s"]
        # Known depth: at most half of it, 3/4 pot fits.
        self.assertEqual(turn(hole, board, eff=12000)[2], 4500)
        self.assertEqual(turn(hole, board, eff=8000)[2], 4000)
        # Unknown depth: a third of min(40 BB, own stack) = 6666 carries a 4500 bet...
        unknown = dict(eff=None, eff_low=None, hero_stack_low=100000)
        self.assertEqual(turn(hole, board, **unknown)[:1], ("raise",))
        # ...but a 9000 pot (6750) does not fit and checks rather than betting small.
        self.assertEqual(turn(hole, board, pot=9000, **unknown)[0], "check")
        self.assertEqual(turn(hole, board, eff=None, eff_low=None)[0], "check")

    def test_combo_draws_keep_the_old_semi_bluff(self):
        # 14.11 16:30 Ac8c on Qc-Jc-Jh-Ts: 15 outs bet 2/3 before this rule and still do.
        action, why, size = turn(["Ac", "8c"], ["Qc", "Jc", "Jh", "Ts"])
        self.assertEqual((action, size), ("raise", 4000))
        self.assertNotIn(st.TURN_BARREL, why)


if __name__ == "__main__":
    unittest.main()
