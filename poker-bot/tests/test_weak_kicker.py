"""Top pair with a weak kicker keeps the pot small against the preflop raiser."""

import unittest

from pokerbot.poker import history_events
from pokerbot.poker import strategy as st

# 52bb1ddf4004:16: BB called a button raise with AdTs and bet 3/4 pot twice into AcQc.
HOLE = ["Ad", "Ts"]
FLOP = ["Ah", "9h", "2d"]
TURN = FLOP + ["3c"]
RIVER = TURN + ["3s"]
BB = 5000


def free(hole, board, pot=44950, opponents=2, aggressor=False, **ctx):
    base = dict(bb=BB, eff=250000, villain_raised_preflop=True)
    return st.postflop(hole, board, 0, pot, aggressor, opponents, dict(base, **ctx))


class TestWeakTopPair(unittest.TestCase):
    def test_kicker_needs_two_higher_ranks_off_the_board(self):
        for hole, board, expected in (
            (["Ad", "Ts"], FLOP, True),
            (["Ad", "Js"], FLOP, True),
            (["Ad", "Qs"], FLOP, False),
            (["Ad", "Ks"], FLOP, False),
            # The king and queen are on the board, so only the jack beats this ten.
            (["Ad", "Ts"], ["Ah", "Kc", "Qd"], False),
            (["Ks", "Ts"], ["Kh", "7c", "2d"], True),
            (["Ks", "Qd"], ["Kh", "7c", "2d"], False),
        ):
            with self.subTest(hole=hole, board=board):
                self.assertIs(st.weak_top_pair(hole, board), expected)

    def test_other_pair_top_hands_are_not_weak_top_pairs(self):
        self.assertFalse(st.weak_top_pair(["Qs", "Qd"], ["Th", "7c", "2d"]))
        # A one-card flush also classifies as pair_top, but it is not one pair.
        self.assertFalse(st.weak_top_pair(["9h", "2c"], ["Kh", "7h", "3h", "Jh"]))


class TestAgainstTheRaiser(unittest.TestCase):
    def test_flop_bets_a_third_instead_of_three_quarters(self):
        action, why, size = free(HOLE, FLOP)
        self.assertEqual((action, size), ("raise", 14983))
        self.assertIn("weak kicker vs raiser", why)

    def test_flop_into_three_on_a_dry_board_also_bets_a_third(self):
        self.assertEqual(free(HOLE, FLOP, opponents=3)[2], 14983)

    def test_flop_into_four_still_checks(self):
        self.assertEqual(free(HOLE, FLOP, opponents=4)[0], "check")

    def test_turn_checks_after_the_raiser_called_our_flop_bet(self):
        action, why, size = free(
            HOLE, TURN, pot=111500, opponents=1, flop_bet_delivered=True
        )
        self.assertEqual((action, size), ("check", 0))
        self.assertIn("weak kicker vs raiser", why)

    def test_turn_without_our_flop_bet_keeps_the_old_size(self):
        action, _, size = free(HOLE, TURN, pot=111500, opponents=1)
        self.assertEqual((action, size), ("raise", 83625))

    def test_river_checks(self):
        action, _, size = free(HOLE, RIVER, pot=111500, opponents=1)
        self.assertEqual((action, size), ("check", 0))


class TestUnchanged(unittest.TestCase):
    def test_strong_kicker_keeps_three_quarters(self):
        self.assertEqual(free(["Ad", "Qs"], FLOP)[2], 33712)

    def test_our_own_preflop_raise_keeps_three_quarters(self):
        self.assertEqual(free(HOLE, FLOP, aggressor=True)[2], 33712)

    def test_without_a_raiser_keeps_three_quarters(self):
        self.assertEqual(free(HOLE, FLOP, villain_raised_preflop=False)[2], 33712)

    def test_two_pair_keeps_its_rule(self):
        # Two pair multiway: 3/4 since 2026-11-18 (the pot, 44950, before).
        self.assertEqual(free(["Ad", "9s"], FLOP)[2], 33712)

    def test_paid_decision_keeps_the_price_rule(self):
        ctx = dict(bb=BB, eff=250000, villain_raised_preflop=True)
        self.assertEqual(
            st.postflop(HOLE, FLOP, 10000, 40000, False, 1, ctx)[0], "call"
        )


class TestPreflopRaiser(unittest.TestCase):
    def action(self, seat="TR", action="raise", street="preflop", certainty="inferred"):
        return {
            "type": "action",
            "seat": seat,
            "action": action,
            "street": street,
            "certainty": certainty,
        }

    def test_raiser_still_in_the_hand_counts(self):
        events = [self.action()]
        self.assertTrue(history_events.preflop_raiser_in_hand(events, ["TR", "BR"]))

    def test_raiser_who_left_the_hand_does_not_count(self):
        events = [self.action()]
        self.assertFalse(history_events.preflop_raiser_in_hand(events, ["BR"]))

    def test_our_own_raise_does_not_count(self):
        events = [self.action(seat="ME")]
        self.assertFalse(history_events.preflop_raiser_in_hand(events, ["ME", "TR"]))

    def test_call_flop_raise_or_unknown_action_does_not_count(self):
        for event in (
            self.action(action="call"),
            self.action(street="flop"),
            self.action(certainty="unknown"),
        ):
            with self.subTest(event=event):
                self.assertFalse(history_events.preflop_raiser_in_hand([event], ["TR"]))


if __name__ == "__main__":
    unittest.main()
