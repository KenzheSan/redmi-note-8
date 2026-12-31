"""Air bets two thirds of the pot on a wet Q+ flop heads-up against a confirmed unknown player (agreed
2026-12-29, backlog 79). The spots in REAL are flop checks from the journal."""

import unittest

from pokerbot.engine import actions, turn_execution
from pokerbot.poker import hand_story, rule_report, strategy


def spot(hole, board, pot, bb, eff, reason="too_few_known_hands", own=None):
    ctx = dict(
        eff=eff,
        eff_low=eff,
        villain=None,
        villain_reason=reason,
        hero_stack_low=own or 150 * bb,
    )
    return hole.split(), board.split(), pot, bb, ctx


def decide(hand, opponents=1, aggressor=True, **changes):
    hole, board, pot, bb, ctx = hand
    return strategy.decide(
        hole,
        board,
        0,
        pot,
        bb,
        size=5,
        aggressor=aggressor,
        opponents=opponents,
        ctx=dict(ctx, **changes),
    )


CLASSLESS = "unclassified_statistics"
AJ = spot("Ac Jc", "Qc Ks 7s", 11450, 1000, 139500, CLASSLESS)
REAL = (
    AJ,
    spot("Ad Qh", "Js 5s Kc", 21950, 2000, 73150),
    spot("Ah Qd", "7d 8d Kc", 6165, 500, 26750),
    spot("Ad Td", "Kh 5h 7c", 23650, 2000, 142500, CLASSLESS),
)


class TestWetAirCbet(unittest.TestCase):
    def assert_checks(self, hand, *args, **changes):
        self.assertEqual(decide(hand, *args, **changes)[0], "check")

    def test_real_checks_become_a_two_thirds_bet(self):
        for hand in REAL:
            with self.subTest(hole=hand[0]):
                name, why, amount = decide(hand)
                self.assertEqual(name, "raise", why)
                self.assertIn(strategy.WET_AIR_CBET, why)
                self.assertEqual(amount, int(hand[2] * 2 / 3))

    def test_a_flop_below_a_queen_still_checks(self):
        self.assert_checks(spot("Kh Qs", "9h 8h 4c", 3495, 500, 33101))
        self.assert_checks(spot("Ah Ks", "Jh 9h 4c", 3495, 500, 33101))

    def test_other_opponents_keep_the_check(self):
        for villain in ("station", "maniac", "reg", "nit"):
            with self.subTest(villain=villain):
                self.assert_checks(AJ, villain=villain, villain_reason="classified")
        for reason in ("label_unread", "identity_unconfirmed", None):
            with self.subTest(reason=reason):
                self.assert_checks(AJ, villain_reason=reason)

    def test_only_heads_up_with_the_initiative(self):
        self.assert_checks(AJ, 2)
        self.assert_checks(AJ, 1, False)

    def test_our_own_pair_still_checks(self):
        for hole in ("Tc Td", "7c 6d"):
            with self.subTest(hole=hole):
                self.assert_checks((hole.split(), *AJ[1:]))
        self.assert_checks(spot("Th 9c", "Ks Ts 4s", 11450, 1000, 139500))

    def test_an_all_in_seat_or_a_second_attempt_checks(self):
        self.assert_checks(AJ, pots={"all_in": ["TL"]})
        self.assert_checks(AJ, raised_this_street=True)

    def test_a_bluff_that_does_not_fit_the_depth_checks(self):
        real = spot("Ad Jh", "Qs 9s 6s", 9515, 500, 8355)
        self.assertIn("cut by depth", decide(real)[1])
        self.assert_checks(real)
        self.assert_checks(AJ, eff=None, eff_low=None, hero_stack_low=None)

    def test_a_strong_draw_keeps_its_own_bet(self):
        name, why, _ = decide(spot("As Js", "Qs Ks 7d", 11450, 1000, 139500))
        self.assertEqual(name, "raise")
        self.assertNotIn(strategy.WET_AIR_CBET, why)

    def test_the_executor_and_the_turn_treat_it_as_an_air_cbet(self):
        why = decide(AJ)[1]
        self.assertIn(strategy.BLUFF_CBET + strategy.AIR_CBET_FLOOR, why)
        self.assertEqual(
            turn_execution.raise_minimum("raise", 4000, 500, why, False),
            4000 * actions.VALUE_RAISE_MIN_PERCENT // 100,
        )

    def test_it_is_reported_apart_from_the_dry_flop_bluff(self):
        event = dict(type="decision", action="raise", street="flop", why=decide(AJ)[1])
        event["board"] = AJ[1]
        self.assertEqual(rule_report.rule_of(event)[0], "wet_air_cbet")
        self.assertNotRegex(hand_story.reason(event["why"]), r"wet|board|air|size")


if __name__ == "__main__":
    unittest.main()
