"""Up to 10% a third of eff_low does not block a one-pair call (agreed 2026-11-18)."""

import unittest

from pokerbot.poker import strategy

ASJC = (["As", "Jc"], ["2s", "7s", "Jd"])


def decide(call, pot, opponents, **ctx):
    return strategy.decide(*ASJC, call, pot, 500, "MP", 5, False, opponents, ctx)


class CheapLowCapTest(unittest.TestCase):
    def test_asjc_calls_six_percent(self):
        action, why, _ = decide(1631, 25350, 3, eff_low=1645)
        self.assertEqual(action, "call", why)

    def test_a_dearer_call_keeps_the_lower_bound_cap(self):
        action, why, _ = decide(12000, 40000, 1, eff_low=9000)
        self.assertEqual(action, "fold", why)
        self.assertIn("too big", why)

    def test_the_absolute_cap_stays(self):
        action, why, _ = decide(25000, 400000, 3, eff_low=30000)
        self.assertEqual(action, "fold", why)


if __name__ == "__main__":
    unittest.main()
