"""5-max preflop agreed with the user on 2026-10-26: positional opens, value 3-bets, no 3-bet bluffs."""

import unittest

from pokerbot.poker import ranges
from pokerbot.poker import strategy as st
from tests.test_strategy import combos

BB = 10


def act(hole, call, pos, pot, **ctx):
    """Preflop on a 5-seat table at blinds 5/10."""
    return st.preflop(hole, call, BB, pos, 5, pot, ctx)


class TestOpens(unittest.TestCase):
    def test_range_sizes(self):
        for pos, pct in (("MP", 16.4), ("CO", 24.6), ("BTN", 33.9), ("SB", 24.3)):
            with self.subTest(pos=pos):
                self.assertAlmostEqual(
                    combos(ranges.OPEN_5MAX[pos]) / 1326 * 100, pct, delta=0.1
                )

    def test_each_position_opens_its_own_range(self):
        for pos, hole, expected in (
            ("MP", ["6c", "6d"], "fold"),  # 22--66 excluded by the user on 2026-11-09
            ("MP", ["Ah", "5h"], "raise"),
            ("MP", ["Kd", "Jc"], "raise"),
            ("MP", ["Ad", "Tc"], "raise"),  # 17:57 ATo MP folded unopened
            ("MP", ["Ad", "9c"], "fold"),
            ("CO", ["Ah", "8s"], "raise"),  # 17:50 / 18:04 A8o CO folded
            ("CO", ["Kh", "8h"], "raise"),  # 18:12 K8s CO folded
            ("CO", ["Kd", "7d"], "fold"),
            ("CO", ["Ah", "2h"], "raise"),
            ("CO", ["Qd", "Tc"], "raise"),
            ("CO", ["8h", "7h"], "raise"),
            ("CO", ["7h", "6h"], "fold"),
            ("BTN", ["Kh", "8h"], "raise"),
            ("BTN", ["Ad", "8c"], "raise"),
            ("BTN", ["Kd", "9c"], "raise"),
            ("BTN", ["9s", "8d"], "raise"),  # BTN widened to ~34% (2026-10-26)
            ("BTN", ["Ad", "6s"], "raise"),  # 18:10 A6o BTN folded
            ("BTN", ["Tc", "8s"], "raise"),  # 17:50 T8o BTN folded
            ("BTN", ["9d", "7s"], "fold"),
            ("BTN", ["5h", "4h"], "fold"),
            ("SB", ["Ad", "8c"], "raise"),
            ("SB", ["Qh", "8h"], "fold"),
        ):
            with self.subTest(pos=pos, hole=hole):
                self.assertEqual(act(hole, 10, pos, 15)[0], expected)

    def test_open_size_is_unchanged(self):
        self.assertEqual(act(["7c", "7d"], 10, "MP", 15), ("raise", "77 MP", 30))

    def test_isolation_is_one_step_tighter(self):
        # One limper (pot 25): BTN isolates with the CO range, CO and SB with the MP range.
        self.assertEqual(act(["Ah", "9d"], 10, "BTN", 25), ("raise", "A9o BTN", 50))
        self.assertEqual(act(["Kh", "8h"], 10, "BTN", 25)[0], "fold")
        self.assertEqual(act(["Qd", "Tc"], 10, "CO", 25)[0], "fold")
        self.assertEqual(act(["7c", "7d"], 10, "CO", 25)[0], "raise")
        self.assertEqual(act(["Ad", "8c"], 5, "SB", 25)[0], "fold")

    def test_big_blind_raises_limpers_with_the_mp_range(self):
        self.assertEqual(act(["7c", "7d"], 0, "BB", 30)[0], "raise")
        self.assertEqual(act(["6c", "6d"], 0, "BB", 30)[0], "check")
        self.assertEqual(act(["Kh", "9h"], 0, "BB", 30)[0], "check")


class TestVsRaise(unittest.TestCase):
    def test_value_3bets_and_sizes(self):
        # A 3bb open: BTN calls 30 and 3-bets x3; the blinds (posted 5 / 10) 3-bet x4.
        self.assertEqual(act(["Qh", "Qd"], 30, "BTN", 45), ("raise", "QQ BTN 3bet", 90))
        self.assertEqual(act(["Ah", "Kd"], 25, "SB", 45), ("raise", "AKo SB 3bet", 120))
        self.assertEqual(act(["Jh", "Jd"], 20, "BB", 45), ("raise", "JJ BB 3bet", 120))
        self.assertEqual(act(["Ah", "Qh"], 30, "BTN", 45)[0], "raise")
        # Against an unknown raiser CO 3-bets them for value too (agreed 2026-11-07); a regular gets a call.
        self.assertEqual(act(["Jh", "Jd"], 30, "CO", 45)[0], "raise")
        self.assertEqual(act(["Ah", "Qh"], 30, "CO", 45)[0], "raise")
        reg = st.preflop(["Jh", "Jd"], 30, 10, "CO", 5, 45, {"villain": "reg"})
        self.assertEqual(reg[0], "call")

    def test_calls_in_position(self):
        for hole, expected in (
            (["Ah", "Jd"], "call"),
            (["Th", "9h"], "call"),
            (["Ah", "9h"], "fold"),
            (["Kd", "Tc"], "fold"),
        ):
            with self.subTest(hole=hole):
                self.assertEqual(act(hole, 30, "BTN", 45)[0], expected)

    def test_small_blind_calls_tight(self):
        # TT and AJs 3-bet an unknown raiser since 2026-11-07, and still call a regular.
        for hole in (["Th", "Td"], ["Ah", "Jh"]):
            self.assertEqual(act(hole, 25, "SB", 45)[0], "raise")
            self.assertEqual(
                st.preflop(hole, 25, 10, "SB", 5, 45, {"villain": "reg"})[0], "call"
            )
        self.assertEqual(act(["Kh", "Jh"], 25, "SB", 45)[0], "fold")
        self.assertEqual(act(["5h", "5d"], 25, "SB", 45)[0], "fold")

    def test_big_blind_defends_by_raise_size(self):
        # Up to 2.5bb: the wide defence; a 3bb raise: the 15% range.
        self.assertEqual(act(["Kh", "9h"], 10, "BB", 35)[0], "call")
        self.assertEqual(act(["Kh", "9h"], 20, "BB", 45)[0], "fold")
        self.assertEqual(act(["Kh", "Th"], 20, "BB", 45)[0], "call")
        self.assertEqual(act(["9h", "8h"], 20, "BB", 45)[0], "call")

    def test_small_pairs_stay_excluded_against_raises_even_with_implied_odds(self):
        # The new limp window does not permit set-mining against a raise.
        self.assertEqual(act(["5h", "5d"], 40, "BTN", 55)[0], "fold")
        self.assertEqual(act(["5h", "5d"], 40, "BTN", 55, eff=600)[0], "fold")
        self.assertEqual(act(["5h", "5d"], 40, "BTN", 55, eff=599)[0], "fold")
        self.assertEqual(act(["5h", "5d"], 30, "BTN", 45)[0], "fold")

    def test_big_raises_still_fold_except_premiums(self):
        self.assertEqual(act(["Jh", "Jd"], 60, "BTN", 75)[0], "fold")
        self.assertEqual(act(["Kh", "Kd"], 60, "BTN", 75)[0], "raise")


class TestVs3Bet(unittest.TestCase):
    def test_jj_tt_aqs_call_a_3bet_in_position(self):
        for hole in (["Jh", "Jd"], ["Th", "Td"], ["Ah", "Qh"]):
            with self.subTest(hole=hole):
                self.assertEqual(act(hole, 60, "BTN", 135, aggressor=True)[0], "call")
                self.assertEqual(act(hole, 60, "MP", 135, aggressor=True)[0], "fold")
        self.assertEqual(act(["Ah", "Jh"], 60, "BTN", 135, aggressor=True)[0], "fold")
        # Above 10bb even JJ folds; premiums keep the 4-bet.
        self.assertEqual(act(["Jh", "Jd"], 110, "BTN", 185, aggressor=True)[0], "fold")
        self.assertEqual(act(["Ah", "Kd"], 60, "BTN", 135, aggressor=True)[0], "raise")


class TestOtherTablesKeepTheBlueChart(unittest.TestCase):
    def test_nine_seat_and_unknown_positions(self):
        self.assertEqual(st.preflop(["6c", "6d"], 10, BB, "CO", 9, 15)[0], "fold")
        self.assertEqual(st.preflop(["Ad", "Tc"], 10, BB, "MP", 9, 15)[0], "raise")
        self.assertEqual(act(["6c", "6d"], 10, None, 15)[0], "fold")


if __name__ == "__main__":
    unittest.main()
