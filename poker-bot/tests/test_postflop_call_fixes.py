"""Agreed call corrections from session fd797616b5e4, without requiring labels."""

import unittest

from pokerbot.engine import tracking
from pokerbot.engine.state import SessionState
from pokerbot.poker import facing_bet, hand_eval
from pokerbot.poker import strategy as st


def play(hole, board, call, pot, opponents=1, **context):
    return st.postflop(
        hole, board, call, pot, False, opponents, dict(bb=5000, **context)
    )


class TestDrawCallCorrections(unittest.TestCase):
    def test_hand_38_does_not_buy_overcard_outs_on_a_three_club_turn(self):
        result = play(["Kh", "Tc"], ["3c", "7s", "5c", "2c"], 22500, 67450, 2)
        self.assertEqual(result[0], "fold")

    def test_three_suited_board_removes_overcard_bonus_even_heads_up(self):
        hole, board = ["Kh", "Tc"], ["3c", "7s", "5c", "2c"]
        self.assertEqual(
            facing_bet.draw_outs(hole, board, hand_eval.outs(hole, board)), 9
        )
        self.assertEqual(play(hole, board, 22500, 67450)[0], "fold")

    def test_heads_up_keeps_its_bonus_but_multiway_does_not(self):
        hole, board = ["Kh", "Th"], ["3h", "7s", "5h", "2c"]
        self.assertEqual(play(hole, board, 22500, 67450)[0], "call")
        self.assertEqual(play(hole, board, 22500, 67450, 2)[0], "fold")

    def test_a_cheap_multiway_draw_still_calls_without_overcard_bonus(self):
        action, why, _ = play(["Kh", "Th"], ["3h", "7s", "5h", "2c"], 5000, 44950, 2)
        self.assertEqual(action, "call")
        self.assertIn("draw9", why)

    def test_overcards_alone_are_not_a_draw(self):
        self.assertEqual(facing_bet.draw_outs(["Kh", "Tc"], ["3c", "7s", "5d"], 0), 0)


class TestRepeatedMiddlePairCalls(unittest.TestCase):
    hole = ["Qs", "Qh"]
    flop = ["Ad", "8c", "7c"]
    turn = ["Ad", "8c", "7c", "Ts"]

    def test_oleg_a7_turn_does_not_pay_again_just_because_vpip_is_high(self):
        action, why, _ = play(
            ["Ad", "7d"],
            ["7s", "5h", "Td", "2c"],
            90000,
            269500,
            prev_street_action="call",
            villain="station",
        )
        self.assertEqual(action, "fold")
        self.assertIn("after flop call", why)

    def test_first_turn_call_remains_and_a_maniac_repay_folds(self):
        cases = (
            ("station", "check", "call"),
            ("maniac", "check", "call"),
            ("maniac", "call", "fold"),
        )
        for villain, previous, expected in cases:
            with self.subTest(villain=villain, previous=previous):
                self.assertEqual(
                    play(
                        ["Ad", "7d"],
                        ["7s", "5h", "Td", "2c"],
                        90000,
                        269500,
                        prev_street_action=previous,
                        villain=villain,
                    )[0],
                    expected,
                )

    def test_station_guard_keeps_a_free_check_improvement_and_sufficient_draw(self):
        context = {"prev_street_action": "call", "villain": "station"}
        cases = (
            (["Ad", "7d"], ["7s", "5h", "Td", "2c"], 0, 179500, "check"),
            (["Ad", "7d"], ["7s", "5h", "Td", "7c"], 90000, 269500, "raise"),
            (["9s", "9d"], ["Th", "8c", "6s", "2d"], 1000, 49950, "call"),
        )
        for hole, board, call, pot, expected in cases:
            with self.subTest(hole=hole, board=board):
                self.assertEqual(play(hole, board, call, pot, **context)[0], expected)

    def test_hand_151_calls_flop_but_does_not_pay_the_second_barrel(self):
        self.assertEqual(play(self.hole, self.flop, 22500, 67450)[0], "call")
        self.assertEqual(
            play(self.hole, self.turn, 45000, 134500, prev_street_action="call")[0],
            "fold",
        )

    def test_free_check_and_a_first_paid_turn_remain_available(self):
        self.assertEqual(
            play(self.hole, self.turn, 0, 89950, prev_street_action="call")[0], "check"
        )
        self.assertEqual(
            play(self.hole, self.turn, 45000, 134500, prev_street_action="check")[0],
            "call",
        )

    def test_known_maniac_no_longer_gets_the_second_barrel_paid(self):
        self.assertEqual(
            play(
                self.hole,
                self.turn,
                45000,
                134500,
                prev_street_action="call",
                villain="maniac",
            )[0],
            "fold",
        )

    def test_improving_to_a_set_uses_the_strong_hand_rule(self):
        self.assertEqual(
            play(
                self.hole,
                ["Ad", "8c", "7c", "Qd"],
                45000,
                134500,
                prev_street_action="call",
            )[0],
            "raise",
        )

    def test_sufficient_draw_remains_available_after_a_flop_call(self):
        self.assertEqual(
            play(
                ["9h", "8h"],
                ["Th", "8c", "2h", "3d"],
                5000,
                44950,
                prev_street_action="call",
            )[0],
            "call",
        )

    def test_middle_pair_can_still_pay_for_a_sufficient_independent_draw(self):
        hole, board = ["9s", "9d"], ["Th", "8c", "6s", "2d"]
        self.assertEqual(hand_eval.classify(hole, board), "pair_mid")
        action, why, _ = play(hole, board, 1000, 49950, prev_street_action="call")
        self.assertEqual(action, "call")
        self.assertIn("draw4", why)

    def test_missing_label_uses_unknown_rules_not_a_legacy_nickname_profile(self):
        session = SessionState()
        session.players["bob"] = {"hands": 100, "vpip": 90}
        seats = {"ME": {"cards": True}, "TL": {"cards": True, "name": "Bob"}}
        kind = tracking.villain_kind(session, self.turn, seats, ["TL"])
        self.assertIsNone(kind)
        context = dict(prev_street_action="call")
        implicit = play(self.hole, self.turn, 45000, 134500, **context)
        explicit = play(self.hole, self.turn, 45000, 134500, villain=kind, **context)
        self.assertEqual(implicit, explicit)
        self.assertEqual(explicit[0], "fold")


if __name__ == "__main__":
    unittest.main()
