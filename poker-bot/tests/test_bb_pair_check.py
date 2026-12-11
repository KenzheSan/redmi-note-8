"""77-99 in the big blind check behind two or more entrants (agreed with the user 2026-12-11).

Every hand is a real big-blind raise from the journal 13.11-11.12 (hand id, pot, bb, known depth). The
pool pays such a raise, we play it out of position and flop a set one time in eight; the guides raise
several limpers from the blinds with strong hands only."""

import unittest

from pokerbot.poker import preflop, rule_report
from pokerbot.poker import strategy as st


def free(hole, pot, bb, low, opponents=1, pos="BB", **ctx):
    ctx.setdefault("eff_low", low)
    return st.decide(hole, [], 0, pot, bb, pos, 5, False, opponents, ctx)


class TestPairsBehindLimpers(unittest.TestCase):
    def test_real_raises_become_checks(self):
        for hand_id, hole, pot, bb, opponents, low in (
            ("418dd840f198:21", ["9s", "9h"], 1495, 500, 2, 80538),
            ("6feb1005c792:46", ["8h", "8c"], 1500, 500, 2, 32201),
            ("4104a37ce935:135", ["7h", "7d"], 1745, 500, 2, 40701),
            ("3b503ec0168f:41", ["8h", "8d"], 3995, 1000, 3, 171495),
            ("f2116dd85c96:113", ["8s", "8d"], 2995, 1000, 2, 68537),
            ("6a80246919b4:270", ["8s", "8h"], 2495, 500, 4, 49101),
            ("6a80246919b4:456", ["9h", "9c"], 2500, 500, 4, 151313),
            ("9adec955c1f7:107", ["8s", "8d"], 3995, 1000, 3, 19546),
        ):
            with self.subTest(hand=hand_id):
                action, why, amount = free(hole, pot, bb, low, opponents)
                self.assertEqual((action, amount), ("check", 0))
                self.assertTrue(why.endswith(preflop.BB_PAIR_CHECK), why)

    def test_real_loose_table_raise_becomes_a_check(self):
        read = {"vpip": 0.9, "known": 4, "loose": 4, "nit": False, "reg": False}
        action, why, _ = free(["7h", "7c"], 4995, 1000, 80837, 4, table_read=read)
        self.assertEqual(action, "check", why)

    def test_one_entrant_keeps_the_raise(self):
        for hole, pot, bb, low in (
            (["7h", "7c"], 995, 500, 22451),
            (["9h", "9d"], 1250, 500, 80000),
        ):
            with self.subTest(pot=pot):
                self.assertEqual(free(hole, pot, bb, low)[0], "raise")

    def test_an_unread_pot_proves_no_single_entrant(self):
        for pot in (0, None):
            with self.subTest(pot=pot):
                self.assertEqual(free(["8h", "8d"], pot, 500, 80000)[0], "check")

    def test_other_hands_keep_their_big_blind_rule(self):
        for hole, expected in (
            (["Th", "Td"], "raise"),
            (["As", "Ah"], "raise"),
            (["Ad", "Jc"], "raise"),
            (["Kd", "Jc"], "raise"),
            (["Ts", "9s"], "raise"),
            (["6h", "6d"], "check"),
        ):
            with self.subTest(hole=hole):
                self.assertEqual(free(hole, 1995, 500, 80000, 3)[0], expected)

    def test_other_seats_keep_the_isolation(self):
        for pos in ("MP", "CO", "BTN", "SB"):
            with self.subTest(pos=pos):
                action = st.decide(
                    ["8h", "8d"],
                    [],
                    500,
                    1750,
                    500,
                    pos,
                    5,
                    False,
                    2,
                    {"eff_low": 80000},
                )[0]
                self.assertEqual(action, "raise")

    def test_a_raise_keeps_the_call(self):
        ctx = dict(eff_low=80000, single_raise=True)
        action = st.decide(["8h", "8d"], [], 1000, 3250, 500, "BB", 5, False, 2, ctx)[0]
        self.assertEqual(action, "call")

    def test_a_short_stack_keeps_the_push(self):
        self.assertEqual(free(["8h", "8d"], 1995, 500, 4000, 3, eff=4000)[0], "allin")


class TestReports(unittest.TestCase):
    def test_the_check_has_its_own_rule_row(self):
        row = next(r for r in rule_report.RULES if r[0] == "bb_pair_check")
        self.assertEqual(row[2:], (preflop.BB_PAIR_CHECK, ("check",), "preflop"))


if __name__ == "__main__":
    unittest.main()
