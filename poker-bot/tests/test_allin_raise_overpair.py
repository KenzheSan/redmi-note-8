"""An overpair calls a proven heads-up all-in raise of our bet priced 33-45% when the range model that saw
the raise gives at least the price plus RANGE_CALL_MARGIN (agreed with the user 2026-12-18).

Two real folds of the Note 9 Pro copy (same code, fixture from its history.jsonl): K♥K♦ 16.12 13:49 on
5h2s5d (price 35%, model 74%) and Q♦Q♣ 18.12 09:03 on 2c5c7d8h against a maniac (price 40%, model 74%)
were folded as "too big" because the all-in raise call stopped at a third.
"""

import gzip
import json
import unittest
from copy import deepcopy
from pathlib import Path

from pokerbot.poker import facing_bet, strategy
from tests.test_allin_raise_call import all_kinds, coverage, proof, recorded

FIXTURE = Path(__file__).parent / "fixtures" / "allin-raise-overpair-20261218.json.gz"
KK, QQ = "ef7f7512b67e:77", "ad8aa4bb69bc:370"


def rows(hand_id):
    return deepcopy(json.loads(gzip.decompress(FIXTURE.read_bytes()))[hand_id])


def model(hand_id):
    """The range model's result the loop passed to the decision (the last equity_context before it)."""
    return next(e for e in reversed(rows(hand_id)) if e["type"] == "equity_context")


def context(hand_id, events=None, **changes):
    events = rows(hand_id) if events is None else events
    hand, decision = recorded(hand_id, events)
    ctx = {
        **coverage(hand),
        "raise_allin_kinds": all_kinds(hand, decision["villain"]),
        "eff": decision["eff"],
        "eff_low": decision["eff_low"],
        "villain": decision["villain"],
        "shown_call": decision["shown_call"],
        "stack_bound": decision["stack_bound"],
        "bet_delivered_this_street": True,
        "hero_covers": True,
        "equity": model(hand_id),
        "raise_allin_proof": proof(hand_id, events),
        "history_events": hand.events,
    }
    ctx.update(changes)
    return hand, decision, ctx


def decide(hand_id, call=None, pot=None, events=None, **changes):
    hand, decision, ctx = context(hand_id, events, **changes)
    return strategy.decide(
        hand.hole,
        decision["board"],
        decision["call"] if call is None else call,
        decision["pot"] if pot is None else pot,
        decision["bb"],
        opponents=decision["opponents"],
        ctx=ctx,
    )


def street_event(events, seq):
    return next(e for e in events if e["seq"] == seq)


def inserted(events, *extra):
    """The hand's events with extra journal records placed by their seq."""
    return sorted(events + list(extra), key=lambda e: e["seq"])


def price(hand_id):
    _, decision, ctx = context(hand_id)
    debt = max(decision["call"], ctx["owed_high"])
    return debt / (decision["pot"] + debt)


class TestOverpairAllinRaiseCall(unittest.TestCase):
    def test_the_two_real_folds_are_priced_above_a_third(self):
        for hand_id, expected in ((KK, 0.35), (QQ, 0.40)):
            with self.subTest(hand_id):
                self.assertAlmostEqual(price(hand_id), expected, delta=0.01)
                self.assertIsNotNone(context(hand_id)[2]["raise_allin_proof"])

    def test_the_two_real_folds_call(self):
        for hand_id in (KK, QQ):
            with self.subTest(hand_id):
                action, why, _ = decide(hand_id)
                self.assertEqual(action, "call", why)
                self.assertIn("allin raise call", why)
                self.assertIn("overpair eq", why)

    def test_late_read_cannot_extend_the_overpair_call_limit(self):
        result = dict(model(QQ), money_reasons=["late_card_read"])
        self.assertEqual(decide(QQ, equity=result)[0], "fold")

    def test_unknown_model_keeps_the_fold(self):
        for hand_id in (KK, QQ):
            with self.subTest(hand_id):
                action, why, _ = decide(hand_id, equity={"known": False})
                self.assertEqual(action, "fold", why)

    def test_model_that_missed_the_raise_keeps_the_fold(self):
        stale = model(QQ)
        stale["assumptions"] = {
            "BL": {"actions": [{"street": "preflop", "action": "call"}]}
        }
        self.assertEqual(decide(QQ, equity=stale)[0], "fold")

    def test_model_that_saw_only_a_call_on_this_street_keeps_the_fold(self):
        stale = model(QQ)
        stale["assumptions"] = {
            "BL": {
                "actions": [
                    {"street": "preflop", "action": "call"},
                    {"street": "turn", "action": "call"},
                ]
            }
        }
        self.assertEqual(decide(QQ, equity=stale)[0], "fold")

    def test_model_that_saw_the_raise_still_calls(self):
        seen = model(QQ)
        self.assertTrue(
            any(
                e.get("street") == "turn" and e.get("action") == "raise"
                for e in seen["assumptions"]["BL"]["actions"]
            )
        )
        self.assertEqual(decide(QQ, equity=seen)[0], "call")

    def test_model_raise_of_another_seat_keeps_the_fold(self):
        other = model(QQ)
        other["assumptions"] = {"TR": other["assumptions"]["BL"]}
        self.assertEqual(decide(QQ, equity=other)[0], "fold")

    def test_shove_recorded_only_as_a_contribution_keeps_the_fold(self):
        events = rows(QQ)
        street_event(events, 66)["to"] = 20000
        shove = dict(street_event(events, 66), seq=67, action="contribution", to=58300)
        self.assertEqual(decide(QQ, events=inserted(events, shove))[0], "fold")

    def test_opponent_bet_before_our_aggression_keeps_the_fold(self):
        events = rows(QQ)
        lead = dict(street_event(events, 66), seq=57.5, action="bet", to=3000)
        self.assertEqual(decide(QQ, events=inserted(events, lead))[0], "fold")

    def test_our_second_aggressive_input_keeps_the_fold(self):
        events = rows(QQ)
        street_event(events, 66)["seq"] = 61
        street_event(events, 61)["to"] = 20000
        again = dict(street_event(events, 58), seq=62, actual_to=30000)
        ours = dict(street_event(events, 60), seq=63, action="raise", to=30000)
        shove = dict(street_event(events, 61), seq=66, to=58300)
        events = inserted(events, again, ours, shove)
        self.assertEqual(decide(QQ, events=events)[0], "fold")

    def test_our_raise_over_an_unrecorded_bet_keeps_the_fold(self):
        events = rows(QQ)
        street_event(events, 56)["call"] = 3000
        self.assertEqual(decide(QQ, events=events)[0], "fold")

    def test_shove_over_a_third_players_raise_keeps_the_fold(self):
        events = rows(QQ)
        raise_ = dict(street_event(events, 66), seq=61, seat="TR", to=20000)
        call_input = dict(
            street_event(events, 58), seq=62, action="call", actual_to=20000
        )
        fold = dict(street_event(events, 66), seq=67, seat="TR", action="fold", to=0)
        events = inserted(events, raise_, call_input, fold)
        self.assertEqual(decide(QQ, events=events)[0], "fold")

    def test_third_players_raise_without_our_input_keeps_the_fold(self):
        events = rows(QQ)
        raise_ = dict(street_event(events, 66), seq=61, seat="TR", to=20000)
        self.assertEqual(decide(QQ, events=inserted(events, raise_))[0], "fold")

    def test_street_started_before_capture_keeps_the_fold(self):
        events = rows(QQ)
        gap = {
            "type": "gap",
            "reason": "street_started_before_capture",
            "street": "turn",
            "seq": 55.5,
        }
        self.assertEqual(decide(QQ, events=inserted(events, gap))[0], "fold")

    def test_our_action_recorded_as_a_raise_keeps_the_fold(self):
        events = rows(QQ)
        street_event(events, 60)["action"] = "raise"
        self.assertEqual(decide(QQ, events=events)[0], "fold")

    def test_without_the_hand_journal_keeps_the_fold(self):
        self.assertEqual(decide(QQ, history_events=())[0], "fold")

    def test_model_for_other_cards_keeps_the_fold(self):
        other = model(QQ)
        other["board"] = ["2c", "5c", "7d", "9h"]
        self.assertEqual(decide(QQ, equity=other)[0], "fold")

    def test_model_below_price_plus_margin_keeps_the_fold(self):
        weak = model(QQ)
        weak["equity"] = price(QQ) + facing_bet.RANGE_CALL_MARGIN - 0.01
        self.assertEqual(decide(QQ, equity=weak)[0], "fold")
        enough = model(QQ)
        enough["equity"] = price(QQ) + facing_bet.RANGE_CALL_MARGIN + 0.02
        self.assertEqual(decide(QQ, equity=enough)[0], "call")

    def test_price_above_the_overpair_limit_keeps_the_fold(self):
        _, decision, ctx = context(QQ)
        debt = max(decision["call"], ctx["owed_high"])
        pot = int(debt * 1.1)
        self.assertGreater(
            debt / (pot + debt), facing_bet.ALLIN_RAISE_OVERPAIR_MAX_PRICE
        )
        self.assertEqual(decide(QQ, pot=pot)[0], "fold")

    def test_nit_regular_or_unconfirmed_keeps_the_fold(self):
        for kind in ("nit", "reg", "unconfirmed"):
            with self.subTest(kind):
                self.assertEqual(
                    decide(QQ, villain=kind, raise_allin_kinds={"BL": kind})[0], "fold"
                )

    def test_coverage_and_money_conflicts_keep_the_fold(self):
        self.assertEqual(decide(QQ, hero_covers=False)[0], "fold")
        self.assertEqual(decide(QQ, amount_conflict=True)[0], "fold")
        self.assertEqual(decide(QQ, raise_allin_proof=None)[0], "fold")

    def test_top_pair_that_is_not_an_overpair_keeps_the_third(self):
        hand, decision, ctx = context(QQ)
        hole = ["As", "8s"]
        ctx["raise_allin_proof"] = dict(ctx["raise_allin_proof"], hole=hole)
        ctx["equity"] = dict(ctx["equity"], hole=hole)
        result = facing_bet.allin_raise_pair_call(
            hole,
            decision["board"],
            decision["call"],
            decision["pot"],
            "pair_top",
            "maniac",
            1,
            ctx,
        )
        self.assertIsNone(result)

    def test_multiway_keeps_twenty_percent(self):
        hand, decision, ctx = context(QQ)
        ctx["raise_allin_kinds"] = {"BL": "maniac", "TR": None}
        ctx["raise_allin_proof"] = dict(
            ctx["raise_allin_proof"], opponents=["BL", "TR"]
        )
        ctx["equity"] = dict(
            ctx["equity"],
            assumptions={
                "BL": {"actions": [{"street": "turn", "action": "raise"}]},
                "TR": {"actions": [{"street": "turn", "action": "call"}]},
            },
        )
        result = facing_bet.allin_raise_pair_call(
            hand.hole,
            decision["board"],
            decision["call"],
            decision["pot"],
            "pair_top",
            "maniac",
            2,
            ctx,
        )
        self.assertIsNone(result)

    def test_up_to_a_third_without_a_model_still_calls(self):
        _, decision, ctx = context(QQ)
        debt = max(decision["call"], ctx["owed_high"])
        pot = debt * 3
        action, why, _ = decide(QQ, pot=pot, equity={"known": False})
        self.assertEqual(action, "call", why)
        self.assertNotIn("overpair eq", why)


if __name__ == "__main__":
    unittest.main()
