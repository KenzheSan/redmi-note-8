"""Postflop as the preflop raiser, agreed with the user on 2026-10-26: value and strong semi-bluffs only."""

import unittest

from pokerbot.engine import tracking
from pokerbot.engine.state import HandState, SessionState
from pokerbot.poker import strategy as st


def play(hole, board, prev=None, aggressor=True, opponents=1, **ctx):
    """Checked to us (call 0) into a pot of 100 with a deep stack; `prev` is our last action on the
    previous street."""
    ctx = dict(ctx, prev_street_action=prev, eff=10000, bb=10)
    action, why, size = st.postflop(hole, board, 0, 100, aggressor, opponents, ctx)
    return action, size


class TestFlopMiddlePair(unittest.TestCase):
    def test_middle_pair_c_bets_a_third_on_a_dry_low_board(self):
        # 99 on T-6-2 rainbow: protection against overcards, thin value from worse pairs.
        self.assertEqual(play(["9s", "9d"], ["Td", "6c", "2h"]), ("raise", 33))
        self.assertEqual(
            play(["9s", "9d"], ["Td", "6c", "2h"], villain="station"), ("raise", 33)
        )

    def test_middle_pair_checks_a_wet_board_and_multiway(self):
        self.assertEqual(play(["9s", "9d"], ["Th", "8h", "3c"]), ("check", 0))
        self.assertEqual(
            play(["9s", "9d"], ["Td", "6c", "2h"], opponents=2), ("check", 0)
        )

    def test_air_on_a_low_dry_board_bets_since_27_11(self):
        # Agreed 2026-11-27: low dry flops folded 52% to our heads-up c-bets (30 of 58), the board
        # height no longer blocks the air c-bet against an unknown player; a regular keeps the check.
        # Only a confirmed unclassified player counts as unknown (review 2026-11-27).
        action, amount = play(
            ["Kh", "3c"], ["Td", "8c", "2h"], villain_reason="too_few_known_hands"
        )
        self.assertEqual(action, "raise")
        self.assertGreater(amount, 0)
        self.assertEqual(play(["Kh", "3c"], ["Td", "8c", "2h"]), ("check", 0))
        self.assertEqual(
            play(["Kh", "3c"], ["Td", "8c", "2h"], villain="reg"), ("check", 0)
        )


class TestTurnAfterOurFlopBet(unittest.TestCase):
    def test_combo_draw_barrels_two_thirds(self):
        # JhTh on 9h-8c-2h-3d: flush and open-ended straight draw, 15 outs.
        board = ["9h", "8c", "2h", "3d"]
        self.assertEqual(play(["Jh", "Th"], board, prev="raise"), ("raise", 66))

    def test_a_plain_flush_draw_takes_the_free_card(self):
        board = ["Kh", "9h", "2c", "7d"]
        self.assertEqual(play(["Qh", "5h"], board, prev="raise"), ("check", 0))


class TestDelayedCBet(unittest.TestCase):
    board = ["Td", "6c", "2h", "3s"]

    def test_checked_flop_then_middle_pair_or_draw_bets_half(self):
        self.assertEqual(play(["9s", "9d"], self.board, prev="check"), ("raise", 50))
        self.assertEqual(
            play(["Qh", "5h"], ["Kh", "9h", "2c", "7d"], prev="check"), ("raise", 50)
        )

    def test_no_delayed_c_bet_without_a_checked_flop_or_the_lead(self):
        for kwargs in (
            dict(prev="call"),  # we called a flop bet: not a delayed c-bet
            dict(prev=None),  # unknown flop line
            dict(prev="check", aggressor=False),
            dict(prev="check", opponents=2),
        ):
            with self.subTest(**kwargs):
                self.assertEqual(play(["9s", "9d"], self.board, **kwargs), ("check", 0))

    def test_air_still_gives_up(self):
        self.assertEqual(play(["Kh", "4c"], self.board, prev="check"), ("check", 0))


class TestRiverUnchanged(unittest.TestCase):
    def test_missed_draw_does_not_bluff(self):
        board = ["9h", "8c", "2h", "3d", "Kc"]
        self.assertEqual(play(["Jh", "Th"], board, prev="raise"), ("check", 0))


class TestStreetActionsBelongToOneHand(unittest.TestCase):
    def test_a_new_hand_forgets_the_last_streets(self):
        session = SessionState(hand=HandState(hole=("9s", "9d")))
        session.hand.street_actions = {3: "check"}
        tracking.track_hand(session, ["Ah", "Kd"], board=[])
        self.assertEqual(session.hand.street_actions, {})


if __name__ == "__main__":
    unittest.main()
