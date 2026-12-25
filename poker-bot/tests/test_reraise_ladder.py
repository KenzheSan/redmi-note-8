"""Small re-raises after our preflop call are judged by the whole bet (agreed 2026-12-25).

Two players raising in turn by 2-4 BB made the bot pay every step: only the increment was compared
with the charts, so 8d7d called up to 129 BB while a direct raise to 7 BB folded it. The journal of
13.11-24.12 holds 21 re-raises after our call (the smallest adds 4.5 BB), none of them a ladder."""

import unittest
from unittest import mock

from pokerbot.poker import four_bet, hand_story, preflop, strategy

BB = 1000
BLINDS = {"BB": BB, "SB": BB // 2}


def decide(hole, pos, front, level, stack=200, size=5, **changes):
    """Our `front` BB face a bet of `level` BB; the other raiser holds the bet before it."""
    front, level = int(front * BB), int(level * BB)
    behind = stack * BB - front
    ctx = dict(
        shown_call=level,
        hero_bet_low=front,
        eff=stack * BB,
        eff_low=stack * BB,
        hero_stack_low=behind,
        amount_conflict=False,
        called_preflop=True,
    )
    pot = changes.pop("pot", level + max(level - 2 * BB, BB) + front + BB)
    ctx.update(changes)
    return strategy.decide(
        hole.split(), [], level - front, pot, BB, pos, size, False, 2, ctx
    )


def ladder(hole, pos, step, stack=200):
    """The last level, in BB, the bot pays when the raisers go up by `step` from 3 BB."""
    front, level, paid = BLINDS.get(pos, 0) / BB, 3, 0
    while level <= 60:
        if decide(hole, pos, front, level, stack)[0] != "call":
            return paid
        paid = front = level
        level += step
    return paid


class ReraiseLadderTest(unittest.TestCase):
    def test_a_ladder_stops_at_8_bb(self):
        for hole, pos in (
            ("8d 7d", "BB"),
            ("Kd Jh", "BB"),
            ("Ad Jh", "BTN"),
            ("Ah Th", "CO"),
            ("Qh Jh", "BTN"),
        ):
            with self.subTest(hole=hole):
                self.assertEqual(ladder(hole, pos, 2), 7)
                self.assertEqual(ladder(hole, pos, 4), 7)

    def test_tens_and_jacks_stop_at_10_bb(self):
        for hole in ("Td Ts", "Jd Js"):
            self.assertEqual(ladder(hole, "CO", 2), 9)
            self.assertEqual(decide(hole, "CO", 7, 10)[0], "call")
            self.assertEqual(decide(hole, "CO", 7, 10.5)[0], "fold")

    def test_the_cap_is_inclusive_and_named(self):
        self.assertEqual(decide("Qh Jh", "BTN", 5, 8)[0], "call")
        action, why, _ = decide("Qh Jh", "BTN", 5, 8.5)
        self.assertEqual(action, "fold")
        self.assertIn(preflop.RERAISED_AFTER_CALL, why)
        self.assertIn("перерейз после нашего колла", hand_story.reason(why))

    def test_an_unread_own_bet_uses_the_label(self):
        ctx = dict(hero_bet_low=None)
        self.assertEqual(decide("Qh Jh", "BTN", 12, 14, **ctx)[0], "fold")

    def test_premiums_never_raise_below_the_bet(self):
        for hole in ("Qh Qd", "Kh Kd", "Ah Ad", "Ah Kd"):
            for front, level in ((16, 18), (16, 20), (30, 32)):
                action, why, amount = decide(hole, "BTN", front, level)
                self.assertTrue(
                    action in ("call", "allin")
                    or action == "raise"
                    and amount > level * BB,
                    (hole, front, level, action, why, amount),
                )

    def test_a_raise_target_below_the_bet_becomes_a_call(self):
        action, why, _ = decide("Ah Qh", "BTN", 6, 8)
        self.assertEqual(action, "call", why)

    def test_first_calls_blinds_and_limps_keep_their_rules(self):
        self.assertEqual(decide("8d 7d", "BB", 1, 3)[0], "call")
        self.assertEqual(decide("Qh Jh", "BTN", 0, 3)[0], "call")
        self.assertNotIn(preflop.RERAISED_AFTER_CALL, decide("8d 7d", "BB", 1, 12)[1])
        limped = decide("Qh Jh", "BTN", 1, 12, limped_preflop=True)[1]
        self.assertNotIn(preflop.RERAISED_AFTER_CALL, limped)

    def test_a_short_stack_and_a_priced_all_in_keep_their_charts(self):
        self.assertEqual(decide("Td Ts", "CO", 3, 11, stack=11)[0], "allin")
        shove = dict(villain_allin=True, hero_covers=True, live_behind=0, opponents=1)
        self.assertEqual(decide("Ad Jd", "BTN", 3, 14, **shove)[0], "call")

    def test_a_cheap_price_above_the_cap_needs_the_all_in_badge(self):
        self.assertEqual(decide("8d 7d", "BB", 19, 21)[0], "fold")
        badge = dict(allin_badge_max=True, villain_allin=True, live_behind=1)
        self.assertEqual(decide("8d 7d", "BB", 19, 21, **badge)[0], "call")

    def test_small_pairs_and_the_nine_seat_table_stop_too(self):
        self.assertNotEqual(decide("5h 5s", "BB", 10, 12)[0], "call")
        self.assertEqual(decide("Qh Jh", "BB", 12, 14, size=9)[0], "fold")
        self.assertEqual(decide("Ah Qh", "BTN", 12, 14, size=9)[0], "fold")

    def test_a_proven_re_raise_after_our_call_keeps_the_four_bet(self):
        evidence = dict(
            level=2,
            hero_raised=False,
            closed=False,
            hero_bet=3 * BB,
            last=dict(bounds=(9 * BB, 9 * BB), to=9 * BB),
        )
        with mock.patch.object(four_bet, "preflop_context", return_value=evidence):
            self.assertEqual(
                decide("Ah Ad", "BTN", 3, 9), ("raise", "AA BTN 4bet", 19800)
            )
            self.assertEqual(decide("Ah Ad", "BTN", 3, 9, stack=50)[0], "allin")

    def test_the_four_bet_threshold_is_the_increment(self):
        def evidence(ours, to):
            last = dict(bounds=(to * BB, to * BB), to=to * BB)
            return dict(
                level=2,
                hero_raised=False,
                closed=False,
                hero_bet=ours * BB,
                last=last,
            )

        for ours, to, expected in ((16, 30, "raise"), (10, 30, "call")):
            with mock.patch.object(
                four_bet, "preflop_context", return_value=evidence(ours, to)
            ):
                for hole in ("Ah Ad", "Qh Qd", "Ah Kd"):
                    action, why, amount = decide(hole, "BTN", ours, to)
                    self.assertEqual(action, expected, (hole, why))
                    if action == "raise":
                        self.assertEqual(amount, 66000)

    def test_a_regular_all_in_lifts_the_cap(self):
        shove = dict(pot=40600, owed_high=2500, villain="reg", all_in_signal=True)
        self.assertEqual(decide("Kh Qd", "BTN", 8, 10.5, **shove)[0], "fold")
        shove["top_bet_allin"] = True
        action, why, _ = decide("Kh Qd", "BTN", 8, 10.5, **shove)
        self.assertEqual(action, "call")
        self.assertNotIn("vs allin", why)

    def test_our_last_chips_are_not_capped(self):
        rest = dict(eff=None, eff_low=None, hero_stack_low=4 * BB, pot=28500)
        self.assertEqual(decide("Td Ts", "CO", 10, 14, **rest)[0], "call")
        rest["hero_stack_conflict"] = True
        self.assertEqual(decide("Td Ts", "CO", 10, 14, **rest)[0], "fold")

    def test_a_short_effective_stack_keeps_the_cheap_price(self):
        short = dict(eff=12 * BB, eff_low=12 * BB, hero_stack_low=90 * BB, pot=26000)
        action, why, _ = decide("8d 7d", "BB", 8, 9, **short)
        self.assertEqual(action, "call")
        self.assertIn("cheap price", why)
        short.update(eff=13 * BB, eff_low=13 * BB)
        self.assertEqual(decide("8d 7d", "BB", 8, 9, **short)[0], "fold")

    def test_a_stack_read_below_the_call_does_not_lift_the_cap(self):
        """13 Nov: a 114K stack was read as 4."""
        for depth in (200 * BB, BB, None):
            misread = dict(eff=depth, eff_low=depth, hero_stack_low=BB)
            action = decide("8d 7d", "BB", 19, 21, **misread)[0]
            self.assertEqual(action, "fold", depth)

    def test_a_30_bb_stack_does_not_pay_the_ladder(self):
        for hole, pos in (("8d 7d", "BB"), ("Qh Jh", "BTN"), ("Td Ts", "CO")):
            for step in (2, 4):
                self.assertLessEqual(ladder(hole, pos, step, 30), 10, (hole, step))

    def test_the_all_in_badge_lifts_the_cap_on_both_tables(self):
        badge = dict(allin_badge_max=True, villain_allin=True, live_behind=1)
        for size in (5, 9):
            action = decide("8d 7d", "BB", 19, 21, size=size, **badge)[0]
            self.assertEqual(action, "call", size)

    def test_an_all_in_sign_with_unread_bets_keeps_the_cheap_call(self):
        sign = dict(all_in_signal=True, pot=40600)
        self.assertEqual(decide("Kh Qd", "BTN", 8, 10.5, **sign)[0], "call")
        for refused in (
            dict(sign, owed_high=2500),
            dict(sign, villain="reg"),
            dict(sign, villain="nit"),
            dict(sign, pot=20000),
        ):
            self.assertEqual(decide("Kh Qd", "BTN", 8, 10.5, **refused)[0], "fold")

    def test_a_re_raise_of_our_own_raise_is_not_after_a_call(self):
        ours = dict(called_preflop=False, pot=20000)
        self.assertEqual(decide("Ah Js", "BTN", 8, 9.2, **ours)[0], "call")


if __name__ == "__main__":
    unittest.main()
