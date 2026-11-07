"""Rounded live preflop data must not invent exact money or disprove a pending all-in."""

import gzip
import json
import unittest
from copy import deepcopy
from pathlib import Path

from pokerbot.poker import pots


def live_limp():
    with gzip.open(
        Path(__file__).parent / "fixtures" / "kto-money-prefix.json.gz", "rt"
    ) as source:
        return json.load(source)["limped_snapshot"]


class TestLimpedMoneyUncertainty(unittest.TestCase):
    def test_unproven_live_limp_keeps_raw_precision(self):
        raw = live_limp()
        before = deepcopy(raw)
        ledger = pots.PotLedger()
        normalized = ledger.observe(raw)
        self.assertFalse(ledger.context(5000)["known"])
        self.assertFalse(ledger.initialized)
        self.assertEqual(normalized["pot_step"], 100)
        self.assertEqual(raw, before)

    def test_still_positive_stack_of_the_actor_does_not_disprove_short_allin(self):
        # The same pixels can show a 4999-chip shove as 5K, a 12499 pot as 12.5K, and a stale stack.
        raw = live_limp()
        raw["seats"]["TR"].update(stack=5000, stack_step=10, stack_exact=False)
        raw["seats"]["ME"].update(stack_step=1, stack_exact=True)
        ledger = pots.PotLedger()
        normalized = ledger.observe(raw)
        self.assertFalse(ledger.context(5000)["known"])
        self.assertFalse(ledger.initialized)
        self.assertFalse(normalized["seats"]["TR"]["bet_exact"])
        self.assertEqual(normalized["pot_step"], 100)
        self.assertFalse(ledger.all_in)


if __name__ == "__main__":
    unittest.main()
