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


if __name__ == "__main__":
    unittest.main()
