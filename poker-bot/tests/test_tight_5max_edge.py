"""5-max MP/CO/BTN raise first in or over limpers only with the tight core chart (agreed 2026-12-03).

13.11-03.12 the raises with hands of the positional charts outside the core (preflop.OPEN_RAISE) lost
-1.32 +- 0.98 BB per hand over 595 hands, while the core won +2.94. The edge now folds first in; behind
limpers the suited edge the CO/BTN used to isolate overlimps through the existing window, the offsuit
edge folds. The SB and the BB keep their charts."""

import unittest

from pokerbot.poker import hand_codes, preflop, ranges
from pokerbot.poker import strategy as st


def act(hole, pos, bb, pot, eff=None, eff_low=None, **ctx):
    """Unraised preflop at a 5-max table with one big blind to call."""
    call = bb // 2 if pos == "SB" else bb
    return st.decide(
        hole,
        [],
        call,
        pot,
        bb,
        pos,
        5,
        aggressor=False,
        ctx=dict(eff=eff, eff_low=eff_low, **ctx),
    )


class TestFirstInEdgeFolds(unittest.TestCase):
    def test_real_edge_opens_fold(self):
        for hole, pos, bb, pot, eff, eff_low, villain in (
            (["Kd", "Js"], "MP", 200, 300, 49150, 49150, None),
            (["Ad", "5d"], "MP", 500, 750, None, 34050, None),
            (["Kh", "Js"], "CO", 200, 300, 48550, 48550, None),
            (["Ah", "5h"], "CO", 500, 750, 21950, 21950, None),
            (["Ac", "9h"], "CO", 500, 750, 50750, 50750, None),
            (["Ts", "9s"], "CO", 500, 750, 69800, 69800, None),
            (["Ac", "4d"], "BTN", 500, 750, 28950, 28950, None),
            (["Kc", "7c"], "BTN", 500, 750, 30100, 30100, "station"),
            (["Ks", "9s"], "BTN", 500, 750, 81800, 81800, "station"),
        ):
            with self.subTest(hole=hole, pos=pos):
                action, _, amount = act(
                    hole, pos, bb, pot, eff, eff_low, villain=villain
                )
                self.assertEqual((action, amount), ("fold", 0))

    def test_core_opens_still_raise(self):
        for hole, pos, bb, pot, eff in (
            (["Ah", "8h"], "MP", 200, 300, 36950),
            (["Kc", "Qh"], "CO", 5000, 7495, 213500),
            (["Ah", "Tc"], "BTN", 500, 750, 84350),
        ):
            with self.subTest(hole=hole, pos=pos):
                self.assertEqual(act(hole, pos, bb, pot, eff, eff)[0], "raise")


class TestBehindLimpers(unittest.TestCase):
    def test_real_offsuit_edge_isolations_fold(self):
        for hole, pos, bb, pot, eff, eff_low in (
            (["Qs", "Th"], "BTN", 200, 500, 53450, 53450),
            (["Kc", "Js"], "CO", 500, 1245, None, 29900),
        ):
            with self.subTest(hole=hole, pos=pos):
                self.assertEqual(act(hole, pos, bb, pot, eff, eff_low)[0], "fold")

    def test_real_suited_edge_isolations_overlimp(self):
        for hole, pos, eff, eff_low, line in (
            (["Ah", "6h"], "BTN", 22050, 22050, "overlimp edge"),
            (["As", "5s"], "CO", 102500, 102500, "overlimp edge"),
            (["Th", "9h"], "CO", 45950, 45950, "overlimp edge"),
            (["9c", "8c"], "BTN", None, 100750, "overlimp edge"),
            (["Ks", "9s"], "BTN", None, 56450, "overlimp suited"),
        ):
            with self.subTest(hole=hole, pos=pos):
                action, why, amount = act(hole, pos, 500, 1245, eff, eff_low)
                self.assertEqual((action, amount), ("call", 0))
                self.assertIn(line, why)

    def test_the_overlimp_window_guards_the_edge(self):
        hole = ["As", "5s"]
        for kwargs in (
            dict(eff=None, eff_low=None),
            dict(eff=9999, eff_low=9999),
            dict(eff=102500, eff_low=102500, villain="maniac"),
            dict(eff=102500, eff_low=102500, limped_preflop=True),
        ):
            with self.subTest(**kwargs):
                self.assertEqual(act(hole, "CO", 500, 1245, **kwargs)[0], "fold")

    def test_suited_hands_the_co_folded_stay_folded(self):
        for hole in (["Ah", "7h"], ["Ah", "3h"], ["Kh", "8h"]):
            with self.subTest(hole=hole):
                self.assertEqual(act(hole, "CO", 500, 1245, 50000, 50000)[0], "fold")

    def test_core_isolations_keep_their_charts(self):
        self.assertEqual(act(["Ah", "Tc"], "BTN", 500, 1745, 84350, 84350)[0], "raise")
        self.assertEqual(act(["Ah", "Tc"], "CO", 500, 1745, 84350, 84350)[0], "fold")


def free(hole, pos, pot, eff_low):
    """A free preflop option at blinds 250/500, as on 03.12 03:41 (859f169a35eb:52)."""
    return st.decide(
        hole,
        [],
        0,
        pot,
        500,
        pos,
        5,
        aggressor=False,
        ctx=dict(eff=None, eff_low=eff_low, opponents=1, live_behind=0),
    )


class TestFreeOption(unittest.TestCase):
    def test_real_free_btn_option_checks_the_edge(self):
        self.assertEqual(free(["Ah", "5h"], "BTN", 995, 16813), ("check", "A5s BTN", 0))

    def test_the_big_blind_chart_cut_to_the_core_still_raises(self):
        for hole in (["Ah", "8h"], ["Ad", "Jc"], ["Kd", "Qc"]):
            for pos in ("MP", "CO", "BTN"):
                with self.subTest(hole=hole, pos=pos):
                    self.assertEqual(free(hole, pos, 995, 16813)[0], "raise")

    def test_no_new_raise_outside_the_big_blind_chart(self):
        self.assertEqual(free(["Ad", "Tc"], "MP", 1995, None)[0], "check")
        self.assertEqual(free(["Ad", "Tc"], "BTN", 995, 16813)[0], "check")
        self.assertEqual(free(["Kh", "Jd"], "BTN", 995, 16813)[0], "check")


class TestBlindsKeepTheirCharts(unittest.TestCase):
    def test_real_sb_isolation_still_raises(self):
        self.assertEqual(act(["Ad", "5d"], "SB", 500, 1745, None, 61350)[0], "raise")

    def test_big_blind_keeps_the_old_mp_isolation(self):
        self.assertEqual(
            preflop.preflop(["Kh", "Jd"], 0, 10, "BB", 5, 30, {})[0], "raise"
        )


CORE = hand_codes.expand("AA-77, A8s+, KTs+, QTs+, JTs, ATo+, KQo")


class TestCharts(unittest.TestCase):
    def test_late_seats_open_and_isolate_only_the_core(self):
        for pos in ("MP", "CO", "BTN"):
            with self.subTest(pos=pos):
                self.assertEqual(ranges.OPEN_5MAX[pos], CORE)
                self.assertLessEqual(ranges.ISO_5MAX[pos], CORE)
        self.assertEqual(preflop.OPEN_RAISE, CORE)

    def test_shared_charts_cannot_change_in_place(self):
        for chart in (ranges.OPEN_CORE, ranges.ISO_5MAX["CO"], preflop.OPEN_RAISE):
            self.assertIsInstance(chart, frozenset)

    def test_the_edge_overlimp_list_is_suited_and_outside_the_core(self):
        for pos, hands in ranges.OVERLIMP_EDGE.items():
            with self.subTest(pos=pos):
                self.assertIn(pos, ("CO", "BTN"))
                self.assertTrue(all(code.endswith("s") for code in hands))
                self.assertFalse(hands & preflop.OPEN_RAISE)
                self.assertFalse(hands & ranges.OVERLIMP_SUITED)


if __name__ == "__main__":
    unittest.main()
