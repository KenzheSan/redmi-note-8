"""Heads-up strong-hand value sizes from the 17 November hands; All-ins stay available."""

import unittest

from pokerbot.poker import strategy as st


class TestStrongValueSizing(unittest.TestCase):
    def test_jj_set_no_longer_shoves_more_than_the_pot(self):
        # c43426160aac:13, 17:04:52; two diamonds, read depth 14550 > pot 11950.
        for villain in (None, "nit", "reg"):
            with self.subTest(villain=villain):
                action, why, amount = st.postflop(
                    ["Js", "Jc"],
                    ["6h", "Jd", "2d"],
                    0,
                    11950,
                    ctx=dict(bb=1000, eff=14550, eff_low=14550, villain=villain),
                )
                self.assertEqual((action, amount), ("raise", 7275))
                self.assertIn("value sized", why)

    def test_ak_trips_keeps_a_bet_instead_of_a_180_percent_push(self):
        # b68514cd70ba:63, 19:03:30; the two spades still count as a draw board.
        action, _, amount = st.decide(
            ["Ac", "Ks"],
            ["As", "9s", "Ad"],
            0,
            7995,
            500,
            "BTN",
            5,
            True,
            1,
            dict(eff=14450, eff_low=14450),
        )
        self.assertEqual((action, amount), ("raise", 5996))

    def test_42_trips_on_the_flop_bets_half_on_a_dry_board(self):
        # HU variant of fdfb872fd707:59's flop, 12:56:24 (the actual flop was multiway).
        action, _, amount = st.postflop(
            ["4s", "2s"],
            ["Qd", "2c", "2h"],
            0,
            1995,
        )
        # One size per board since 2026-11-18: 2/3 on a dry board, as top pair and bluffs.
        self.assertEqual((action, amount), ("raise", 1330))

    def test_two_pair_turn_charges_draws_without_shoving_a_deep_stack(self):
        # 570955ff2468:145, 15:27:46; recorded depth unread, then test both read-SPR bounds.
        hole, board = ["Th", "8h"], ["Tc", "Qd", "8s", "6s"]
        for eff, expected in (
            (None, ("raise", 4496)),
            (7000, ("raise", 3500)),
            (5995, ("allin", 5995)),
        ):
            with self.subTest(eff=eff):
                self.assertEqual(
                    st.postflop(hole, board, 0, 5995, ctx=dict(eff=eff))[::2],
                    expected,
                )

    def test_trips_turn_uses_half_on_a_dry_runout(self):
        # A rainbow 8 instead of the 3 in fdfb872fd707:59 removes the wheel-draw connection.
        hole, board = ["4s", "2s"], ["Qd", "2c", "2h", "8s"]
        self.assertFalse(st.draw_board(board))
        for eff, expected in (
            # 2/3 since 2026-11-18 (was 1/2); half of eff=6000 caps it at 3000.
            (None, ("raise", 3996)),
            (6000, ("raise", 3000)),
            (5995, ("allin", 5995)),
        ):
            with self.subTest(eff=eff):
                self.assertEqual(
                    st.postflop(hole, board, 0, 5995, ctx=dict(eff=eff))[::2],
                    expected,
                )

    def test_ak_two_pair_charges_the_spade_draw_three_quarters(self):
        # 3c088bac3846:2, 21:07:18, depth unknown.
        self.assertEqual(
            st.postflop(["Ac", "Kd"], ["6d", "Ks", "As"], 0, 32450)[::2],
            ("raise", 24337),
        )

    def test_read_spr_at_or_below_one_preserves_the_value_push(self):
        # Same JJ scene at a genuinely short read depth, never a lower bound alone.
        for eff in (11950, 6000):
            with self.subTest(eff=eff):
                self.assertEqual(
                    st.postflop(
                        ["Js", "Jc"], ["6h", "Jd", "2d"], 0, 11950, ctx=dict(eff=eff)
                    )[::2],
                    ("allin", eff),
                )

    def test_lower_bound_alone_does_not_authorize_an_all_in(self):
        action, _, amount = st.postflop(
            ["Js", "Jc"],
            ["6h", "Jd", "2d"],
            0,
            11950,
            ctx=dict(eff=None, eff_low=6000),
        )
        self.assertEqual((action, amount), ("raise", 8962))

    def test_preflop_loose_profiles_do_not_prove_a_larger_value_payment(self):
        for villain in ("station", "maniac"):
            with self.subTest(villain=villain):
                self.assertEqual(
                    st.postflop(
                        ["Js", "Jc"],
                        ["6h", "Jd", "2d"],
                        0,
                        11950,
                        ctx=dict(eff=14550, villain=villain),
                    )[::2],
                    ("raise", 7275),
                )

    def test_multiway_free_bet_stays_and_paid_raise_uses_a_pot_floor(self):
        hole, board = ["Js", "Jc"], ["6h", "Jd", "2d"]
        self.assertEqual(
            # Multiway 3/4 since 2026-11-18 (pot-sized before).
            st.postflop(hole, board, 0, 11950, opponents=2)[::2],
            ("raise", 8962),
        )
        self.assertEqual(st.postflop(hole, board, 1000, 11950)[::2], ("raise", 10712))

    def test_river_value_and_one_card_straight_keep_their_rules(self):
        self.assertEqual(
            # Heads-up river value bets 1/2 like top pair and the bluff since 2026-11-18.
            st.postflop(["Js", "Jc"], ["6h", "Jd", "2d", "Kh", "3c"], 0, 11950)[::2],
            ("raise", 5975),
        )
        self.assertEqual(
            st.postflop(["As", "Jd"], ["Th", "Qs", "Kd", "Js"], 0, 99500)[::2],
            ("raise", 74625),
        )

    def test_one_pair_and_preflop_keep_their_rules(self):
        self.assertEqual(
            st.postflop(["Ah", "Ac"], ["5h", "9s", "Kd"], 0, 18950)[::2],
            ("raise", 14212),
        )
        self.assertEqual(
            st.decide(["Ac", "Kd"], [], 500, 750, 500, "MP", 5)[::2],
            ("raise", 1500),
        )
