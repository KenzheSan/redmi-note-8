"""A panel cancelled for its size uses up the street's raise (code review 28.11).

Without it the same free value bet or preflop raise is decided again every frame, the panel opens
and cancels again, and the turn timer acts: on a bet it folds (AA 28.11 00:52 would have looped:
pair_top thin value 53250 above our 46700 stack cancels since the 75% floor)."""

import unittest
from types import SimpleNamespace
from unittest import mock

from pokerbot.engine import actions, turn_execution, turn_policies
from pokerbot.engine.state import HandState, SessionState
from tests.test_river_block_bet import play_river

AA_BOARD = ["6d", "3h", "8c", "8d", "6c"]
AA_DECISION = turn_policies.TurnDecision(
    action="raise", why="pair_scary river dry vs1 maniac thin value", amount=53250
)


def execute(session, board, result):
    with mock.patch.object(actions, "do_raise", return_value=result):
        turn_execution.execute(
            session,
            SimpleNamespace(dry_run=False),
            (),
            ["As", "Ac"],
            board,
            {"call": 0},
            AA_DECISION,
            button="mid",
            final="check",
            call=0,
            bb=500,
            eff=None,
            raise_checks_freshness=False,
            float_applied=False,
        )


class TestSizeCancelRetry(unittest.TestCase):
    def test_size_cancel_marks_the_street(self):
        for result in (
            "panel no safe preset; cancelled",
            "panel below minimum; cancelled",
        ):
            with self.subTest(result):
                session = SessionState(hand=HandState(hole=("As", "Ac")))
                execute(session, AA_BOARD, result)
                self.assertEqual(session.hand.size_cancel_board, tuple(AA_BOARD))

    def test_other_cancels_and_sent_bets_do_not_mark_the_street(self):
        for result in (
            "panel cards changed; cancelled",
            "raised via slider=3554",
            "raise state changed; waiting; x",
        ):
            with self.subTest(result):
                session = SessionState(hand=HandState(hole=("As", "Ac")))
                execute(session, AA_BOARD, result)
                self.assertIsNone(session.hand.size_cancel_board)

    def test_next_decision_on_that_street_checks_instead_of_reopening(self):
        self.assertEqual(play_river().action, "raise")
        decision = play_river(size_cancelled=True)
        self.assertEqual(decision.action, "check")
        self.assertIn("after size cancel", decision.why)

    def test_facing_a_bet_calls_a_proven_price_or_folds(self):
        hand = HandState(hole=("As", "Ad"), size_cancel_board=())
        free = {"buttons": [("Check", 509, 2132)], "call": 0}
        paid = {"buttons": [("Call 2.5K", 509, 2132)], "call": 2500}
        for info, known, want in (
            (free, True, "check"),
            (dict(paid, call_known=True), True, "call"),
            (dict(paid, call_known=False), False, "fold"),
        ):
            with self.subTest(want=want):
                for action in ("raise", "allin"):
                    got = turn_policies.after_size_cancel(
                        hand, [], info, action, "AA BTN 4bet", 15120
                    )
                    self.assertEqual(got[0], want)
                    self.assertEqual(got[2], 0)
        # A new street, or a call/check decision, is left alone.
        self.assertEqual(
            turn_policies.after_size_cancel(
                hand, ["6d", "3h", "8c"], free, "raise", "x", 9000
            ),
            ("raise", "x", 9000),
        )
        self.assertEqual(
            turn_policies.after_size_cancel(hand, [], paid, "call", "x", 0),
            ("call", "x", 0),
        )


if __name__ == "__main__":
    unittest.main()
