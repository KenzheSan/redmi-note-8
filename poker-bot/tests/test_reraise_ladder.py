"""Small re-raises after our preflop call are judged by the whole bet (agreed 2026-12-25).

Two players raising in turn by 2-4 BB made the bot pay every step: only the increment was compared
with the charts, so 8d7d called up to 129 BB while a direct raise to 7 BB folded it. The journal of
13.11-24.12 holds 21 re-raises after our call (the smallest adds 4.5 BB), none of them a ladder."""

import unittest

from pokerbot.poker import hand_story, preflop, strategy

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
    )
    ctx.update(changes)
    pot = level + max(level - 2 * BB, BB) + front + BB
    return strategy.decide(
        hole.split(), [], level - front, pot, BB, pos, size, False, 2, ctx
    )


def ladder(hole, pos, step):
    """The last level, in BB, the bot pays when the raisers go up by `step` from 3 BB."""
    front, level, paid = BLINDS.get(pos, 0) / BB, 3, 0
    while level <= 60:
        if decide(hole, pos, front, level)[0] != "call":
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


if __name__ == "__main__":
    unittest.main()
