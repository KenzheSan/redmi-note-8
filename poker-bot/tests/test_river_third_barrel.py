"""19.12 11:09 QdTd: the third bet, a river bluff after the opponent called our flop and turn bets.

Journal 13.11-19.12: such river bluffs lost all three hands (-139.6 BB); after one called bet the
bluff stays (agreed with the user 2026-12-19)."""

import unittest

from pokerbot.engine import decision_context
from pokerbot.poker import strategy as st

HOLE = ["Qd", "Td"]
BOARD = ["2c", "9h", "9d", "4d", "4c"]
CTX = dict(
    eff=93750,
    eff_low=93750,
    hero_stack_low=208500,
    bb=1000,
    villain=None,
    villain_reason="unclassified_statistics",
    live_behind=0,
    earlier_bet_delivered=True,
    turn_bet_delivered=True,
    flop_turn_bets_called=True,
)


class ThirdBarrelTest(unittest.TestCase):
    def test_qdtd_checks_the_river_after_two_called_bets(self):
        action, why, _ = st.postflop(HOLE, BOARD, 0, 87250, True, 1, dict(CTX))
        self.assertEqual(action, "check", why)

    def test_one_called_bet_keeps_the_river_bluff(self):
        ctx = dict(CTX, turn_bet_delivered=False, flop_turn_bets_called=False)
        action, why, _ = st.postflop(HOLE, BOARD, 0, 87250, True, 1, ctx)
        self.assertEqual(action, "raise", why)
        self.assertIn(st.RIVER_BLUFF, why)

    def test_flag_needs_both_bets_to_stand(self):
        called = decision_context._flop_turn_bets_called
        turn = tuple(BOARD[:4])
        self.assertTrue(called(turn, BOARD, {3: "raise", 4: "raise"}))
        self.assertTrue(called(turn, BOARD, {3: "raise", 4: "allin"}))
        self.assertFalse(called(turn, BOARD, {3: "check", 4: "raise"}))
        self.assertFalse(called(turn, BOARD, {3: "call", 4: "raise"}))
        self.assertFalse(called(tuple(BOARD[:3]), BOARD, {3: "raise", 4: "check"}))
        self.assertFalse(called(turn, BOARD, {3: "raise", 4: "call"}))
        self.assertFalse(called(turn, BOARD[:4], {3: "raise", 4: "raise"}))
        self.assertFalse(called(None, BOARD, {3: "raise", 4: "raise"}))


if __name__ == "__main__":
    unittest.main()
