"""A lower bound of the opponent's depth no longer caps a one-pair or draw call (agreed with the user 29.11).

Backlog item A♣J♣ 25.11: with eff unread, a third of eff_low capped every call of one pair or a draw,
so knowing "at least X" was stricter than knowing nothing (the absolute 40 BB cap). 13-29.11 that cap
folded 26 hands; of the 9 shown down we were ahead in 4 at prices of 11-34%. The user chose the looser
variant (2): the bound no longer caps those calls at all; the absolute 40 BB and the pot limits stay.

Review 2026-11-29 (xhigh): a bound at min(40 BB, our stack) only would leave a cliff (39 BB calls,
41 BB folds); a bound equal to our own stack is the real effective stack and keeps its third; a
conflicting read of our stack or of any amount keeps the old cap; only the one-pair and draw calls
change (ace-high float, one-card flush and the cheap calls keep theirs); an all-in bet we face is
decided by the 10.11/26.11 all-in rules.

Review 2026-11-29 (high): the journal writes villain_allin False by default even with unread bets,
so any all-in badge keeps the cap (the user chose the simple guard; Ad8d 25.11 folds again); an
unread BB keeps it (no 40 BB cap then); the range-equity top-pair call keeps it (no pot limit);
the middle-pair bluff-catch against a maniac lifts it. Real hands from history.jsonl unless stated."""

import unittest

from pokerbot.poker import strategy


def decide(hole, board, call, pot, aggressor, opponents, **ctx):
    base = {"eff": None}
    base.update(ctx)
    return strategy.postflop(hole, board, call, pot, aggressor, opponents, base)


NOW_CALL = {
    "KcTc 18.11": (
        ["Kc", "Tc"],
        ["Ts", "8d", "6s"],
        13900,
        33450,
        False,
        2,
        {"eff_low": 35150, "bb": 1000, "hero_stack_low": 100000},
    ),
    "KcQd 25.11": (
        ["Kc", "Qd"],
        ["2s", "4s", "Kd"],
        4325,
        26850,
        True,
        1,
        {
            "eff_low": 8376,
            "bb": 500,
            "hero_stack_low": 140000,
            "shown_call": 10600,
            "bet_delivered_this_street": True,
            "villain_allin": False,
            "all_in_signal": False,
        },
    ),
    "KhJh 25.11": (
        ["Kh", "Jh"],
        ["3d", "6d", "5s", "Ks"],
        4010,
        15950,
        True,
        2,
        {
            "eff_low": 9316,
            "bb": 500,
            "hero_stack_low": 50000,
            "shown_call": 4010,
            "villain_allin": False,
        },
    ),
    "AhAd 15.11": (
        ["Ah", "Ad"],
        ["2d", "4c", "Kh"],
        15275,
        30150,
        False,
        1,
        {"eff_low": 18726, "bb": 500, "hero_stack_low": 28000},
    ),
    "Ah4h 18.11": (
        ["Ah", "4h"],
        ["9h", "Jd", "Ad", "7c", "Jh"],
        11100,
        48750,
        False,
        2,
        {"eff_low": 14250, "bb": 1000, "hero_stack_low": 100000},
    ),
    "9s8s 21.11": (
        ["9s", "8s"],
        ["5h", "Ks", "4h", "9d"],
        3370,
        10050,
        False,
        1,
        {"eff_low": 6836, "bb": 500, "hero_stack_low": 35000},
    ),
    "KsJd 19.11": (
        ["Ks", "Jd"],
        ["Qd", "Ts", "8s"],
        2540,
        8785,
        False,
        1,
        {"eff_low": 1036, "bb": 500, "hero_stack_low": 150000},
    ),
    "AcJc 25.11": (
        ["Ac", "Jc"],
        ["6h", "Js", "8h"],
        8780,
        26250,
        True,
        3,
        {
            "eff_low": 22350,
            "bb": 500,
            "hero_stack_low": 220000,
            "shown_call": 8780,
            "villain_allin": False,
            "all_in_signal": False,
        },
    ),
    "QsJd 17.11": (
        ["Qs", "Jd"],
        ["6s", "7h", "Qh"],
        9310,
        34750,
        False,
        3,
        {"eff_low": 26401, "bb": 500, "hero_stack_low": 100000},
    ),
    "KhJc 18.11": (
        ["Kh", "Jc"],
        ["3d", "Qs", "Kc"],
        19000,
        38050,
        False,
        1,
        {"eff_low": 51851, "bb": 1000, "hero_stack_low": 100000},
    ),
}


class TestLowerBoundDoesNotCapCalls(unittest.TestCase):
    def test_real_folds_by_the_bound_now_call(self):
        for name, (hole, board, call, pot, aggr, opp, ctx) in NOW_CALL.items():
            with self.subTest(name):
                action, why, _ = decide(hole, board, call, pot, aggr, opp, **ctx)
                self.assertEqual(action, "call", why)

    def test_no_cliff_at_40bb(self):
        hole, board, _, _, aggr, opp, ctx = NOW_CALL["KcTc 18.11"]
        for low in (19999, 20001, 30000):
            with self.subTest(eff_low=low):
                action, why, _ = decide(
                    hole,
                    board,
                    9000,
                    21000,
                    aggr,
                    opp,
                    **dict(ctx, eff_low=low, bb=500, hero_stack_low=100000),
                )
                self.assertEqual(action, "call", why)

    def test_these_keep_the_old_cap(self):
        hole, board, call, pot, aggr, opp, ctx = NOW_CALL["KcTc 18.11"]
        cases = {
            "our stack unread": {k: v for k, v in ctx.items() if k != "hero_stack_low"},
            "eff read": dict(ctx, eff=35150),
            "bound equals our stack": dict(ctx, hero_stack_low=35150),
            "bound above our stack": dict(ctx, hero_stack_low=30000),
            "our stack conflict": dict(ctx, hero_stack_conflict=True),
            "amount conflict": dict(ctx, amount_conflict=True),
            "villain all-in": dict(ctx, villain_allin=True),
            "all-in raise proven": dict(ctx, raise_allin_proof={"seats": ["TR"]}),
            "all-in badge, bets unread": dict(ctx, all_in_signal=True),
            "all-in badge, villain_allin False": dict(
                ctx, all_in_signal=True, villain_allin=False
            ),
            "BB unread": dict(ctx, bb=None),
        }
        for name, case in cases.items():
            with self.subTest(name):
                action, why, _ = decide(hole, board, call, pot, aggr, opp, **case)
                self.assertEqual(action, "fold", why)

    def test_the_real_side_all_in_keeps_its_fold(self):
        action, why, _ = decide(
            ["Ad", "8d"],
            ["Ah", "2s", "Td"],
            3135,
            26450,
            True,
            2,
            eff_low=7571,
            bb=500,
            hero_stack_low=60000,
            shown_call=7730,
            villain_allin=False,
            all_in_signal=True,
        )
        self.assertEqual(action, "fold", why)

    def test_short_own_stack_keeps_its_third(self):
        action, why, _ = decide(
            ["Kc", "Tc"],
            ["Ts", "8d", "2c"],
            9000,
            21000,
            False,
            1,
            eff_low=15000,
            bb=500,
            hero_stack_low=15000,
        )
        self.assertEqual(action, "fold", why)

    def test_the_real_all_in_raise_keeps_its_fold(self):
        action, why, _ = decide(
            ["Qs", "Ts"],
            ["4c", "Qc", "5s"],
            11375,
            36650,
            True,
            2,
            eff_low=11650,
            bb=500,
            hero_stack_low=40000,
            shown_call=16300,
            villain_allin=True,
            all_in_signal=True,
        )
        self.assertEqual(action, "fold", why)

    def test_other_calls_keep_the_cap(self):
        action, why, _ = decide(
            ["Ac", "4d"],
            ["Ts", "8d", "2c"],
            6000,
            18000,
            False,
            1,
            eff_low=12000,
            bb=500,
            hero_stack_low=100000,
            villain="maniac",
        )
        self.assertEqual(action, "fold", why)
        flush = dict(eff_low=15000, bb=500, hero_stack_low=100000, live_behind=0)
        args = (["Qh", "3c"], ["Kh", "9h", "5h", "2h", "Jc"], 12000, 33000, False, 1)
        action, why, _ = decide(*args, **flush)
        self.assertEqual(action, "fold", why)
        self.assertNotIn("one-card flush", why)
        self.assertEqual(decide(*args, **dict(flush, eff_low=None))[0], "call")

    def test_range_equity_top_pair_keeps_the_cap(self):
        hole, board = ["Kc", "Tc"], ["Ts", "8d", "6s"]
        equity = {
            "known": True,
            "hole": hole,
            "board": board,
            "equity": 0.6,
            "stderr_equity": 0.01,
            "assumptions": {"TR": {"actions": [{"street": "flop"}]}},
        }
        ctx = dict(eff_low=35150, bb=1000, hero_stack_low=100000, equity=equity)
        action, why, _ = decide(hole, board, 18000, 30000, False, 1, **ctx)
        self.assertEqual(action, "fold", why)
        self.assertNotIn("range eq", why)

    def test_middle_pair_bluff_catch_vs_maniac_lifts(self):
        action, why, _ = decide(
            ["9s", "8s"],
            ["5h", "Ks", "4h", "9d", "2c"],
            5000,
            20000,
            False,
            1,
            eff_low=9000,
            bb=500,
            hero_stack_low=50000,
            villain="maniac",
        )
        self.assertEqual(action, "call", why)
        self.assertIn("bluff-catch", why)

    def test_the_absolute_and_pot_limits_still_apply(self):
        hole, board, _, _, aggr, opp, ctx = NOW_CALL["KcTc 18.11"]
        action, why, _ = decide(hole, board, 41000, 120000, aggr, opp, **ctx)
        self.assertEqual(action, "fold", why)
        action, why, _ = decide(hole, board, 19000, 37000, aggr, opp, **ctx)
        self.assertEqual(action, "fold", why)
        hole, board, _, _, aggr, opp, ctx = NOW_CALL["Ah4h 18.11"]
        action, why, _ = decide(hole, board, 20000, 50000, aggr, opp, **ctx)
        self.assertEqual(action, "fold", why)


if __name__ == "__main__":
    unittest.main()
