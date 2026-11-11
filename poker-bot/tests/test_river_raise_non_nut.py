"""Approved river raise protection; all decisions go through the public entry point."""

import unittest

from pokerbot.poker import strategy


class TestRiverRaiseNonNut(unittest.TestCase):
    hole = ["7d", "5d"]
    board = ["6c", "9d", "4s", "2d", "6d"]

    def decide(self, hole=None, board=None, call=100050, pot=200000, **ctx):
        return strategy.decide(
            hole or self.hole,
            board or self.board,
            call,
            pot,
            2000,
            ctx=dict(eff=1000000, raised_this_street=True, **ctx),
        )

    def test_real_hand_after_river_call(self):
        result = self.decide(street_action="call")
        self.assertEqual(result[0], "fold")
        self.assertIn("river raise non-nut fold price33%", result[1])
        self.assertIn("flush_low", result[1])
        self.assertIn("paired_board", result[1])

    def test_first_bet_and_unknown_raise_keep_call(self):
        self.assertEqual(self.decide(call=100000, pot=300000)[0], "call")
        self.assertEqual(self.decide()[0], "call")

    def test_cheap_raise_and_exact_boundary_keep_call(self):
        for call, pot in ((15000, 85000), (20000, 80000)):
            self.assertEqual(
                self.decide(call=call, pot=pot, street_action="call")[0], "call"
            )
        self.assertEqual(
            self.decide(call=20001, pot=80000, street_action="call")[0], "fold"
        )

    def test_ace_and_king_flush_unpaired_keep_call(self):
        for rank in ("A", "K"):
            self.assertEqual(
                self.decide(
                    hole=[rank + "d", "5d"],
                    board=["6c", "9d", "4s", "2d", "Jd"],
                    street_action="call",
                )[0],
                "call",
            )

    def test_ace_flush_paired_folds(self):
        self.assertEqual(
            self.decide(hole=["Ad", "5d"], street_action="call")[0], "fold"
        )

    def test_two_card_lower_straight_folds_top_keeps_call(self):
        board = ["6c", "9d", "8s", "2d", "Kh"]
        result = self.decide(hole=["7h", "5s"], board=board, street_action="call")
        self.assertEqual(result[0], "fold")
        self.assertIn("straight_not_top", result[1])
        self.assertEqual(
            self.decide(
                hole=["Th", "Js"],
                board=["6c", "9d", "8s", "2d", "7h"],
                street_action="call",
            )[0],
            "call",
        )

    def test_top_straight_flush_threat_folds(self):
        result = self.decide(
            hole=["Th", "Js"],
            board=["6d", "9d", "8s", "2d", "7h"],
            street_action="call",
        )
        self.assertEqual(result[0], "fold")
        self.assertIn("flush_board", result[1])

    def test_full_house_and_unbeatable_split_keep_call(self):
        self.assertEqual(
            self.decide(hole=["6h", "9c"], street_action="call")[0], "call"
        )
        self.assertEqual(
            self.decide(
                hole=["2h", "3c"],
                board=["Ah", "Kd", "Qs", "Jc", "Td"],
                street_action="call",
            )[0],
            "call",
        )

    def test_maniac_keeps_call(self):
        self.assertEqual(self.decide(street_action="call", villain="maniac")[0], "call")

    def test_delivered_bet_proves_raise(self):
        self.assertEqual(self.decide(bet_delivered_this_street=True)[0], "fold")

    def test_history_proves_raise_only_in_order_on_same_street(self):
        bet = dict(
            type="action", street="river", seat="TR", action="bet", certainty="observed"
        )
        raise_ = dict(
            type="action",
            street="river",
            seat="BL",
            action="raise",
            certainty="inferred",
        )
        self.assertEqual(self.decide(history_events=[bet, raise_])[0], "fold")
        for events in (
            [raise_, bet],
            [bet],
            [bet, dict(raise_, certainty="unknown")],
            [bet, dict(raise_, street="turn")],
            [bet, dict(raise_, seat="TR")],
            [bet, dict(type="gap", street="river"), raise_],
            [bet, dict(raise_, seat="ME")],
        ):
            with self.subTest(events=events):
                self.assertEqual(self.decide(history_events=events)[0], "call")

    def test_guard_precedes_proven_positive_ev(self):
        equity = dict(
            required=True,
            known=True,
            call_ev=100000,
            stderr_return=10,
            call_cost=100050,
        )
        self.assertEqual(self.decide(equity=equity)[0], "call")
        self.assertEqual(self.decide(equity=equity, street_action="call")[0], "fold")
        self.assertEqual(
            self.decide(equity=equity, street_action="call", villain="maniac")[0],
            "call",
        )

    def test_no_change_on_turn_or_free_river(self):
        self.assertEqual(
            self.decide(board=self.board[:-1], street_action="call"),
            self.decide(board=self.board[:-1]),
        )
        self.assertEqual(self.decide(call=0, street_action="call"), self.decide(call=0))

    def test_nuts_value_raise_unchanged(self):
        args = (["Ad", "5d"], ["6c", "9d", "4s", "2d", "Jd"], 100000, 200000, 2000)
        baseline = strategy.decide(*args)
        self.assertEqual(baseline[0], "raise")
        self.assertEqual(
            strategy.decide(*args, ctx={"street_action": "call"}), baseline
        )
