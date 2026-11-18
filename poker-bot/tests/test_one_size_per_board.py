"""Agreed 2026-11-18: heads-up the bet size depends on the board, not on the hand.

Before, a dry flop/turn showed strong 1/2, top pair 2/3 and bluffs 3/4, and the river showed strong
3/4 or the pot against 1/2 for top pair and bluffs; 13-18.11 the pool folded 14 of 16 strong
56-80% river bets. Now a dry flop/turn bets 2/3, a draw board 3/4 and the river 1/2 for every
hand; a station/maniac keeps its own value sizes (it pays and does not read)."""

import unittest

from pokerbot.poker import strategy as st


class TestOneSizePerBoard(unittest.TestCase):
    def test_dry_flop_strong_and_bluff_match_top_pair_pot_control(self):
        board, pot = ["Ks", "7d", "2c"], 900
        self.assertFalse(st.draw_board(board))
        strong = st.postflop(["Kd", "Kh"], board, 0, pot, True, 1, {"eff": 100000})
        bluff = st.postflop(["Ah", "Qd"], board, 0, pot, True, 1, {"eff": 100000})
        self.assertEqual(strong[::2], ("raise", 600))
        self.assertEqual(bluff[::2], ("raise", 600))
        # varied_lines bounds top pair to the same share against an unknown player.
        self.assertEqual(st.pot_control_share(board, None), st.DRY_BOARD_BET_SHARE)

    def test_draw_board_keeps_three_quarters_for_all(self):
        board, pot = ["Jh", "8h", "3c"], 1000
        self.assertTrue(st.draw_board(board))
        self.assertEqual(st.hu_bet_share(board), 0.75)
        self.assertEqual(st.pot_control_share(board, None), 0.75)
        strong = st.postflop(["8d", "8s"], board, 0, pot, True, 1, {"eff": 100000})
        self.assertEqual(strong[::2], ("raise", 750))

    def test_river_value_top_pair_and_bluff_bet_half(self):
        river, pot = ["7d", "Ks", "8h", "2c", "3d"], 20000
        ctx = {"eff": 200000}
        self.assertEqual(
            st.postflop(["7c", "7s"], river, 0, pot, False, 1, ctx)[::2],
            ("raise", 10000),
        )
        self.assertEqual(
            st.postflop(["Kd", "Qc"], river, 0, pot, False, 1, ctx)[::2],
            ("raise", 10000),
        )
        self.assertEqual(st.RIVER_BLUFF_POT_SHARE, st.RIVER_HU_VALUE_SHARE)

    def test_a_short_read_depth_keeps_the_river_all_in(self):
        # Review 2026-11-18: eff 30000 against a 20000 pot; half pot would leave SPR 0.5 behind.
        river = ["7d", "Ks", "8h", "2c", "3d"]
        action, _, size = st.postflop(
            ["7c", "7s"], river, 0, 20000, False, 1, {"eff": 30000}
        )
        self.assertEqual((action, size), ("allin", 30000))
        # From two pots of depth the half-pot bet applies.
        self.assertEqual(
            st.postflop(["7c", "7s"], river, 0, 20000, False, 1, {"eff": 40000})[::2],
            ("raise", 10000),
        )

    def test_a_station_keeps_its_value_sizes(self):
        river = ["7d", "Ks", "8h", "2c", "3d"]
        ctx = {"eff": 200000, "villain": "station"}
        self.assertEqual(
            st.postflop(["7c", "7s"], river, 0, 20000, False, 1, ctx)[2], 25000
        )
        # A scary river still bets 3/4 against a station.
        paired = ["7d", "Ks", "8s", "7h", "3c"]
        self.assertEqual(
            st.postflop(["7c", "Kd"], paired, 0, 20000, False, 1, ctx)[2], 15000
        )


if __name__ == "__main__":
    unittest.main()
