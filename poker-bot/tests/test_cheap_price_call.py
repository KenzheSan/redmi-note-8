"""A cheap bet is called when our equity clearly beats its price: multiway flop/turn (agreed 2026-11-14)
and the river with any number of opponents (agreed 2026-11-15).

The multiway "weak" / "pair_mid" folds came before any price check: 13-14 Nov bot.log had 169 postflop
folds to a bet, 38 of them with the range model above the price. Only the narrow, cheap part changes:
flop or turn with two or more opponents, or the river heads-up too; a bet (not a raise of ours) that our
call closes, price <= 15%, equity less two standard errors at least 1.5x the price, a model that saw
every opponent act, and no nit among them. Review 2026-11-14 narrowed it to that."""

import unittest

from pokerbot.poker import strategy as st

STDERR = 0.007  # the range model's own error at n=4096 samples
SEATS = ("TL", "TR", "BR", "BL")


def model(hole, board, value, opponents=3, scope="showdown", **override):
    """A range-model result shaped like analysis.context: every opponent called preflop and the first
    one bet this street. scope="pot" is a known-money result with its error in chips only."""
    street = {3: "flop", 4: "turn"}.get(len(board), "river")
    assumptions = {
        seat: dict(
            profile="default",
            actions=[dict(street="preflop", action="call", group="call")]
            + (
                [dict(street=street, action="bet", group="made_or_draw")]
                if i == 0
                else []
            ),
            skipped=[],
        )
        for i, seat in enumerate(SEATS[:opponents])
    }
    result = dict(
        known=True,
        equity=value,
        hole=list(hole),
        board=list(board),
        assumptions=assumptions,
    )
    if scope == "pot":
        result.update(stderr_return=STDERR * 14450, eligible_pot_after_call=14450)
    else:
        result.update(stderr_equity=STDERR)
    result.update(override)
    return result


def decide(hole, board, pot, call, opponents, value, aggressor=False, **ctx):
    context = dict(
        eff=None,
        eff_low=ctx.pop("eff_low", None),
        villain=None,
        live_behind=0,
        equity=model(hole, board, value, opponents),
    )
    context.update(ctx)
    return st.postflop(hole, board, call, pot, aggressor, opponents, context)


KJ, KJ_BOARD = (
    ["Kh", "Jd"],
    ["4h", "Jh", "Qd"],
)  # 14.11 13:52, 2000 into 12450 (13.8%), model 26.8%

TT, TT_BOARD = ["Th", "Td"], ["Ac", "6d", "Ah", "9h", "Js"]  # 15.11 06:32

# Multiway folds of 13-14 Nov the rule turns into calls: (hole, board, opponents, pot, call, equity,
# aggressor, eff_low), straight from bot.log.
NOW_CALLS = (
    (["As", "Kc"], ["3c", "7c", "Js"], 2, 8245, 1000, 0.248, True, None),  # 13.11 18:18
    (["Qc", "Tc"], ["Ac", "4s", "9s"], 3, 17950, 1000, 0.108, True, 94951),  # 19:22
    (["7h", "7c"], ["8c", "3s", "2d", "9h"], 3, 12150, 1700, 0.228, True, 88850),
    (["9s", "9d"], ["5s", "Jd", "2c"], 4, 9705, 1100, 0.179, True, 40750),  # 23:06
    (KJ, KJ_BOARD, 3, 12450, 2000, 0.268, False, None),  # 14.11 13:52
)


class TestCheapPriceCall(unittest.TestCase):
    def test_real_cheap_multiway_folds_now_call(self):
        for hole, board, opponents, pot, call, value, aggressor, low in NOW_CALLS:
            with self.subTest(hole=hole, board=board):
                action, why, _ = decide(
                    hole, board, pot, call, opponents, value, aggressor, eff_low=low
                )
                self.assertEqual(action, "call")
                self.assertIn("cheap equity", why)

    def test_known_money_converts_the_chip_error(self):
        # Review: scope "pot" carries stderr_return in chips, not stderr_equity.
        known = model(KJ, KJ_BOARD, 0.268, scope="pot")
        self.assertNotIn("stderr_equity", known)
        self.assertEqual(
            decide(KJ, KJ_BOARD, 12450, 2000, 3, 0.268, equity=known)[0], "call"
        )

    def test_equity_below_one_and_a_half_prices_still_folds(self):
        # 14.11 13:23 Jh7h 20.0% vs 21.3% and 13.11 23:08 AhKs 13.3% vs 18.1% stay folds.
        cases = (
            (["Jh", "7h"], ["Jd", "Kd", "Tc"], 3, 7995, 2000, 0.213, False, 57901),
            (["Ah", "Ks"], ["3c", "6d", "8d"], 3, 14750, 2270, 0.181, True, 36550),
        )
        for hole, board, opponents, pot, call, value, aggressor, low in cases:
            with self.subTest(hole=hole):
                self.assertEqual(
                    decide(
                        hole, board, pot, call, opponents, value, aggressor, eff_low=low
                    )[0],
                    "fold",
                )

    def test_the_model_error_is_taken_off_before_comparing(self):
        # 99 at 10.2%: 17.9% - 2 x 0.7% = 16.5% >= 15.3% calls; a wide or negative error does not.
        hole, board = ["9s", "9d"], ["5s", "Jd", "2c"]
        for error in (0.02, -0.05):
            with self.subTest(error=error):
                broken = model(hole, board, 0.179, 4, stderr_equity=error)
                self.assertEqual(
                    decide(hole, board, 9705, 1100, 4, 0.179, True, equity=broken)[0],
                    "fold",
                )

    def test_price_above_fifteen_percent_still_folds(self):
        # 2400 into 12450 is 16.2%: even 40% equity keeps the multiway fold.
        self.assertEqual(decide(KJ, KJ_BOARD, 12450, 2400, 3, 0.40)[0], "fold")

    def test_model_must_have_seen_every_opponent_act(self):
        # Review: 99 on 5s-Jd-2c had BR with no applied action, a near-random range.
        silent = model(KJ, KJ_BOARD, 0.268)
        silent["assumptions"]["BR"]["actions"] = []
        skipped = model(KJ, KJ_BOARD, 0.268)
        skipped["assumptions"]["TR"]["skipped"] = ["flop:board_unknown"]
        nobody_bet = model(KJ, KJ_BOARD, 0.268)
        nobody_bet["assumptions"]["TL"]["actions"] = nobody_bet["assumptions"]["TL"][
            "actions"
        ][:1]
        fewer = model(KJ, KJ_BOARD, 0.268, opponents=2)  # the table shows three
        for name, result in (
            ("opponent without actions", silent),
            ("skipped street", skipped),
            ("no action on this street", nobody_bet),
            ("model of fewer opponents", fewer),
        ):
            with self.subTest(case=name):
                self.assertEqual(
                    decide(KJ, KJ_BOARD, 12450, 2000, 3, 0.268, equity=result)[0],
                    "fold",
                )

    def test_a_nit_anywhere_in_the_pot_keeps_the_fold(self):
        # Review: postflop multiway leaves ctx["villain"] None; the model keeps each profile.
        with_nit = model(KJ, KJ_BOARD, 0.268)
        with_nit["assumptions"]["BR"]["profile"] = "nit"
        self.assertEqual(
            decide(KJ, KJ_BOARD, 12450, 2000, 3, 0.268, equity=with_nit)[0], "fold"
        )
        self.assertEqual(
            decide(KJ, KJ_BOARD, 12450, 2000, 3, 0.268, villain="nit")[0], "fold"
        )

    def test_players_still_to_act_behind_us_keep_the_fold(self):
        # Review: the model's showdown equity ignores a raise from behind.
        for behind in (1, None):
            with self.subTest(live_behind=behind):
                self.assertEqual(
                    decide(KJ, KJ_BOARD, 12450, 2000, 3, 0.268, live_behind=behind)[0],
                    "fold",
                )

    def test_heads_up_keeps_its_own_rules(self):
        # Review: heads-up the flop float line decides; a cheap equity call would skip its memory.
        hole, board = ["Ac", "Qc"], ["3h", "6h", "Kc"]
        result = model(hole, board, 0.39, opponents=1)
        action, why, _ = decide(hole, board, 8000, 1000, 1, 0.39, True, equity=result)
        self.assertNotIn("cheap equity", why)

    def test_second_middle_pair_barrel_protection_stays(self):
        # Review: QsQh after a flop call, 1000 into 9000 on the turn, stays a fold (agreed 2026-11-09).
        hole, board = ["Qs", "Qh"], ["Ad", "8c", "7c", "Ts"]
        result = model(hole, board, 0.35, opponents=2)
        action, why, _ = decide(
            hole, board, 9000, 1000, 2, 0.35, equity=result, prev_street_action="call"
        )
        self.assertEqual(action, "fold")
        self.assertIn("second barrel", why)

    def test_raise_unaffordable_unknown_or_stale_equity_keep_the_fold(self):
        river = KJ_BOARD + ["2c", "7s"]
        cases = {
            "raise of our bet": decide(
                KJ, KJ_BOARD, 12450, 2000, 3, 0.268, bet_delivered_this_street=True
            ),
            "unknown": decide(
                KJ,
                KJ_BOARD,
                12450,
                2000,
                3,
                0.268,
                equity=model(KJ, KJ_BOARD, 0.268, known=False),
            ),
            "stale cards": decide(
                KJ,
                KJ_BOARD,
                12450,
                2000,
                3,
                0.268,
                equity=model(KJ, river[:4], 0.268),
            ),
            "no equity": decide(KJ, KJ_BOARD, 12450, 2000, 3, 0.268, equity=None),
            # Over the 40 BB one-pair limit (bb 20): the limit, not the price, decides.
            "unaffordable": decide(KJ, KJ_BOARD, 12450, 2000, 3, 0.268, bb=20),
        }
        for name, (action, _, _) in cases.items():
            with self.subTest(case=name):
                self.assertEqual(action, "fold")

    def test_real_cheap_river_folds_now_call(self):
        # Agreed 2026-11-15: the river joins, heads-up too. Both TT folds of 13-15 Nov from bot.log.
        cases = (
            # 15.11 06:32 vs a bet and an overcall; they showed Qd4s and 8s8h.
            (TT, TT_BOARD, 2, 14750, 1000, 0.422, 138001, None),
            # 14.11 01:34 heads-up against a maniac, n=990 river samples.
            (
                TT,
                ["Ad", "8d", "8c", "Ac", "4s"],
                1,
                105500,
                16500,
                0.552,
                None,
                "maniac",
            ),
        )
        for hole, board, opponents, pot, call, value, low, villain in cases:
            with self.subTest(board=board):
                action, why, _ = decide(
                    hole,
                    board,
                    pot,
                    call,
                    opponents,
                    value,
                    True,
                    eff_low=low,
                    villain=villain,
                    bb=5000 if villain else 500,
                )
                self.assertEqual(action, "call")
                self.assertIn("cheap equity", why)

    def test_river_calls_without_a_pair_and_heads_up_against_an_unknown(self):
        cases = (
            # AK high against two, 1000 into 8245 (10.8%) at 24.8%: no pair is needed on the river.
            (["As", "Kc"], ["3c", "7c", "Js", "2d", "8h"], 2, 8245, 1000, 0.248, False),
            # 13.11 23:18 8h8d on Ah-7d-7h-9s-Jc heads-up as the aggressor, 1480 into 9265 (13.8%)
            # at 25.6%.
            (["8h", "8d"], ["Ah", "7d", "7h", "9s", "Jc"], 1, 9265, 1480, 0.256, True),
        )
        for hole, board, opponents, pot, call, value, aggressor in cases:
            with self.subTest(hole=hole):
                action, why, _ = decide(
                    hole, board, pot, call, opponents, value, aggressor
                )
                self.assertEqual(action, "call")
                self.assertIn("cheap equity", why)

    def test_river_keeps_the_price_and_model_limits(self):
        cases = {
            # 6% price needs 9%: 8% equity keeps the fold.
            "below one and a half prices": decide(
                TT, TT_BOARD, 14750, 1000, 2, 0.08, True
            ),
            # 3000 into 14750 is 16.9%.
            "price above fifteen percent": decide(
                TT, TT_BOARD, 14750, 3000, 2, 0.42, True
            ),
            "player behind": decide(
                TT, TT_BOARD, 14750, 1000, 2, 0.42, True, live_behind=1
            ),
            "nit": decide(TT, TT_BOARD, 14750, 1000, 1, 0.42, True, villain="nit"),
            "raise of our bet": decide(
                TT, TT_BOARD, 14750, 1000, 2, 0.42, True, bet_delivered_this_street=True
            ),
        }
        silent = model(TT, TT_BOARD, 0.42, opponents=2)
        # The river bet never reached the model: a near-random range.
        silent["assumptions"]["TL"]["actions"] = silent["assumptions"]["TL"]["actions"][
            :1
        ]
        cases["model without the river bet"] = decide(
            TT, TT_BOARD, 14750, 1000, 2, 0.42, True, equity=silent
        )
        # Since 2026-11-18 a pair of ours calls up to 10% whatever the model says
        # (CHEAP_PAIR_CALL_PRICE): these cases keep the model's limits but no longer fold.
        paired = (
            "below one and a half prices",
            "player behind",
            "model without the river bet",
        )
        for name, (action, why, _) in cases.items():
            with self.subTest(case=name):
                if name in paired:
                    self.assertEqual(action, "call")
                    self.assertIn("cheap pair", why)
                    self.assertNotIn("cheap equity", why)
                else:
                    self.assertEqual(action, "fold")

    def test_full_decide_path_calls_the_real_hand(self):
        action, why, _ = st.decide(
            KJ,
            KJ_BOARD,
            2000,
            12450,
            500,
            "BB",
            5,
            False,
            3,
            dict(
                eff=None,
                eff_low=None,
                villain=None,
                live_behind=0,
                equity=model(KJ, KJ_BOARD, 0.268, required=False),
            ),
        )
        self.assertEqual(action, "call")
        self.assertIn("cheap equity", why)


if __name__ == "__main__":
    unittest.main()
