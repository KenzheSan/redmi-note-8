"""Agreed with the user 2026-12-05 (handoff items 1 and 4): on the flop or the turn top pair with an
A/K kicker or an overpair raises a bet of at most a third of the pot to two thirds of the pot after
our call, against up to three opponents, on a board without three of a suit, four to a straight or a
pair, and never against a regular or a nit. With the stack read, a raise that would leave at most
half the pot behind is an All-in; with the stack unread the raise must fit min(40 BB, our stack).

Widened with the user 2026-12-26: kicker J+, a bet of one big blind and a
third player all-in since an earlier street no longer stop the raise.

Real hand: A♥K♣ 05.12 12:57 on 2♣8♥K♥ only called Molo's (BR, station) 1000 into 11 450 with three
opponents on the flop, again on the turn and on the river; Molo showed K♠7♦."""

import unittest

from pokerbot.engine import tracking, turn_policies
from pokerbot.engine.state import SessionState
from pokerbot.poker import facing_bet, rule_report
from pokerbot.poker import strategy as st

AK = ["Ah", "Kc"]
FLOP = ["2c", "8h", "Kh"]
TURN = ["2c", "8h", "Kh", "3c"]
RIVER = ["2c", "8h", "Kh", "3c", "6h"]
MOLO_KINDS = {"TR": "station", "BR": "station", "BL": "maniac"}


def facing(hole, board, call, pot, opponents=3, **ctx):
    base = dict(
        bb=500,
        eff=None,
        eff_low=65050,
        hero_stack_low=112500,
        villain="station",
        raise_allin_kinds=dict(MOLO_KINDS),
        shown_call=call,
        all_in_signal=False,
        villain_allin=False,
        amount_conflict=False,
        hero_stack_conflict=False,
        bettors=["BR"],
        owed_low=995,
        owed_high=1009,
        top_bet_high=1009,
        hero_bet_low=0,
        bettor_depth=65050,
        single_raise=True,
        bets_at_blind=0,
        bets_below_blind=0,
    )
    base.update(ctx)
    return st.postflop(hole, board, call, pot, False, opponents, base)


def frame_seats(hero_bet=0, **bets):
    """Raw seats of one postflop frame: the given opponents' bets and our own bet."""
    seats = {
        seat: dict(stack=40000, stack_step=1, bet=bet, bet_step=1, cards=True)
        for seat, bet in bets.items()
    }
    seats["ME"] = dict(stack=112500, stack_step=1, bet=hero_bet, bet_step=1, cards=True)
    return seats


class TestSmallBetRaise(unittest.TestCase):
    def test_molo_flop_raises_to_two_thirds_of_the_pot(self):
        action, why, amount = facing(AK, FLOP, 1000, 12450)
        self.assertEqual((action, amount), ("raise", 1000 + 13450 * 2 // 3))
        self.assertIn(facing_bet.SMALL_BET_RAISE, why)

    def test_molo_turn_raises_too(self):
        action, why, amount = facing(
            AK, TURN, 1000, 15450, eff_low=64050, hero_stack_low=111500
        )
        self.assertEqual((action, amount), ("raise", 1000 + 16450 * 2 // 3))
        self.assertIn(facing_bet.SMALL_BET_RAISE, why)

    def test_a_read_stack_left_at_most_half_the_pot_goes_all_in(self):
        action, why, amount = facing(AK, FLOP, 1000, 12450, eff=15200)
        self.assertEqual((action, amount), ("allin", 15200))
        self.assertIn(facing_bet.SMALL_BET_RAISE, why)

    def test_a_deep_read_stack_keeps_the_raise(self):
        action, _, amount = facing(AK, FLOP, 1000, 12450, eff=65100)
        self.assertEqual((action, amount), ("raise", 1000 + 13450 * 2 // 3))

    def test_a_caller_before_us_keeps_the_raise_sized_on_the_current_pot(self):
        action, why, amount = facing(AK, FLOP, 1000, 13450, bettors=["BR", "TR"])
        self.assertEqual((action, amount), ("raise", 1000 + 14450 * 2 // 3))
        self.assertIn(facing_bet.SMALL_BET_RAISE, why)

    def test_the_first_bet_is_measured_against_the_pot_before_it(self):
        action, why, _ = facing(
            AK, FLOP, 1200, 5400, shown_call=1200, bettors=["BR", "TR"]
        )
        self.assertNotIn(facing_bet.SMALL_BET_RAISE, why)
        self.assertNotIn(action, ("raise", "allin"))

    def test_an_overpair_raises(self):
        action, why, _ = facing(["Jd", "Jc"], ["8d", "7h", "2c"], 1000, 12450)
        self.assertEqual(action, "raise")
        self.assertIn(facing_bet.SMALL_BET_RAISE, why)

    def test_outside_the_rule_the_call_stays(self):
        four = dict(MOLO_KINDS, TL="station")
        cases = (
            dict(hole=["Kc", "Td"]),
            dict(opponents=4, raise_allin_kinds=four),
            dict(raise_allin_kinds=dict(MOLO_KINDS, TR="reg")),
            dict(raise_allin_kinds=dict(MOLO_KINDS, BL="nit")),
            dict(raise_allin_kinds=dict(MOLO_KINDS, TR="unconfirmed")),
            dict(bettors=None),
            dict(single_raise=False),
            dict(single_raise=None),
            dict(bets_at_blind=1),
            dict(bets_at_blind=None),
            dict(bets_below_blind=1),
            dict(bets_below_blind=None),
            dict(top_bet_high=None),
            dict(hero_bet_low=500),
            dict(hero_bet_low=None),
            dict(pot_conflict=True),
            dict(owed_low=11995, owed_high=12009),
            dict(owed_low=None),
            dict(owed_high=None),
            dict(bettors=[]),
            dict(raise_allin_kinds=None),
            dict(raise_allin_kinds={"BR": "station"}),
            dict(villain="nit"),
            dict(villain="reg"),
            dict(board=["2c", "8h", "Kh", "8c"], pot=15450),
            dict(board=["2h", "8h", "Kh"]),
            dict(
                board=RIVER, pot=17450, opponents=1, raise_allin_kinds={"BR": "station"}
            ),
            dict(call=4000, pot=15450, shown_call=4000),
            dict(hero_stack_low=9000),
            dict(hero_stack_low=None),
            dict(raised_this_street=True),
            dict(bet_delivered_this_street=True),
            dict(called_this_street=True),
            dict(all_in_signal=True),
            dict(villain_allin=True),
            dict(amount_conflict=True),
            dict(hero_stack_conflict=True),
            dict(pots={"required": True, "known": False}),
            dict(
                history_events=[
                    dict(
                        type="action",
                        street="flop",
                        seat="BR",
                        action="bet",
                        certainty="observed",
                        frame=1,
                    ),
                    dict(
                        type="action",
                        street="flop",
                        seat="BL",
                        action="raise",
                        certainty="inferred",
                        frame=2,
                    ),
                ]
            ),
        )
        for case in cases:
            with self.subTest(case=case):
                case = dict(case)
                hole = case.pop("hole", AK)
                board = case.pop("board", FLOP)
                call = case.pop("call", 1000)
                pot = case.pop("pot", 12450)
                action, why, _ = facing(hole, board, call, pot, **case)
                self.assertNotIn(facing_bet.SMALL_BET_RAISE, why)
                self.assertNotIn(action, ("raise", "allin"))

    def test_real_short_kq_with_a_queen_kicker_keeps_calling(self):
        """The raise would leave less than half the pot of the 17 BB opponent behind."""
        frame = tracking.allin_call_values(frame_seats(TL=1000), 1000, 1000)
        action, why, amount = facing(
            ["Kh", "Qd"],
            ["8s", "Kc", "4s"],
            1000,
            10150,
            opponents=1,
            **dict(
                frame,
                bb=1000,
                eff_low=17251,
                bettor_depth=17251,
                hero_stack_low=153500,
                villain=None,
                raise_allin_kinds={"TL": None},
            ),
        )
        self.assertEqual((action, amount), ("call", 0))
        self.assertNotIn(facing_bet.SMALL_BET_RAISE, why)

    def test_real_aq_with_an_unconfirmed_opponent_keeps_calling(self):
        """No answer to a shove accepts an unconfirmed player (review 2026-12-26)."""
        action, why, _ = facing(
            ["Ah", "Qc"],
            ["Qs", "6s", "9d"],
            1000,
            10450,
            opponents=2,
            hero_stack_low=126500,
            raise_allin_kinds={"TL": "unconfirmed", "BR": "station"},
        )
        self.assertEqual(action, "call")
        self.assertNotIn(facing_bet.SMALL_BET_RAISE, why)

    def test_a_queen_kicker_keeps_calling_on_the_turn(self):
        """The pool pays a turn raise of a small bet mostly with two pair or better (2026-12-26)."""
        action, why, _ = facing(["Ah", "Qc"], ["As", "8h", "3c", "Jd"], 1000, 15450)
        self.assertEqual(action, "call")
        self.assertNotIn(facing_bet.SMALL_BET_RAISE, why)

    def test_a_queen_kicker_never_goes_all_in(self):
        action, why, _ = facing(
            ["Ah", "Qc"], ["As", "8h", "3c"], 1000, 12450, eff=15200
        )
        self.assertEqual(action, "call")
        self.assertNotIn(facing_bet.SMALL_BET_RAISE, why)

    def test_a_queen_kicker_needs_depth_when_the_stack_is_unread(self):
        """Review 2026-12-26: AhQc raised to 9 966 of our 10 000."""
        board = ["As", "8h", "3c"]
        cases = (
            (dict(hero_stack_low=10000), "call"),
            (dict(bettor_depth=3500), "call"),
            (dict(bettor_depth=None), "call"),
            (dict(eff=11000), "call"),
            (dict(bettor_depth=41000), "raise"),
        )
        for change, expected in cases:
            with self.subTest(change=change):
                action, why, _ = facing(["Ah", "Qc"], board, 1000, 12450, **change)
                self.assertEqual(action, expected)
                self.assertEqual(facing_bet.SMALL_BET_RAISE in why, expected == "raise")

    def test_a_ten_kicker_keeps_calling(self):
        action, why, _ = facing(
            ["Kh", "Td"],
            ["Kc", "7h", "2d"],
            1000,
            12450,
        )
        self.assertEqual(action, "call")
        self.assertNotIn(facing_bet.SMALL_BET_RAISE, why)

    def test_real_aj_against_queen_deuce_raises(self):
        """2026-12-26 15:40: AsJs called 2 BB on Ac8hQh, then Qc2c filled up on the river."""
        seats = dict(
            TL=dict(stack=82500, stack_step=100, bet=4000, bet_step=10, cards=True),
            ME=dict(stack=642000, stack_step=1000, bet=0, bet_step=1, cards=True),
        )
        frame = tracking.allin_call_values(seats, 4000, 2000)
        action, why, amount = facing(
            ["As", "Js"],
            ["Ac", "8h", "Qh"],
            4000,
            37550,
            opponents=1,
            **dict(
                frame,
                bb=2000,
                eff_low=85146,
                bettor_depth=85146,
                hero_stack_low=641500,
                raise_allin_kinds={"TL": "station"},
            ),
        )
        self.assertEqual((action, amount), ("raise", 4000 + 41550 * 2 // 3))
        self.assertIn(facing_bet.SMALL_BET_RAISE, why)

    def test_real_aces_raise_past_a_third_player_all_in(self):
        """2026-12-26 15:39: BR was all-in since preflop, TL bet 2 BB with 101 000 behind."""
        action, why, amount = self.aces(self.aces_seats())
        self.assertEqual((action, amount), ("raise", 4000 + 49650 * 2 // 3))
        self.assertIn(facing_bet.SMALL_BET_RAISE, why)

    def test_an_all_in_that_is_not_a_bystanders_keeps_the_call(self):
        cases = dict(
            bettor_badge=self.aces_seats(TL=dict(badge="allin", stack=None)),
            bettor_stack_unread=self.aces_seats(TL=dict(stack=None)),
            bettor_stack_empty=self.aces_seats(TL=dict(stack=0)),
            bystander_bet_now=self.aces_seats(BR=dict(bet=4000)),
            bystander_bet_unread=self.aces_seats(BR=dict(bet=None)),
            no_badge=self.aces_seats(BR=dict(badge=None)),
        )
        for name, seats in cases.items():
            with self.subTest(name=name):
                action, why, _ = self.aces(seats)
                self.assertNotIn(facing_bet.SMALL_BET_RAISE, why)
                self.assertNotIn(action, ("raise", "allin"))

    @staticmethod
    def aces_seats(**changes):
        seats = dict(
            TL=dict(stack=101000, stack_step=0, bet=4000, bet_step=10, cards=True),
            BR=dict(
                stack=None, stack_step=0, bet=0, bet_step=1, cards=True, badge="allin"
            ),
            ME=dict(stack=605000, stack_step=1000, bet=0, bet_step=1, cards=True),
        )
        for seat, change in changes.items():
            seats[seat].update(change)
        return seats

    @staticmethod
    def aces(seats):
        frame = tracking.allin_call_values(seats, 4000, 2000)
        return facing(
            ["Ah", "Ad"],
            ["Td", "3s", "Kh"],
            4000,
            45650,
            opponents=2,
            **dict(
                frame,
                bb=2000,
                eff_low=103996,
                hero_stack_low=604500,
                raise_allin_kinds={"TL": "station", "BR": "station"},
                all_in_signal=True,
                pots={"required": True, "known": False},
            ),
        )

    def test_a_bet_of_one_big_blind_raises(self):
        """2026-12-26 12:15: QsJd only called 1 BB on 6dJh7d."""
        frame = tracking.allin_call_values(frame_seats(BR=500), 500, 500)
        action, why, amount = facing(AK, FLOP, 500, 6000, **frame)
        self.assertEqual((action, amount), ("raise", 500 + 6500 * 2 // 3))
        self.assertIn(facing_bet.SMALL_BET_RAISE, why)

    def test_an_all_in_needs_a_big_blind_of_depth(self):
        for eff_low in (300, 0, None):
            with self.subTest(eff_low=eff_low):
                action, why, _ = facing(
                    AK, FLOP, 1000, 12450, eff=15200, eff_low=eff_low
                )
                self.assertNotEqual(action, "allin")
                self.assertNotIn(facing_bet.SMALL_BET_RAISE, why)

    def test_a_bet_above_the_one_pair_call_limit_stays_a_fold(self):
        action, why, _ = facing(
            AK,
            FLOP,
            25000,
            125000,
            opponents=1,
            eff=250000,
            eff_low=250000,
            hero_stack_low=300000,
            raise_allin_kinds={"BR": "station"},
            owed_low=25000,
            owed_high=25000,
            top_bet_high=25000,
        )
        self.assertEqual(action, "fold")
        self.assertNotIn(facing_bet.SMALL_BET_RAISE, why)

    def test_an_overpair_call_above_the_one_pair_limit_is_still_raised(self):
        action, why, amount = facing(
            ["Jd", "Jc"],
            ["8d", "7h", "2c"],
            25000,
            125000,
            opponents=1,
            eff=250000,
            eff_low=250000,
            hero_stack_low=300000,
            raise_allin_kinds={"BR": "station"},
            owed_low=25000,
            owed_high=25000,
            top_bet_high=25000,
        )
        self.assertEqual((action, amount), ("allin", 250000))
        self.assertIn(facing_bet.SMALL_BET_RAISE, why)

    def test_a_rounded_bet_above_a_third_of_the_pot_keeps_the_call(self):
        action, why, _ = facing(AK, FLOP, 1000, 4000)
        self.assertEqual(action, "call")
        self.assertNotIn(facing_bet.SMALL_BET_RAISE, why)

    def test_an_exact_bet_of_a_third_of_the_pot_raises(self):
        action, why, _ = facing(
            AK, FLOP, 1000, 4000, owed_low=1000, owed_high=1000, top_bet_high=1000
        )
        self.assertEqual(action, "raise")
        self.assertIn(facing_bet.SMALL_BET_RAISE, why)

    def test_the_frame_seats_decide_one_bet_level(self):
        cases = (
            (frame_seats(BR=1000), 1000, 12450, "raise"),
            (frame_seats(BR=1000, TR=1000), 1000, 13450, "raise"),
            (frame_seats(BR=500, TR=1000), 1000, 12950, "call"),
            (frame_seats(hero_bet=500, TR=1000), 500, 12950, "call"),
        )
        for seats, call, pot, expected in cases:
            with self.subTest(bets={s: r["bet"] for s, r in seats.items()}):
                frame = tracking.allin_call_values(seats, call, 500)
                self.assertTrue(frame["single_raise"])
                action, why, _ = facing(AK, FLOP, call, pot, **frame)
                self.assertEqual(action, expected)
                self.assertEqual(facing_bet.SMALL_BET_RAISE in why, expected == "raise")

    def test_rule_report_counts_the_raise(self):
        row = next(r for r in rule_report.RULES if r[0] == "small_bet_raise")
        self.assertEqual(row[2], facing_bet.SMALL_BET_RAISE)
        self.assertEqual(row[3], ("raise", "allin"))

    def test_summarize_counts_the_sent_raise_and_all_in(self):
        why = "pair_top flop dry vs3 station" + facing_bet.SMALL_BET_RAISE
        for action, reason in (("raise", why), ("allin", why + " allin")):
            with self.subTest(action=action):
                rows = [
                    dict(
                        type="decision",
                        hand_id="h",
                        street="flop",
                        action=action,
                        why=reason,
                        time="2026-12-05T12:57:00",
                    ),
                    dict(type="input_sent", hand_id="h", action=action),
                    dict(type="hand_result", result_hand_id="h", delta_bb=12.0),
                ]
                self.assertEqual(
                    sorted(rule_report.summarize(rows)), ["small_bet_raise"]
                )


class TestSmallBetRaiseExecutorLimit(unittest.TestCase):
    def limit(self, eff, pot=26050):
        action, why, amount = facing(AK, FLOP, 1000, pot, eff=eff)
        ctx = dict(
            eff=eff, eff_low=65050, hero_stack_low=112500, raised_this_street=False
        )
        table_context = ([], {}, ["TR", "BR", "BL"], eff)
        return turn_policies._limit_bet(
            SessionState(),
            AK,
            FLOP,
            1000,
            500,
            {"pot": pot},
            table_context,
            ctx,
            (action, why, amount, None, False),
        )

    def test_an_unread_stack_caps_the_executor_at_forty_big_blinds(self):
        action, why, amount, max_amount, _ = self.limit(None)
        self.assertEqual((action, amount), ("raise", 1000 + 27050 * 2 // 3))
        self.assertIn(facing_bet.SMALL_BET_RAISE, why)
        self.assertEqual(max_amount, 20000)

    def test_a_queen_kicker_caps_the_executor_where_depth_ends(self):
        """Review 2026-12-26: a Pot preset of 14 450 over the 9 966 target left 7 050 behind."""
        ctx = dict(eff=None, hero_stack_low=21500, bettor_depth=60000, shown_call=1000)
        why = "pair_top flop dry vs1 station" + facing_bet.SMALL_BET_RAISE
        cap = turn_policies._limit_bet(
            SessionState(),
            ["Ah", "Qc"],
            ["As", "8h", "3c"],
            1000,
            1000,
            {"pot": 12450},
            ([], {}, ["BR"], None),
            dict(ctx, raised_this_street=False),
            ("raise", why, 9966, None, False),
        )[3]
        self.assertGreaterEqual(cap, 9966)
        self.assertGreater(21500 - cap, (12450 + cap) // 2)
        self.assertLessEqual(21500 - cap - 2, (12450 + cap + 2) // 2)

    def test_a_read_stack_leaves_the_executor_as_before(self):
        action, _, _, max_amount, _ = self.limit(65100, pot=12450)
        self.assertEqual(action, "raise")
        self.assertIsNone(max_amount)


if __name__ == "__main__":
    unittest.main()
