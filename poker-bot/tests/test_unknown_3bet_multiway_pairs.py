"""Agreed 2026-11-18: no light 3-bet vs an unknown raiser, tighter multiway one-pair calls.

Real hands from history.jsonl 13-18.11; the bot was 3-betting AQo/AJs/KQs against unknown raisers
(11 known hands, -142 BB, 2 won) and paying multiway bets with a middle pair (half-pot: 0 of 6 won).
"""

import unittest

from pokerbot.engine import tracking
from pokerbot.poker import strategy as st


class TestNoLight3BetVsUnknown(unittest.TestCase):
    def test_blind_hands_call_instead_of_3betting(self):
        cases = (
            # hole, call, pot: the 3-bet the bot made (18.11 01:02 AdQh 18030, 01:15 AdQc 21030,
            # 01:33 AcQd 16100, 17.11 18:54 AcJc 18000, 04:54 AQo 11250 at BB 500).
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
        # 17.11 09:36 KQs CO 3-bet 8250 vs an unknown 3750 open, then folded the flop.
        self.assertEqual(
            st.decide(["Kc", "Qc"], [], 2750, 4245, 1000, "CO", 5)[0], "call"
        )
        action, why, _ = st.decide(["Ac", "Qc"], [], 2750, 4245, 1000, "CO", 5)
        self.assertEqual(action, "raise")
        self.assertIn("3bet vs unknown", why)

    def test_station_and_maniac_still_get_the_value_3bet(self):
        for villain in ("station", "maniac"):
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
                self.assertEqual(action, "raise")
                self.assertIn(f"3bet vs {villain}", why)


class TestMultiwayMiddlePair(unittest.TestCase):
    def test_three_way_middle_pair_folds_a_half_pot_bet(self):
        # 16.11 02:02 9h9d on 8s-Kd-Kc paid 3770 into 7480 three-way (-12.6 BB);
        # 13.11 10:51 KhTh on 2h-Ad-Tc paid 1020 into 2045 three-way (-8.5 BB).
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
                # Heads-up the same half-pot bet is still called.
                self.assertEqual(
                    st.postflop(hole, board, call, pot, False, 1, ctx=dict(ctx))[0],
                    "call",
                )

    def test_three_way_middle_pair_still_calls_a_third_of_the_pot(self):
        # 18.11 02:22 KcJc on Ks-4d-Ac: the first 4000 into 21950 (18%) stays a call.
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
        # 18.11 02:23 KcJc paid 16305 more after BL raised to 20300 behind our 4000 call (KK, AQ).
        args = (["Kc", "Jc"], ["Ks", "4d", "Ac"], 16305, 59450, False, 2)
        action, why, _ = st.postflop(
            *args, ctx={"bb": 1000, "called_this_street": True}
        )
        self.assertEqual(action, "fold")
        self.assertIn("raised after our multiway call", why)
        # A maniac keeps the old answer, and so does the same price without our earlier call.
        self.assertNotIn(
            "raised after our multiway call",
            st.postflop(
                *args,
                ctx={"bb": 1000, "called_this_street": True, "villain": "maniac"},
            )[1],
        )

    def test_review_cheap_price_committed_allin_and_made_hands_keep_old_rules(self):
        # Review 2026-11-18: a min-raise at 1.6%, a villain all-in, a committed stack and a made
        # straight are not "one pair facing a raise".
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
        # 16.11 10:54 KsKh on Ts-Jc-Jd (pair_top) paid a second bet; heads-up keeps the old rules.
        args = (["Ks", "Kh"], ["Ts", "Jc", "Jd"], 2000, 9000, False, 1)
        why = st.postflop(*args, ctx={"bb": 500, "called_this_street": True})[1]
        self.assertNotIn("raised after our multiway call", why)


class TestCalledThisStreetProof(unittest.TestCase):
    BOARD = ("Ks", "4d", "Ac")

    def test_requires_our_whole_call_on_the_table(self):
        # 18.11 02:23 KcJc: Call sent at 4000 total; then 20305 shown with our 4000 in front.
        called = (self.BOARD, 4000)
        self.assertTrue(
            tracking.called_this_street(called, list(self.BOARD), 16305, 20305)
        )
        # Review 2026-11-18: we bet 1000, A raised to 4000, our Call was lost: only our 1000 is
        # in front, so facing 3000 more is not a raise after our call.
        self.assertFalse(
            tracking.called_this_street(called, list(self.BOARD), 3000, 4000)
        )
        # No Call sent, a Call on another street, unread amounts.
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


if __name__ == "__main__":
    unittest.main()
