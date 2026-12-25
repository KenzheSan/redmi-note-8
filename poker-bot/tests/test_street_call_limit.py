"""One pair or a draw pays at most two calls on one street (agreed 2026-12-25).

Small raises in turn made a top pair pay 2-4 BB steps up to 120 BB: every price was cheap. The journal
of 13.11-24.12 holds 13 streets with two calls and none with three."""

import unittest
from types import SimpleNamespace
from unittest import mock

from pokerbot.engine import decision_context, tracking, turn_execution
from pokerbot.engine.state import SessionState
from pokerbot.engine.turn_policies import TurnDecision
from pokerbot.poker import hand_story, strategy

BB = 1000
TOP = ("Ah Td", "As 7c 2d")


def decide(hole, board, calls, front=6, level=8, opponents=2, **changes):
    ctx = dict(
        shown_call=level * BB,
        hero_bet_low=front * BB,
        eff=200 * BB,
        eff_low=200 * BB,
        hero_stack_low=194 * BB,
        hero_covers=True,
        called_this_street=calls > 0,
        calls_this_street=calls,
    )
    ctx.update(changes)
    return strategy.decide(
        hole.split(),
        board.split(),
        (level - front) * BB,
        (12 + 2 * level) * BB,
        BB,
        opponents=opponents,
        ctx=ctx,
    )


class StreetCallLimitTest(unittest.TestCase):
    def test_the_third_call_folds_one_pair_and_draws(self):
        for hole, board in (
            TOP,
            ("9h 8h", "9s 7c 2d"),
            ("Kh Kd", "9s 7c 2d"),
            ("Ah Td", "As 7c 2d 9h Jc"),
            ("Qh Jh", "9h 4h 2c"),
        ):
            for opponents in (1, 2):
                with self.subTest(hole=hole, board=board, opponents=opponents):
                    action, why, _ = decide(hole, board, 2, opponents=opponents)
                    self.assertEqual(action, "fold", why)
                    self.assertIn(strategy.STREET_CALL_LIMIT, why)

    def test_the_second_call_keeps_its_rule(self):
        for calls in (0, 1):
            action, why, _ = decide(*TOP, calls)
            self.assertEqual(action, "call", why)

    def test_two_pair_and_better_are_not_limited(self):
        for hole, board in (
            ("Ah 7d", "As 7c 2d"),
            ("7h 7d", "As 7c 2d"),
            ("Ah Kh", "Qh 7h 2h"),
            ("Ah Td", "As Ac 2d"),
        ):
            why = decide(hole, board, 3)[1]
            self.assertNotIn(strategy.STREET_CALL_LIMIT, why)

    def test_an_all_in_a_closing_call_and_a_committed_stack_keep_their_rules(self):
        for ctx in (
            dict(villain_allin=True),
            dict(allin_badge_max=True),
            dict(eff=8 * BB, eff_low=8 * BB),
            dict(eff=15 * BB, eff_low=15 * BB),
        ):
            why = decide(*TOP, 2, **ctx)[1]
            self.assertNotIn(strategy.STREET_CALL_LIMIT, why)

    def test_our_last_chips_are_not_limited(self):
        rest = dict(eff=None, eff_low=None, hero_stack_low=4 * BB, level=10)
        self.assertEqual(decide(*TOP, 2, **rest)[0], "call")
        rest["hero_stack_conflict"] = True
        self.assertEqual(decide(*TOP, 2, **rest)[0], "fold")
        rest = dict(eff=None, eff_low=None, hero_stack_low=20 * BB)
        self.assertEqual(decide(*TOP, 2, **rest)[0], "fold")

    def test_a_stack_read_below_the_call_does_not_lift_the_limit(self):
        for depth in (200 * BB, BB, None):
            misread = dict(eff=depth, eff_low=depth, hero_stack_low=BB)
            self.assertEqual(decide(*TOP, 2, **misread)[0], "fold", depth)

    def test_a_river_hand_nobody_beats_is_not_folded(self):
        for board in ("As Ks Qs Js Ts", "Ad Kc Qs Jh Ts"):
            self.assertEqual(decide("2h 3d", board, 2)[0], "call")

    def test_only_a_betting_closed_now_lifts_the_limit(self):
        pots = dict(required=True, known=False, all_in=["BL"])
        both = dict(pots=pots, opponent_seats=("BL", "TR"))
        self.assertEqual(decide(*TOP, 2, **both)[0], "fold")
        hidden = dict(pots=pots, opponent_seats=("TR",), opponents=1)
        self.assertEqual(decide(*TOP, 2, **hidden)[0], "fold")
        pots["all_in"] = ["BL", "TR"]
        self.assertEqual(decide(*TOP, 2, **both)[0], "call")

    def test_a_river_call_that_ends_the_hand_is_not_limited(self):
        river = ("Ah Kd", "As 7c 2d 9h Js", 2)
        closing = dict(live_behind=0, owed_high=2 * BB)
        self.assertEqual(decide(*river, **closing)[0], "call")
        self.assertEqual(decide(*river, live_behind=1, owed_high=2 * BB)[0], "fold")
        self.assertEqual(decide(*river, live_behind=0, owed_high=None)[0], "fold")
        self.assertEqual(decide(*TOP, 2, **closing)[0], "fold")

    def test_a_regular_all_in_lifts_the_limit(self):
        self.assertEqual(decide(*TOP, 2, top_bet_allin=True)[0], "call")

    def test_a_free_check_is_never_folded(self):
        ctx = dict(calls_this_street=2, eff=200 * BB)
        action = strategy.decide(
            TOP[0].split(), TOP[1].split(), 0, 40 * BB, BB, ctx=ctx
        )[0]
        self.assertNotEqual(action, "fold")

    def test_the_reason_is_russian(self):
        self.assertIn("третий колл на улице", hand_story.reason(decide(*TOP, 2)[1]))


class DeliveredCallsTest(unittest.TestCase):
    """The loop counts only the calls that reached the table on this board."""

    BOARD = ["As", "7c", "2d"]

    def setUp(self):
        self.session = SessionState(history=SimpleNamespace(hand=None))

    def call(self, label, board=None):
        with (
            mock.patch.object(turn_execution, "actions"),
            mock.patch.object(turn_execution.logger, "safe_log"),
        ):
            turn_execution.execute(
                self.session,
                SimpleNamespace(dry_run=False),
                {},
                TOP[0].split(),
                self.BOARD if board is None else board,
                {"call": label, "call_step": 10},
                TurnDecision("call", "pair_top", 0),
                button=None,
                final="call",
                call=label,
                bb=BB,
                eff=None,
                raise_checks_freshness=False,
                float_applied=False,
            )

    def raise_to(self, amount, result, board=()):
        with (
            mock.patch.object(turn_execution, "actions") as actions,
            mock.patch.object(turn_execution.logger, "safe_log"),
        ):
            actions.do_raise.return_value = result
            actions.InputTimedOut = TimeoutError
            actions.FELT_COVERED = "felt"
            turn_execution.execute(
                self.session,
                SimpleNamespace(dry_run=False),
                {},
                TOP[0].split(),
                list(board),
                {"call": 4000, "call_step": 10},
                TurnDecision("raise", "AA BTN 3bet", amount),
                button=None,
                final="raise",
                call=4000,
                bb=BB,
                eff=None,
                raise_checks_freshness=False,
                float_applied=False,
            )

    def seen(self, label, front, board=None):
        return self.context(label, front, board)["calls_this_street"]

    def context(self, label, front, board=None, step=10):
        return decision_context.build(
            self.session,
            SimpleNamespace(),
            self.BOARD if board is None else board,
            {"call": label, "call_step": step, "pot": 90000},
            history_hand=None,
            seat_info={"ME": dict(bet=None, shown_bet=front, bet_step=10)},
            in_hand=["TR"],
            eff=None,
            bb=BB,
        )[0]

    def test_each_delivered_call_counts_once(self):
        self.assertEqual(self.seen(4000, 0), 0)
        self.call(4000)
        self.assertEqual(self.seen(8000, 4000), 1)
        self.assertEqual(self.seen(8000, 4000), 1)
        self.call(8000)
        self.assertEqual(self.seen(12000, 8000), 2)

    def test_a_call_counts_when_our_bet_is_unread_and_the_price_grew(self):
        self.call(4000)
        self.assertEqual(self.seen(8000, 4000), 1)
        self.call(8000)
        self.assertEqual(self.seen(8000, None), 1)
        self.assertEqual(self.seen(12000, None), 2)

    def after_call(self, label, step=10):
        return self.context(label, 0, [], step)["called_preflop"]

    def test_a_preflop_call_counts_only_when_the_label_grew(self):
        self.assertFalse(self.after_call(9000))
        self.call(4360, [])
        self.assertFalse(self.after_call(4360))
        self.assertFalse(self.after_call(4400, 100))
        self.assertTrue(self.after_call(9000))
        tracking.track_hand(self.session, ["Kh", "Kd"], [], "BL")
        self.assertFalse(self.after_call(9000))

    def test_only_a_sent_raise_forgets_the_preflop_call(self):
        for result, called in (
            ("panel below minimum; cancelled", True),
            ("open panel input unconfirmed; waiting", True),
            ("raise unavailable -> call", True),
            ("raise input unconfirmed; waiting", False),
            ("raised via slider=9000", False),
        ):
            self.call(4000, [])
            self.raise_to(9000, result)
            self.session.hand.aggressor = False
            self.assertEqual(self.after_call(9000), called, result)

    def test_a_call_instead_of_an_unavailable_raise_counts(self):
        self.raise_to(9000, "raise unavailable -> call", self.BOARD)
        self.assertEqual(self.seen(8000, 4000), 1)

    def test_a_rounded_repeat_of_the_same_label_does_not_count(self):
        self.call(12360)
        self.assertEqual(self.context(12400, None, step=100)["calls_this_street"], 0)
        self.assertEqual(self.context(12600, None, step=100)["calls_this_street"], 1)

    def test_the_loop_names_the_opponents(self):
        self.assertEqual(self.context(4000, 0)["opponent_seats"], ("TR",))

    def test_a_lost_call_and_a_new_street_do_not_count(self):
        self.call(4000)
        self.assertEqual(self.seen(8000, 1000), 0)
        self.call(8000)
        self.assertEqual(self.seen(12000, 8000), 1)
        self.assertEqual(self.seen(5000, 0, self.BOARD + ["9h"]), 0)


if __name__ == "__main__":
    unittest.main()
