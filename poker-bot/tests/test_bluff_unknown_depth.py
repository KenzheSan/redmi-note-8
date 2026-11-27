"""A heads-up bluff c-bet no longer checks only because the effective depth is unknown (agreed 2026-11-14).

13-14 Nov: of 42 heads-up flops after our raise, 24 were checked; six of them wanted the agreed 3/4-pot
bluff c-bet but checked with "bluff stack limit unknown" (neither eff nor eff_low). With a read big
blind and our own stack, the bluff takes the unknown-depth share already agreed for one pair on
12 Nov: a third of min(40 BB, our stack). The pool folded 4 of 7 to that bluff (break-even 43%)."""

import unittest

from pokerbot.poker import strategy as st

OWN = 100000  # our stack behind: every real hand below had far more than 40 BB


def flop(hole, board, pot, bb, pos, **ctx):
    context = dict(eff=None, eff_low=None, villain=None, hero_stack_low=OWN)
    context.update(ctx)
    return st.decide(hole, board, 0, pot, bb, pos, 5, True, 1, context)


# (hole, flop, pot, bb, position) straight from bot.log, 13-14 Nov.
REAL = (
    (["Ac", "Kd"], ["Jh", "Jd", "6d"], 1195, 200, "BB"),  # 13.11 08:34
    (["As", "5s"], ["Kh", "8c", "Kc"], 2315, 200, "BTN"),  # 13.11 13:48
    (["7s", "7d"], ["Qc", "Td", "Ts"], 34950, 5000, "CO"),  # 14.11 08:53
    (["As", "Jc"], ["3c", "3s", "7c"], 2995, 500, "BB"),  # 14.11 13:27
    (["9s", "8s"], ["4s", "4h", "Jd"], 7015, 500, "BB"),  # 14.11 13:28
    (["As", "4s"], ["Js", "6s", "2d"], 5805, 500, "BTN"),  # 14.11 13:47, flush draw
)


class TestBluffLimitWithUnknownDepth(unittest.TestCase):
    def test_limit_is_a_third_of_the_one_pair_cap(self):
        self.assertEqual(st.bluff_limit(None, None, bb=500, own=OWN), 40 * 500 // 3)
        self.assertEqual(st.bluff_limit(None, None, bb=500, own=6000), 2000)
        # A known depth keeps half of it; without bb or own stack the depth stays unknown.
        self.assertEqual(st.bluff_limit(10000, None, bb=500, own=OWN), 5000)
        # A lower bound counts only where half of it is above the unknown-depth cap (2026-11-18).
        self.assertEqual(st.bluff_limit(None, 8000, bb=500, own=OWN), 40 * 500 // 3)
        self.assertEqual(st.bluff_limit(None, 16000, bb=500, own=OWN), 8000)
        self.assertEqual(st.bluff_limit(None, 8000, bb=None, own=None), 4000)
        self.assertIsNone(st.bluff_limit(None, None, bb=None, own=OWN))
        self.assertIsNone(st.bluff_limit(None, None, bb=500, own=None))

    def test_the_six_real_checks_now_bluff_three_quarters_within_the_cap(self):
        for hole, board, pot, bb, pos in REAL:
            with self.subTest(hole=hole, board=board):
                action, why, size = flop(hole, board, pot, bb, pos)
                self.assertEqual(action, "raise")
                self.assertIn(st.BLUFF_CBET, why)
                cap = 40 * bb // 3
                # One size per board since 2026-11-18: 2/3 on a dry board, 3/4 on a draw board.
                self.assertEqual(size, min(int(pot * st.hu_bet_share(board)), cap))
                self.assertLessEqual(size, cap)

    def test_a_bluff_that_does_not_fit_the_cap_checks_instead_of_shrinking(self):
        # This pool calls small bets: a 3/4-pot bluff cut down to the unknown-depth cap would be
        # called, so it checks. 30000 at bb 500: 3/4 pot is 22500, the cap 6666.
        action, why, _ = flop(["Ac", "Kd"], ["Jh", "Jd", "6d"], 30000, 500, "BB")
        self.assertEqual(action, "check")
        self.assertIn("bluff over unknown-depth cap", why)
        # A known depth keeps the old behaviour: half of it, even below 3/4 pot.
        action, _, size = flop(
            ["Ac", "Kd"], ["Jh", "Jd", "6d"], 30000, 500, "BB", eff=10000
        )
        self.assertEqual((action, size), ("raise", 5000))

    def test_the_bet_leaves_room_under_the_cap_for_rounding(self):
        # Review: 8888 at bb 500 asked exactly the 6666 cap, so the slider had no room and the panel
        # opened for nothing. A bluff must fit 95% of the cap.
        action, why, _ = flop(["Ac", "Kd"], ["Jh", "Jd", "6d"], 8888, 500, "BB")
        self.assertEqual(action, "check")
        self.assertIn("bluff over unknown-depth cap", why)
        action, _, size = flop(["Ac", "Kd"], ["Jh", "Jd", "6d"], 8400, 500, "BB")
        self.assertEqual((action, size), ("raise", 6300))

    def test_a_proven_zero_depth_is_not_an_unknown_depth(self):
        # Review: eff or eff_low of 0 proves no chips behind; it must not fall back to our stack.
        self.assertIsNone(st.bluff_limit(0, None, bb=500, own=OWN))
        self.assertIsNone(st.bluff_limit(None, 0, bb=500, own=OWN))
        action, why, _ = flop(
            ["Ac", "Kd"], ["Jh", "Jd", "6d"], 1195, 200, "BB", eff_low=0
        )
        self.assertEqual(action, "check")

    def test_turn_semi_bluff_after_the_flop_bluff_keeps_the_cap(self):
        # Review: a called flop bluff with depth still unknown must not barrel the turn uncapped.
        hole, board = (
            ["As", "4s"],
            ["Js", "6s", "2d", "5h"],
        )  # flush draw + gutshot, 12 outs
        big = st.decide(
            hole,
            board,
            0,
            30000,
            500,
            "BTN",
            5,
            True,
            1,
            dict(
                eff=None,
                eff_low=None,
                villain=None,
                hero_stack_low=OWN,
                prev_street_action="raise",
            ),
        )
        self.assertEqual(big[0], "check")
        self.assertIn("semi-bluff over unknown-depth cap", big[1])
        small = st.decide(
            hole,
            board,
            0,
            9000,
            500,
            "BTN",
            5,
            True,
            1,
            dict(
                eff=None,
                eff_low=None,
                villain=None,
                hero_stack_low=OWN,
                prev_street_action="raise",
            ),
        )
        self.assertEqual(small[0], "raise")
        self.assertIn(st.SEMI_BLUFF, small[1])
        self.assertLessEqual(small[2], st.unknown_depth_cap(500, OWN))

    def test_one_pair_and_bluffs_share_one_unknown_depth_cap(self):
        self.assertEqual(
            st.unknown_depth_cap(500, OWN), 40 * 500 // st.UNKNOWN_DEPTH_SHARE
        )
        self.assertEqual(
            st.unknown_depth_cap(500, 6000), 6000 // st.UNKNOWN_DEPTH_SHARE
        )
        self.assertIsNone(st.unknown_depth_cap(None, OWN))
        self.assertIsNone(st.unknown_depth_cap(500, None))

    def test_unread_own_stack_still_checks(self):
        hole, board, pot, bb, pos = REAL[0]
        action, why, _ = flop(hole, board, pot, bb, pos, hero_stack_low=None)
        self.assertEqual(action, "check")
        self.assertIn("bluff stack limit unknown", why)

    def test_maniacs_still_get_no_air_c_bet(self):
        # Since 2026-11-27 a station on a dry flop gets the air c-bet (tests/test_hu_cbet_dry_flop.py).
        hole, board, pot, bb, pos = REAL[0]
        action, why, _ = flop(hole, board, pot, bb, pos, villain="maniac")
        self.assertNotIn(st.BLUFF_CBET, why)
        action, why, _ = flop(hole, board, pot, bb, pos, villain="station")
        self.assertEqual(action, "raise")
        self.assertIn(st.BLUFF_CBET, why)


if __name__ == "__main__":
    unittest.main()
