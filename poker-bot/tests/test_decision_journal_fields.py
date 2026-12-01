"""The decision event journals every input of the wider BB defence guard (2026-12-02).

strategy.bb_wide_blocked reads single_raise, allin_badge_max and hero_stack_conflict; the 02.12 replay
had to rebuild single_raise from the last snapshot. On the real K♣J♦ 25.11 loop scene the journaled
values are the ones the strategy received."""

import unittest
from unittest.mock import patch

from pokerbot.engine import loop
from tests.test_allin_raise_call_runtime import TestAllinRaiseCallRuntime

FIELDS = ("single_raise", "allin_badge_max", "hero_stack_conflict")


class TestDecisionJournalFields(unittest.TestCase):
    def test_bb_guard_inputs_are_journaled_as_the_strategy_saw_them(self):
        seen = []
        decide = loop.strategy.decide

        def capture(*args, **kwargs):
            seen.append(dict(kwargs.get("ctx") or args[-1]))
            return decide(*args, **kwargs)

        with patch.object(loop.strategy, "decide", side_effect=capture):
            selected, _, _ = TestAllinRaiseCallRuntime().run_scene()
        self.assertTrue(seen)
        for field in FIELDS:
            with self.subTest(field=field):
                self.assertIn(field, selected)
                self.assertIn(field, seen[0])
                self.assertEqual(selected[field], seen[0][field])


if __name__ == "__main__":
    unittest.main()
