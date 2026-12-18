"""Decision rules. Pure functions only: no phone, no screen."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from pokerbot.poker import facing_bet, hand_codes, hand_eval, limits, preflop, ranges
from pokerbot.poker import strategy as st


def combos(hands):
    return sum(6 if len(h) == 2 else 4 if h[2] == "s" else 12 for h in hands)


class TestHandNotation(unittest.TestCase):
    def test_hand_code(self):
        self.assertEqual(hand_codes.hand_code("Ah", "Kd"), "AKo")
        self.assertEqual(hand_codes.hand_code("Kd", "Ah"), "AKo")
        self.assertEqual(hand_codes.hand_code("7s", "7h"), "77")
        self.assertEqual(hand_codes.hand_code("9h", "Qh"), "Q9s")

    def test_expand(self):
        self.assertEqual(hand_codes.expand("AA-QQ"), {"AA", "KK", "QQ"})
        self.assertEqual(hand_codes.expand("A9s+"), {"A9s", "ATs", "AJs", "AQs", "AKs"})
        self.assertEqual(len(hand_codes.expand("22+")), 13)

    def test_range_sizes_match_sources(self):
        expected = {"UTG": 12.5, "MP": 14.0, "CO": 23.4, "BTN": 40.0, "SB": 22.5}
        for pos, pct in expected.items():
            self.assertAlmostEqual(
                combos(ranges.OPEN_6MAX[pos]) / 1326 * 100, pct, delta=0.1, msg=pos
            )


class TestPreflop(unittest.TestCase):
    def act(self, hole, call, pos, pot, bb=10, size=5):
        return preflop.preflop(hole, call, bb, pos, size, pot)[0]

    def test_tight_blue_chart_in_every_position(self):
        for hole, pot, pos, expected in (
            (["9s", "8d"], 3000, "BTN", "fold"),
            (["Ks", "4s"], 3000, "BTN", "fold"),
            (["As", "8s"], 5000, "CO", "raise"),
        ):
            with self.subTest(hole=hole, pos=pos):
                self.assertEqual(
                    st.decide(hole, [], 2000, pot, 2000, pos, 5)[0], expected
                )
        for size in (9,):
            for pos in ("UTG", "MP", "CO", "BTN", "SB"):
                for hole, expected in (
                    (["Ah", "8h"], "raise"),
                    (["Ad", "Tc"], "raise"),
                    (["7c", "7d"], "raise"),
                    (["Kd", "Qc"], "raise"),
                    (["Ah", "5h"], "fold"),
                    (["Kd", "Jc"], "fold"),
                    (["Ah", "7h"], "fold"),
                    (["6c", "6d"], "fold"),
                    (["5h", "4h"], "fold"),
                ):
                    with self.subTest(hole=hole, pos=pos, size=size):
                        self.assertEqual(
                            self.act(hole, 10, pos, 15, size=size), expected
                        )

    def test_opponent_open_model_keeps_the_wide_chart(self):
        self.assertIn("A5o", st.open_range("BTN", 5))
        self.assertIn("98o", st.open_range("BTN", 9))
        self.assertNotIn("A5o", preflop.OPEN_RAISE)

    def test_no_speculative_overlimp(self):
        self.assertEqual(self.act(["7c", "6c"], 10, "UTG", 40), "fold")
        self.assertEqual(
            st.decide(["7h", "6h"], [], 2000, 4995, 2000, "CO", 5)[0], "fold"
        )
        action, why, _ = st.decide(
            ["7h", "6h"], [], 2000, 4995, 2000, "CO", 5, ctx={"eff": 100000}
        )
        self.assertEqual(action, "call")
        self.assertIn("overlimp suited", why)
        self.assertEqual(self.act(["Td", "4s"], 10, "CO", 15), "fold")

    def test_big_blind_unraised_never_folds(self):
        self.assertEqual(self.act(["Js", "4c"], 0, "BB", 50), "check")
        self.assertEqual(self.act(["Kh", "Qd"], 0, "BB", 40), "raise")

    def test_big_blind_vs_min_raise_is_a_raise(self):
        self.assertEqual(self.act(["Ks", "9s"], 10, "BB", 35), "call")
        self.assertEqual(self.act(["Ks", "9s"], 20, "BB", 45), "fold")
        self.assertEqual(self.act(["7s", "2d"], 10, "BB", 35), "fold")
        self.assertEqual(self.act(["Qs", "Qd"], 10, "BB", 35), "raise")

    def test_vs_big_raise(self):
        self.assertEqual(self.act(["9d", "8h"], 518, "CO", 600), "fold")
        self.assertEqual(self.act(["Ah", "Kd"], 100, "CO", 150), "raise")
        self.assertEqual(self.act(["Ah", "Kd"], 600, "CO", 650), "call")
        self.assertEqual(self.act(["As", "6s"], 600, "SB", 1210), "fold")

    def test_isolation_size(self):
        self.assertEqual(ranges.iso_size(10, 0), 30)
        self.assertEqual(ranges.iso_size(10, 1), 50)
        self.assertEqual(ranges.iso_size(10, 2), 60)

    def test_open_raise_with_unknown_preflop_pot_uses_base_size(self):
        action, _, raise_to = st.decide(["Ad", "Jd"], [], 500, None, 500, "SB", 5)
        self.assertEqual((action, raise_to), ("raise", 1500))

    def test_unknown_position_uses_base_chart(self):
        self.assertEqual(self.act(["Kd", "2s"], 10, None, 25), "fold")
        self.assertEqual(self.act(["Ah", "Kd"], 10, None, 25), "raise")


class TestClassify(unittest.TestCase):
    def test_made_hands(self):
        self.assertEqual(hand_eval.classify(["5h", "5d"], ["5c", "Kd", "2s"]), "strong")
        self.assertEqual(
            hand_eval.classify(["Ah", "Kd"], ["Kc", "7d", "2s"]), "pair_top"
        )
        self.assertEqual(
            hand_eval.classify(["Qs", "Qd"], ["Jc", "7d", "2s"]), "pair_top"
        )
        self.assertEqual(hand_eval.classify(["6s", "6h"], ["3d", "Js", "Kd"]), "weak")

    def test_board_pair_is_not_our_two_pair(self):
        self.assertEqual(hand_eval.classify(["As", "2c"], ["Kd", "Kh", "7c"]), "weak")

    def test_draws(self):
        self.assertEqual(hand_eval.classify(["Ah", "2h"], ["Kh", "7h", "3d"]), "draw")
        self.assertEqual(hand_eval.classify(["9c", "8d"], ["7h", "6s", "2c"]), "draw")

    def test_beating_a_board_straight_or_flush(self):
        self.assertEqual(
            hand_eval.classify(["Ts", "Jc"], ["5h", "6d", "7s", "8c", "9h"]), "strong"
        )
        self.assertEqual(
            hand_eval.classify(["Jc", "2d"], ["5h", "6d", "7s", "8c", "9h"]), "weak"
        )
        self.assertEqual(
            hand_eval.classify(["Ah", "2c"], ["3h", "7h", "9h", "Jh", "Kh"]), "strong"
        )
        self.assertEqual(
            hand_eval.classify(["Qh", "2c"], ["3h", "7h", "9h", "Jh", "Kh"]), "pair_top"
        )
        self.assertEqual(
            hand_eval.classify(["Kd", "Qc"], ["As", "Ah", "Ac", "Ad", "2s"]), "weak"
        )
        self.assertEqual(
            st.postflop(
                ["Ts", "Jc"], ["5h", "6d", "7s", "8c", "9h"], 100, 400, False, 1
            )[0],
            "raise",
        )

    def test_one_card_straight_or_flush_is_medium(self):
        self.assertEqual(
            hand_eval.classify(["3h", "9c"], ["Ah", "Kh", "8h", "2h"]), "pair_top"
        )
        self.assertEqual(
            hand_eval.classify(["9c", "2d"], ["5h", "6s", "7d", "8c"]), "pair_top"
        )
        self.assertEqual(
            hand_eval.classify(["Ah", "3h"], ["Kh", "Qh", "8h", "2h"]), "strong"
        )
        self.assertEqual(
            hand_eval.classify(["9h", "4h"], ["Ah", "Kh", "8h", "2c"]), "strong"
        )
        self.assertEqual(
            hand_eval.classify(["9c", "Td"], ["6s", "7d", "8c", "2h"]), "strong"
        )


class TestPostflop(unittest.TestCase):
    def test_cbet_heads_up_only_as_aggressor(self):
        board = ["Qs", "4h", "4d"]
        ctx = {"eff": 1000}
        self.assertEqual(
            st.postflop(["Ks", "Jc"], board, 0, 90, True, 1, ctx)[0], "raise"
        )
        self.assertEqual(
            st.postflop(["Ks", "Jc"], board, 0, 90, True, 3, ctx)[0], "check"
        )
        self.assertEqual(
            st.postflop(["Ks", "Jc"], board, 0, 90, False, 1, ctx)[0], "check"
        )

    def test_value_bets(self):
        action, _, size = st.postflop(
            ["5h", "5d"], ["5c", "Kd", "2s"], 0, 200, False, 3
        )
        self.assertEqual((action, size), ("raise", 150))
        action, _, size = st.postflop(
            ["Ah", "7h"], ["Ad", "9c", "4d"], 0, 200, False, 2
        )
        self.assertEqual((action, size), ("raise", 150))
        river = ["Ad", "9c", "4d", "2c", "Js"]
        self.assertEqual(
            st.postflop(["Ah", "7h"], river, 0, 200, False, 2)[::2], ("raise", 100)
        )
        self.assertEqual(st.postflop(["Ah", "7h"], river, 0, 200, False, 3)[0], "check")

    def test_facing_bets(self):
        self.assertEqual(
            st.postflop(["5h", "5d"], ["5c", "Kd", "2s"], 60, 200, False, 1)[0], "raise"
        )
        self.assertEqual(
            st.postflop(["Ah", "Kd"], ["Kc", "7d", "2s"], 300, 700, False, 1)[0], "call"
        )
        self.assertEqual(
            st.postflop(["Ah", "Kd"], ["Kc", "7d", "2s"], 1000, 1030, False, 1)[0],
            "fold",
        )
        self.assertEqual(
            st.postflop(["Ah", "2h"], ["Kh", "7h", "3d"], 140, 540, False, 1)[0], "call"
        )
        self.assertEqual(
            st.postflop(["Ah", "2h"], ["Kh", "7h", "3d"], 200, 600, False, 1)[0], "call"
        )
        self.assertEqual(
            st.postflop(["Ah", "2h"], ["Kh", "7h", "3d"], 300, 700, False, 1)[0], "fold"
        )
        self.assertEqual(
            st.postflop(["7s", "6c"], ["8h", "Ks", "Ts"], 250, 1000, False, 1)[0],
            "fold",
        )

    def test_pre_check_fold(self):
        self.assertTrue(st.pre_check_fold(["Jc", "3d"], [], "BTN", 5))
        self.assertFalse(st.pre_check_fold(["Ah", "Kd"], [], "UTG", 5))
        self.assertFalse(st.pre_check_fold(["9h", "7h"], [], "BB", 5))
        self.assertTrue(st.pre_check_fold(["Kc", "3h"], ["Qd", "Ac", "As"], "BB", 5))
        self.assertFalse(
            st.pre_check_fold(
                ["Ks", "Jc"], ["Qs", "4h", "4d"], "BTN", 5, True, 1, {"eff": 1000}
            )
        )
        self.assertTrue(
            st.pre_check_fold(["Ks", "Jc"], ["8c", "4h", "2s"], "BTN", 5, True, 1)
        )


class TestShortStack(unittest.TestCase):
    """Item 1: effective stack <= 12bb -> push/fold with All-in (allowed by the user)."""

    def act(self, hole, call, pos, eff, pot=15, bb=10):
        return preflop.preflop(hole, call, bb, pos, 5, pot, {"eff": eff})

    def test_push_range_goes_all_in(self):
        action, _, size = self.act(["As", "4d"], 10, "UTG", 100)
        self.assertEqual((action, size), ("allin", 100))

    def test_micro_stack_still_push_fold(self):
        self.assertEqual(self.act(["As", "4d"], 10, "UTG", 25)[0], "allin")
        self.assertEqual(self.act(["7s", "2d"], 10, "UTG", 25)[0], "fold")

    def test_wider_from_late_position(self):
        self.assertEqual(self.act(["Ks", "6s"], 10, "UTG", 100)[0], "fold")
        self.assertEqual(self.act(["Ks", "6s"], 10, "BTN", 100)[0], "allin")

    def test_trash_folds_and_bb_checks(self):
        self.assertEqual(self.act(["7s", "2d"], 10, "CO", 100)[0], "fold")
        self.assertEqual(self.act(["7s", "2d"], 0, "BB", 100)[0], "check")

    def test_vs_raise_only_premiums(self):
        self.assertEqual(self.act(["Ts", "Td"], 30, "CO", 100)[0], "allin")
        self.assertEqual(self.act(["Ah", "Qd"], 30, "CO", 100)[0], "allin")
        self.assertEqual(self.act(["Ah", "Jd"], 30, "CO", 100)[0], "fold")

    def test_deep_stack_unchanged(self):
        self.assertEqual(self.act(["As", "4d"], 10, "UTG", 2000)[0], "fold")


class TestStackCommitment(unittest.TestCase):
    """Item 1: don't stack off with one pair; bets above half the stack become pot-sized."""

    def test_top_pair_never_more_than_third_of_stack(self):
        board = ["Kc", "7d", "2s"]
        self.assertEqual(
            st.postflop(["Ah", "Kd"], board, 300, 700, False, 1, {"eff": 1000})[0],
            "call",
        )
        self.assertEqual(
            st.postflop(["Ah", "Kd"], board, 300, 700, False, 1, {"eff": 800})[0],
            "fold",
        )
        self.assertEqual(
            st.postflop(["Ah", "Kd"], board, 300, 700, False, 1, {"eff": 350})[0],
            "call",
        )

    def test_big_bets_go_all_in(self):
        self.assertEqual(
            st.postflop(
                ["5h", "5d"], ["5c", "Kd", "2s"], 0, 200, False, 1, {"eff": 200}
            )[0],
            "allin",
        )
        action, _, size = st.postflop(
            ["5h", "5d"], ["5c", "Kd", "2s"], 0, 200, False, 1, {"eff": 1000}
        )
        self.assertEqual((action, size), ("raise", 133))
        action, _, size = st.postflop(
            ["5h", "5d"], ["5c", "Kd", "2s"], 300, 600, False, 1, {"eff": 1000}
        )
        self.assertEqual((action, size), ("allin", 1000))

    def test_unknown_stack_never_all_in(self):
        action, _, size = st.postflop(
            ["5h", "5d"], ["5c", "Kd", "2s"], 300, 600, False, 1, {"eff": None}
        )
        self.assertEqual((action, size), ("raise", 975))

    def test_deep_stack_one_pair_capped_at_40bb(self):
        board = [
            "Kc",
            "7d",
            "2s",
        ]
        ctx = {"eff": 3000, "bb": 10}
        self.assertEqual(
            st.postflop(["Ah", "Kd"], board, 500, 1100, False, 1, ctx)[0], "fold"
        )
        self.assertEqual(
            st.postflop(["Ah", "Kd"], board, 350, 950, False, 1, ctx)[0], "call"
        )
        self.assertEqual(
            st.decide(
                ["Ah", "Kd"], board, 500, 1100, 10, "BTN", 5, False, 1, {"eff": 3000}
            )[0],
            "fold",
        )

    def test_unknown_stack_still_capped_at_40bb(self):
        board = ["Kc", "7d", "2s"]
        self.assertEqual(
            st.decide(
                ["Ah", "Kd"], board, 500, 1100, 10, "BTN", 5, False, 1, {"eff": None}
            )[0],
            "fold",
        )
        self.assertEqual(
            st.decide(
                ["Ah", "Kd"], board, 300, 900, 10, "BTN", 5, False, 1, {"eff": None}
            )[0],
            "call",
        )


class TestOuts(unittest.TestCase):
    """Item 2: rule of 2 with counted outs."""

    def test_counts(self):
        self.assertEqual(hand_eval.outs(["Ah", "2h"], ["Kh", "7h", "3d"]), 9)
        self.assertEqual(hand_eval.outs(["9c", "8d"], ["7h", "6s", "2c"]), 8)
        self.assertEqual(hand_eval.outs(["9c", "8d"], ["Jh", "7s", "2c"]), 4)
        self.assertEqual(hand_eval.outs(["9h", "8h"], ["7h", "6h", "2c"]), 15)
        self.assertEqual(hand_eval.outs(["Ah", "Kd"], ["7c", "4d", "2s"]), 0)
        self.assertEqual(
            hand_eval.outs(["9c", "8d"], ["7h", "6s", "2c", "Jd", "Kh"]), 0
        )

    def test_open_ender_price(self):
        hole, board = ["9c", "8d"], ["7h", "6s", "2c"]
        self.assertEqual(st.postflop(hole, board, 120, 520, False, 1)[0], "call")
        self.assertEqual(st.postflop(hole, board, 200, 600, False, 1)[0], "call")
        self.assertEqual(st.postflop(hole, board, 250, 650, False, 1)[0], "fold")

    def test_gutshot_only_tiny_bets(self):
        hole, board = ["9c", "8d"], ["Jh", "7s", "2c"]
        self.assertEqual(st.postflop(hole, board, 30, 430, False, 1)[0], "call")
        self.assertEqual(st.postflop(hole, board, 60, 460, False, 1)[0], "fold")

    def test_combo_draw_calls_bigger(self):
        self.assertEqual(
            st.postflop(["9h", "8h"], ["7h", "6h", "2c"], 250, 650, False, 1)[0], "call"
        )


class TestTexture(unittest.TestCase):
    """Item 3: dry/wet c-bets, careful top pair on scary boards."""

    def test_classification(self):
        self.assertEqual(hand_eval.texture(["Ks", "7d", "2c"]), "dry")
        self.assertEqual(hand_eval.texture(["4s", "3s", "3h"]), "dry")
        self.assertEqual(hand_eval.texture(["9h", "8h", "6s"]), "wet")
        self.assertEqual(hand_eval.texture(["Kh", "7h", "2h"]), "wet")
        self.assertEqual(hand_eval.texture(["Jd", "Tc", "9s"]), "wet")

    def test_cbet_sizes(self):
        _, _, size = st.postflop(
            ["Ah", "Qd"], ["Ks", "7d", "2c"], 0, 90, True, 1, {"eff": 1000}
        )
        self.assertEqual(size, 60)
        self.assertEqual(
            st.postflop(["As", "Qd"], ["9h", "8h", "6c"], 0, 90, True, 1)[0], "check"
        )
        action, _, size = st.postflop(["Ah", "Qh"], ["9h", "8h", "6c"], 0, 90, True, 1)
        self.assertEqual((action, size), ("raise", 60))

    def test_air_cbet_only_on_high_dry_boards(self):
        for hole, board, eff, kind, size in (
            (["9s", "8d"], ["9c", "Qd", "3s"], 66700, "pair_mid flop dry vs1", 4666),
            (["Kh", "4h"], ["5h", "2d", "Qd"], 93900, "weak flop dry vs1 bluff", 10500),
        ):
            self.assertEqual(
                st.decide(hole, board, 0, 14000, 2000, "BTN", 5, True, 1, {"eff": eff}),
                ("raise", f"{kind} c-bet", size),
            )
        self.assertEqual(
            st.postflop(["Ks", "Jc"], ["8c", "4h", "2s"], 0, 90, True, 1)[0], "check"
        )
        action, _, size = st.postflop(["As", "5d"], ["8c", "5h", "2s"], 0, 90, True, 1)
        self.assertEqual((action, size), ("raise", 30))
        action, _, size = st.postflop(
            ["7s", "6d"], ["8c", "5h", "2s"], 0, 90, True, 1, {"eff": 1000}
        )
        self.assertEqual((action, size), ("raise", 60))

    def test_air_cbets_paired_low_boards(self):
        self.assertEqual(
            st.postflop(
                ["Kh", "Th"], ["2d", "7d", "2c"], 0, 13950, True, 1, {"eff": 30000}
            ),
            ("raise", "weak flop dry vs1 bluff c-bet", 10462),
        )
        self.assertEqual(
            st.postflop(
                ["Ks", "Jc"], ["4s", "3s", "3h"], 0, 90, True, 1, {"eff": 1000}
            )[0],
            "raise",
        )
        for aggressor, opponents, ctx in (
            (True, 1, {"villain": "maniac", "eff": 30000}),
            (True, 2, {"eff": 30000}),
            (False, 1, {"eff": 30000}),
        ):
            with self.subTest(aggressor=aggressor, opponents=opponents, ctx=ctx):
                self.assertEqual(
                    st.postflop(
                        ["Kh", "Th"],
                        ["2d", "7d", "2c"],
                        0,
                        13950,
                        aggressor,
                        opponents,
                        ctx,
                    )[0],
                    "check",
                )

    def test_ace_with_two_overcards_cbets_low_dry_boards(self):
        self.assertEqual(
            st.postflop(
                ["Ah", "Kd"], ["9h", "9c", "3s"], 0, 11950, True, 1, {"eff": 30000}
            ),
            ("raise", "weak flop dry vs1 bluff c-bet", 7966),
        )
        self.assertEqual(
            st.postflop(
                ["As", "Kd"], ["8c", "4h", "2s"], 0, 90, True, 1, {"eff": 1000}
            )[::2],
            ("raise", 67),
        )
        for hole, board, ctx in (
            (["Ks", "Qd"], ["8c", "4h", "2s"], None),
            (["As", "7d"], ["8c", "4h", "2s"], None),
            (["Ah", "Kd"], ["9h", "8h", "6c"], None),
            (["Ah", "Kd"], ["9h", "9c", "3s"], {"villain": "station"}),
        ):
            with self.subTest(hole=hole, board=board):
                self.assertEqual(
                    st.postflop(hole, board, 0, 90, True, 1, ctx)[0], "check"
                )
        self.assertFalse(
            st.pre_check_fold(
                ["Ah", "Kd"], ["9h", "9c", "3s"], "SB", 5, True, 1, {"eff": 30000}
            )
        )

    def test_top_pair_calls_a_pot_sized_bet_with_rounding(self):
        self.assertEqual(
            st.postflop(
                ["Ad", "Jh"], ["9s", "Jc", "4c"], 5500, 10950, True, 1, {"bb": 500}
            )[0],
            "call",
        )
        self.assertEqual(
            st.postflop(
                ["Ad", "Jh"], ["9s", "Jc", "4c"], 6000, 11450, True, 1, {"bb": 500}
            ),
            ("fold", "pair_top flop wet vs1 too big", 0),
        )

    def test_top_pair_on_scary_board(self):
        board = ["Kh", "7h", "2h"]
        self.assertEqual(st.postflop(["Kd", "Qc"], board, 0, 200, False, 1)[0], "check")
        self.assertEqual(
            st.postflop(["Kd", "Qc"], board, 100, 300, False, 1)[0], "call"
        )
        self.assertEqual(
            st.postflop(["Kd", "Qc"], board, 150, 350, False, 1)[0], "fold"
        )


class TestVillainTypes(unittest.TestCase):
    """Item 4: calling stations and nits."""

    def test_station_no_air_cbet_bigger_value(self):
        self.assertEqual(
            st.postflop(
                ["As", "Qd"], ["Ks", "7d", "2c"], 0, 90, True, 1, {"villain": "station"}
            )[0],
            "check",
        )
        _, _, size = st.postflop(
            ["Ah", "7h"], ["Ad", "9c", "4s"], 0, 200, False, 1, {"villain": "station"}
        )
        self.assertEqual(size, 150)

    def test_strong_pot_sized_value(self):
        hole = ["Tc", "7s"]
        self.assertEqual(
            st.decide(
                hole,
                ["7d", "Ks", "8s", "7h"],
                0,
                16500,
                2000,
                "BB",
                5,
                False,
                2,
                {"eff": 82500},
            ),
            ("raise", "strong turn dry vs2 outs10 value", 12375),
        )
        paired = ["7d", "Ks", "8s", "7h", "3c"]
        deep = {"eff": 200000, "villain": "station"}
        self.assertEqual(
            st.decide(hole, paired, 0, 20000, 2000, "BB", 5, False, 1, deep)[2], 15000
        )
        hole, river = ["7c", "7s"], ["7d", "Ks", "8h", "2c", "3d"]
        for villain, size in ((None, 10000), ("nit", 10000), ("station", 25000)):
            self.assertEqual(
                st.decide(
                    hole,
                    river,
                    0,
                    20000,
                    2000,
                    "BB",
                    5,
                    False,
                    1,
                    dict(deep, villain=villain),
                )[2],
                size,
            )
        self.assertEqual(
            st.decide(
                hole, ["7d", "Kh", "8h", "2h"], 0, 20000, 2000, "BB", 5, False, 1, deep
            )[2],
            15000,
        )

    def test_river_raise_for_value(self):
        river, deep = ["7d", "Ks", "8h", "2c", "3d"], {"eff": 200000}
        self.assertEqual(
            st.decide(["7c", "7s"], river, 10000, 30000, 2000, "BB", 5, False, 1, deep),
            ("raise", "strong river wet vs1 river raise for value", 25000),
        )
        self.assertEqual(
            st.decide(
                ["7c", "7s"],
                river,
                10000,
                30000,
                2000,
                "BB",
                5,
                False,
                1,
                {"eff": 40000},
            )[0],
            "allin",
        )
        for hole, board, ctx in (
            (["Kc", "7c"], river, deep),
            (["7c", "7s"], river, dict(deep, villain="nit")),
            (["7c", "7s"], river, dict(deep, raised_this_street=True)),
            (["Tc", "7s"], ["7d", "Ks", "8s", "7h", "3c"], deep),
        ):
            with self.subTest(hole=hole, board=board, ctx=ctx):
                self.assertEqual(
                    st.decide(hole, board, 10000, 30000, 2000, "BB", 5, False, 1, ctx)[
                        0
                    ],
                    "call",
                )

    def test_unknown_value_sizes_and_one_pair_stack_cap(self):
        hole, ctx = ["Ah", "7h"], {"eff": 86200}
        self.assertEqual(
            st.decide(
                hole,
                ["2s", "9c", "Ad"],
                0,
                30000,
                2000,
                "SB",
                5,
                True,
                1,
                {"eff": 101000},
            ),
            ("raise", "pair_top flop dry vs1 value", 22500),
        )
        turn = ["2s", "9c", "Ad", "9h"]
        self.assertEqual(
            st.decide(hole, turn, 0, 60000, 2000, "SB", 5, True, 1, ctx),
            ("raise", "pair_top turn dry vs1 outs4 value", 43100),
        )
        self.assertEqual(
            st.decide(hole, turn, 0, 60000, 2000, "SB", 5, True, 1, {"eff": 50000})[0],
            "raise",
        )
        self.assertEqual(
            st.decide(
                hole, turn, 0, 60000, 2000, "SB", 5, True, 1, dict(ctx, villain="nit")
            )[2],
            30000,
        )
        river, deep = ["2s", "9c", "Ad", "5h", "Kc"], {"eff": 80000}
        self.assertEqual(
            st.decide(hole, river, 0, 60000, 2000, "SB", 5, True, 1, deep)[2], 30000
        )
        self.assertEqual(
            st.decide(
                hole,
                river,
                0,
                60000,
                2000,
                "SB",
                5,
                True,
                1,
                dict(deep, villain="station"),
            ),
            ("raise", "pair_top river wet vs1 station thin value", 40000),
        )

    def test_nit_bets_respected(self):
        board = ["Kc", "7d", "2s"]
        self.assertEqual(
            st.postflop(["Ah", "Kd"], board, 100, 500, False, 1, {"villain": "nit"})[0],
            "call",
        )
        self.assertEqual(
            st.postflop(["Ah", "Kd"], board, 200, 600, False, 1, {"villain": "nit"})[0],
            "fold",
        )
        self.assertEqual(
            preflop.preflop(["Ah", "Jd"], 30, 10, "CO", 5, 45, {"villain": "nit"})[0],
            "fold",
        )
        self.assertEqual(
            preflop.preflop(["Ah", "Kd"], 30, 10, "CO", 5, 45, {"villain": "nit"})[0],
            "raise",
        )


class TestLiveHands20261026(unittest.TestCase):
    KK_EQUITY = {
        "known": True,
        "equity": 0.763671875,
        "stderr_equity": 0.006622982336505705,
        "hole": ["Kh", "Kc"],
        "board": ["Tc", "3h", "4s"],
        "assumptions": {
            "BL": {
                "actions": [
                    {"street": "preflop", "action": "call", "group": "call"},
                    {"street": "flop", "action": "raise", "group": "made_or_draw"},
                ],
                "skipped": [],
            }
        },
    }

    def kk(self, equity=None, call=72750):
        ctx = {"shown_call": 84000}
        if equity is not None:
            ctx["equity"] = equity
        return st.decide(
            ["Kh", "Kc"], ["Tc", "3h", "4s"], call, 109500, 2000, "MP", 5, True, 1, ctx
        )

    def test_late_read_cannot_authorize_an_overbet_call(self):
        result = dict(
            self.KK_EQUITY, scope="showdown", money_reasons=["late_card_read"]
        )
        self.assertEqual(self.kk(result)[0], "fold")

    def test_overpair_calls_an_overbet_raise_the_range_model_beats(self):
        self.assertEqual(
            self.kk(self.KK_EQUITY),
            ("call", "pair_top flop dry vs1 range eq75% price40%", 0),
        )
        self.assertEqual(self.kk()[0], "fold")
        self.assertEqual(self.kk(dict(self.KK_EQUITY, equity=0.48))[0], "fold")
        self.assertEqual(self.kk(self.KK_EQUITY, call=90000)[0], "fold")

    def test_raise_sizes_use_the_total_shown_on_call(self):
        ctx = {"shown_call": 14100}
        self.assertEqual(
            st.decide(["Ks", "Kh"], [], 6015, 27150, 2000, "CO", 5, True, 1, ctx),
            ("raise", "KK CO 4bet", 48300),
        )
        board = ["7d", "Ks", "2h"]
        self.assertEqual(
            st.decide(
                ["7c", "7s"],
                board,
                200,
                700,
                10,
                "BTN",
                5,
                True,
                1,
                {"shown_call": 300, "eff": 100000},
            )[::2],
            ("raise", 975),
        )

    def test_big_blind_defends_wide_at_a_multiway_price(self):
        self.assertEqual(
            st.decide(["Jd", "Tc"], [], 11700, 45050, 5000, "BB", 5),
            ("call", "JTo BB", 0),
        )
        proven = {"single_raise": True, "eff_low": 500000}
        self.assertEqual(
            st.decide(["Qh", "8h"], [], 10000, 44950, 5000, "BB", 5, ctx=proven),
            ("call", "Q8s BB" + preflop.BB_WIDE_SUITED, 0),
        )
        self.assertEqual(
            st.decide(["Qh", "8h"], [], 10000, 44950, 5000, "BB", 5)[0], "fold"
        )
        self.assertEqual(
            st.decide(["Qh", "8d"], [], 10000, 44950, 5000, "BB", 5)[0], "fold"
        )
        self.assertEqual(
            st.decide(["Jd", "Tc"], [], 10000, 22500, 5000, "BB", 5, ctx=proven),
            ("call", "JTo BB" + preflop.BB_WIDE_HU_RAISE, 0),
        )
        self.assertEqual(
            st.decide(
                ["Jd", "Tc"], [], 10000, 22500, 5000, "BB", 5, False, 2, ctx=proven
            )[0],
            "fold",
        )
        self.assertEqual(
            st.decide(["Jd", "Tc"], [], 11700, 0, 5000, "BB", 5)[0], "fold"
        )

    def test_top_pair_bets_the_river_into_two(self):
        board = ["3s", "9h", "2s", "7c", "Th"]
        self.assertEqual(
            st.decide(["Jd", "Tc"], board, 0, 17950, 2000, "BTN", 5, True, 2),
            ("raise", "pair_top river wet vs2 thin value", 8975),
        )
        self.assertEqual(
            st.decide(["Jd", "Tc"], board, 0, 17950, 2000, "BTN", 5, True, 3)[0],
            "check",
        )

    def test_aces_call_when_the_pot_already_exceeds_the_one_pair_cap(self):
        board = ["3c", "Qc", "9s"]
        self.assertEqual(
            st.decide(["Ah", "Ac"], board, 120000, 295500, 2000, "BB", 5, True, 3)[0],
            "call",
        )
        self.assertEqual(
            st.decide(["Ah", "Ac"], board, 120000, 180000, 2000, "BB", 5, True, 3),
            ("fold", "pair_top flop dry vs3 too big", 0),
        )
        self.assertEqual(
            st.decide(["Ah", "Qd"], board, 120000, 295500, 2000, "BB", 5, True, 3)[0],
            "fold",
        )
        self.assertEqual(
            st.decide(["Ah", "Ac"], board, 360000, 535500, 2000, "BB", 5, True, 3)[0],
            "fold",
        )

    def test_nut_flush_raises_the_river_on_a_three_suit_board(self):
        board = ["2h", "Th", "Kc", "8d", "6h"]
        self.assertEqual(
            st.decide(["Ah", "7h"], board, 10000, 112500, 5000, "BTN", 5, True, 1),
            ("raise", "strong river wet vs1 river nuts raise for value", 84375),
        )
        self.assertEqual(
            st.decide(
                ["Ah", "7h"],
                board,
                10000,
                112500,
                5000,
                "BTN",
                5,
                True,
                1,
                {"villain": "nit"},
            )[0],
            "raise",
        )
        self.assertEqual(
            st.decide(
                ["Ah", "7h"],
                board,
                10000,
                112500,
                5000,
                "BTN",
                5,
                True,
                1,
                {"raised_this_street": True},
            )[0],
            "call",
        )
        self.assertEqual(
            st.decide(
                ["Ah", "7h"],
                board,
                10000,
                112500,
                5000,
                "BTN",
                5,
                True,
                1,
                {"eff": 150000},
            )[0],
            "allin",
        )
        self.assertEqual(
            st.decide(["Ah", "7h"], board, 60000, 160000, 5000, "BTN", 5, True, 1)[2],
            150000,
        )
        self.assertEqual(
            st.decide(["Qh", "7h"], board, 10000, 112500, 5000, "BTN", 5, True, 1)[0],
            "call",
        )

    def test_middle_pair_calls_a_small_river_bet(self):
        board = ["2s", "Qd", "Kh", "8c", "As"]
        self.assertEqual(
            st.decide(["Kd", "Tc"], board, 10000, 122500, 5000, "BTN", 5, True, 3),
            ("call", "pair_mid river wet vs3 small river bet", 0),
        )
        self.assertEqual(
            st.decide(["Kd", "Tc"], board, 50000, 162500, 5000, "BTN", 5, True, 3)[0],
            "fold",
        )

    def test_top_pair_bets_into_three_on_a_dry_board(self):
        self.assertEqual(
            st.decide(
                ["Kd", "Tc"], ["2s", "Qd", "Kh"], 0, 102500, 5000, "BTN", 5, True, 3
            ),
            ("raise", "pair_top flop dry vs3 value", 51250),
        )
        self.assertEqual(
            st.decide(
                ["Kd", "Tc"],
                ["2s", "Qd", "Kh", "8c"],
                0,
                102500,
                5000,
                "BTN",
                5,
                True,
                3,
            )[0],
            "raise",
        )
        self.assertEqual(
            st.decide(
                ["Kd", "Tc"], ["Kh", "Jh", "4d"], 0, 102500, 5000, "BTN", 5, True, 3
            ),
            ("raise", "pair_top flop wet vs3 value", 51250),
        )
        for board, opponents in (
            (["2s", "Qd", "Kh"], 4),
            (["Kh", "Jh", "4h"], 3),
        ):
            self.assertEqual(
                st.decide(
                    ["Kd", "Tc"], board, 0, 102500, 5000, "BTN", 5, True, opponents
                )[0],
                "check",
            )

    def test_a_shared_broadway_board_only_calls(self):
        self.assertEqual(
            st.decide(
                ["2c", "3d"],
                ["Ah", "Kd", "Qc", "Js", "Th"],
                10000,
                112500,
                5000,
                "BTN",
                5,
                True,
                1,
            )[0],
            "call",
        )


class TestAgreedAdjustments20261026(unittest.TestCase):
    """Agreed 2026-10-26 after comparing the rules with regulars' advice."""

    def test_squeeze_adds_a_raise_size_per_caller(self):
        self.assertEqual(
            st.decide(["As", "Ad"], [], 5005, 29950, 2000, "BB", 5, False, 4),
            ("raise", "AA BB 3bet", 49035),
        )
        self.assertEqual(
            st.decide(["Ah", "Kh"], [], 13700, 32450, 5000, "BB", 5, False, 2)[2], 74800
        )
        self.assertEqual(
            st.decide(["As", "Ad"], [], 5000, 16000, 2000, "BB", 5, False, 2)[2], 35000
        )
        self.assertEqual(
            st.decide(["As", "Ad"], [], 5000, 30000, 2000, "BB", 5, False, 2)[2], 35000
        )
        self.assertEqual(
            st.decide(
                ["Ah", "Kd"], [], 6000, 27000, 2000, "BTN", 5, False, 4, {"eff": 60000}
            ),
            ("raise", "AKo BTN 3bet", 30000),
        )

    def test_station_raiser_meets_aqs_3bet_and_calls(self):
        for hole in (
            ["Ah", "Qh"],
            ["Ah", "Qd"],
            ["Ah", "Jh"],
            ["Kh", "Qh"],
        ):
            with self.subTest(hole=hole):
                action, why, size = preflop.preflop(
                    hole, 6000, 2000, "CO", 5, 9000, {"villain": "station"}
                )
                if hole == ["Ah", "Qh"]:
                    self.assertEqual((action, size), ("raise", 18000))
                    self.assertIn("3bet vs station", why)
                else:
                    self.assertEqual((action, size), ("call", 0))
                    self.assertIn(preflop.STATION_CALL, why)
                self.assertEqual(
                    preflop.preflop(hole, 6000, 2000, "CO", 5, 9000)[:1],
                    ("raise",) if hole == ["Ah", "Qh"] else ("call",),
                )
                self.assertEqual(
                    preflop.preflop(
                        hole, 6000, 2000, "CO", 5, 9000, {"villain": "reg"}
                    )[0],
                    "call",
                )
        self.assertEqual(
            preflop.preflop(
                ["Th", "Td"],
                10000,
                2000,
                "CO",
                5,
                13000,
                {
                    "villain": "station",
                    "single_raise": True,
                    "top_bet_high": 10000,
                    "other_bets_low": 3000,
                },
            )[0],
            "call",
        )
        self.assertEqual(
            preflop.preflop(
                ["Th", "Td"], 22000, 2000, "CO", 5, 25000, {"villain": "station"}
            )[0],
            "fold",
        )

    def test_middle_pair_bets_thin_into_a_station_on_the_river(self):
        hole, board = ["Jh", "9h"], ["Kc", "9d", "4s", "2h", "7c"]
        self.assertEqual(
            st.postflop(hole, board, 0, 20000, False, 1, {"villain": "station"}),
            ("raise", "pair_mid river wet vs1 station thin value", 6666),
        )
        for opponents, ctx, river in (
            (1, None, "7c"),
            (2, {"villain": "station"}, "7c"),
            (
                1,
                {"villain": "station"},
                "4c",
            ),
        ):
            with self.subTest(opponents=opponents, ctx=ctx, river=river):
                self.assertEqual(
                    st.postflop(
                        hole, board[:4] + [river], 0, 20000, False, opponents, ctx
                    )[0],
                    "check",
                )


class TestLiveHands20261022(unittest.TestCase):
    def test_full_house_on_a_paired_board_raises_the_river(self):
        self.assertEqual(
            st.decide(
                ["8h", "8c"],
                ["9c", "2d", "2c", "7h", "8d"],
                10500,
                112500,
                2000,
                "BTN",
                5,
                True,
                2,
            ),
            ("raise", "strong river dry vs2 river raise for value pot-sized", 67500),
        )
        self.assertEqual(
            st.decide(
                ["Ah", "9h"],
                ["9c", "2d", "5c", "7h", "2s"],
                10500,
                112500,
                2000,
                "BTN",
                5,
                True,
                2,
            )[0],
            "call",
        )

    def test_top_pair_value_bet_against_a_short_stack_stays_bounded(self):
        board = ["Th", "Qh", "8d", "2d"]
        self.assertEqual(
            st.decide(
                ["Qd", "Jd"],
                board,
                0,
                68950,
                2000,
                "SB",
                5,
                False,
                1,
                ctx={"eff": 10125},
            ),
            ("raise", "pair_top turn wet vs1 outs12 value", 5062),
        )

    """Spots from the 25/50 session on 2026-10-22 (bot.log 14:09-14:24)."""

    def test_late_position_isolates_one_step_tighter(self):
        self.assertEqual(st.decide(["Ks", "Tc"], [], 50, 125, 50, "CO", 5)[0], "fold")
        self.assertEqual(
            st.decide(["Ah", "9d"], [], 2000, 4995, 2000, "BTN", 5)[0], "fold"
        )
        self.assertEqual(
            st.decide(["Ah", "Td"], [], 2000, 4995, 2000, "BTN", 5),
            ("raise", "ATo BTN", 10000),
        )
        self.assertEqual(st.decide(["5s", "3s"], [], 50, 175, 50, "BTN", 5)[0], "fold")

    def test_isolation_range_stays_tight_where_it_should(self):
        self.assertEqual(st.decide(["As", "3d"], [], 50, 125, 50, "CO", 5)[0], "fold")
        self.assertEqual(st.decide(["Ks", "Tc"], [], 50, 125, 50, "MP", 5)[0], "fold")
        self.assertEqual(st.decide(["Ks", "Tc"], [], 50, None, 50, "CO", 5)[0], "fold")

    def test_flush_draw_overcard_bonus_depends_on_opponent_count(self):
        action, why, _ = st.decide(
            ["Ks", "Qs"], ["4s", "Tc", "2s"], 406, 1615, 50, "CO", 5, True, 3
        )
        self.assertEqual(action, "call")
        self.assertIn(facing_bet.MULTIWAY_FLOP_DRAW, why)
        self.assertNotIn("draw13", why)
        action, why, _ = st.decide(
            ["Js", "9s"], ["4s", "Tc", "2s"], 406, 1615, 50, "CO", 5, True, 3
        )
        self.assertEqual(action, "fold")
        self.assertNotIn("draw11", why)
        action, why, _ = st.decide(
            ["Ks", "Qs"], ["4s", "Tc", "2s"], 406, 1615, 50, "CO", 5, True, 1
        )
        self.assertEqual(action, "call")
        self.assertIn("draw13", why)

    def test_middle_pair_calls_one_half_pot_bet(self):
        args = (["Ah", "Td"], ["Ts", "Qs", "2h"])
        self.assertEqual(st.decide(*args, 7500, 22450, 2000, "BB", 5)[0], "call")
        self.assertEqual(st.decide(*args, 12000, 27000, 2000, "BB", 5)[0], "fold")
        self.assertEqual(
            hand_eval.classify(["9s", "9d"], ["Tc", "6h", "6c"]), "pair_mid"
        )

    def test_middle_pair_stays_cautious(self):
        hole, board = ["Ah", "Td"], ["Ts", "Qs", "2h"]
        river = board + ["4c", "7d"]
        self.assertEqual(st.postflop(hole, river, 50, 150, False, 1)[0], "fold")
        self.assertEqual(st.postflop(hole, board, 50, 150, False, 3)[0], "fold")
        self.assertEqual(st.postflop(hole, board, 0, 100, False, 1)[0], "check")
        self.assertEqual(hand_eval.classify(["8h", "4d"], ["Ts", "Qs", "8c"]), "weak")
        self.assertEqual(hand_eval.classify(["5h", "5d"], ["Ts", "Qs", "8h"]), "weak")
        self.assertEqual(
            st.postflop(hole, ["Ts", "Qs", "2s"], 50, 150, False, 1)[0], "fold"
        )

    def test_all_in_call_on_the_flop_sees_two_cards(self):
        args = (["Ah", "2h"], ["Kh", "7h", "Kd"], 300, 900, False, 1)
        self.assertEqual(st.postflop(*args, ctx={"eff": 300, "bb": 10})[0], "call")
        self.assertEqual(st.postflop(*args, ctx={"eff": 3000, "bb": 10})[0], "call")
        deep = (["Ah", "2h"], ["Kh", "7h", "Kd"], 350, 950, False, 1)
        self.assertEqual(st.postflop(*deep, ctx={"eff": 3000, "bb": 10})[0], "fold")


class TestAggression20261107(unittest.TestCase):
    def test_aqo_no_longer_3bets_an_unknown_raiser(self):
        self.assertEqual(
            st.decide(["Ac", "Qh"], [], 12505, 22450, 5000, "SB", 5)[0], "fold"
        )
        station = {"villain": "station"}
        action, why, _ = st.decide(
            ["Ac", "Qh"], [], 12505, 22450, 5000, "SB", 5, ctx=station
        )
        self.assertEqual(action, "call")
        self.assertIn(preflop.STATION_CALL, why)

    def test_3bet_stays_off_against_nit_and_above_the_limit(self):
        nit = {"villain": "nit"}
        self.assertEqual(
            st.decide(["Ac", "Qh"], [], 12505, 22450, 5000, "SB", 5, ctx=nit)[0], "fold"
        )
        self.assertEqual(
            st.decide(["Ac", "Qh"], [], 22500, 37450, 5000, "BTN", 5)[0], "fold"
        )

    def test_isolation_over_one_limper_is_5bb(self):
        self.assertEqual(
            st.decide(["Ks", "Js"], [], 5000, 12450, 5000, "BTN", 5)[::2],
            ("raise", 25000),
        )
        self.assertEqual(
            st.decide(["Ks", "Kd"], [], 5000, 7495, 5000, "MP", 5)[::2],
            ("raise", 15000),
        )

    def test_top_pair_bets_a_paired_river_heads_up_only_against_a_maniac(self):
        board = ["4s", "7h", "Qd", "Ad", "7s"]
        ctx = {"eff": 215500, "bb": 5000}
        self.assertEqual(
            st.postflop(["Ac", "9d"], board, 0, 117500, True, 1, dict(ctx))[0], "check"
        )
        action, why, size = st.postflop(
            ["Ac", "9d"], board, 0, 117500, True, 1, {**ctx, "villain": "maniac"}
        )
        self.assertEqual((action, size), ("raise", 58750))
        self.assertIn("thin value", why)

    def test_paired_river_stays_a_check_where_it_should(self):
        paired = ["4s", "7h", "Qd", "Ad", "7s"]
        for hole, board, opponents, ctx in (
            (["Ac", "9d"], paired, 2, {}),
            (["Ac", "9d"], paired, 1, {"villain": "nit"}),
            (["Ac", "9d"], paired, 1, {"villain": "reg"}),
            (["Ah", "9c"], ["2h", "7h", "Qh", "Ad", "7s"], 1, {}),
            (["Ks", "Kh"], ["3h", "3s", "9h", "5s", "4h"], 2, {}),
        ):
            with self.subTest(hole=hole, board=board, ctx=ctx):
                self.assertEqual(
                    st.postflop(hole, board, 0, 117500, True, opponents, ctx)[0],
                    "check",
                )

    def test_a_cancelled_panel_does_not_retry_the_bluff(self):
        self.assertEqual(
            st.postflop(
                ["Ah", "Kd"],
                ["9h", "9c", "3s"],
                0,
                11950,
                True,
                1,
                {"raised_this_street": True},
            )[0],
            "check",
        )

    def test_big_bluff_never_goes_all_in(self):
        action, _, size = st.postflop(
            ["Ah", "Kd"], ["9h", "9c", "3s"], 0, 11950, True, 1, {"eff": 10000}
        )
        self.assertEqual((action, size), ("raise", 5000))
        self.assertEqual(limits.bluff_limit(10000, None), 5000)
        self.assertEqual(limits.bluff_limit(None, 8000), 4000)
        self.assertIsNone(limits.bluff_limit(None, None))

    def test_big_bluff_checks_without_a_positive_stack_limit(self):
        for ctx in ({}, {"eff": None, "eff_low": None}, {"eff": 1}):
            with self.subTest(ctx=ctx):
                action, _, size = st.postflop(
                    ["Ah", "Kd"], ["9h", "9c", "3s"], 0, 30000, True, 1, ctx
                )
                self.assertEqual((action, size), ("check", 0))

    def test_big_bluff_uses_a_remembered_stack_lower_bound(self):
        action, _, size = st.postflop(
            ["Ah", "Kd"],
            ["9h", "9c", "3s"],
            0,
            30000,
            True,
            1,
            {"eff": None, "eff_low": 20000},
        )
        self.assertEqual((action, size), ("raise", 10000))


class TestAuditFixes20261107(unittest.TestCase):
    def test_ak_calls_a_tiny_price_multiway(self):
        action, why, _ = st.decide(
            ["Ac", "Kh"],
            ["2h", "4h", "Qd"],
            12600,
            504500,
            5000,
            "BTN",
            5,
            aggressor=True,
            opponents=2,
        )
        self.assertEqual(action, "call")
        self.assertIn("cheap", why)

    def test_cheap_call_needs_a_hand_and_the_price(self):
        flop = ["2h", "4h", "Qd"]
        self.assertEqual(
            st.decide(["Jc", "9d"], flop, 12600, 504500, 5000, "BTN", 5, opponents=2)[
                0
            ],
            "fold",
        )
        self.assertEqual(
            st.decide(["Ac", "Kh"], flop, 50000, 504500, 5000, "BTN", 5, opponents=2)[
                0
            ],
            "fold",
        )

    def test_cheap_call_on_the_river_needs_a_pair(self):
        river = ["2h", "4h", "Qd", "3d", "7c"]
        self.assertEqual(
            st.decide(["Ac", "Kh"], river, 12600, 504500, 5000, "BTN", 5, opponents=2)[
                0
            ],
            "fold",
        )
        self.assertEqual(
            st.decide(["7d", "6c"], river, 12600, 504500, 5000, "BTN", 5, opponents=2)[
                0
            ],
            "call",
        )

    def test_blind_rounding_does_not_fold_kqs_in_the_sb(self):
        reg = {"villain": "reg"}
        for facing in (20000, 20005):
            self.assertEqual(
                st.decide(["Kh", "Qh"], [], facing, 57450, 5000, "SB", 5, ctx=reg)[0],
                "call",
            )

    def test_a_real_raise_above_the_limit_still_folds(self):
        self.assertEqual(
            st.decide(["Kh", "Qh"], [], 22500, 57450, 5000, "SB", 5)[0], "fold"
        )


class TestLiveHands20261113(unittest.TestCase):
    """Agreed 13.11: top pair three-way on wet boards, overpair on a low paired river."""

    def test_live_qq_four_way_wet_board_and_low_paired_river(self):
        ctx = {"eff": None, "eff_low": 54350, "bb": 500}
        hole = ["Qd", "Qc"]
        for board, opponents, why in (
            (["9c", "8h", "3c"], 3, "pair_top flop wet vs3 value"),
            (["9c", "8h", "3c", "2h"], 3, "pair_top turn wet vs3 value"),
            (
                ["9c", "8h", "3c", "2h", "2d"],
                2,
                "pair_scary river dry vs2 low paired river thin value",
            ),
        ):
            with self.subTest(board=board):
                self.assertEqual(
                    st.decide(
                        hole, board, 0, 5995, 500, "CO", 5, True, opponents, dict(ctx)
                    ),
                    ("raise", why, 2997),
                )

    def test_live_t9_top_pair_bets_a_wet_flop_three_way(self):
        self.assertEqual(
            st.decide(
                ["Th", "9h"],
                ["Td", "5c", "8d"],
                0,
                5835,
                200,
                "SB",
                5,
                True,
                3,
                {"eff": 36650, "bb": 200},
            ),
            ("raise", "pair_top flop wet vs3 value", 2917),
        )

    def test_straight_ready_wet_flop_three_way_bets_only_an_overpair(self):
        ctx = {"bb": 100}
        for hole, board, action in (
            (["Kc", "Jh"], ["Jd", "Tc", "9h"], "check"),
            (["Ts", "6h"], ["3h", "6s", "2c"], "check"),
            (["Qc", "Qh"], ["Jd", "Tc", "9h"], "raise"),
            (["Th", "9h"], ["Td", "5c", "8d"], "raise"),
        ):
            with self.subTest(hole=hole, board=board):
                self.assertEqual(
                    st.decide(hole, board, 0, 6000, 100, "BTN", 5, True, 3, dict(ctx))[
                        0
                    ],
                    action,
                )

    def test_low_paired_river_is_narrow(self):
        qq = ["Qd", "Qc"]
        self.assertTrue(hand_eval.low_paired_river(qq, ["9c", "8h", "3c", "2h", "2d"]))
        for board in (
            ["9c", "8h", "3c", "2h", "9d"],
            ["8c", "8h", "3c", "2h", "8d"],
            ["9c", "8h", "2c", "2h", "2d"],
            ["9c", "8h", "8c", "2h", "2d"],
            ["9c", "8h", "3c", "2c", "2d"],
            ["9c", "8h", "7c", "6h", "6d"],
            ["Kc", "8h", "3c", "2h", "2d"],
        ):
            with self.subTest(board=board):
                self.assertFalse(hand_eval.low_paired_river(qq, board))
        self.assertFalse(
            hand_eval.low_paired_river(["Kd", "Qc"], ["9c", "8h", "3c", "2h", "2d"])
        )

    def test_low_paired_river_never_bets_into_a_regular_or_three(self):
        board = ["9c", "8h", "3c", "2h", "2d"]
        ctx = {"eff": 54350, "bb": 500}
        self.assertEqual(
            st.decide(["Qd", "Qc"], board, 0, 5995, 500, "CO", 5, True, 3, dict(ctx))[
                0
            ],
            "check",
        )
        self.assertEqual(
            st.decide(
                ["Qd", "Qc"],
                board,
                0,
                5995,
                500,
                "CO",
                5,
                True,
                1,
                dict(ctx, villain="reg"),
            )[0],
            "check",
        )
        self.assertEqual(
            st.decide(
                ["Qd", "Qc"],
                board,
                0,
                5995,
                500,
                "CO",
                5,
                True,
                1,
                dict(ctx, villain="nit"),
            )[0],
            "check",
        )

    def test_low_paired_river_two_way_bets_half_pot_whatever_the_villain(self):
        board = ["9c", "8h", "3c", "2h", "2d"]
        for villain in (None, "station", "maniac"):
            with self.subTest(villain=villain):
                self.assertEqual(
                    st.decide(
                        ["Qd", "Qc"],
                        board,
                        0,
                        6000,
                        500,
                        "CO",
                        5,
                        True,
                        2,
                        {"eff": 54350, "bb": 500, "villain": villain},
                    )[2],
                    3000,
                )

    def test_weak_kicker_against_the_raiser_keeps_its_old_lines(self):
        ctx = {"bb": 100, "villain_raised_preflop": True}
        hole = ["Ac", "Ts"]
        cases = (
            (
                ["Ad", "9h", "8h"],
                ("check", "pair_top flop wet vs3 weak kicker vs raiser", 0),
            ),
            (
                ["Ad", "9h", "8h", "2c"],
                ("check", "pair_top turn wet vs3 weak kicker vs raiser", 0),
            ),
            (
                ["Ad", "9c", "2h"],
                ("raise", "pair_top flop dry vs3 weak kicker vs raiser", 2000),
            ),
        )
        for board, expected in cases:
            with self.subTest(board=board):
                self.assertEqual(
                    st.decide(hole, board, 0, 6000, 100, "BB", 5, False, 3, dict(ctx)),
                    expected,
                )
        self.assertEqual(
            st.decide(
                hole,
                ["Ad", "9c", "2h", "7s"],
                0,
                6000,
                100,
                "BB",
                5,
                False,
                3,
                dict(ctx),
            )[0],
            "raise",
        )


class TestReraiseShoveAndPairCalls20261118(unittest.TestCase):
    """Agreed 2026-11-18: re-raised AA/KK shove; TT/JJ call a raise except a maniac's."""

    def live(self, hole, pos, call, pot, bb, **ctx):
        context = dict(aggressor=True, eff=None, live_behind=0, opponents=1)
        context.update(ctx)
        return preflop.preflop(hole, call, bb, pos, 5, pot, context)

    def test_live_aces_shove_instead_of_4bet_or_call(self):
        self.assertEqual(
            self.live(
                ["As", "Ah"], "MP", 7505, 14950, 1000, eff_low=46646, shown_call=10500
            ),
            ("allin", "AA MP vs reraise shove", 46646),
        )
        self.assertEqual(
            self.live(
                ["As", "Ad"], "CO", 7505, 14950, 1000, eff_low=206495, shown_call=10500
            )[:1],
            ("allin",),
        )
        self.assertEqual(
            self.live(
                ["Ah", "Ac"],
                "MP",
                4485,
                9475,
                500,
                eff=92745,
                villain="station",
                shown_call=5980,
            ),
            ("allin", "AA MP vs reraise shove", 92745),
        )
        self.assertEqual(
            self.live(
                ["Ad", "Ac"],
                "CO",
                6415,
                12350,
                500,
                eff_low=66945,
                villain="station",
                opponents=3,
            )[:1],
            ("allin",),
        )
        self.assertEqual(
            self.live(["Kh", "Kd"], "CO", 6415, 12350, 500, eff_low=66945)[0], "allin"
        )

    def test_shove_keeps_the_old_line_without_proof(self):
        aces = (["As", "Ah"], "MP", 7505, 14950, 1000)
        for ctx in (
            dict(),
            dict(eff_low=46646, villain_allin=True),
            dict(eff_low=46646, four_bet_current=False),
            dict(eff_low=46646, pots={"reasons": ["pot_mismatch"]}),
        ):
            with self.subTest(ctx=ctx):
                self.assertNotIn("shove", self.live(*aces, **ctx)[1])

    def test_queens_and_ace_king_keep_the_4bet(self):
        for hole in (["Qs", "Qh"], ["Ah", "Kd"], ["Ah", "Kh"]):
            with self.subTest(hole=hole):
                action, why, _ = self.live(
                    hole, "MP", 7505, 14950, 1000, eff_low=206495
                )
                self.assertEqual((action, why.split()[-1]), ("raise", "4bet"))

    def test_an_unraised_first_raise_is_still_a_3bet(self):
        self.assertEqual(
            preflop.preflop(
                ["As", "Ah"], 2005, 1000, "BB", 5, 3995, {"eff_low": 197495}
            )[0],
            "raise",
        )

    def test_tt_jj_call_a_raise(self):
        live = preflop.preflop(
            ["Td", "Tc"],
            2005,
            1000,
            "BB",
            5,
            3995,
            {"villain": "station", "eff_low": 197495, "shown_call": 3000},
        )
        self.assertEqual(live[0], "call")
        for hole in (["Jh", "Jd"], ["Th", "Td"]):
            for pos in ("MP", "CO", "BTN", "SB", "BB"):
                for villain in (None, "station"):
                    with self.subTest(hole=hole, pos=pos, villain=villain):
                        action = preflop.preflop(
                            hole, 6000, 2000, pos, 5, 9000, {"villain": villain}
                        )[0]
                        self.assertEqual(action, "call")
                with self.subTest(hole=hole, pos=pos, villain="maniac"):
                    action, why, _ = preflop.preflop(
                        hole, 6000, 2000, pos, 5, 9000, {"villain": "maniac"}
                    )
                    self.assertEqual(action, "raise")
                    self.assertIn("3bet vs maniac", why)


if __name__ == "__main__":
    unittest.main()
