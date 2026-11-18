"""Agreed 2026-11-18: a check no longer means a weak hand.

13-18.11 we folded 88% of flop bets after our check and never check-raised: every set and two pair
was bet. Now a set or two own pairs, acting first on an unpaired flop without three of a suit (two-tone
and connected flops added the same day), checks one time in
three (deterministic per hand); the bet that follows meets the existing value raise. Multiway flop
and turn value bets are 3/4 pot instead of the pot (strategy.STRONG_MULTIWAY_BET_SHARE)."""

import unittest

from pokerbot.poker import strategy, varied_lines


def scene(**changes):
    # 13.11 23:56 AdKd on Ks-Ah-5c, first to act heads-up, bet 3745 (the stored evidence fields).
    value = dict(
        hole=["Ad", "Kd"],
        board=["Ks", "Ah", "5c"],
        call=0,
        call_known=True,
        free_action_known=True,
        pot_low=4995,
        eff=60000,
        eff_low=60000,
        bb=500,
        opponents=["BL"],
        opponent_kinds={"BL": {"kind": None, "identity_confirmed": True}},
        attempted=False,
        checked_this_street=False,
        blocked=False,
        hand_id="1ba74cc39617:10",
        aggressor=False,
        history_complete=False,
        participation_known=True,
        possible_all_in=False,
        trap_possible_all_in=False,
        money_conflicts=[],
        trap_money_conflicts=[],
        hero_first=True,
        last_to_act=False,
        villain=None,
        identity_confirmed=False,
    )
    value.update(changes)
    return value


def bet(amount=3745):
    return dict(
        action="raise",
        amount=amount,
        max_amount=None,
        reason="strong flop dry vs1 value",
    )


def choices(**changes):
    return [
        varied_lines.evaluate(scene(hand_id=f"s:{i}", **changes), bet())
        for i in range(300)
    ]


class TestCheckRaiseTrap(unittest.TestCase):
    def test_real_two_pair_mixes_about_one_in_three(self):
        results = choices()
        checks = sum(r["action"] == "check" for r in results)
        self.assertTrue(80 <= checks <= 120, checks)
        for r in results:
            self.assertEqual(r["mix"]["window"], "check_raise_trap")
            self.assertEqual(r["action"] == "check", r["mix"]["sample"] < 1 / 3)
            if r["action"] == "raise":
                self.assertEqual(r["amount"], 3745)
        # The real hand drew 0.87: it kept the bet, and the choice is stable per hand.
        real = varied_lines.evaluate(scene(), bet())
        self.assertEqual(real["action"], "raise")
        self.assertEqual(real, varied_lines.evaluate(scene(), bet()))

    def test_sets_mix_multiway_too(self):
        results = choices(
            hole=["7h", "4c"], board=["Ad", "7s", "4h"], opponents=["TL", "TR", "BL"]
        )
        self.assertEqual({r["action"] for r in results}, {"check", "raise"})

    def test_two_tone_and_connected_flops_mix_since_the_widening(self):
        # 13-18.11 first-to-act sets/two pair: 8 of 9 were on such flops and all were bet.
        for hole, board, opponents in (
            (["7h", "4c"], ["As", "7s", "4h"], ["TL", "TR", "BL"]),  # 16.11 04:49
            (["Th", "8h"], ["Tc", "Qd", "8s"], ["TL", "TR"]),  # 17.11 15:27
            (["Jh", "Jd"], ["8c", "Jc", "6d"], ["BL"]),  # 16.11 12:14
            (["9d", "4d"], ["4s", "6h", "9h"], ["TL", "TR"]),  # 14.11 11:14
        ):
            with self.subTest(hole=hole, board=board):
                results = choices(hole=hole, board=board, opponents=opponents)
                checks = sum(r["action"] == "check" for r in results)
                self.assertTrue(80 <= checks <= 120, checks)
                self.assertEqual(results[0]["mix"]["window"], "check_raise_trap")

    def test_outside_the_window_the_bet_stays(self):
        for changes in (
            # 17.11 05:34 QhJd on Qc-Jc-6c: a flush on the board.
            dict(board=["Qc", "Jc", "6c"], hole=["Qh", "Jd"]),
            dict(board=["Ks", "Kh", "5c"], hole=["Ad", "5d"]),  # paired board
            dict(
                hero_first=False
            ),  # in position: a check back is a slowplay, not a check-raise
            dict(villain="station"),
            dict(opponent_kinds={"BL": {"kind": "nit"}}),
            dict(possible_all_in=True, trap_possible_all_in=True),
            dict(money_conflicts=["pot_mismatch"]),
            dict(board=["Ks", "Ah", "5c", "9d"]),  # flop only
            dict(hole=["Ac", "Qd"]),  # one pair
        ):
            with self.subTest(changes=changes):
                for r in choices(**changes)[:60]:
                    self.assertNotEqual(
                        (r.get("mix") or {}).get("window"), "check_raise_trap"
                    )

    def test_missing_opponent_kinds_does_not_crash(self):
        # Review 2026-11-18: opponent_kinds=None is accepted elsewhere (_careful).
        result = varied_lines.evaluate(scene(opponent_kinds=None), bet())
        self.assertIn(result["action"], ("check", "raise"))

    def test_after_the_check_a_bet_meets_the_value_raise(self):
        action, why, size = strategy.postflop(
            ["Ad", "Kd"], ["Ks", "Ah", "5c"], 2500, 7495, False, 1, {"eff": 60000}
        )
        self.assertEqual(action, "raise")
        self.assertIn("strong", why)
        self.assertGreater(size, 2500)


class TestMultiwayValueSize(unittest.TestCase):
    def test_sets_bet_three_quarters_multiway(self):
        # 16.11 04:49 7h4c on As-7s-4h, three opponents: 2245 into 2245 before, 3/4 now.
        action, _, size = strategy.postflop(
            ["7h", "4c"], ["As", "7s", "4h"], 0, 2245, False, 3, {"eff": 60000}
        )
        self.assertEqual((action, size), ("raise", 1683))

    def test_short_depth_keeps_the_pot_sized_commitment(self):
        action, _, size = strategy.postflop(
            ["7h", "4c"], ["As", "7s", "4h"], 0, 2245, False, 3, {"eff": 2000}
        )
        self.assertEqual(action, "allin")


if __name__ == "__main__":
    unittest.main()
