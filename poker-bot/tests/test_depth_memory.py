"""A villain stack hidden by an action badge keeps a proven lower depth bound for one-pair caps."""

import unittest
from types import SimpleNamespace
from unittest import mock

from pokerbot.adapters.vision import layout, table
from pokerbot.engine import tracking
from pokerbot.engine.state import HandState, SessionState
from pokerbot.poker import strategy


def seat(stack, step=1, bet=0, badge=None):
    """A read_seats record; step 0 is a stack hidden under an action badge."""
    return {
        "stack": stack if step else None,
        "stack_step": step,
        "stack_exact": step == 1,
        "bet": bet,
        "bet_step": 1,
        "bet_exact": True,
        "badge": badge,
    }


class TestDepthMemory(unittest.TestCase):
    def setUp(self):
        self.session = SessionState(hand=HandState(hole=("Ac", "Qd"), history_id=66))

    def context(self, raw, in_hand):
        with (
            mock.patch.object(table, "table_layout", return_value=layout.SEATS_5),
            mock.patch.object(table, "read_seats", return_value=raw),
            mock.patch.object(table, "in_hand_seats", return_value=in_hand),
        ):
            return tracking.table_context(self.session, SimpleNamespace(), [])

    def test_hand_66_turn_keeps_the_hidden_villain_depth(self):
        # 08:23:40 flop: TR '577K' and our '1.10M' are read before anyone acts.
        self.context(
            {
                "ME": seat(1100000, 10000),
                "TR": seat(577000, 1000),
                "BR": seat(2390000, 10000),
            },
            ["TR", "BR"],
        )
        # 08:23:57 turn: TR check-called 130K and its stack hides under the check badge.
        _, _, _, eff = self.context(
            {
                "ME": seat(973000, 1000),
                "TR": seat(447000, 0, badge="check_call"),
                "BR": seat(2390000, 0, badge="fold"),
            },
            ["TR"],
        )
        self.assertIsNone(eff)  # All-in rules still see an unknown depth
        low = self.session.hand.depth_low
        self.assertIsNotNone(low)
        self.assertLessEqual(low, 447000)  # never above TR's real 447K
        self.assertGreater(low, 430000)

    def test_a_villain_read_on_this_frame_needs_no_drop(self):
        self.context({"ME": seat(1100000, 10000), "TR": seat(577000, 1000)}, ["TR"])
        self.assertEqual(self.session.hand.depth_low, 576500)  # lowest value of '577K'

    def test_an_all_in_villain_has_no_remembered_depth(self):
        self.context({"ME": seat(100000), "TR": seat(50000)}, ["TR"])
        self.context({"ME": seat(100000), "TR": seat(0, 0, badge="allin")}, ["TR"])
        self.assertIsNone(self.session.hand.depth_low)

    def test_an_unread_own_stack_gives_no_bound(self):
        self.context({"ME": seat(100000), "TR": seat(50000)}, ["TR"])
        self.context({"ME": seat(0, 0), "TR": seat(0, 0, badge="check_call")}, ["TR"])
        self.assertIsNone(self.session.hand.depth_low)

    def test_a_new_hand_forgets_old_reads(self):
        self.context({"ME": seat(100000), "TR": seat(50000)}, ["TR"])
        tracking.track_hand(self.session, ["7h", "2c"], board=[])
        self.assertEqual(self.session.hand.depth_reads, {})
        self.assertIsNone(self.session.hand.depth_low)


class TestOnePairCapsUseTheLowerBound(unittest.TestCase):
    board = ["Qc", "Th", "6s", "2d"]

    def test_hand_66_turn_bet_is_capped_by_the_remembered_depth(self):
        # Was: eff unknown, 3/4 pot (292125) into 389500 with top pair.
        ctx = {"eff": None, "eff_low": 440000}
        action, why, size = strategy.decide(
            ["Ac", "Qd"], self.board, 0, 389500, 20000, "BTN", 5, False, 1, ctx
        )
        self.assertEqual((action, size), ("raise", 220000))
        self.assertNotIn("allin", why)

    def test_unknown_depth_without_a_bound_keeps_the_old_size(self):
        action, _, size = strategy.decide(
            ["Ac", "Qd"],
            self.board,
            0,
            389500,
            20000,
            "BTN",
            5,
            False,
            1,
            {"eff": None},
        )
        self.assertEqual((action, size), ("raise", 292125))

    def test_one_pair_call_limit_uses_the_lower_bound(self):
        # A 160K river-sized bet is over a third of a remembered 440K depth.
        ctx = {"eff": None, "eff_low": 440000}
        action, _, _ = strategy.decide(
            ["Ac", "Qd"], self.board, 160000, 549500, 20000, "BTN", 5, False, 1, ctx
        )
        self.assertEqual(action, "fold")
        action, _, _ = strategy.decide(
            ["Ac", "Qd"], self.board, 160000, 549500, 20000, "BTN", 5, False, 1, {}
        )
        self.assertEqual(action, "call")


if __name__ == "__main__":
    unittest.main()
