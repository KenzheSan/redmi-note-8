"""Agreed 2026-11-18: no light 3-bet vs an unknown raiser, tighter multiway one-pair calls.

Real hands from history.jsonl 13-18.11; the bot was 3-betting AQo/AJs/KQs against unknown raisers
(11 known hands, -142 BB, 2 won) and paying multiway bets with a middle pair (half-pot: 0 of 6 won).
"""

import unittest
from types import SimpleNamespace
from unittest import mock

from pokerbot.engine import decision_context, tracking, turn_execution
from pokerbot.engine.state import SessionState
from pokerbot.engine.turn_policies import TurnDecision
from pokerbot.poker import preflop
from pokerbot.poker import strategy as st


class TestNoLight3BetVsUnknown(unittest.TestCase):
    def test_blind_hands_call_instead_of_3betting(self):
        cases = (
            (["Ad", "Qh"], 2005, 9950, 1000),
            (["Ad", "Qc"], 2505, 11450, 1000),
            (["Ac", "Qd"], 3025, 6015, 1000),
            (["Ac", "Jc"], 1000, 4995, 1000),
            (["Ac", "Qh"], 1750, 5495, 500),
        )
        for hole, call, pot, bb in cases:
            with self.subTest(hole=hole, call=call):
                self.assertEqual(st.decide(hole, [], call, pot, bb, "BB", 5)[0], "call")

    def test_co_kqs_calls_and_aqs_keeps_the_3bet(self):
        self.assertEqual(
            st.decide(["Kc", "Qc"], [], 2750, 4245, 1000, "CO", 5)[0], "call"
        )
        action, why, _ = st.decide(["Ac", "Qc"], [], 2750, 4245, 1000, "CO", 5)
        self.assertEqual(action, "raise")
        self.assertIn("3bet vs unknown", why)

    def test_maniac_gets_the_value_3bet_and_station_a_call(self):
        expected = {
            "maniac": ("raise", "3bet vs maniac"),
            "station": ("call", preflop.STATION_CALL),
        }
        for villain, (action_expected, marker) in expected.items():
            with self.subTest(villain=villain):
                action, why, _ = st.decide(
                    ["Ad", "Qh"],
                    [],
                    2005,
                    9950,
                    1000,
                    "BB",
                    5,
                    ctx={"villain": villain},
                )
                self.assertEqual(action, action_expected)
                self.assertIn(marker, why)


class TestMultiwayMiddlePair(unittest.TestCase):
    def test_three_way_middle_pair_folds_a_half_pot_bet(self):
        cases = (
            (["9h", "9d"], ["8s", "Kd", "Kc"], 3770, 11250, 500, 96650),
            (["Kh", "Th"], ["2h", "Ad", "Tc"], 1020, 3065, 200, 10350),
        )
        for hole, board, call, pot, bb, depth in cases:
            ctx = {"bb": bb, "eff_low": depth}
            with self.subTest(hole=hole):
                self.assertEqual(
                    st.postflop(hole, board, call, pot, False, 2, ctx=dict(ctx))[0],
                    "fold",
                )
                self.assertEqual(
                    st.postflop(hole, board, call, pot, False, 1, ctx=dict(ctx))[0],
                    "call",
                )

    def test_three_way_middle_pair_still_calls_a_third_of_the_pot(self):
        self.assertEqual(
            st.postflop(
                ["Kc", "Jc"],
                ["Ks", "4d", "Ac"],
                4000,
                25950,
                False,
                2,
                ctx={"bb": 1000},
            )[0],
            "call",
        )


class TestRaiseAfterOurMultiwayCall(unittest.TestCase):
    def test_one_pair_folds_the_raise_after_our_call(self):
        args = (["Kc", "Jc"], ["Ks", "4d", "Ac"], 16305, 59450, False, 2)
        action, why, _ = st.postflop(
            *args, ctx={"bb": 1000, "called_this_street": True}
        )
        self.assertEqual(action, "fold")
        self.assertIn("raised after our multiway call", why)
        self.assertNotIn(
            "raised after our multiway call",
            st.postflop(
                *args,
                ctx={"bb": 1000, "called_this_street": True, "villain": "maniac"},
            )[1],
        )

    def test_review_cheap_price_committed_allin_and_made_hands_keep_old_rules(self):
        cases = (
            (["Ah", "Kd"], ["Ks", "7d", "2c"], 500, 30000, {}),
            (["Ah", "Kd"], ["Ks", "7d", "2c"], 16305, 59450, {"villain_allin": True}),
            (["9h", "2c"], ["5d", "6s", "7c", "8h"], 16305, 59450, {}),
        )
        for hole, board, call, pot, extra in cases:
            ctx = dict(bb=1000, eff=100000, called_this_street=True, **extra)
            with self.subTest(hole=hole, extra=extra):
                why = st.postflop(hole, board, call, pot, False, 2, ctx=ctx)[1]
                self.assertNotIn("raised after our multiway call", why)

    def test_heads_up_is_unchanged(self):
        args = (["Ks", "Kh"], ["Ts", "Jc", "Jd"], 2000, 9000, False, 1)
        why = st.postflop(*args, ctx={"bb": 500, "called_this_street": True})[1]
        self.assertNotIn("raised after our multiway call", why)


class TestCalledThisStreetProof(unittest.TestCase):
    BOARD = ("Ks", "4d", "Ac")

    def test_requires_our_whole_call_on_the_table(self):
        called = (self.BOARD, 4000, 1)
        self.assertTrue(
            tracking.called_this_street(called, list(self.BOARD), 16305, 20305)
        )
        self.assertFalse(
            tracking.called_this_street(called, list(self.BOARD), 3000, 4000)
        )
        self.assertFalse(
            tracking.called_this_street(None, list(self.BOARD), 16305, 20305)
        )
        self.assertFalse(
            tracking.called_this_street(called, ["Ks", "4d", "Ac", "2h"], 16305, 20305)
        )
        self.assertFalse(
            tracking.called_this_street(called, list(self.BOARD), None, 20305)
        )
        self.assertFalse(
            tracking.called_this_street(called, list(self.BOARD), 16305, None)
        )

    def record(self, bet, step):
        return dict(bet=bet if step == 1 else None, shown_bet=bet, bet_step=step)

    def seen(self, paid, shown, bet):
        """The flag as decision_context builds it; a rounded bet is kept in shown_bet, bet is None."""
        me = self.record(*bet)
        call = tracking.call_increment(shown, me)
        called = (self.BOARD, *paid)
        return tracking.called_this_street(called, list(self.BOARD), call, shown, me)

    def test_a_rounded_label_does_not_hide_our_call(self):
        """9c8c 24.11 20:43, Qc5d 09.12 11:24 and the review's 12.3K: our bet reads as its lower bound."""
        self.assertTrue(self.seen((4500, 10), 14600, (4500, 10)))
        self.assertTrue(self.seen((1000, 10), 4250, (1000, 10)))
        self.assertTrue(self.seen((12300, 100), 36900, (12300, 100)))
        self.assertTrue(self.seen((12340, 1), 36900, (12300, 100)))

    def test_the_loop_remembers_the_label_step_of_our_call(self):
        session = SessionState(history=SimpleNamespace(hand=None))
        board = list(self.BOARD)
        with (
            mock.patch.object(turn_execution, "actions"),
            mock.patch.object(turn_execution.logger, "safe_log"),
        ):
            turn_execution.execute(
                session,
                SimpleNamespace(dry_run=False),
                {},
                ["Kc", "Jc"],
                board,
                {"call": 12300, "call_step": 100},
                TurnDecision("call", "pair_top", 0),
                button=None,
                final="call",
                call=12300,
                bb=500,
                eff=None,
                raise_checks_freshness=False,
                float_applied=False,
            )
        me = self.record(12300, 100)
        built, _, call = decision_context.build(
            session,
            SimpleNamespace(),
            board,
            {"call": 36900, "pot": 90000},
            history_hand=None,
            seat_info={"ME": me},
            in_hand=["TR"],
            eff=None,
            bb=500,
        )
        self.assertEqual(call, 24650)
        self.assertTrue(built["called_this_street"])

    def test_a_lost_call_or_the_same_price_is_no_raise_after_our_call(self):
        """7d6c 02.12 21:35: the Call to 7450 never reached the table, our 1820 stayed."""
        self.assertFalse(self.seen((7450, 10), 7450, (1820, 10)))
        self.assertFalse(self.seen((7450, 10), 20000, (1820, 10)))
        self.assertFalse(self.seen((12300, 100), 12340, (12300, 100)))


if __name__ == "__main__":
    unittest.main()
