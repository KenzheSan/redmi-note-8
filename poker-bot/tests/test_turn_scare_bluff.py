"""Half-pot bluff on a scare turn heads-up (agreed with the user 2026-12-02, backlog item 4).

The turn brings the third card of a suit or a new possible straight, we check air (weak, under 8
outs, no pair of ours, no ace) on a free turn against a confirmed unknown player. Journal 13.11-02.12:
the pool folded 65% to heads-up turn bets on a flush turn (150) and 47% on a straight turn (315), our
own such bets 76% (41); half pot needs 33%. Stations, maniacs, nits, regulars and unread or
unconfirmed identities keep the check (the user's choice). Every hand below is a real journal line.
"""

import unittest

from pokerbot.engine import turn_execution, turn_policies
from pokerbot.poker import hand_eval
from pokerbot.poker import strategy as st

UNKNOWN = {"villain": None, "villain_reason": "too_few_known_hands"}


def turn(hole, board, pot, bb, aggressor=True, opponents=1, **ctx):
    full = dict(UNKNOWN, bb=bb, prev_street_action="check")
    full.update(ctx)
    return st.decide(hole, board, 0, pot, bb, "BTN", 5, aggressor, opponents, full)


QT = (
    ["Qh", "Td"],
    ["6c", "Kc", "8d", "4c"],
    1495,
    500,
    dict(eff=28950, aggressor=False),
)
NINE_EIGHT = (
    ["9d", "8d"],
    ["6h", "2s", "Ah", "3c"],
    6765,
    500,
    dict(
        eff_low=19901,
        hero_stack_low=31150,
        villain_reason="unclassified_statistics",
        aggressor=True,
    ),
)


def real(case, **extra):
    hole, board, pot, bb, ctx = case
    ctx = dict(ctx, **extra)
    return turn(hole, board, pot, bb, **ctx)


class TestTurnScareBluff(unittest.TestCase):
    def test_real_flush_turn_check_becomes_half_pot_bluff(self):
        action, why, size = real(QT)
        self.assertEqual((action, size), ("raise", 747))
        self.assertTrue(why.endswith(st.TURN_SCARE_BLUFF), why)

    def test_real_straight_turn_check_becomes_half_pot_bluff(self):
        action, why, size = real(NINE_EIGHT)
        self.assertEqual((action, size), ("raise", 3382))
        self.assertTrue(why.endswith(st.TURN_SCARE_BLUFF), why)

    def test_blank_turn_keeps_the_check(self):
        hole, _, pot, bb, ctx = QT
        self.assertEqual(
            turn(hole, ["6c", "Kc", "8d", "2h"], pot, bb, **ctx)[0], "check"
        )

    def test_villain_kinds_and_unconfirmed_identity_keep_the_check(self):
        for extra in (
            dict(villain="station"),
            dict(villain="maniac"),
            dict(villain="nit"),
            dict(villain="reg"),
            dict(villain_reason="label_unread"),
            dict(villain_reason="identity_unconfirmed"),
            dict(villain_reason=None),
        ):
            with self.subTest(extra=extra):
                self.assertEqual(real(QT, **extra)[0], "check")

    def test_ace_pair_multiway_attempt_and_all_in_keep_the_check(self):
        _, board, pot, bb, ctx = QT
        self.assertEqual(turn(["Ah", "Td"], board, pot, bb, **ctx)[0], "check")
        self.assertEqual(turn(["Qh", "8s"], board, pot, bb, **ctx)[0], "check")
        self.assertEqual(real(QT, opponents=2)[0], "check")
        self.assertEqual(real(QT, raised_this_street=True)[0], "check")
        self.assertEqual(real(QT, pots={"all_in": ["TL"]})[0], "check")

    def test_no_bluff_after_our_called_bet_on_a_draw_flop(self):
        self.assertEqual(
            turn(
                ["Kd", "Qd"],
                ["As", "2d", "8s", "6s"],
                19950,
                500,
                eff=20350,
                prev_street_action="raise",
                flop_bet_delivered=True,
                earlier_bet_delivered=True,
            )[0],
            "check",
        )
        self.assertEqual(
            turn(
                ["Kd", "Td"],
                ["5d", "Ah", "Qs", "4h"],
                12850,
                500,
                eff=60000,
                prev_street_action="raise",
                flop_bet_delivered=True,
                earlier_bet_delivered=True,
            )[0],
            "check",
        )
        self.assertEqual(real(QT, flop_air_cbet=True)[0], "check")
        self.assertEqual(real(QT, flop_multiway_draw=True)[0], "check")

    def test_three_of_a_suit_already_on_board_is_no_scare(self):
        self.assertEqual(
            turn(["9d", "5d"], ["8s", "2s", "Qs", "Td"], 1245, 500, eff=55850)[0],
            "check",
        )
        self.assertEqual(
            turn(["Jh", "5c"], ["Ks", "9s", "3s", "Qs"], 4000, 500, eff=55850)[0],
            "check",
        )

    def test_a_bluff_that_does_not_fit_the_depth_checks(self):
        action, why, _ = turn(
            ["Qh", "Td"], ["6c", "Kc", "8d", "4c"], 19950, 500, eff=8000
        )
        self.assertEqual(action, "check")
        self.assertNotIn(st.TURN_SCARE_BLUFF, why)

    def test_refused_bluff_is_logged_apart_from_a_bet(self):
        action, why, _ = real(QT, eff=None)
        self.assertEqual(action, "check")
        self.assertNotIn(st.TURN_SCARE_BLUFF, why)
        self.assertIn(st.TURN_SCARE_REFUSED, why)

    def test_executor_limits_and_protects_the_size(self):
        self.assertIn(st.TURN_SCARE_BLUFF, turn_policies.BLUFF_LIMIT_MARKERS)
        self.assertEqual(
            turn_execution.raise_minimum(
                "raise", 1000, 50, "weak turn" + st.TURN_SCARE_BLUFF, False
            ),
            900,
        )


class TestScareTurn(unittest.TestCase):
    def test_flush_and_straight_turns(self):
        self.assertEqual(hand_eval.scare_turn(["6c", "Kc", "8d", "4c"]), "flush")
        self.assertEqual(hand_eval.scare_turn(["6h", "2s", "Ah", "3c"]), "straight")
        self.assertEqual(hand_eval.scare_turn(["8d", "7s", "2c", "4d"]), "straight")
        self.assertIsNone(hand_eval.scare_turn(["As", "2d", "8s", "Kh"]))
        self.assertIsNone(hand_eval.scare_turn(["As", "2s", "8s", "Kh"]))
        self.assertIsNone(hand_eval.scare_turn(["8s", "2s", "Qs", "Td"]))
        self.assertIsNone(hand_eval.scare_turn(["9s", "8d", "7c", "2h"]))
        self.assertIsNone(hand_eval.scare_turn(["As", "2d", "8s"]))


if __name__ == "__main__":
    unittest.main()
