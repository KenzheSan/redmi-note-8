"""Sub-blind opponents do not open a raise panel on a free turn."""

import unittest

from pokerbot.poker import strategy
from tests import test_cbet_runtime as scenes


class TestSubBB(unittest.TestCase):
    def test_aj(self):
        r = strategy.decide(
            ["Ad", "Jh"], ["9d", "Th", "As"], 0, 84050, 5000, ctx={"eff": 1175}
        )
        self.assertEqual(r[0], "check")
        self.assertIn("sub_bb_opponent check eff=1175", r[1])

    def test_other_depths(self):
        for eff in (None, 5000, 10000):
            self.assertIn(
                strategy.decide(
                    ["Ad", "Jh"], ["9d", "Th", "As"], 0, 84050, 5000, ctx={"eff": eff}
                )[0],
                ("raise", "allin"),
            )

    def test_runtime(self):
        rows, bet, tap, _ = scenes.TestCbetRuntime().run_turn(
            ["Ad", "Jh"],
            board_cards=["9d", "Th", "As"],
            effective_stack=1175,
            bb=5000,
            varied_lines=True,
            aggressor=False,
        )
        bet.assert_not_called()
        self.assertEqual(tap.call_args.kwargs["action"], "check")

    def test_short_allin_call(self):
        self.assertEqual(
            strategy.decide(
                ["Ad", "Jh"],
                ["9d", "Th", "As"],
                1175,
                84050,
                5000,
                ctx={"eff": 1175, "villain_allin": True, "hero_covers": True},
            )[0],
            "call",
        )

    def test_zero_remaining_also_checks(self):
        self.assertEqual(
            strategy.decide(
                ["Ad", "Jh"], ["9d", "Th", "As"], 0, 84050, 5000, ctx={"eff": 0}
            )[0],
            "check",
        )
