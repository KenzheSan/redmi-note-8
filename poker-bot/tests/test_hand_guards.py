"""Position fixed per hand after the button chip settles, and balance verification."""

import unittest
from types import SimpleNamespace
from unittest import mock

from pokerbot.adapters.vision import table
from pokerbot.engine import tracking
from pokerbot.engine.state import SessionState


class TestHandPosition(unittest.TestCase):
    def setUp(self):
        self.session = SessionState()

    def new_hand(self, prev_dealer, at=100.0):
        self.session.hand.prev_dealer = prev_dealer
        self.session.hand.seen_at = at
        self.session.hand.position = None

    def position(self, dealer, pos, now, board=()):
        """A dealer read is confirmed by two distinct frames; return the second frame's result."""
        with (
            mock.patch.object(table, "table_layout", return_value=[]),
            mock.patch.object(table, "dealer_seat", return_value=dealer),
            mock.patch.object(table, "position", return_value=(pos, 5, 5)),
            mock.patch.object(tracking.time, "monotonic", return_value=now),
        ):
            tracking.hand_position(self.session, SimpleNamespace(), list(board))
            return tracking.hand_position(self.session, SimpleNamespace(), list(board))

    def test_waits_while_the_button_chip_is_still_on_the_previous_dealer(self):
        # 14:54:40 98s: new cards with the chip still on TL gave MP; two seconds later it was the BB.
        self.new_hand("TL")
        self.assertIsNone(self.position("TL", "MP", now=101.0))
        self.assertEqual(self.position("TR", "BB", now=102.0), ("BB", 5, 5))

    def test_gives_up_waiting_after_the_settle_time(self):
        self.new_hand("TL")
        self.assertEqual(self.position("TL", "MP", now=103.0), ("MP", 5, 5))

    def test_position_is_fixed_for_the_rest_of_the_hand(self):
        # 15:21:26 KQo MP: a player left mid-hand and the same hand was logged as BB.
        self.new_hand("TR")
        self.assertEqual(self.position("BR", "MP", now=101.0), ("MP", 5, 5))
        self.assertEqual(
            self.position("BR", "BB", now=110.0, board=["2c", "7d", "9h"]),
            ("MP", 5, 5),
        )

    def test_late_start_on_a_later_street_is_not_fixed(self):
        self.new_hand(None)
        self.assertEqual(
            self.position("BR", "CO", now=101.0, board=["2c", "7d", "9h"]), ("CO", 5, 5)
        )
        self.assertIsNone(self.session.hand.position)


class TestRoundedResults(unittest.TestCase):
    def test_k_table_stacks_record_hand_results(self):
        # Since 2026-10-21 no hand reached hands.csv: "198K" is never an exact stack.
        session = SessionState()
        session.hand.start_pending = True
        for _ in range(2):  # a start needs two agreeing frames
            rounded = {
                "ME": {
                    "stack": None,
                    "bet": 2000,
                    "shown_stack": 198000,
                    "shown_bet": 2000,
                    "stack_step": 1000,
                    "stack_exact": False,
                    "bet_step": 1,
                    "bet_exact": True,
                }
            }
            tracking.record_hand_start(session, rounded, 2000, "BB", persist=False)
        self.assertEqual(session.hand.start, 200000)
        self.assertFalse(session.hand.start_pending)

    def test_unread_shown_bet_keeps_the_start_pending(self):
        session = SessionState()
        session.hand.start_pending = True
        unread = {"ME": {"shown_stack": 198000, "shown_bet": None}}
        tracking.record_hand_start(session, unread, 2000, "BB", persist=False)
        self.assertTrue(session.hand.start_pending)


class TestBalanceGuard(unittest.TestCase):
    def test_confirmed_chip_loss_never_stops_or_waits_for_a_loss_threshold(self):
        session = SessionState()
        for _ in range(2):
            tracking.check_balance(
                session, {"ME": {"stack": 198000, "bet": 2000}}, bb=2000
            )
        self.assertEqual(session.balance_bb, 2000)
        for stack in (101000, 99000, 99000, 1, 1):
            with self.subTest(stack=stack):
                self.assertTrue(
                    tracking.check_balance(
                        session, {"ME": {"stack": stack, "bet": 0}}, bb=2000
                    )
                )

    def test_unread_stack_cannot_establish_a_verification_scope(self):
        session = SessionState()
        tracking.check_balance(session, {"ME": {"stack": None, "bet": 0}})
        tracking.check_balance(session, {})
        self.assertIsNone(session.balance_bb)

    def test_one_frame_cannot_confirm_startup_balance_twice(self):
        session = SessionState()
        info = {"ME": {"stack": 99000, "bet": 1000}}
        first = object()
        for _ in range(2):
            self.assertFalse(
                tracking.check_balance(
                    session, info, bb=1000, pos="BB", observation=first
                )
            )
        self.assertTrue(
            tracking.check_balance(
                session, info, bb=1000, pos="BB", observation=object()
            )
        )
        self.assertFalse(session.balance_pending)

    def test_new_blind_level_is_verified_without_comparing_previous_chips(self):
        session = SessionState(balance_bb=2000)
        info = {"ME": {"stack": 1000, "bet": 0}}
        first = object()
        with mock.patch.object(tracking.events, "emit_history") as emit:
            for _ in range(2):
                self.assertFalse(
                    tracking.check_balance(
                        session, info, bb=100, pos="CO", observation=first
                    )
                )
            self.assertTrue(
                tracking.check_balance(
                    session, info, bb=100, pos="CO", observation=object()
                )
            )
        self.assertEqual(session.balance_bb, 100)
        self.assertFalse(session.balance_pending)
        emit.assert_called_once_with(
            session,
            "balance_reset",
            reason="limit_changed",
            previous_bb=2000,
            bb=100,
            balance=1000,
            balance_bounds=[1000, 1000],
            samples=2,
        )

    def test_unread_blind_level_never_replaces_a_verified_scope(self):
        session = SessionState(balance_bb=2000)
        self.assertFalse(
            tracking.check_balance(session, {"ME": {"stack": 1000, "bet": 0}}, bb=None)
        )
        self.assertEqual(session.balance_bb, 2000)


if __name__ == "__main__":
    unittest.main()
