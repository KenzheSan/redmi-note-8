"""Suited connectors and gappers overlimp on the CO/BTN behind limpers, never raising (agreed 2026-11-16).

The tight raise charts stay first. 13-16.11 the bot folded 10 such hands for one big blind in an unraised
limped pot (J9s, T8s, 64s x3, Q9s x2, 65s, 76s, 86s), while the cheap SB complete of 12 Nov won +29.3 BB
in 33 hands. The same window as the 22-66 overlimp applies, including depth for 20 calls; weak suited
aces stay out (A2-A9 lost 228 BB postflop 13-16.11)."""

import unittest

from pokerbot.poker import ranges
from pokerbot.poker import strategy as st

BB = 500


def act(hole, pos, pot, eff=None, eff_low=None, call=BB, **ctx):
    return st.decide(
        hole,
        [],
        call,
        pot,
        BB,
        pos,
        5,
        aggressor=False,
        ctx=dict(eff=eff, eff_low=eff_low, **ctx),
    )


class TestOverlimpSuited(unittest.TestCase):
    def test_real_folds_become_overlimps(self):
        # (time, hole, seat, pot with 1-2 limpers, proven depth) from history.jsonl.
        for hole, pos, pot, depth in (
            (["Jh", "9h"], "CO", 1250, 20500),  # 13.11 15:46, 41 BB
            (["Td", "8d"], "BTN", 1750, 91500),  # 13.11 16:08, 183 BB
            (["6s", "4s"], "CO", 1250, 108500),  # 13.11 16:24, 217 BB
            (["Qc", "9c"], "CO", 1250, 32500),  # 13.11 16:46, 65 BB
            (["7d", "6d"], "BTN", 1750, 21500),  # 15.11 15:55, 43 BB
            (["8s", "6s"], "BTN", 1750, 90000),  # 16.11 02:52, 180 BB
        ):
            with self.subTest(hole=hole, pos=pos):
                action, why, amount = act(hole, pos, pot, eff_low=depth)
                self.assertEqual((action, amount), ("call", 0))
                self.assertIn("overlimp suited", why)

    def test_remaining_replay_hands_and_the_depth_edge(self):
        # 14.11 00:02 65s BTN (190 BB) and 13.11 23:59 64s BTN (99 BB), two limpers each.
        for hole, depth in ((["6h", "5h"], 95000), (["6c", "4c"], 49500)):
            with self.subTest(hole=hole):
                self.assertEqual(act(hole, "BTN", 1750, eff_low=depth)[0], "call")
        # Exactly 20 calls of 500 is enough, one chip less is not.
        self.assertEqual(act(["6s", "4s"], "CO", 1250, eff=10000)[0], "call")
        self.assertEqual(act(["6s", "4s"], "CO", 1250, eff=9999)[0], "fold")

    def test_the_sb_complete_keeps_its_own_depth(self):
        # Review 2026-11-16: a full-BB SB call at 15 BB still completes (>12BB, not 20 calls).
        action, why, _ = act(["7h", "6h"], "SB", 1250, eff=7500, call=BB)
        self.assertEqual(action, "call")
        self.assertIn("limp complete", why)

    def test_the_raise_charts_keep_priority(self):
        # JTs is in the CO isolation chart and K9s in the BTN one: they still isolate.
        self.assertEqual(act(["Jh", "Th"], "CO", 1250, eff=50000)[0], "raise")
        self.assertEqual(act(["Kh", "9h"], "BTN", 1250, eff=50000)[0], "raise")

    def test_never_first_in_and_never_against_a_raise(self):
        # Unopened (blinds only) the CO open chart decides: 64s folds.
        self.assertEqual(act(["6s", "4s"], "CO", 750, eff=50000)[0], "fold")
        # A raise to 3 BB in front is not a limp.
        self.assertEqual(act(["6s", "4s"], "CO", 2250, eff=50000, call=1500)[0], "fold")

    def test_window_limits(self):
        hole = ["6s", "4s"]
        for kwargs in (
            dict(pos="CO", eff=9999),  # under 20 calls of 500
            dict(pos="CO", eff=None),  # depth unknown
            dict(pos="CO", eff=50000, villain="maniac"),
            dict(pos="MP", eff=50000),
            dict(pos="CO", eff=50000, limped_preflop=True),
        ):
            with self.subTest(**kwargs):
                pos = kwargs.pop("pos")
                self.assertEqual(act(hole, pos, 1250, **kwargs)[0], "fold")
        self.assertEqual(act(hole, "CO", 1250, eff=10000)[0], "call")

    def test_weak_suited_aces_and_offsuit_hands_stay_out(self):
        for hole in (["Ah", "3h"], ["Ah", "7h"], ["6s", "4d"], ["Qh", "Jd"]):
            with self.subTest(hole=hole):
                self.assertEqual(act(hole, "CO", 1250, eff=50000)[0], "fold")

    def test_playable_on_the_co_and_btn_only(self):
        self.assertTrue(st.playable_preflop(["6s", "4s"], "CO", 5, 50000, BB))
        self.assertTrue(st.playable_preflop(["6s", "4s"], "BTN", 5, 50000, BB))
        self.assertFalse(st.playable_preflop(["6s", "4s"], "MP", 5, 50000, BB))

    def test_list_holds_only_suited_hands(self):
        self.assertTrue(all(code.endswith("s") for code in ranges.OVERLIMP_SUITED))
        # Hands both isolation charts raise would be dead entries.
        both = ranges.ISO_5MAX["CO"] & ranges.ISO_5MAX["BTN"]
        self.assertFalse(ranges.OVERLIMP_SUITED & both)


if __name__ == "__main__":
    unittest.main()
