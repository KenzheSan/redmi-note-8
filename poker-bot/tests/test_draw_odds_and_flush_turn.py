"""Agreed 2026-12-28 after the outs audit: exact draw odds, no full-house outs on a trips board, and
no raise with a hand below a flush on a turn with four cards of one suit."""

import unittest

from pokerbot.poker import facing_bet, hand_eval, hand_story, strategy

FLUSH_TURN = "7h 6h Th 2h"
STRAIGHT, TWO_PAIR, SET = "9c 8d", "7c 6c", "7c 7d"


def act(hole, board, call, pot, opponents=1, bb=1000, **ctx):
    ctx.setdefault("shown_call", call)
    return strategy.decide(
        hole.split(), board.split(), call, pot, bb, None, 5, False, opponents, ctx
    )


def equity(hole, board, value, **fields):
    return dict(
        known=True, hole=hole.split(), board=board.split(), equity=value, **fields
    )


class ExactDrawEquityTest(unittest.TestCase):
    def test_one_card_counts_the_unseen_cards(self):
        flop, turn = ["Jc", "3d", "Kc"], ["9s", "6h", "3h", "Kd"]
        self.assertAlmostEqual(facing_bet.draw_equity(4, flop, 1), 4 / 47)
        self.assertAlmostEqual(facing_bet.draw_equity(9, turn, 1), 9 / 46)

    def test_two_cards_miss_both_times(self):
        flop = ["Jc", "3d", "Kc"]
        want = 1 - (38 * 37) / (47 * 46)
        self.assertAlmostEqual(facing_bet.draw_equity(9, flop, 2), want)
        self.assertEqual(facing_bet.draw_equity(0, flop, 2), 0)

    def test_real_hands_folded_by_the_rounded_rule_now_call(self):
        for hole, board, call, pot, bb in (
            ("Ad Qd", "Jc 3d Kc", 16600, 178500, 2000),
            ("Qh 3h", "Jc Ts Kh 2s", 1000, 4995, 1000),
        ):
            with self.subTest(hole=hole):
                action, why, _ = act(hole, board, call, pot, 2, bb)
                self.assertEqual(action, "call", why)

    def test_a_low_one_card_flush_draw_keeps_two_percent_heads_up(self):
        board = "Kc Qc 9c 2d"
        for hole, pot, want in (
            ("5h 4c", 4200, "fold"),
            ("5h 8c", 4200, "fold"),
            ("5h Tc", 4200, "call"),
            ("5h 4c", 4600, "call"),
            ("5h Jc", 4200, "call"),
            ("5h Ac", 4200, "call"),
        ):
            with self.subTest(hole=hole, pot=pot):
                action, why, _ = act(hole, board, 1000, pot)
                self.assertEqual(action, want, why)

    def test_a_low_flush_draw_pays_the_exact_odds_only_heads_up(self):
        spot = ("Th 9h", "9s 6h 3h Kd", 6940, 29350)
        self.assertEqual(act(*spot, 1, 500)[0], "call")
        self.assertEqual(act(*spot, 2, 500)[0], "fold")

    def test_a_price_above_the_exact_odds_still_folds(self):
        action, why, _ = act("Th 9h", "9s 6h 3h Kd", 7400, 29350, 2, 500)
        self.assertEqual(action, "fold", why)


class TripsBoardOutsTest(unittest.TestCase):
    def test_real_hand_keeps_only_the_straight_outs(self):
        hole, board = ["6c", "3h"], ["5s", "5h", "7c", "5c"]
        self.assertEqual(hand_eval.outs(hole, board), 4)
        action, why, _ = act("6c 3h", "5s 5h 7c 5c", 2000, 9950, 3, 2000)
        self.assertEqual(action, "fold", why)

    def test_overcards_add_no_outs_to_trips_on_the_board(self):
        hole, board = ["Kh", "9h"], ["2s", "2h", "2d"]
        n = hand_eval.outs(hole, board)
        self.assertEqual(facing_bet.draw_outs(hole, board, n), n)

    def test_a_high_pair_filling_up_over_the_board_stays_an_out(self):
        for hole, board, want in (
            ("Ah Kh", "5c 5h 5s 8d", 7),
            ("Ah Kh", "5c 5h 5s", 7),
            ("Kh 9h", "2s 2h 2d", 7),
            ("Jh 9h", "5c 5h 5s Td", 4),
            ("Kc Qc", "4c 4d Ad 4s", 0),
            ("9h 7h", "5c 5h 5s 2d", 4),
            ("6c 3h", "5c 5h 5s", 1),
        ):
            with self.subTest(hole=hole, board=board):
                self.assertEqual(hand_eval.outs(hole.split(), board.split()), want)

    def test_ace_king_calls_a_cheap_bet_on_trips(self):
        for board, call, pot in (("5c 5h 5s 8d", 2000, 18000), ("5c 5h 5s", 900, 9100)):
            with self.subTest(board=board):
                action, why, _ = act("Ah Kh", board, call, pot)
                self.assertEqual(action, "call", why)
        self.assertEqual(act("Ah Kh", "5c 5h 5s 8d", 4000, 18000)[0], "fold")

    def test_a_full_house_out_stays_without_trips_on_the_board(self):
        self.assertEqual(
            hand_eval.outs(["7c", "7d"], ["7h", "6h", "Th", "2s"]),
            10,
        )
        self.assertEqual(
            hand_eval.outs(["Kc", "Qd"], ["Ks", "7h", "7d"]),
            4,
        )


class StraightUnderFlushOutsTest(unittest.TestCase):
    def test_a_straight_under_four_suited_cards_is_no_out(self):
        for hole, board, want in (
            ("9c 8d", "7h 6h Kh 2h", 0),
            ("9c 8d", "7h 6h Kh 2c", 6),
            ("9c 8d", "7h 6h Kh", 6),
            ("9c 8d", "7h 6h Kc", 8),
            ("Ah 8d", "7h 6h Kh 2c", 9),
        ):
            with self.subTest(hole=hole, board=board):
                cards = hole.split(), board.split()
                n = hand_eval.outs(*cards)
                self.assertEqual(facing_bet.draw_outs(*cards, n, 2), want)

    def test_beaten_outs_do_not_buy_the_heads_up_flop_price(self):
        action, why, _ = act("9c 8d", "7h 6h Kh", 1000, 3000)
        self.assertEqual(action, "fold", why)
        action, why, _ = act("9c 8d", "7h 6h Kc", 1000, 3000)
        self.assertEqual(action, "call", why)

    def test_a_bare_low_flush_draw_does_not_get_the_flop_price(self):
        for hole, board, pot, want in (
            ("5h 4c", "Kc Qc 9c", 3000, "fold"),
            ("5h 4c", "Kc Qc 9c", 4600, "call"),
            ("Qd Jh", "6d 2d 8d", 3000, "call"),
            ("4h 4c", "Kc Qc 9c", 3000, "call"),
            ("5h Jc", "Kc Qc 9c", 3000, "call"),
            ("Ks 9h", "Th 6h Qh", 2500, "call"),
        ):
            with self.subTest(hole=hole, pot=pot):
                action, why, _ = act(hole, board, 1000, pot)
                self.assertEqual(action, want, why)

    def test_the_drawing_hand_folds(self):
        action, why, _ = act("9c 8d", "7h 6h Kh 2h", 3000, 21000)
        self.assertEqual(action, "fold", why)


class FlushTurnRaiseTest(unittest.TestCase):
    def test_never_raises_a_bet_below_a_flush(self):
        for hole in (STRAIGHT, TWO_PAIR, SET):
            for model in (None, equity(hole, FLUSH_TURN, 0.60)):
                with self.subTest(hole=hole, model=bool(model)):
                    action, why, size = act(
                        hole, FLUSH_TURN, 5000, 15000, equity=model, eff=200000
                    )
                    self.assertEqual((action, size), ("call", 0), why)

    def test_a_short_stack_does_not_shove_either(self):
        action, why, _ = act(SET, FLUSH_TURN, 5000, 15000, eff=12000)
        self.assertEqual(action, "call", why)

    def test_other_hands_and_boards_still_raise(self):
        for hole, board in (
            ("Ah 8d", FLUSH_TURN),
            ("9h 8h", FLUSH_TURN),
            (STRAIGHT, "7h 6h Th 2c"),
            (SET, "7h 6h Th 2c"),
            ("7c 7d", "7h 6h Th 6c"),
        ):
            with self.subTest(hole=hole, board=board):
                action, why, _ = act(hole, board, 5000, 15000, eff=200000)
                self.assertEqual(action, "raise", why)

    def test_our_free_bet_does_not_change(self):
        for hole in (STRAIGHT, TWO_PAIR, SET):
            with self.subTest(hole=hole):
                self.assertEqual(act(hole, FLUSH_TURN, 0, 15000)[0], "raise")


class FlushTurnRaisedTest(unittest.TestCase):
    def raised(self, hole, call, pot, **ctx):
        return act(
            hole,
            FLUSH_TURN,
            call,
            pot,
            bet_delivered_this_street=True,
            raised_this_street=True,
            **ctx,
        )

    def test_the_price_limits(self):
        for hole, call, want in (
            (STRAIGHT, 10000, "call"),
            (STRAIGHT, 10500, "fold"),
            (TWO_PAIR, 10000, "call"),
            (TWO_PAIR, 10500, "fold"),
            (SET, 17000, "call"),
            (SET, 17500, "fold"),
        ):
            with self.subTest(hole=hole, call=call):
                action, why, _ = self.raised(hole, call, 40000)
                self.assertEqual(action, want, why)

    def test_the_fold_comes_before_the_equity_call(self):
        model = equity(
            STRAIGHT,
            FLUSH_TURN,
            0.45,
            required=True,
            call_ev=5000.0,
            stderr_return=10.0,
            call_cost=20000,
        )
        action, why, _ = self.raised(STRAIGHT, 20000, 40000, equity=model)
        self.assertEqual(action, "fold", why)
        self.assertNotIn("equity EV", why)

    def test_the_part_of_the_raise_above_our_stack_is_not_in_the_pot(self):
        ctx = dict(hero_stack_low=10000, hero_bet_low=10000, shown_call=60000)
        for debts in (dict(owed_high=50000), dict(owed_by_seat={"TL": 50000})):
            with self.subTest(debts=debts):
                action, why, _ = self.raised(STRAIGHT, 10000, 75000, **ctx, **debts)
                self.assertEqual(action, "fold", why)

    def test_only_a_maniac_is_paid_above_the_limits(self):
        for hole, call in ((TWO_PAIR, 10500), (SET, 17500), (STRAIGHT, 10500)):
            for villain, want in (
                ("maniac", "call"),
                ("station", "fold"),
                ("reg", "fold"),
                (None, "fold"),
            ):
                with self.subTest(hole=hole, villain=villain):
                    action, why, _ = self.raised(hole, call, 40000, villain=villain)
                    self.assertEqual(action, want, why)

    def test_a_raise_behind_our_call_has_the_same_limits(self):
        for hole, villain, pot, want in (
            (STRAIGHT, None, 70000, "fold"),
            (STRAIGHT, "nit", 70000, "fold"),
            (TWO_PAIR, None, 70000, "fold"),
            (SET, None, 70000, "fold"),
            (SET, None, 90000, "call"),
            (STRAIGHT, "maniac", 70000, "call"),
        ):
            with self.subTest(hole=hole, villain=villain, pot=pot):
                action, why, _ = act(
                    hole,
                    FLUSH_TURN,
                    35000,
                    pot,
                    2,
                    villain=villain,
                    called_this_street=True,
                    hero_bet_low=5000,
                    shown_call=40000,
                )
                self.assertEqual(action, want, why)

    def test_a_caller_of_the_raise_gets_his_excess_back_too(self):
        action, why, _ = self.raised(
            STRAIGHT,
            20000,
            215000,
            opponents=2,
            hero_stack_low=20000,
            hero_bet_low=10000,
            owed_high=90000,
            owed_by_seat={"TL": 90000, "TR": 90000},
        )
        self.assertEqual(action, "fold", why)

    def test_a_known_eligible_pot_is_already_trimmed(self):
        pots = dict(
            required=True,
            known=True,
            call_cost=20000,
            street_call=20000,
            eligible_pot_before_call=60000,
        )
        ctx = dict(
            hero_stack_low=20000,
            hero_bet_low=10000,
            owed_high=90000,
            shown_call=100000,
        )
        for hole, want in ((SET, "call"), (STRAIGHT, "fold")):
            with self.subTest(hole=hole):
                action, why, _ = self.raised(hole, 20000, 130000, pots=pots, **ctx)
                self.assertEqual(action, want, why)

    def test_an_unconfirmed_bet_that_left_no_chips_is_not_raised(self):
        action, why, _ = self.raised(STRAIGHT, 15000, 30000, hero_bet_low=0)
        self.assertEqual(action, "call", why)

    def test_a_flush_and_a_first_bet_keep_the_call(self):
        self.assertEqual(self.raised("Ah 8d", 20000, 40000)[0], "call")
        self.assertEqual(act(STRAIGHT, FLUSH_TURN, 20000, 40000)[0], "call")

    def test_a_three_suited_turn_and_the_river_keep_their_rules(self):
        ctx = dict(bet_delivered_this_street=True, raised_this_street=True)
        action, why, _ = act(STRAIGHT, "7h 6h Th 2c", 20000, 40000, **ctx)
        self.assertEqual(action, "call", why)
        action, why, _ = act(STRAIGHT, FLUSH_TURN + " 3c", 5000, 40000, **ctx)
        self.assertIn("board beats strong raised", why)

    def test_the_window_shows_both_reasons_in_russian(self):
        for why in (
            act(STRAIGHT, FLUSH_TURN, 5000, 15000)[1],
            self.raised(STRAIGHT, 20000, 40000)[1],
        ):
            with self.subTest(why=why):
                self.assertIn("четыре карты масти", hand_story.reason(why))


if __name__ == "__main__":
    unittest.main()
