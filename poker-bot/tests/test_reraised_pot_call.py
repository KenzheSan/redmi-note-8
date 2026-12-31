"""After our own 3-bet or 4-bet two overcards pay a bet cheaper than their chance on the next card
(agreed 2026-12-30). On the river the same hands buy a cheap showdown. Every spot in REAL was folded in the journal."""

import unittest
from unittest import mock

from pokerbot.engine import actions, tracking, turn_execution, turn_policies
from pokerbot.engine.state import SessionState
from pokerbot.poker import facing_bet, hand_story, preflop, rule_report, strategy
from pokerbot.settings import Settings


def spot(hole, board, call, pot, bb, kinds, **ctx):
    named = [kind for kind in kinds if kind]
    base = dict(
        eff=None,
        eff_low=100 * bb,
        villain=named[0] if named else None,
        shown_call=call,
        owed_low=call - 5,
        owed_high=call + 9,
        hero_stack_low=150 * bb,
        hero_covers=True,
        hero_bet_low=0,
        live_behind=1,
        amount_conflict=False,
        hero_stack_conflict=False,
        villain_allin=False,
        all_in_signal=False,
        allin_badge_max=False,
        raise_allin_kinds=dict(zip(("BR", "BL", "TL"), kinds)),
        reraised_preflop=True,
    )
    hand = dict(
        hole=hole.split(),
        board=board.split(),
        call=call,
        pot=pot,
        bb=bb,
        opponents=len(kinds),
        ctx=dict(base, **ctx),
    )
    hand["ctx"].setdefault("equity", model(hand, 0.32))
    return hand


def model(hand, equity):
    street = {3: "flop", 4: "turn", 5: "river"}[len(hand["board"])]
    return dict(
        known=True,
        hole=hand["hole"],
        board=hand["board"],
        equity=equity,
        stderr_equity=0.007,
        assumptions={
            seat: {"actions": [{"street": street, "action": "bet"}]}
            for seat in hand["ctx"]["raise_allin_kinds"]
        },
    )


def decide(hand, **changes):
    hand = dict(hand, ctx=dict(hand["ctx"], **changes))
    return strategy.decide(size=5, aggressor=True, **hand)


AK = spot(
    "Ac Kd", "3s 6d Jh", 10000, 175500, 5000, ("maniac", "maniac"), owed_high=10099
)
AK["ctx"]["equity"] = model(AK, 0.2916)
AQ_TURN = spot("Ac Qs", "3d 6c Ts Td", 3700, 53000, 1000, (None, None))
AJ = spot("Ah Jh", "5d Ts 5h", 3700, 33000, 1000, ("station", None))
AK_LOW = spot("Ac Ks", "5h 5d 2d", 9600, 93000, 1000, ("station", None, "station"))
AQ_GUTSHOT = spot("Ad Qd", "Jc 3d Kc", 16600, 178500, 2000, (None, None))
TT = spot("Th Td", "Ac 6d Ah 9h Js", 2000, 30000, 1000, (None, None))
REAL = (AK, AQ_TURN, AJ, AK_LOW)


class TestReraiseIsRemembered(unittest.TestCase):
    def raise_preflop(self, session, why, result="raised via slider to 52500"):
        decision = turn_policies.TurnDecision("raise", why, 52500)
        with (
            mock.patch.object(actions, "do_raise", return_value=result),
            mock.patch.object(turn_execution.time, "sleep"),
        ):
            turn_execution.execute(
                session,
                Settings(),
                (),
                ["Ac", "Kd"],
                [],
                {"pot": 24950, "call": 17500},
                decision,
                button="right",
                final="raise",
                call=17500,
                bb=5000,
                eff=None,
                raise_checks_freshness=False,
                float_applied=False,
            )

    def test_only_a_sent_three_bet_is_remembered(self):
        cases = (
            ("AKo CO 3bet", "raised via slider to 52500", True),
            ("AKo CO", "raised via slider to 52500", False),
            ("AKo CO 3bet", "raise unavailable -> call", False),
        )
        for why, result, expected in cases:
            with self.subTest(why=why, result=result):
                session = SessionState()
                self.raise_preflop(session, why, result)
                self.assertIs(session.hand.reraised_preflop, expected)

    def test_the_next_hand_forgets_it(self):
        session = SessionState()
        self.raise_preflop(session, "AKo CO 3bet")
        tracking.track_hand(session, ["8d", "5c"], [])
        self.assertFalse(session.hand.reraised_preflop)


class TestReraisedPotCall(unittest.TestCase):
    def assert_folds(self, hand, **changes):
        self.assertEqual(decide(hand, **changes)[0], "fold")

    def test_real_folds_become_calls(self):
        for hand in REAL:
            with self.subTest(hole=hand["hole"], board=hand["board"]):
                action, why, _ = decide(hand)
                self.assertEqual(action, "call")
                self.assertIn(facing_bet.RERAISED_POT_CALL, why)

    def test_older_rules_already_call_the_other_two_folds(self):
        for hand in (AQ_GUTSHOT, TT):
            with self.subTest(hole=hand["hole"]):
                action, why, _ = decide(hand)
                self.assertEqual(action, "call")
                self.assertNotIn(facing_bet.RERAISED_POT_CALL, why)

    def test_a_regular_is_called(self):
        kinds = {"BR": "reg", "BL": None}
        self.assertEqual(decide(AJ, raise_allin_kinds=kinds)[0], "call")

    def test_an_unconfirmed_bettor_may_be_a_nit(self):
        kinds = {"BR": "unconfirmed", "BL": None}
        self.assertEqual(decide(AJ, raise_allin_kinds=kinds, bettors=["BL"])[0], "call")
        for bettors in (["BR"], ["BL", "BR"], None):
            with self.subTest(bettors=bettors):
                self.assert_folds(AJ, raise_allin_kinds=kinds, bettors=bettors)

    def test_a_bettor_without_a_kind_may_be_a_nit(self):
        kinds = {"BR": "station", "BL": None}
        self.assertEqual(decide(AJ, raise_allin_kinds=kinds, bettors=["BR"])[0], "call")
        for bettors in (["TL"], ["BR", "TL"]):
            with self.subTest(bettors=bettors):
                self.assert_folds(AJ, raise_allin_kinds=kinds, bettors=bettors)

    def test_an_unclear_roster_keeps_the_fold(self):
        known = model(AJ, 0.32)
        self.assert_folds(AJ, equity=dict(known, roster_conflict={"x": 1}))
        self.assert_folds(AJ, equity=dict(known, reasons=["participants_unknown"]))
        self.assert_folds(AJ, pots={"all_in": ["TL"]})

    def test_without_our_reraise_the_fold_stays(self):
        for hand in REAL:
            for value in (False, None):
                with self.subTest(hole=hand["hole"], value=value):
                    self.assert_folds(hand, reraised_preflop=value)

    def test_a_bet_dearer_than_the_next_card_is_folded(self):
        self.assertEqual(decide(dict(AJ, pot=26000))[0], "call")
        self.assert_folds(dict(AJ, pot=25000))
        self.assert_folds(dict(AJ, pot=26000), owed_high=4000)

    def test_the_river_buys_a_cheap_showdown(self):
        board = "3s 6d Jh 2c 8s"
        for kinds in ((None,), ("maniac", "maniac"), (None, "reg", "station")):
            with self.subTest(kinds=kinds):
                hand = spot("Ac Kd", board, 2000, 40000, 1000, kinds)
                action, why, _ = decide(hand)
                self.assertEqual(action, "call")
                self.assertIn(facing_bet.RERAISED_POT_CALL, why)
                self.assert_folds(dict(hand, pot=17000))
                self.assert_folds(dict(hand, pot=90000), owed_high=4100)
                self.assert_folds(hand, equity=model(hand, 0.03))
                self.assert_folds(hand, reraised_preflop=False)

    def test_an_ordinary_raised_pot_calls_before_the_river(self):
        flags = dict(reraised_preflop=False, raised_preflop=True)
        for hand in REAL:
            with self.subTest(hole=hand["hole"]):
                action, why, _ = decide(hand, **flags)
                self.assertEqual(action, "call")
                self.assertIn(facing_bet.RAISED_POT_CALL, why)
                self.assertNotIn(facing_bet.RERAISED_POT_CALL, why)
                self.assertIn("после нашего рейза", hand_story.reason(why))
        river = spot("Ac Kd", "3s 6d Jh 2c 8s", 2000, 40000, 1000, (None,))
        self.assert_folds(river, **flags)
        self.assert_folds(AJ, **flags, raise_allin_kinds={"BR": "nit", "BL": None})

    def test_other_hands_keep_the_fold(self):
        cases = {
            "a lone ace": spot("Ad 4c", "Kc 9s 7h", 3000, 30000, 1000, (None, None)),
            "three of a suit": spot(
                "As Kd", "3c 6c Jc", 3000, 40000, 1000, (None, None)
            ),
            "four to a straight": spot(
                "Ac Kd", "6s 7d 8h 9c", 3000, 40000, 1000, (None, None)
            ),
            "a king on the river": spot(
                "Kc 9d", "3s 6d Jh 2c 8s", 2000, 40000, 1000, (None, None)
            ),
            "four to a flush on the river": spot(
                "Ac Kd", "3s 6s Js 2s 8h", 2000, 40000, 1000, (None, None)
            ),
        }
        for name, hand in cases.items():
            with self.subTest(case=name):
                self.assert_folds(hand)

    def test_refusals_keep_the_fold(self):
        cases = {
            "nit": dict(raise_allin_kinds={"BR": "nit", "BL": None}),
            "kinds unread": dict(raise_allin_kinds=None),
            "an opponent without a kind": dict(raise_allin_kinds={"BR": None}),
            "debt unread": dict(owed_high=None),
            "amount conflict": dict(amount_conflict=True),
            "stack conflict": dict(hero_stack_conflict=True),
            "pot conflict": dict(pot_conflict=True),
            "our chips raised": dict(hero_bet_low=2000),
            "our bet delivered": dict(bet_delivered_this_street=True),
            "the model is below the price": dict(equity=model(AJ, 0.12)),
        }
        for name, changes in cases.items():
            with self.subTest(case=name):
                self.assert_folds(AJ, **changes)

    def test_the_reason_names_our_reraise(self):
        for why in ("AKo CO 3bet", "AQo BB 3bet vs unknown", "KK BTN 4bet commit"):
            self.assertTrue(preflop.is_reraise(why))
        for why in ("AKo CO open", "AQs SB iso", ""):
            self.assertFalse(preflop.is_reraise(why))

    def test_the_call_is_reported_in_russian(self):
        self.assertIn(facing_bet.RERAISED_POT_CALL, {r[2] for r in rule_report.RULES})
        self.assertIn("после нашего 3-бета", hand_story.reason(decide(AK)[1]))


if __name__ == "__main__":
    unittest.main()
