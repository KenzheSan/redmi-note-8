"""Weak top pair after our turn bet was raised: live KTo, 2026-11-07 18:54:42."""

import gzip
import json
import unittest
from copy import deepcopy
from pathlib import Path

from pokerbot.poker import strategy


class TestWeakTopPairTurnRaise(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with gzip.open(
            Path(__file__).parent / "fixtures" / "kto-money-prefix.json.gz", "rt"
        ) as source:
            cls.events = json.load(source)["events"]

    def setUp(self):
        self.decision = next(
            e for e in reversed(self.events) if e["type"] == "decision"
        )
        self.equity = next(
            e for e in reversed(self.events) if e["type"] == "equity_context"
        )
        self.money = next(
            e for e in reversed(self.events) if e["type"] == "pot_context"
        )

    def play(self, *, model=True, hole=None, board=None, **updates):
        ctx = {
            "eff": None,
            "villain": None,
            "shown_call": 259000,
            "bet_delivered_this_street": True,
            "prev_street_action": "raise",
            "pots": deepcopy(self.money),
        }
        if model:
            ctx["equity"] = deepcopy(self.equity)
        ctx.update(updates)
        return strategy.decide(
            hole or ["Kd", "Th"],
            board or self.decision["board"],
            self.decision["call"],
            self.decision["pot"],
            5000,
            "CO",
            5,
            True,
            1,
            ctx,
        )

    def test_live_turn_raise_folds_with_or_without_the_range_estimate(self):
        for model in (True, False):
            with self.subTest(model=model):
                self.assertEqual(self.play(model=model)[0], "fold")

    def test_cancelled_bet_does_not_turn_an_opponents_bet_into_a_raise(self):
        self.assertEqual(self.play(bet_delivered_this_street=False)[0], "call")

    def test_known_maniac_keeps_the_existing_defence(self):
        self.assertEqual(self.play(villain="maniac")[0], "call")

    def test_strong_kicker_keeps_the_existing_defence(self):
        self.assertEqual(self.play(model=False, hole=["Kd", "Ah"])[0], "call")

    def test_two_pair_is_not_folded_by_the_one_pair_guard(self):
        self.assertEqual(
            self.play(model=False, hole=["Kd", "8h"], raised_this_street=True)[0],
            "call",
        )

    def test_a_proven_profitable_closing_call_keeps_priority(self):
        # Controlled proof variant, not a claim that the recorded turn had known money.
        equity = dict(
            self.equity,
            required=True,
            money_known=True,
            money_reasons=[],
            call_cost=self.decision["call"],
            call_ev=10000,
            stderr_return=0,
        )
        self.assertEqual(self.play(equity=equity)[0], "call")


if __name__ == "__main__":
    unittest.main()
