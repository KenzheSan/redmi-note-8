"""Overcards on the flop and a middle pair on the turn pay a small heads-up bet (agreed 2026-12-29,
backlog 80, 82 and 86). Every spot in OVERCARDS, ACES and MIDDLE_PAIRS comes from the journal."""

import unittest

from pokerbot.poker import facing_bet, hand_story, rule_report, strategy


def spot(hole, board, call, pot, bb, villain=None, aggressor=True, **ctx):
    base = dict(
        eff=None,
        eff_low=50 * bb,
        villain=villain,
        shown_call=call,
        owed_low=call - 5,
        owed_high=call + 9,
        hero_stack_low=150 * bb,
        hero_covers=True,
        hero_bet_low=0,
        live_behind=0,
        amount_conflict=False,
        hero_stack_conflict=False,
        villain_allin=False,
        all_in_signal=False,
        allin_badge_max=False,
        raise_allin_kinds={"TR": villain},
    )
    return dict(
        hole=hole.split(),
        board=board.split(),
        call=call,
        pot=pot,
        bb=bb,
        aggressor=aggressor,
        ctx=dict(base, **ctx),
    )


def decide(hand, opponents=1, **changes):
    hand = dict(hand, ctx=dict(hand["ctx"], **changes))
    return strategy.decide(size=5, opponents=opponents, **hand)


MODEL = dict(
    known=True,
    hole=["Ad", "Qs"],
    board=["Jd", "2c", "9c"],
    equity=0.406,
    stderr_equity=0.005,
    assumptions={"TR": {"actions": [{"street": "flop", "action": "bet"}]}},
)
AQ = spot("Ad Qs", "Jd 2c 9c", 4000, 48650, 2000, eff_low=20446, equity=MODEL)
AJ = spot("Ac Jd", "5s 9c 3s", 2000, 13450, 1000, "station")
OVERCARDS = (
    AQ,
    AJ,
    spot("As Jc", "7c 5s 6d", 4000, 38250, 2000, "station"),
    spot("Ac Kh", "7s Tc 9d", 4000, 35250, 2000, "station"),
    spot("Kc Jh", "3c 2d 4s", 4000, 35050, 2000, eff_low=40951),
    spot("Ac Jh", "6c 5h 7s", 1000, 6815, 500, "station", eff_low=21451),
    spot("Ah Qc", "7s 3s 5s", 2000, 12950, 1000, eff_low=0),
    spot("Kc Jd", "6s 3d 4d", 10000, 54950, 5000, None, False, owed_high=10099),
)
A9 = spot("Ac 9c", "3s Qs 5c", 4000, 27050, 2000)
ACES = (
    A9,
    spot("Ah 5h", "2s Qs Jd", 1000, 7505, 500, "station", eff_low=6086),
    spot("As Td", "2c Ks 6c", 3330, 22350, 1000, eff_low=1876),
    spot("Ad Jd", "Kh 6s 3s", 2000, 12450, 1000, "station"),
)
KT = spot(
    "Ks Th",
    "4s Jc Ts 8c",
    3990,
    25450,
    2000,
    None,
    False,
    prev_street_action="call",
)
MIDDLE_PAIRS = (
    KT,
    spot("Ah Qs", "Qh 5c 6s Ks", 1000, 15950, 500, prev_street_action="call"),
    spot(
        "Qh Jd",
        "3c Jc Ts As",
        2000,
        17950,
        2000,
        None,
        False,
        prev_street_action="call",
    ),
)


class TestSmallBetCall(unittest.TestCase):
    def assert_folds(self, hand, *args, **changes):
        self.assertEqual(decide(hand, *args, **changes)[0], "fold")

    def test_real_small_bets_are_called(self):
        for hand in OVERCARDS + ACES + MIDDLE_PAIRS:
            with self.subTest(hole=hand["hole"], board=hand["board"]):
                action, why, _ = decide(hand)
                self.assertEqual(action, "call")
                self.assertIn(facing_bet.SMALL_BET_CALL, why)

    def test_other_hands_keep_the_fold(self):
        cases = {
            "a king over the board": spot("Kd 8c", "Qc 9s 2h", 2000, 13000, 1000),
            "no overcard": spot("9d 8c", "Qc Js 2h", 2000, 13000, 1000),
            "overcards on the turn": spot("Ad Qs", "Jd 2c 9c 3h", 2000, 13000, 1000),
            "a board ace is not ours": spot("Kd 8c", "As 9s 2h", 2000, 13000, 1000),
        }
        for name, hand in cases.items():
            with self.subTest(case=name):
                self.assert_folds(hand)

    def test_the_price_uses_the_upper_bound_of_the_debt(self):
        for hand in (AJ, A9, KT):
            with self.subTest(hole=hand["hole"]):
                dear = dict(hand, pot=5 * hand["call"])
                self.assert_folds(dear)
                edge = dict(hand, pot=53 * hand["call"] // 10, bb=2 * hand["bb"])
                self.assertEqual(decide(edge)[0], "call")
                self.assert_folds(edge, owed_high=11 * hand["call"] // 10)

    def test_the_call_is_capped_at_four_big_blinds(self):
        for hand in (AJ, A9, KT):
            with self.subTest(hole=hand["hole"]):
                self.assert_folds(dict(hand, bb=10 * hand["call"] // 41))

    def test_refusals_keep_the_fold(self):
        cases = {
            "nit": dict(villain="nit"),
            "regular": dict(villain="reg"),
            "regular seat": dict(raise_allin_kinds={"TR": "reg"}),
            "unconfirmed seat": dict(raise_allin_kinds={"TR": "unconfirmed"}),
            "kinds unread": dict(raise_allin_kinds=None),
            "debt unread": dict(owed_high=None),
            "amount conflict": dict(amount_conflict=True),
            "stack conflict": dict(hero_stack_conflict=True),
            "pot conflict": dict(pot_conflict=True),
            "our chips raised": dict(hero_bet_low=2000),
            "our bet delivered": dict(bet_delivered_this_street=True),
        }
        for hand in (AJ, A9, KT):
            for name, changes in cases.items():
                with self.subTest(case=name, hole=hand["hole"]):
                    self.assert_folds(hand, **changes)

    def test_multiway_keeps_the_fold(self):
        for hand in (AJ, A9, KT):
            with self.subTest(hole=hand["hole"]):
                self.assert_folds(hand, 2, raise_allin_kinds={"TR": None, "BL": None})

    def test_the_range_model_below_the_price_keeps_the_fold(self):
        self.assertIsNotNone(facing_bet.range_equity(MODEL, AQ["hole"], AQ["board"]))
        self.assert_folds(AQ, equity=dict(MODEL, equity=0.1))

    def test_the_call_is_reported_in_russian(self):
        self.assertIn(facing_bet.SMALL_BET_CALL, {r[2] for r in rule_report.RULES})
        self.assertIn("колл мелкой ставки", hand_story.reason(decide(AQ)[1]))


if __name__ == "__main__":
    unittest.main()
