"""All-in call by equity when no betting is left (agreed with the user 2026-11-13)."""

import unittest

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


def raised_qj(equity=0.40, **changes):
    """QhJh 23.12 13:31: our 23.5K c-bet, the station's All-in to 48.8K; eff counts both bets."""
    ctx = dict(
        eff=48750,
        eff_low=48750,
        villain="station",
        villain_allin=True,
        shown_call=48800,
        hero_bet_low=23450,
        bet_delivered_this_street=True,
        raised_this_street=True,
        equity=dict(known=True, hole=["Qh", "Jh"], board=QJ_BOARD, equity=equity),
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

    def test_equity_and_price_limits_stay(self):
        self.assertEqual(raised_qj(equity=0.24)[0], "fold")


if __name__ == "__main__":
    unittest.main()
