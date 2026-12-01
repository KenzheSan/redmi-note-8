"""Agreed 2026-11-18: heads-up on the flop, after our own check, a combo draw (12+ outs) raises a bet
of up to the pot to three times the bet within the bluff limit. 13-18.11 both such draws were
folded and our check-raising range held only sets, so it was easy to read. Not against a station
(it calls), a nit or a regular (their bet is strength); otherwise the old calls/folds stay."""

import unittest

from pokerbot.poker import facing_bet, strategy


def ctx(**changes):
    value = dict(
        checked_this_street=True,
        raised_this_street=False,
        bet_delivered_this_street=False,
        eff=None,
        eff_low=88751,
        bb=1000,
        hero_stack_low=150000,
        villain=None,
        prev_street_action="call",
    )
    value.update(changes)
    return value


class TestSemiBluffCheckRaise(unittest.TestCase):
    hole, board, call, pot = ["9c", "7s"], ["As", "Ts", "Js"], 3000, 5995

    def decide(self, **changes):
        options = dict(hole=self.hole, board=self.board, call=self.call, pot=self.pot)
        context = ctx(**changes.pop("context", {}))
        options.update(changes)
        return strategy.postflop(
            options["hole"],
            options["board"],
            options["call"],
            options["pot"],
            aggressor=False,
            opponents=options.get("opponents", 1),
            ctx=context,
        )

    def test_real_pot_sized_bet_is_raised_three_times(self):
        action, why, size = self.decide()
        self.assertEqual(action, "raise", why)
        self.assertIn(facing_bet.SEMI_BLUFF_CHECK_RAISE, why)
        self.assertEqual(size, 9000)

    def test_real_two_thirds_bet_that_used_to_be_called_raises_too(self):
        action, why, size = self.decide(
            hole=["5h", "5c"],
            board=["2c", "Ac", "3c"],
            call=1000,
            pot=2495,
            context=dict(eff_low=29950, bb=500, hero_stack_low=30000),
        )
        self.assertEqual((action, size), ("raise", 3000), why)

    def test_old_answers_stay_outside_the_window(self):
        for changes in (
            dict(context=dict(checked_this_street=False)),
            dict(context=dict(bet_delivered_this_street=True)),
            dict(context=dict(raised_this_street=True)),
            dict(context=dict(villain="station")),
            dict(context=dict(villain="nit")),
            dict(context=dict(villain="reg")),
            dict(context=dict(villain_allin=True)),
            dict(call=3300, pot=6295),
            dict(opponents=2),
            dict(board=["As", "Ts", "Js", "2d"]),
            dict(hole=["9c", "2h"], board=["As", "Ts", "3d"]),
        ):
            with self.subTest(changes=changes):
                _, why, _ = self.decide(**changes)
                self.assertNotIn(facing_bet.SEMI_BLUFF_CHECK_RAISE, why)

    def test_a_short_lower_bound_counts_as_an_unknown_depth(self):
        action, why, size = self.decide(context=dict(eff_low=12000))
        self.assertEqual((action, size), ("raise", 9000), why)

    def test_a_maniac_is_raised(self):
        action, why, _ = self.decide(context=dict(villain="maniac"))
        self.assertEqual(action, "raise", why)

    def test_unknown_depth_raises_only_inside_the_unknown_depth_cap(self):
        action, _, size = self.decide(context=dict(eff_low=None))
        self.assertEqual((action, size), ("raise", 9000))
        _, why, _ = self.decide(call=5000, pot=10995, context=dict(eff_low=None))
        self.assertNotIn(facing_bet.SEMI_BLUFF_CHECK_RAISE, why)


class TestSemiBluffCheckRaiseRuntime(unittest.TestCase):
    def test_known_depth_binds_the_executor_to_the_bluff_limit(self):
        from tests import test_cbet_runtime as scenes

        _, bet, _, _ = scenes.TestCbetRuntime().run_turn(
            ["9c", "7s"],
            board_cards=["As", "Ts", "Js"],
            facing_bet=True,
            effective_stack=10000,
            depth_low=10000,
            aggressor=False,
            baseline_decision=(
                "raise",
                "draw flop wet vs1 outs12" + facing_bet.SEMI_BLUFF_CHECK_RAISE,
                300,
            ),
            analysis_result=dict(known=False, required=False, reasons=["unknown"]),
        )
        self.assertEqual(bet.call_args.kwargs.get("max_amount"), 5000)


if __name__ == "__main__":
    unittest.main()
