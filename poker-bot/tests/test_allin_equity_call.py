"""All-in call by equity when no betting is left (agreed with the user 2026-11-13)."""

import unittest

from pokerbot.engine import tracking
from pokerbot.poker import strategy

AH6H = ["Ah", "6h"]
AH6H_RIVER = ["6c", "5d", "9h", "3s", "Kh"]


def ah6h_ctx(equity=0.4393638170974155, **changes):
    """Decision 13.11 09:57:00, hand cb167c1410ce:134, from history.jsonl."""
    ctx = {
        "eff": None,
        "eff_low": None,
        "villain": "maniac",
        "stack_bound": {
            "known": True,
            "upper": 11099,
            "hole": AH6H,
            "board": AH6H_RIVER,
            "opponents": ["BR"],
        },
        "equity": {
            "known": True,
            "required": False,
            "scope": "showdown",
            "hole": AH6H,
            "board": AH6H_RIVER,
            "equity": equity,
        },
    }
    ctx.update(changes)
    return ctx


def decide_ah6h(**changes):
    return strategy.decide(
        AH6H, AH6H_RIVER, 11000, 33950, 500, opponents=1, ctx=ah6h_ctx(**changes)
    )


class TestAllinEquityCall(unittest.TestCase):
    def test_ah6h_calls_the_maniac_all_in(self):
        action, why, _ = decide_ah6h()
        self.assertEqual(action, "call")
        self.assertIn("weak river", why)
        self.assertIn("allin equity44% price24%", why)

    def test_equity_below_price_plus_margin_still_folds(self):
        self.assertEqual(decide_ah6h(equity=0.28)[0], "fold")

    def test_unproven_depth_keeps_the_fold(self):
        self.assertEqual(decide_ah6h(stack_bound=None)[0], "fold")

    def test_stack_behind_after_the_call_keeps_the_fold(self):
        action, _, _ = strategy.decide(
            AH6H, AH6H_RIVER, 11000, 33950, 500, opponents=1, ctx=ah6h_ctx(eff=40000)
        )
        self.assertEqual(action, "fold")

    def test_equity_of_another_board_is_ignored(self):
        ctx = ah6h_ctx()
        ctx["equity"]["board"] = ["6c", "5d", "9h", "3s"]
        action, _, _ = strategy.decide(
            AH6H, AH6H_RIVER, 11000, 33950, 500, opponents=1, ctx=ctx
        )
        self.assertEqual(action, "fold")

    def test_price_above_quarter_is_never_called_by_this_rule(self):
        self.assertIsNone(
            strategy.allin_equity_call(
                AH6H, AH6H_RIVER, 11000, 30000, 500, 1, ah6h_ctx(eff=11000)
            )
        )

    def test_late_read_does_not_fall_through_to_overcards(self):
        hole, board = ["Ah", "Ks"], ["7c", "9d", "2h"]
        ctx = {
            "eff": 5000,
            "equity": {"known": False},
            "pots": {"known": False, "reasons": ["late_card_read"]},
        }
        self.assertIsNone(
            strategy.allin_equity_call(hole, board, 5000, 30000, 200, 2, ctx)
        )

    def test_flop_overcards_heads_up_short_all_in(self):
        hole, board = ["Ah", "Ks"], ["7c", "9d", "2h"]
        ctx = {"eff": 5000, "equity": {"known": False}}
        action, why, _ = strategy.decide(hole, board, 5000, 30000, 200, ctx=ctx)
        self.assertEqual(action, "call")
        self.assertIn("allin overcards price14%", why)

    def test_flop_overcards_against_three_keep_the_fold(self):
        hole, board = ["Ah", "Ks"], ["7c", "9d", "7h"]
        ctx = {"eff": 5460, "equity": {"known": False}}
        action, _, _ = strategy.decide(
            hole, board, 5460, 28250, 200, opponents=3, ctx=ctx
        )
        self.assertEqual(action, "fold")

    def test_overcards_need_both_cards_above_the_board(self):
        hole, board = ["Ah", "8s"], ["7c", "9d", "2h"]
        ctx = {"eff": 5000, "equity": {"known": False}}
        self.assertEqual(
            strategy.decide(hole, board, 5000, 30000, 200, ctx=ctx)[0], "fold"
        )

    def test_turn_short_all_in_without_model_is_no_equity_call(self):
        hole, board = ["Ac", "Qs"], ["3d", "6c", "Ts", "Td"]
        ctx = {"eff": None, "eff_low": 8735, "equity": {"known": False}}
        action, why, _ = strategy.decide(
            hole, board, 743, 10650, 200, opponents=2, ctx=ctx
        )
        self.assertEqual(action, "call")
        self.assertIn("cheap wide price", why)
        self.assertNotIn("equity", why)


QJ_BOARD = ["5s", "7c", "Td"]
AK_BOARD = ["7s", "Tc", "2h"]


def model(hole, board, equity, action="raise"):
    """A range model that applied the opponent's action on the flop."""
    seen = dict(actions=[dict(street="flop", action=action)], skipped=[])
    return dict(
        known=True,
        hole=hole,
        board=board,
        equity=equity,
        stderr_equity=0,
        assumptions={"TR": seen},
    )


def raised_qj(equity=0.40, **changes):
    """QhJh 23.12 13:31: our 23.5K c-bet, the station's All-in to 48.8K; eff counts both bets."""
    ctx = dict(
        eff=48750,
        eff_low=48750,
        villain="station",
        villain_allin=True,
        shown_call=48800,
        owed_high=25449,
        hero_stack_low=79950,
        raise_allin_kinds={"TR": "station"},
        hero_bet_low=23450,
        bet_delivered_this_street=True,
        raised_this_street=True,
        equity=equity
        if isinstance(equity, dict)
        else model(["Qh", "Jh"], QJ_BOARD, equity),
    )
    ctx.update(changes)
    return strategy.decide(["Qh", "Jh"], QJ_BOARD, 25350, 103500, 2000, ctx=ctx)


def raised_ak(**changes):
    """AhKh 24.12 15:11: our 36.6K c-bet, an All-in to 77.9K, no range model."""
    ctx = dict(
        eff=None,
        eff_low=None,
        villain_allin=True,
        shown_call=77900,
        owed_high=41449,
        hero_stack_low=252500,
        raise_allin_kinds={"TL": None},
        hero_bet_low=36550,
        bet_delivered_this_street=True,
        raised_this_street=True,
        stack_bound=dict(
            known=True,
            upper=77999,
            hole=["Ah", "Kh"],
            board=AK_BOARD,
            opponents=["TL"],
        ),
        equity=dict(known=False),
    )
    ctx.update(changes)
    return strategy.decide(["Ah", "Kh"], AK_BOARD, 41350, 211500, 2000, ctx=ctx)


class TestAllinRaiseOfOurBet(unittest.TestCase):
    """Our own street bet is a part of eff and of stack_bound (agreed 2026-12-24)."""

    def test_read_depth_counts_our_bet(self):
        action, why, _ = raised_qj()
        self.assertEqual(action, "call", why)
        self.assertIn("allin equity40% price20%", why)

    def test_bounded_depth_counts_our_bet(self):
        action, why, _ = raised_ak()
        self.assertEqual(action, "call", why)
        self.assertIn("allin overcards price16%", why)

    def test_chips_left_behind_keep_the_fold(self):
        self.assertEqual(raised_qj(eff=48750 + 2100)[0], "fold")
        deeper = dict(
            known=True,
            upper=80000,
            hole=["Ah", "Kh"],
            board=AK_BOARD,
            opponents=["TL"],
        )
        self.assertEqual(raised_ak(stack_bound=deeper)[0], "fold")

    def test_unread_or_disputed_bet_keeps_the_fold(self):
        self.assertEqual(raised_qj(hero_bet_low=None)[0], "fold")
        self.assertEqual(raised_qj(amount_conflict=True)[0], "fold")
        self.assertEqual(raised_ak(hero_bet_low=None)[0], "fold")

    def test_a_raise_of_our_bet_needs_the_range_margin(self):
        self.assertEqual(raised_qj(equity=0.24)[0], "fold")
        self.assertEqual(raised_qj(equity=0.29)[0], "fold")
        self.assertEqual(raised_qj(equity=0.31)[0], "call")

    def test_a_nit_a_regular_or_an_unconfirmed_raiser_folds(self):
        for kind in ("nit", "reg"):
            self.assertEqual(raised_qj(villain=kind)[0], "fold")
            self.assertEqual(raised_ak(villain=kind)[0], "fold")
        for kinds in ({"TR": "nit"}, {"TR": "reg"}, {"TR": "unconfirmed"}, {}, None):
            self.assertEqual(raised_qj(raise_allin_kinds=kinds)[0], "fold")
            self.assertEqual(raised_ak(raise_allin_kinds=kinds)[0], "fold")

    def test_a_shove_without_our_bet_keeps_the_old_margin_and_raisers(self):
        first = dict(
            eff=25350,
            hero_bet_low=0,
            bet_delivered_this_street=False,
            shown_call=25350,
            raise_allin_kinds=None,
        )
        self.assertEqual(raised_qj(equity=0.26, **first)[0], "call")

    def test_a_misread_stack_is_not_an_all_in(self):
        misread = dict(villain_allin=False, raise_allin_proof=None)
        self.assertEqual(raised_qj(**misread)[0], "fold")
        proof = dict(known=True, hole=["Qh", "Jh"], board=QJ_BOARD, opponents=["TR"])
        proven = dict(misread, raise_allin_proof=proof)
        self.assertEqual(raised_qj(**proven)[0], "call")

    def test_a_model_that_missed_the_raise_folds(self):
        blind = model(["Qh", "Jh"], QJ_BOARD, 0.60)
        blind["assumptions"]["TR"]["actions"] = []
        self.assertEqual(raised_qj(equity=blind)[0], "fold")
        skipped = model(["Qh", "Jh"], QJ_BOARD, 0.60)
        skipped["assumptions"]["TR"]["skipped"] = ["raise"]
        self.assertEqual(raised_qj(equity=skipped)[0], "fold")

    def test_the_model_error_counts_against_the_margin(self):
        noisy = dict(model(["Qh", "Jh"], QJ_BOARD, 0.31), stderr_equity=0.01)
        self.assertEqual(raised_qj(equity=noisy)[0], "fold")

    def test_any_hand_against_two_keeps_the_20_percent_cap(self):
        """The 26.11 multiway cap: a middle pair or a draw must not pay more than a top pair."""
        two, one = {"TR": "station", "TL": None}, {"TR": "station"}
        for hole, board in (
            (["Kh", "Qd"], ["Ks", "7c", "2d"]),
            (["9h", "9d"], ["Ks", "7c", "2d"]),
            (["Kh", "Qd"], ["Ks", "7s", "2s"]),
            (["Qh", "Jh"], QJ_BOARD),
        ):
            with self.subTest(hole=hole, board=board):
                self.assertEqual(self.raised(hole, board, 71000, two), "fold")
                self.assertEqual(self.raised(hole, board, 81000, two), "call")
                self.assertEqual(self.raised(hole, board, 71000, one), "call")

    def test_one_badge_does_not_prove_the_third_players_stack(self):
        hole, two = ["Qh", "Jh"], {"TR": "station", "TL": None}
        self.assertEqual(
            self.raised(hole, QJ_BOARD, 81000, two, raise_allin_proof=None), "fold"
        )

    def raised(self, hole, board, pot, kinds, **changes):
        proof = dict(known=True, hole=hole, board=board, opponents=sorted(kinds))
        ctx = dict(
            dict(
                eff=40000,
                villain="station",
                villain_allin=True,
                shown_call=40000,
                owed_high=20000,
                hero_stack_low=90000,
                hero_covers=True,
                hero_bet_low=20000,
                raise_allin_kinds=kinds,
                raise_allin_proof=proof,
                bet_delivered_this_street=True,
                equity=model(hole, board, 0.60),
            ),
            **changes,
        )
        return strategy.decide(
            hole, board, 20000, pot, 2000, opponents=len(kinds), ctx=ctx
        )[0]

    def test_unknown_debt_after_our_bet_folds(self):
        self.assertEqual(raised_qj(owed_high=None)[0], "fold")


class TestReturnedExcess(unittest.TestCase):
    """A raise above our stack goes back to the raiser and must not cheapen our call."""

    BET = dict(
        eff=45000,
        eff_low=45000,
        shown_call=100000,
        hero_bet_low=20000,
        hero_stack_low=25000,
        owed_high=80000,
    )

    def decide(self, equity, pot=130000, **changes):
        ctx = dict(
            dict(
                villain="station",
                villain_allin=True,
                raise_allin_kinds={"TR": "station"},
                bet_delivered_this_street=True,
                raised_this_street=True,
                equity=model(["Qh", "Jh"], QJ_BOARD, equity),
            ),
            **self.BET,
        )
        ctx.update(changes)
        return strategy.decide(["Qh", "Jh"], QJ_BOARD, 25000, pot, 2000, ctx=ctx)

    def test_price_counts_only_the_pot_we_can_win(self):
        self.assertEqual(self.decide(0.34)[0], "fold")
        action, why, _ = self.decide(0.36)
        self.assertEqual(action, "call", why)
        self.assertIn("price25%", why)

    def test_overcards_use_the_same_price(self):
        ctx = dict(
            self.BET,
            villain_allin=True,
            raise_allin_kinds={"TL": None},
            bet_delivered_this_street=True,
            equity=dict(known=False),
        )
        action, why, _ = strategy.decide(
            ["Ah", "Kh"], AK_BOARD, 25000, 130000, 2000, ctx=ctx
        )
        self.assertEqual(action, "fold", why)

    def test_an_eligible_pot_is_not_trimmed_twice(self):
        money = dict(
            known=True,
            required=True,
            call_cost=25000,
            street_call=25000,
            eligible_pot_before_call=75000,
        )
        action, why, _ = self.decide(0.36, pots=money)
        self.assertEqual(action, "call", why)
        self.assertIn("price25%", why)

    def test_every_seat_gets_its_own_excess_back(self):
        """QhJh, 30K behind, 60K before the bets of 10K and 100K: 30 / (60 + 10 + 30 + 30)."""
        ctx = dict(owed_high=100000, owed_by_seat={"BR": 100000, "TL": 10000})
        self.assertEqual(strategy._contested_price(30000, 170000, 2, ctx), 30 / 130)
        ctx["owed_by_seat"] = {"BR": 100000, "TL": 100000}
        self.assertEqual(strategy._contested_price(30000, 260000, 2, ctx), 30 / 150)

    def test_unread_seats_all_count_as_the_top_bet(self):
        ctx = dict(owed_high=80000)
        self.assertEqual(strategy._contested_price(25000, 230000, 2, ctx), 25 / 145)

    def test_the_frame_gives_the_debt_of_every_seat(self):
        frame = {
            "ME": dict(cards=True, bet=2000, bet_step=1, stack=30000, stack_step=1),
            "BR": dict(cards=True, bet=100000, bet_step=1000, stack=5000),
            "TL": dict(cards=True, bet=10000, bet_step=1, stack=5000),
            "BL": dict(cards=False, bet=0, bet_step=1, badge="fold"),
        }
        values = tracking.allin_call_values(frame, 30000, 2000)
        self.assertEqual(values["owed_high"], values["owed_by_seat"]["BR"])
        self.assertEqual(values["owed_by_seat"]["TL"], 8000)
        self.assertNotIn("ME", values["owed_by_seat"])

    def test_a_misread_own_stack_never_cheapens_the_call(self):
        """AhKh: 50K into 100K is 33%, not the 1% of a stack misread as 400."""
        ctx = dict(
            eff=400,
            hero_stack_low=400,
            owed_high=50000,
            hero_bet_low=0,
            equity=dict(known=False),
        )
        args = (["Ah", "Kh"], AK_BOARD, 50000, 100000, 2000)
        self.assertEqual(strategy.decide(*args, ctx=ctx)[0], "fold")

    def test_a_doubtful_own_stack_refuses_the_call(self):
        self.assertEqual(raised_qj(hero_stack_conflict=True)[0], "fold")
        self.assertEqual(raised_ak(hero_stack_conflict=True)[0], "fold")
        self.assertEqual(raised_ak(hero_stack_low=30000)[0], "fold")
        self.assertEqual(raised_ak(hero_stack_low=41300)[0], "call")

    def test_a_bet_above_our_whole_stack_is_not_a_cheap_call(self):
        """Qc8s 23.12 22:29: our 30.3K faced 86.3K, TL had not bet; 23% was really 41%."""
        hole, board = ["Qc", "8s"], ["Td", "8d", "Js"]
        ctx = dict(
            eff=30250,
            eff_low=30250,
            shown_call=30300,
            owed_high=86399,
            hero_stack_low=30250,
            hero_bet_low=0,
            hero_covers=False,
            owed_by_seat={"BR": 86399},
            raise_allin_kinds={"TL": "maniac", "BR": None},
            equity=dict(known=True, hole=hole, board=board, equity=0.416),
        )
        price = strategy._contested_price(30300, 100500, 2, ctx)
        self.assertAlmostEqual(price, 0.406, places=3)
        action, why, _ = strategy.decide(
            hole, board, 30300, 100500, 5000, opponents=2, ctx=ctx
        )
        self.assertEqual(action, "fold", why)


if __name__ == "__main__":
    unittest.main()
