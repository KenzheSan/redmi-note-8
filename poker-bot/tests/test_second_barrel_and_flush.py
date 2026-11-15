"""Two postflop calls agreed with the user on 2026-11-15, each checked on real hands from bot.log.

Turn: top pair that called the flop folds a second bet above 20% of the final pot. 13-15 Nov one pair
that called the flop and faced another turn bet won 0 of 11 hands (-158 BB).
River: a flush made with one card on a four-flush board calls a bet up to the pot when at most two unseen
higher flush cards beat it. The pool bet such rivers with flushes in 11 of 12 shown hands."""

import unittest

from pokerbot.poker import strategy as st


def postflop(hole, board, pot, call, opponents, aggressor, **ctx):
    context = dict(eff=None, eff_low=None, villain=None, live_behind=0)
    context.update(ctx)
    return st.postflop(hole, board, call, pot, aggressor, opponents, context)


# 13.11 19:58 JdTc on the BTN: called 1450 on the flop, then 5830 into 11550 (34%) on the turn and folded
# 11100 on a queen river: -42.5 BB.
JT = (["Jd", "Tc"], ["Td", "7h", "9h", "7c"], 11550, 5830, 1, True)
JT_CTX = dict(bb=200, prev_street_action="call")
# 15.11 06:22 Ac2c in the BB against a station: 4500 into 8995 (33%) after a flop call; folded the river.
A2 = (["Ac", "2c"], ["3d", "Ah", "4d", "8s"], 8995, 4500, 1, False)
A2_CTX = dict(bb=500, eff_low=145751, villain="station", prev_street_action="call")

# 13.11 14:28 QcJd: 800 into 1595 on the river, a jack-high flush with only Ad/Kd above it.
QJ = (["Qc", "Jd"], ["4h", "Td", "6d", "Qd", "4d"], 1595, 800, 1, False)
QJ_CTX = dict(bb=200, eff_low=15701)


class TestSecondBarrelAfterFlopCall(unittest.TestCase):
    def test_real_expensive_second_barrels_now_fold(self):
        for hand, ctx in ((JT, JT_CTX), (A2, A2_CTX)):
            with self.subTest(hole=hand[0]):
                action, why, _ = postflop(*hand, **ctx)
                self.assertEqual(action, "fold")
                self.assertIn("second barrel after flop call", why)

    def test_full_decide_path_folds_the_jack_ten(self):
        hole, board, pot, call, opponents, aggressor = JT
        action, why, _ = st.decide(
            hole,
            board,
            call,
            pot,
            200,
            "BTN",
            5,
            aggressor,
            opponents,
            dict(eff=None, eff_low=None, villain=None, live_behind=0, **JT_CTX),
        )
        self.assertEqual(action, "fold")
        self.assertIn("second barrel", why)

    def test_a_cheap_second_bet_is_still_paid(self):
        # 14.11 13:40 AcJh three-way: 4660 into 40150 (10%) after a flop call stays a call.
        action, _, _ = postflop(
            ["Ac", "Jh"],
            ["5c", "9h", "As", "2c"],
            40150,
            4660,
            3,
            False,
            bb=500,
            prev_street_action="call",
        )
        self.assertEqual(action, "call")

    def test_other_lines_keep_their_rules(self):
        cases = {
            # 13.11 19:07 Jh9d checked the flop, so its first turn call (33%) is unchanged.
            "first call on the turn": postflop(
                ["Jh", "9d"],
                ["3s", "3c", "Tc", "Js"],
                3995,
                2000,
                2,
                False,
                bb=500,
                eff_low=39450,
                prev_street_action="check",
            ),
            # An overpair keeps defending: QQ above the ten-high board at the same price.
            "overpair": postflop(
                ["Qs", "Qh"], ["Td", "7h", "9h", "7c"], 11550, 5830, 1, True, **JT_CTX
            ),
            # A maniac bets without a hand: the old top-pair rules decide.
            "maniac": postflop(*JT, **dict(JT_CTX, villain="maniac")),
        }
        for name, (action, why, _) in cases.items():
            with self.subTest(case=name):
                self.assertNotIn("second barrel", why)
                self.assertEqual(action, "call")

    def test_a_one_card_flush_on_the_turn_is_not_one_pair(self):
        # The rule leaves it alone: the decision is the same as without a flop call.
        hand = (["Ah", "6c"], ["Kc", "8c", "2c", "Tc"], 11550, 5830, 1, False)
        with_call = postflop(*hand, bb=200, prev_street_action="call")
        without = postflop(*hand, bb=200)
        self.assertNotIn("second barrel", with_call[1])
        self.assertEqual(with_call, without)

    def test_review_cases_keep_their_old_calls(self):
        # Review 2026-11-15: 500 into 1000 before it (25%) after a flop call, each with a reason to stay.
        kj, kj_board = ["Kc", "Jd"], ["Kh", "7s", "2d", "4c"]
        flop_call = dict(bb=100, prev_street_action="call")
        cases = {
            "committed stack": postflop(
                kj, kj_board, 1500, 500, 1, False, **dict(flop_call, eff=900)
            ),
            "all-in we may not cover": postflop(
                kj,
                kj_board,
                1500,
                500,
                1,
                False,
                **dict(flop_call, villain_allin=True, hero_covers=False),
            ),
            "top pair and a flush draw": postflop(
                ["Kh", "Qh"], ["Kd", "7h", "2h", "4c"], 1500, 500, 1, False, **flop_call
            ),
            "top pair and an open-ended draw": postflop(
                ["Qs", "Jd"], ["9c", "Th", "2s", "Qc"], 1500, 500, 1, False, **flop_call
            ),
            "two own pairs on a paired board": postflop(
                ["Kc", "7d"], ["Kh", "2s", "2d", "7s"], 1500, 500, 1, False, **flop_call
            ),
        }
        for name, (action, why, _) in cases.items():
            with self.subTest(case=name):
                self.assertNotIn("second barrel", why)
                self.assertEqual(action, "call")

    def test_full_house_outs_are_not_a_draw(self):
        # JdTc's eight outs are a gutshot plus four full-house cards: it still folds.
        self.assertEqual(st.straight_flush_draw_outs(*JT[:2]), 4)


class TestRiverOneCardFlush(unittest.TestCase):
    def test_real_jack_high_flush_now_calls(self):
        action, why, _ = postflop(*QJ, **QJ_CTX)
        self.assertEqual(action, "call")
        self.assertIn("one-card flush beaten by 2", why)

    def test_three_higher_flush_cards_keep_the_fold(self):
        # 14.11 01:25 AhTc: a ten-high flush with Ac/Qc/Jc above folded 21600 into 38550 (36%).
        action, why, _ = postflop(
            ["Ah", "Tc"],
            ["Kc", "8c", "2c", "Ks", "6c"],
            38550,
            21600,
            1,
            True,
            bb=500,
        )
        self.assertEqual(action, "fold")
        self.assertNotIn("one-card flush", why)

    def test_overbets_and_raises_of_our_bet_keep_the_old_rules(self):
        hole, board, pot, _, opponents, aggressor = QJ
        cases = {
            # 1700 into a pot of 895 before it (2595 shown with the bet): almost a 2x overbet.
            "overbet": postflop(
                hole, board, 2595, 1700, opponents, aggressor, **QJ_CTX
            ),
            "raise of our bet": postflop(
                *QJ, **dict(QJ_CTX, bet_delivered_this_street=True)
            ),
        }
        for name, (action, why, _) in cases.items():
            with self.subTest(case=name):
                self.assertNotIn("one-card flush", why)
                self.assertEqual(action, "fold")

    def test_review_guards_keep_the_old_fold(self):
        hole, board, pot, call, _, aggressor = QJ
        cases = {
            # 250 BB with bb=100 and a deep stack: the one-pair limit still applies.
            "over the one-pair limit": postflop(
                hole, board, 75000, 25000, 1, aggressor, bb=100, eff=500000
            ),
            "nit": postflop(*QJ, **dict(QJ_CTX, villain="nit")),
            "multiway": postflop(hole, board, pot, call, 2, aggressor, **QJ_CTX),
            "player behind": postflop(*QJ, **dict(QJ_CTX, live_behind=1)),
            # Five diamonds on the board: our 7d does not play, so this is no one-card flush.
            "board flush": postflop(
                ["7d", "3c"],
                ["Ad", "Kd", "Qd", "Jd", "8d"],
                2000,
                1000,
                1,
                False,
                bb=200,
            ),
        }
        for name, (action, why, _) in cases.items():
            with self.subTest(case=name):
                self.assertNotIn("one-card flush", why)
                self.assertNotEqual(action, "raise")
        for name in ("over the one-pair limit", "nit", "multiway", "player behind"):
            with self.subTest(fold=name):
                self.assertEqual(cases[name][0], "fold")


if __name__ == "__main__":
    unittest.main()
