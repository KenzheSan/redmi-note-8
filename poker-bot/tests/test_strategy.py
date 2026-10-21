"""Decision rules. Pure functions only: no phone, no screen."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from pokerbot.poker import hand_codes, ranges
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
        # Percent of all 1326 combos, as published by the source charts.
        expected = {"UTG": 12.5, "MP": 14.0, "CO": 23.4, "BTN": 40.0, "SB": 22.5}
        for pos, pct in expected.items():
            self.assertAlmostEqual(
                combos(ranges.OPEN_6MAX[pos]) / 1326 * 100, pct, delta=0.1, msg=pos
            )


class TestPreflop(unittest.TestCase):
    def act(self, hole, call, pos, pot, bb=10, size=5):
        return st.preflop(hole, call, bb, pos, size, pot)[0]

    def test_open_by_position(self):
        self.assertEqual(self.act(["Ah", "5h"], 10, "BTN", 30), "raise")
        self.assertEqual(self.act(["Ah", "5h"], 10, "UTG", 30), "fold")

    def test_limp_speculative(self):
        self.assertEqual(self.act(["7c", "6c"], 10, "UTG", 40), "call")
        self.assertEqual(self.act(["Td", "4s"], 10, "CO", 15), "fold")

    def test_big_blind_unraised_never_folds(self):
        self.assertEqual(self.act(["Js", "4c"], 0, "BB", 50), "check")
        self.assertEqual(self.act(["Kh", "Qd"], 0, "BB", 40), "raise")

    def test_big_blind_vs_min_raise_is_a_raise(self):
        # Review fix: a min-raise costs the BB exactly 1bb; must not be treated as a limp.
        self.assertEqual(self.act(["Ks", "9s"], 10, "BB", 35), "call")
        self.assertEqual(self.act(["Ks", "9s"], 20, "BB", 45), "call")
        self.assertEqual(self.act(["7s", "2d"], 10, "BB", 35), "fold")
        self.assertEqual(self.act(["Qs", "Qd"], 10, "BB", 35), "raise")

    def test_vs_big_raise(self):
        self.assertEqual(self.act(["9d", "8h"], 518, "CO", 600), "fold")
        self.assertEqual(self.act(["Ah", "Kd"], 600, "CO", 650), "raise")
        self.assertEqual(self.act(["As", "6s"], 600, "SB", 1210), "fold")

    def test_isolation_size(self):
        self.assertEqual(ranges.iso_size(10, 0), 30)
        self.assertEqual(ranges.iso_size(10, 2), 50)

    def test_unknown_position_uses_base_chart(self):
        self.assertEqual(self.act(["Kd", "2s"], 10, None, 25), "fold")
        self.assertEqual(self.act(["Ah", "Kd"], 10, None, 25), "raise")


class TestClassify(unittest.TestCase):
    def test_made_hands(self):
        self.assertEqual(st.classify(["5h", "5d"], ["5c", "Kd", "2s"]), "strong")
        self.assertEqual(st.classify(["Ah", "Kd"], ["Kc", "7d", "2s"]), "pair_top")
        self.assertEqual(st.classify(["Qs", "Qd"], ["Jc", "7d", "2s"]), "pair_top")
        self.assertEqual(st.classify(["6s", "6h"], ["3d", "Js", "Kd"]), "weak")

    def test_board_pair_is_not_our_two_pair(self):
        self.assertEqual(st.classify(["As", "2c"], ["Kd", "Kh", "7c"]), "weak")

    def test_draws(self):
        self.assertEqual(st.classify(["Ah", "2h"], ["Kh", "7h", "3d"]), "draw")
        self.assertEqual(st.classify(["9c", "8d"], ["7h", "6s", "2c"]), "draw")

    def test_beating_a_board_straight_or_flush(self):
        self.assertEqual(
            st.classify(["Ts", "Jc"], ["5h", "6d", "7s", "8c", "9h"]), "strong"
        )  # higher straight
        self.assertEqual(
            st.classify(["Jc", "2d"], ["5h", "6d", "7s", "8c", "9h"]), "weak"
        )  # plays the board
        self.assertEqual(
            st.classify(["Ah", "2c"], ["3h", "7h", "9h", "Jh", "Kh"]), "strong"
        )  # nut flush
        self.assertEqual(
            st.classify(["Qh", "2c"], ["3h", "7h", "9h", "Jh", "Kh"]), "pair_top"
        )
        self.assertEqual(
            st.classify(["Kd", "Qc"], ["As", "Ah", "Ac", "Ad", "2s"]), "weak"
        )  # kicker to quads
        self.assertEqual(
            st.postflop(
                ["Ts", "Jc"], ["5h", "6d", "7s", "8c", "9h"], 100, 400, False, 1
            )[0],
            "call",
        )

    def test_one_card_straight_or_flush_is_medium(self):
        # Review fix: four to a flush/straight on board, we only add one low card.
        self.assertEqual(
            st.classify(["3h", "9c"], ["Ah", "Kh", "8h", "2h"]), "pair_top"
        )
        self.assertEqual(
            st.classify(["9c", "2d"], ["5h", "6s", "7d", "8c"]), "pair_top"
        )
        self.assertEqual(st.classify(["Ah", "3h"], ["Kh", "Qh", "8h", "2h"]), "strong")
        self.assertEqual(st.classify(["9h", "4h"], ["Ah", "Kh", "8h", "2c"]), "strong")
        self.assertEqual(st.classify(["9c", "Td"], ["6s", "7d", "8c", "2h"]), "strong")


class TestPostflop(unittest.TestCase):
    def test_cbet_heads_up_only_as_aggressor(self):
        board = ["Qs", "4h", "4d"]
        self.assertEqual(st.postflop(["Ks", "Jc"], board, 0, 90, True, 1)[0], "raise")
        self.assertEqual(st.postflop(["Ks", "Jc"], board, 0, 90, True, 3)[0], "check")
        self.assertEqual(st.postflop(["Ks", "Jc"], board, 0, 90, False, 1)[0], "check")

    def test_value_bets(self):
        action, _, size = st.postflop(
            ["5h", "5d"], ["5c", "Kd", "2s"], 0, 200, False, 3
        )
        self.assertEqual((action, size), ("raise", 150))
        action, _, size = st.postflop(
            ["Ah", "7h"], ["Ad", "9c", "4d"], 0, 200, False, 2
        )
        self.assertEqual(
            (action, size), ("raise", 150)
        )  # unknown: 3/4 pot like a station
        self.assertEqual(
            st.postflop(["Ah", "7h"], ["Ad", "9c", "4d", "2c", "Js"], 0, 200, False, 2)[
                0
            ],
            "check",
        )

    def test_facing_bets(self):
        self.assertEqual(
            st.postflop(["5h", "5d"], ["5c", "Kd", "2s"], 60, 200, False, 1)[0], "raise"
        )
        self.assertEqual(
            st.postflop(["Ah", "Kd"], ["Kc", "7d", "2s"], 300, 700, False, 1)[0], "call"
        )  # 300 into 400
        self.assertEqual(
            st.postflop(["Ah", "Kd"], ["Kc", "7d", "2s"], 1000, 1030, False, 1)[0],
            "fold",
        )  # overbet 1000 into 30
        # Flush draw (9 outs ~18%): 100 into 400 -> pot 500, price 16.7% call; 140 into 400 -> 20.6% fold.
        self.assertEqual(
            st.postflop(["Ah", "2h"], ["Kh", "7h", "3d"], 100, 500, False, 1)[0], "call"
        )
        self.assertEqual(
            st.postflop(["Ah", "2h"], ["Kh", "7h", "3d"], 140, 540, False, 1)[0], "fold"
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
        # Would c-bet, so must not pre-select Check/Fold.
        self.assertFalse(
            st.pre_check_fold(["Ks", "Jc"], ["Qs", "4h", "4d"], "BTN", 5, True, 1)
        )
        # Low dry board: no air c-bet, so Check/Fold may be pre-selected.
        self.assertTrue(
            st.pre_check_fold(["Ks", "Jc"], ["4s", "3s", "3h"], "BTN", 5, True, 1)
        )


class TestShortStack(unittest.TestCase):
    """Item 1: effective stack <= 12bb -> push/fold with All-in (allowed by the user)."""

    def act(self, hole, call, pos, eff, pot=15, bb=10):
        return st.preflop(hole, call, bb, pos, 5, pot, {"eff": eff})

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
        self.assertEqual(self.act(["Ts", "Td"], 30, "CO", 100)[0], "allin")  # re-shove
        self.assertEqual(self.act(["Ah", "Qd"], 30, "CO", 100)[0], "allin")
        self.assertEqual(self.act(["Ah", "Jd"], 30, "CO", 100)[0], "fold")

    def test_deep_stack_unchanged(self):
        self.assertEqual(self.act(["As", "4d"], 10, "UTG", 2000)[0], "fold")


class TestStackCommitment(unittest.TestCase):
    """Item 1: don't stack off with one pair; bets above half the stack become pot-sized."""

    def test_top_pair_never_more_than_third_of_stack(self):
        board = ["Kc", "7d", "2s"]  # 300 into 400 -> displayed pot 700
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
        )  # committed

    def test_big_bets_go_all_in(self):
        # Value bet 3/4 pot = 150 > half of a 200 stack -> All-in.
        self.assertEqual(
            st.postflop(
                ["5h", "5d"], ["5c", "Kd", "2s"], 0, 200, False, 1, {"eff": 200}
            )[0],
            "allin",
        )
        action, _, size = st.postflop(
            ["5h", "5d"], ["5c", "Kd", "2s"], 0, 200, False, 1, {"eff": 1000}
        )
        self.assertEqual((action, size), ("raise", 150))
        action, _, size = st.postflop(
            ["5h", "5d"], ["5c", "Kd", "2s"], 300, 600, False, 1, {"eff": 1000}
        )
        self.assertEqual((action, size), ("allin", 1000))  # 3x = 900 > half stack

    def test_unknown_stack_never_all_in(self):
        action, _, size = st.postflop(
            ["5h", "5d"], ["5c", "Kd", "2s"], 300, 600, False, 1, {"eff": None}
        )
        self.assertEqual((action, size), ("raise", 900))

    def test_deep_stack_one_pair_capped_at_40bb(self):
        board = [
            "Kc",
            "7d",
            "2s",
        ]  # bet 500 into 600 with 3000 behind: 1/3 stack would allow it, 40bb doesn't
        ctx = {"eff": 3000, "bb": 10}
        self.assertEqual(
            st.postflop(["Ah", "Kd"], board, 500, 1100, False, 1, ctx)[0], "fold"
        )
        self.assertEqual(
            st.postflop(["Ah", "Kd"], board, 350, 950, False, 1, ctx)[0], "call"
        )
        # Via decide(): bb is passed through automatically.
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
        self.assertEqual(st.outs(["Ah", "2h"], ["Kh", "7h", "3d"]), 9)  # flush draw
        self.assertEqual(st.outs(["9c", "8d"], ["7h", "6s", "2c"]), 8)  # open-ender
        self.assertEqual(st.outs(["9c", "8d"], ["Jh", "7s", "2c"]), 4)  # gutshot
        self.assertEqual(
            st.outs(["9h", "8h"], ["7h", "6h", "2c"]), 15
        )  # flush + open-ender
        self.assertEqual(
            st.outs(["Ah", "Kd"], ["7c", "4d", "2s"]), 0
        )  # overcards are not counted
        self.assertEqual(
            st.outs(["9c", "8d"], ["7h", "6s", "2c", "Jd", "Kh"]), 0
        )  # river

    def test_open_ender_price(self):
        hole, board = ["9c", "8d"], ["7h", "6s", "2c"]
        self.assertEqual(
            st.postflop(hole, board, 90, 490, False, 1)[0], "call"
        )  # 90 into 400: 15.5% <= 16%
        self.assertEqual(
            st.postflop(hole, board, 120, 520, False, 1)[0], "fold"
        )  # 120 into 400: 18.8% > 16%

    def test_gutshot_only_tiny_bets(self):
        hole, board = ["9c", "8d"], ["Jh", "7s", "2c"]
        self.assertEqual(st.postflop(hole, board, 30, 430, False, 1)[0], "call")  # 6.5%
        self.assertEqual(
            st.postflop(hole, board, 60, 460, False, 1)[0], "fold"
        )  # 11.5%

    def test_combo_draw_calls_bigger(self):
        self.assertEqual(
            st.postflop(["9h", "8h"], ["7h", "6h", "2c"], 250, 650, False, 1)[0], "call"
        )  # 27.8%


class TestTexture(unittest.TestCase):
    """Item 3: dry/wet c-bets, careful top pair on scary boards."""

    def test_classification(self):
        self.assertEqual(st.texture(["Ks", "7d", "2c"]), "dry")
        self.assertEqual(st.texture(["4s", "3s", "3h"]), "dry")  # paired
        self.assertEqual(st.texture(["9h", "8h", "6s"]), "wet")
        self.assertEqual(st.texture(["Kh", "7h", "2h"]), "wet")  # monotone
        self.assertEqual(st.texture(["Jd", "Tc", "9s"]), "wet")  # straight-ish

    def test_cbet_sizes(self):
        _, _, size = st.postflop(["Ah", "Qd"], ["Ks", "7d", "2c"], 0, 90, True, 1)
        self.assertEqual(size, 30)  # dry: 1/3 pot
        self.assertEqual(
            st.postflop(["As", "Qd"], ["9h", "8h", "6c"], 0, 90, True, 1)[0], "check"
        )  # wet, air
        action, _, size = st.postflop(["Ah", "Qh"], ["9h", "8h", "6c"], 0, 90, True, 1)
        self.assertEqual((action, size), ("raise", 60))  # wet with a draw: 2/3 pot

    def test_air_cbet_only_on_high_dry_boards(self):
        # Real hands ecbf3f69eeaf:7 and :14 (BTN, heads-up, Q-high dry flop): still c-bet 1/3.
        for hole, board, eff in (
            (["9s", "8d"], ["9c", "Qd", "3s"], 66700),
            (["Kh", "4h"], ["5h", "2d", "Qd"], 93900),
        ):
            self.assertEqual(
                st.decide(hole, board, 0, 14000, 2000, "BTN", 5, True, 1, {"eff": eff}),
                ("raise", "weak flop dry vs1 c-bet", 4666),
            )
        # Low dry boards hit loose callers: air and weak pairs check, draws still bet 1/3.
        for hole, board in (
            (["Ks", "Jc"], ["4s", "3s", "3h"]),
            (["As", "Kd"], ["8c", "4h", "2s"]),
            (["As", "5d"], ["8c", "5h", "2s"]),
        ):
            self.assertEqual(st.postflop(hole, board, 0, 90, True, 1)[0], "check")
        action, _, size = st.postflop(["7s", "6d"], ["8c", "5h", "2s"], 0, 90, True, 1)
        self.assertEqual((action, size), ("raise", 30))

    def test_top_pair_on_scary_board(self):
        board = ["Kh", "7h", "2h"]
        self.assertEqual(st.postflop(["Kd", "Qc"], board, 0, 200, False, 1)[0], "check")
        self.assertEqual(
            st.postflop(["Kd", "Qc"], board, 100, 300, False, 1)[0], "call"
        )  # 100 into 200
        self.assertEqual(
            st.postflop(["Kd", "Qc"], board, 150, 350, False, 1)[0], "fold"
        )  # 150 into 200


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

    def test_unknown_value_sizes_and_one_pair_stack_cap(self):
        hole, ctx = ["Ah", "7h"], {"eff": 86200}
        # Real hand from bot.log (SB, heads-up, we raised preflop): flop 2-9-A pays 3/4 pot vs unknown.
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
        # Same hand on the turn: 3/4 pot (45000) would cross half the stack, so it stops at 43100, not All-in.
        turn = ["2s", "9c", "Ad", "9h"]
        self.assertEqual(
            st.decide(hole, turn, 0, 60000, 2000, "SB", 5, True, 1, ctx),
            ("raise", "pair_top turn dry vs1 outs4 value", 43100),
        )
        # Stack no bigger than the pot: we're committed, the general All-in rule applies.
        self.assertEqual(
            st.decide(hole, turn, 0, 60000, 2000, "SB", 5, True, 1, {"eff": 50000})[0],
            "allin",
        )
        # A nit keeps 1/2 pot on the flop/turn.
        self.assertEqual(
            st.decide(
                hole, turn, 0, 60000, 2000, "SB", 5, True, 1, dict(ctx, villain="nit")
            )[2],
            30000,
        )
        # River: unknown stays at 1/2 pot; a station's 3/4 pot is capped at half the stack too.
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
            st.preflop(["Ah", "Jd"], 30, 10, "CO", 5, 45, {"villain": "nit"})[0], "fold"
        )
        self.assertEqual(
            st.preflop(["Ah", "Kd"], 30, 10, "CO", 5, 45, {"villain": "nit"})[0],
            "raise",
        )


if __name__ == "__main__":
    unittest.main()
