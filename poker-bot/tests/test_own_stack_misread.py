"""Own stack misread as a few chips on our turn (13.11 11:41, 82s full house checked three streets)."""

import unittest
from copy import deepcopy
from types import SimpleNamespace
from unittest import mock

from pokerbot.adapters.vision import table
from pokerbot.engine import events, tracking
from pokerbot.engine.state import HandState, SessionState
from pokerbot.poker import strategy

# Seats of hand 0f83e9d39b59:2, flop 2s 8h 8d: frame 5 (11:41:04) and our decision frame 6 (11:41:06).
OPPONENTS = {
    "TR": {
        "stack": 22600,
        "bet": 0,
        "cards": True,
        "stack_step": 100,
        "stack_exact": False,
    },
    "BR": {
        "stack": 96000,
        "bet": 0,
        "cards": True,
        "stack_step": 100,
        "stack_exact": False,
    },
    "BL": {
        "stack": 73200,
        "bet": 0,
        "cards": True,
        "stack_step": 100,
        "stack_exact": False,
    },
}
ME_ROUNDED = {
    "stack": 114000,
    "bet": 0,
    "cards": True,
    "stack_step": 1000,
    "stack_exact": False,
}
ME_MISREAD = {"stack": 4, "bet": 0, "cards": True, "stack_step": 1, "stack_exact": True}


def seats(me):
    raw = deepcopy(OPPONENTS)
    raw["ME"] = dict(me)
    for rec in raw.values():
        rec.setdefault("bet_step", 1)
        rec.setdefault("bet_exact", True)
    return raw


class TestOwnStackMisread(unittest.TestCase):
    def setUp(self):
        self.session = SessionState(hand=HandState(history_id=1))
        patcher = mock.patch.object(events, "emit_history")
        self.emitted = patcher.start()
        self.addCleanup(patcher.stop)

    def read(self, me):
        raw = seats(me)
        in_hand = [s for s in raw if s != "ME"]
        with (
            mock.patch.object(table, "table_layout", return_value=list(raw)),
            mock.patch.object(table, "read_seats", return_value=raw),
            mock.patch.object(table, "in_hand_seats", return_value=in_hand),
        ):
            _, info, _, eff = tracking.table_context(
                self.session, SimpleNamespace(), []
            )
        return info, eff

    def test_tiny_own_read_after_a_deep_one_is_unread(self):
        self.read(ME_ROUNDED)
        self.assertEqual(self.session.hand.hero_stack_floor, 113500)
        info, eff = self.read(ME_MISREAD)
        self.assertIsNone(info["ME"]["stack"])
        self.assertIsNone(info["ME"]["shown_stack"])
        self.assertIsNone(tracking.hero_stack_low(info))
        self.assertNotEqual(eff, 4)
        reasons = [c.kwargs.get("reason") for c in self.emitted.call_args_list]
        self.assertIn("own_stack_impossible", reasons)
        # The misread never lowers the floor, so the turn frame with the same '4' stays unread too.
        self.assertEqual(self.session.hand.hero_stack_floor, 113500)
        info, _ = self.read(ME_MISREAD)
        self.assertIsNone(info["ME"]["stack"])

    def test_full_house_is_not_checked_by_the_sub_bb_rule(self):
        self.read(ME_ROUNDED)
        _, eff = self.read(ME_MISREAD)
        self.assertIsNone(strategy.sub_bb_check("raise", 0, eff, 500))

    def test_chips_moved_into_our_bet_are_not_a_drop(self):
        self.read(
            {
                "stack": 10000,
                "bet": 0,
                "cards": True,
                "stack_step": 1,
                "stack_exact": True,
            }
        )
        info, _ = self.read(
            {
                "stack": 6000,
                "bet": 4000,
                "cards": True,
                "stack_step": 1,
                "stack_exact": True,
            }
        )
        self.assertEqual(info["ME"]["stack"], 6000)
        self.assertEqual(self.session.hand.hero_stack_floor, 6000)

    def test_first_read_of_the_hand_is_accepted(self):
        info, _ = self.read(ME_MISREAD)
        self.assertEqual(info["ME"]["stack"], 4)

    def test_unread_own_bet_leaves_the_read_unchecked(self):
        self.read(ME_ROUNDED)
        me = dict(ME_MISREAD, bet=None, bet_exact=False, bet_step=0)
        info, _ = self.read(me)
        self.assertEqual(info["ME"]["stack"], 4)


class FakeFrame:
    def __init__(self, changed=()):
        self.changed = set(changed)

    def px(self, x, y):
        return (60, 90, 130) if (x, y) in self.changed else (250, 250, 250)


class TestPanelCardDifference(unittest.TestCase):
    def test_counts_changed_corner_pixels(self):
        from pokerbot.adapters.vision import cards, layout

        point = (layout.HOLE_LEFT[0], layout.HOLE_Y[0])
        changed, compared, largest = cards.hole_difference(
            FakeFrame(), FakeFrame([point])
        )
        self.assertEqual((changed, largest), (1, 190))
        self.assertGreater(compared, 1)
        self.assertEqual(cards.hole_difference(FakeFrame(), FakeFrame())[0], 0)


if __name__ == "__main__":
    unittest.main()
