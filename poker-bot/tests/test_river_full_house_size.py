"""River full-house sizing approved on 2026-11-12, based on logged 33 and 88."""

import unittest

from pokerbot.poker import strategy


class TestRiverFullHouseSize(unittest.TestCase):
    # 2026-11-12 11:10:27: 33 made a full house after a free BB flop.
    hole = ["3h", "3c"]
    board = ["3d", "2h", "2s", "5s", "Jh"]

    def decide(self, call=400, pot=13250, direct=False, **ctx):
        if direct:
            return strategy.postflop(
                self.hole, self.board, call, pot, opponents=2, ctx=dict(bb=200, **ctx)
            )
        return strategy.decide(
            self.hole, self.board, call, pot, 200, opponents=2, ctx=ctx
        )

    def test_real_33_raises_sixty_percent_of_pot_in_both_paths(self):
        for direct in (False, True):
            with self.subTest(direct=direct):
                self.assertEqual(
                    self.decide(direct=direct, eff=100000),
                    (
                        "raise",
                        "strong river dry vs2 river raise for value pot-sized",
                        7950,
                    ),
                )

    def test_unknown_stack_keeps_the_new_target_without_allin(self):
        self.assertEqual(
            self.decide(),
            ("raise", "strong river dry vs2 river raise for value pot-sized", 7950),
        )

    def test_stack_threshold_still_uses_bet(self):
        for eff, action, size in ((12000, "allin", 12000), (15900, "raise", 7950)):
            with self.subTest(eff=eff):
                result = self.decide(eff=eff)
                self.assertEqual((result[0], result[2]), (action, size))
                self.assertIn("river raise for value pot-sized", result[1])

    def test_larger_bet_multiplier_and_equal_size_do_not_get_suffix(self):
        # Same real board with alternative price/pot observations.
        for call, pot in ((4000, 13250), (2400, 10000)):
            with self.subTest(call=call, pot=pot):
                self.assertEqual(
                    self.decide(call=call, pot=pot, eff=100000),
                    (
                        "raise",
                        "strong river dry vs2 river raise for value",
                        int(call * 2.5),
                    ),
                )

    def test_full_current_price_still_sets_multiplier(self):
        # A previously paid amount makes the displayed full price greater than Call.
        self.assertEqual(
            self.decide(eff=100000, shown_call=4000),
            ("raise", "strong river dry vs2 river raise for value", 10000),
        )

    def test_nit_repeat_attempt_and_free_action_keep_existing_paths(self):
        for ctx in ({"villain": "nit"}, {"raised_this_street": True}):
            with self.subTest(ctx=ctx):
                self.assertEqual(self.decide(eff=100000, **ctx)[0], "call")
        self.assertEqual(
            self.decide(call=0, eff=100000),
            ("raise", "strong river dry vs2 value", 9937),
        )

    def test_real_88_short_stack_uses_allin(self):
        self.assertEqual(
            strategy.decide(
                ["8h", "8c"],
                ["9c", "2d", "2c", "7h", "8d"],
                10500,
                112500,
                2000,
                "BTN",
                5,
                True,
                2,
                {"eff": 100000},
            ),
            (
                "allin",
                "strong river dry vs2 river raise for value pot-sized allin",
                100000,
            ),
        )


if __name__ == "__main__":
    unittest.main()
