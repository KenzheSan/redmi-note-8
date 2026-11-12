"""River one-pair raise veto approved on 2026-11-12; real logged hands."""

import unittest

from pokerbot.poker import strategy


class TestRiverRaiseOnePair(unittest.TestCase):
    # d54eacecaa2d:126 / 83ad12f3fc77:30, audited as S3 / S1 in step 0.
    paired_hole = ["Qc", "5d"]
    paired_board = ["Jh", "6c", "Qs", "9h", "6d"]
    unpaired_hole = ["Ks", "7s"]
    unpaired_board = ["4d", "5h", "2s", "9c", "Kd"]

    def decide(
        self, hole=None, board=None, call=4385, pot=17050, direct=False, bb=200, **ctx
    ):
        hole = self.paired_hole if hole is None else hole
        board = self.paired_board if board is None else board
        ctx = dict(eff=1000000, bb=bb, raised_this_street=True, **ctx)
        if direct:
            return strategy.postflop(hole, board, call, pot, ctx=ctx)
        return strategy.decide(hole, board, call, pot, bb, ctx=ctx)

    def test_real_q5_delivered_bet_raise_folds_in_both_paths(self):
        for direct in (False, True):
            with self.subTest(direct=direct):
                self.assertEqual(
                    self.decide(direct=direct, bet_delivered_this_street=True),
                    ("fold", "river raise one-pair fold price20% (paired_board)", 0),
                )

    def test_real_k7_delivered_bet_raise_folds_in_both_paths(self):
        for direct in (False, True):
            with self.subTest(direct=direct):
                self.assertEqual(
                    self.decide(
                        self.unpaired_hole,
                        self.unpaired_board,
                        60050,
                        119500,
                        direct=direct,
                        bb=5000,
                        bet_delivered_this_street=True,
                        equity=dict(
                            known=True,
                            required=False,
                            hole=self.unpaired_hole,
                            board=self.unpaired_board,
                            equity=0.5598208573256558,
                            stderr_equity=0,
                            assumptions={
                                "TR": {"actions": [{"street": "river"}], "skipped": []}
                            },
                        ),
                    ),
                    ("fold", "river raise one-pair fold price33% (unpaired)", 0),
                )

    def test_cheap_prices_and_exact_boundaries_keep_previous_decision(self):
        for hole, board, call, pot in (
            (self.unpaired_hole, self.unpaired_board, 25000, 75000),
            (self.unpaired_hole, self.unpaired_board, 30000, 70000),
            (self.paired_hole, self.paired_board, 18000, 82000),
            (self.paired_hole, self.paired_board, 20000, 80000),
        ):
            with self.subTest(board=board, call=call):
                self.assertIsNone(
                    strategy.river_raise_one_pair_fold(
                        hole, board, call, pot, {"bet_delivered_this_street": True}
                    )
                )
                self.assertEqual(
                    self.decide(hole, board, call, pot, bet_delivered_this_street=True),
                    self.decide(hole, board, call, pot),
                )

    def test_one_chip_above_each_boundary_folds(self):
        for hole, board, call, pot in (
            (self.paired_hole, self.paired_board, 20001, 80000),
            (self.unpaired_hole, self.unpaired_board, 30001, 70000),
        ):
            with self.subTest(board=board):
                self.assertIsNotNone(
                    strategy.river_raise_one_pair_fold(
                        hole, board, call, pot, {"bet_delivered_this_street": True}
                    )
                )

    def test_maniac_and_first_bet_after_check_do_not_trigger(self):
        for ctx in (
            {"villain": "maniac", "bet_delivered_this_street": True},
            {"street_action": "check"},
            {
                "history_events": [
                    dict(type="input_sent", street="river", action="call")
                ]
            },
        ):
            with self.subTest(ctx=ctx):
                self.assertIsNone(
                    strategy.river_raise_one_pair_fold(
                        self.paired_hole, self.paired_board, 4385, 17050, ctx
                    )
                )
                self.assertNotIn("river raise one-pair", self.decide(**ctx)[1])

    def test_observed_paid_call_and_ordered_bet_raise_prove_raise(self):
        bet = dict(
            type="action", street="river", seat="TR", action="bet", certainty="inferred"
        )
        raise_ = dict(
            type="action",
            street="river",
            seat="BL",
            action="raise",
            certainty="inferred",
        )
        paid = dict(
            type="action",
            street="river",
            seat="ME",
            action="call",
            to=3200,
            certainty="inferred",
        )
        for ctx in (
            {"history_events": [bet, raise_]},
            {"history_events": [paid], "shown_call": 7580},
        ):
            with self.subTest(ctx=ctx):
                self.assertIn("river raise one-pair", self.decide(**ctx)[1])
        for events in (
            [raise_, bet],
            [bet, dict(raise_, action="contribution", certainty="unknown")],
            [bet, dict(type="gap", street="river"), raise_],
        ):
            with self.subTest(events=events):
                self.assertNotIn(
                    "river raise one-pair", self.decide(history_events=events)[1]
                )

    def test_real_showdown_hands_outside_one_pair_are_unchanged(self):
        # Real pool showdowns from step 0, plus its S2 flush and S4 underpair.
        for hole, board in (
            ("Kh 5c", "5d Kd Ts 4c As"),  # e1faae8ca2da:4: two own pairs.
            ("Ac 9h", "2c 7d As 9d 2s"),  # 7558d78add4d:1: two own pairs, paired board.
            ("Qh 6s", "Jh 6c Qs 9h 6d"),  # S3 opponent: full house.
            ("7d 5d", "6c 9d 4s 2d 6d"),  # S2: two-card flush.
            ("Ks Th", "4c 4d 3c 5d Ac"),  # 24ac4f7d590f:8: board pair only.
            ("6s 6c", "8d 3h 4c Ad 5c"),  # S4: weak underpair.
        ):
            with self.subTest(hole=hole):
                self.assertIsNone(
                    strategy.river_raise_one_pair_fold(
                        hole.split(),
                        board.split(),
                        4385,
                        17050,
                        {"bet_delivered_this_street": True},
                    )
                )

    def test_set_and_one_card_straight_flush_do_not_trigger(self):
        # Variants of the real S3 board and existing one-card regression hands.
        for hole, board in (
            ("Qh Qd", "Jh 6c Qs 9h 6d"),
            ("Ac 2d", "Th Js Qd Kc Kh"),
            ("Qc 4d", "Jc 4c 7d 9c 8c"),
        ):
            with self.subTest(hole=hole):
                self.assertIsNone(
                    strategy.river_raise_one_pair_fold(
                        hole.split(),
                        board.split(),
                        4385,
                        17050,
                        {"bet_delivered_this_street": True},
                    )
                )

    def test_overpair_and_middle_pair_use_same_guard(self):
        # Real S1 board with pocket AA or a nine instead of its top pair.
        for hole in (["Ah", "Ac"], ["9h", "7s"]):
            with self.subTest(hole=hole):
                self.assertIsNotNone(
                    strategy.river_raise_one_pair_fold(
                        hole,
                        self.unpaired_board,
                        60050,
                        119500,
                        {"bet_delivered_this_street": True},
                    )
                )

    def test_free_river_and_turn_do_not_trigger(self):
        for board, call in ((self.paired_board, 0), (self.paired_board[:-1], 4385)):
            self.assertIsNone(
                strategy.river_raise_one_pair_fold(
                    self.paired_hole,
                    board,
                    call,
                    17050,
                    {"bet_delivered_this_street": True},
                )
            )

    def test_guard_precedes_positive_money_ev(self):
        equity = dict(
            required=True, known=True, call_ev=10000, stderr_return=1, call_cost=4385
        )
        self.assertEqual(self.decide(equity=equity)[0], "call")
        result = self.decide(equity=equity, bet_delivered_this_street=True)
        self.assertIn("river raise one-pair", result[1])
        self.assertEqual(result[0], "fold")


if __name__ == "__main__":
    unittest.main()
