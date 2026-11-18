"""Approved value changes on recorded hands; preflop and strong-hand shoves remain available."""

import unittest

from pokerbot.poker import strategy as st
from pokerbot.poker import varied_lines
from tests.test_committed_reraise_and_cheap_call import RAISED, TT, TT_HAND, postflop
from tests.test_varied_lines import baseline, context


class TestOnePairGuards(unittest.TestCase):
    def test_ak_river_thin_value_does_not_turn_into_a_shove(self):
        # c43426160aac:27, 17.11 17:15:27; K5 called our AK on 8-5-Q-K-2.
        action, _, amount = st.postflop(
            ["Ah", "Kh"],
            ["8s", "5h", "Qd", "Kd", "2c"],
            0,
            52050,
            opponents=1,
            ctx=dict(bb=1000, eff=32850, eff_low=32850),
        )
        self.assertEqual((action, amount), ("raise", 16425))

    def test_tt_raised_flop_uses_the_existing_call_not_a_spr_shove(self):
        self.assertEqual(postflop(*TT_HAND, opponents=1, **TT, **RAISED)[0], "call")

    def test_free_ak_turn_shoves_at_low_spr_again(self):
        # 570955ff2468:21, 17.11 14:06:30: the 17.11 spr_commit shove won +35.6 BB; bounded to
        # 2822 from 17.11, the shove is back since 2026-11-18 (strategy.spr_commit_allin).
        # The recorded board repeats our Ad; Ah keeps the same top pair with a valid deck.
        hole, board = ["Ah", "Ks"], ["4c", "Ad", "3d", "6c"]
        action, why, amount = st.postflop(
            hole, board, 0, 23350, ctx=dict(bb=500, eff=5645, eff_low=5645)
        )
        self.assertEqual((action, amount), ("allin", 5645))
        self.assertIn("spr commit", why)
        scene = context(
            hole=hole,
            board=board,
            pot_low=23350,
            eff=5645,
            eff_low=5645,
            bb=500,
            opponents=["TR"],
        )
        result = varied_lines.evaluate(
            scene, dict(baseline(action, amount), reason=why)
        )
        self.assertEqual((result["action"], result["amount"]), ("allin", 5645))
        self.assertIn("spr_commit", result["reasons"])

    def test_a_short_read_strong_hand_still_shoves(self):
        self.assertEqual(
            st.postflop(["Js", "Jc"], ["6h", "Jd", "2d"], 0, 11950, ctx=dict(eff=6000))[
                ::2
            ],
            ("allin", 6000),
        )

    def test_preflop_premium_shove_is_unchanged(self):
        self.assertEqual(
            st.decide(["As", "Ah"], [], 500, 750, 500, "BTN", 5, ctx=dict(eff=4000))[0],
            "allin",
        )

    def test_middle_pair_cbet_cannot_exceed_its_depth_bound(self):
        # Boundary variant: a dry Q-9-2 flop with second pair and no draw.
        self.assertEqual(
            st.postflop(
                ["Jd", "9c"],
                ["Qs", "9h", "2d"],
                0,
                24000,
                aggressor=True,
                ctx=dict(bb=500, eff=6000, eff_low=6000),
            )[::2],
            ("raise", 3000),
        )

    def test_two_own_pairs_on_a_paired_board_keep_the_strong_value_shove(self):
        # A paired low board must not mislabel our AA+KK as just one pair.
        self.assertEqual(
            st.postflop(
                ["As", "Kd"],
                ["Ah", "Kc", "3s", "3d", "2h"],
                0,
                24000,
                ctx=dict(bb=500, eff=6000),
            )[::2],
            ("allin", 6000),
        )
        # Same protection through the real optional pot-control policy on the turn.
        scene = context(
            hole=["As", "Kd"],
            board=["Ah", "Kc", "3s", "3d"],
            pot_low=24000,
            eff=6000,
            eff_low=6000,
            bb=500,
            opponents=["TR"],
        )
        result = varied_lines.evaluate(
            scene, dict(baseline("allin", 6000), reason="pair_top turn value allin")
        )
        self.assertEqual((result["action"], result["amount"]), ("allin", 6000))

    def test_two_own_pairs_keep_existing_deep_pot_control(self):
        scene = context(
            hole=["As", "Kd"],
            board=["Ah", "Kc", "3s", "3d"],
            pot_low=24000,
            eff=30000,
            eff_low=30000,
            bb=500,
            opponents=["TR"],
        )
        result = varied_lines.evaluate(scene, baseline("raise", 15000))
        self.assertEqual((result["action"], result["amount"]), ("raise", 11400))

    def test_pair_plus_combo_draw_retains_the_separate_semi_bluff(self):
        # JTo has 15 outs on this three-heart turn; it is the existing combo-draw line.
        self.assertEqual(
            st.postflop(
                ["Jh", "Tc"],
                ["Js", "9h", "8h", "2h"],
                0,
                24000,
                aggressor=True,
                ctx=dict(bb=500, eff=6000, eff_low=6000, prev_street_action="raise"),
            )[::2],
            ("allin", 6000),
        )

    def test_unpaired_combo_draw_keeps_its_previous_cbet(self):
        # A wet-flop 15-out draw is not ordinary one-pair value.
        self.assertEqual(
            st.postflop(
                ["Th", "8h"],
                ["Qh", "9h", "7c"],
                0,
                24000,
                aggressor=True,
                ctx=dict(bb=500, eff=30000, eff_low=30000),
            )[::2],
            ("allin", 30000),
        )


class TestStrongValueRaiseFloor(unittest.TestCase):
    def test_aj_flopped_nuts_raise_accounts_for_the_large_pot(self):
        # a9ec636b346b:13, 17.11 13:24:55; BB=5000, three opponents.
        result = st.postflop(
            ["As", "Jd"],
            ["Th", "Qs", "Kd"],
            5000,
            69950,
            opponents=3,
            ctx=dict(bb=5000, eff=251500, eff_low=251500),
        )
        self.assertEqual(result[::2], ("raise", 61212))
        self.assertIn("pot floor", result[1])

    def test_aj_turn_does_not_let_a_one_blind_bet_set_the_raise(self):
        result = st.postflop(
            ["As", "Jd"],
            ["Th", "Qs", "Kd", "Js"],
            5000,
            99500,
            ctx=dict(bb=5000, eff_low=232496),
        )
        self.assertEqual(result[::2], ("raise", 83375))

    def test_the_floor_can_commit_a_read_short_strong_hand(self):
        # Same flop at a shorter read depth, a boundary variant of the recorded hand.
        self.assertEqual(
            st.postflop(
                ["As", "Jd"],
                ["Th", "Qs", "Kd"],
                5000,
                69950,
                opponents=3,
                ctx=dict(bb=5000, eff=90000),
            )[::2],
            ("allin", 90000),
        )

    def test_lower_depth_bound_alone_does_not_allow_a_new_shove(self):
        self.assertEqual(
            st.postflop(
                ["As", "Jd"],
                ["Th", "Qs", "Kd"],
                5000,
                69950,
                opponents=3,
                ctx=dict(bb=5000, eff_low=90000),
            )[::2],
            ("raise", 61212),
        )

    def test_full_price_and_increment_are_not_interchanged(self):
        # A re-raise variant: we already paid 10000; total price 15000, increment 5000.
        self.assertEqual(
            st.postflop(
                ["As", "Jd"],
                ["Th", "Qs", "Kd"],
                5000,
                69950,
                ctx=dict(bb=5000, shown_call=15000),
            )[::2],
            ("raise", 71212),
        )

    def test_a_large_original_raise_is_never_reduced_by_the_floor(self):
        self.assertEqual(
            st.postflop(
                ["As", "Jd"],
                ["Th", "Qs", "Kd"],
                50000,
                69950,
                ctx=dict(bb=5000),
            )[::2],
            ("raise", 150000),
        )

    def test_a_delivered_or_cancelled_raise_does_not_retry(self):
        self.assertEqual(
            st.postflop(
                ["As", "Jd"],
                ["Th", "Qs", "Kd"],
                5000,
                69950,
                ctx=dict(bb=5000, raised_this_street=True),
            )[0],
            "call",
        )


class TestPreflopLabelsDoNotProvePostflopPayment(unittest.TestCase):
    def test_station_and_maniac_get_the_same_deep_set_size_as_unknown(self):
        # c43426160aac:13 with only the preflop type varied.
        for villain in ("station", "maniac"):
            with self.subTest(villain=villain):
                result = st.postflop(
                    ["Js", "Jc"],
                    ["6h", "Jd", "2d"],
                    0,
                    11950,
                    ctx=dict(bb=1000, eff=14550, villain=villain),
                )
                self.assertEqual(result[::2], ("raise", 7275))


if __name__ == "__main__":
    unittest.main()
