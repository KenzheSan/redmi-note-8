"""A hand captured before its blinds are posted starts on the first frame with the blinds.

Journal 18-21.11: 2923 of 2937 hands started partial because the first frame came before the
blinds (bets 0, or 125/62 mid-animation), then SB and BB appeared together as ambiguous_actions.
"""

import unittest
from copy import deepcopy

from pokerbot.poker import history

ORDER = ["TL", "TR", "BR", "ME", "BL"]


def seats(**bets):
    stacks = dict(TL=22700, TR=321000, BR=29700, ME=358000, BL=72900)
    return {
        name: {
            "stack": stacks[name] - bets.get(name, 0),
            "bet": bets.get(name, 0),
            "bet_step": 1,
            "stack_step": 1,
            "cards": True,
            "name": None,
            "badge": None,
        }
        for name in ORDER
    }


def frame(time, pot, pot_step, at_start, **bets):
    # The real 2960df39872b:1 frames of 18.11 23:30:56-57 (dealer TL: SB TR, BB BR).
    return {
        "time": time,
        "board": [],
        "pot": pot,
        "pot_step": pot_step,
        "bb": 1000,
        "dealer": "TL",
        "table_size": 5,
        "seat_order": list(ORDER),
        "actor": None,
        "seats": seats(**bets),
        "at_start": at_start,
    }


PRE_BLIND = frame("2026-11-18T23:30:56.039", None, 0, False)
BLINDS = frame("2026-11-18T23:30:57.327", 1500, 1, True, TR=500, BR=1000)


def gaps(hand):
    return [e.get("reason") for e in hand.events if e["type"] == "gap"]


class PreBlindStartTests(unittest.TestCase):
    def test_real_hand_starts_complete_on_the_blinds_frame(self):
        hand = history.HandHistory("2960df39872b:1", ["Kd", "6d"])
        self.assertEqual(hand.observe(deepcopy(PRE_BLIND)), [])
        hand.observe(deepcopy(BLINDS))
        start = hand.events[0]
        self.assertEqual(start["type"], "hand_start")
        self.assertIs(start["partial"], False)
        self.assertIs(hand.partial, False)
        self.assertNotIn("ambiguous_actions", gaps(hand))

    def test_blinds_mid_animation_are_skipped_too(self):
        hand = history.HandHistory("2960df39872b:2", ["Kd", "6d"])
        self.assertEqual(hand.observe(frame("t1", None, 0, False, TR=125, BR=62)), [])
        hand.observe(deepcopy(BLINDS))
        self.assertIs(hand.events[0]["partial"], False)

    def test_an_action_before_the_first_frame_keeps_the_hand_partial(self):
        # A limp already on the table: the first frame is no pre-blind frame.
        hand = history.HandHistory("s:3", ["Kd", "6d"])
        hand.observe(frame("t1", 2500, 1, False, TR=500, BR=1000, BL=1000))
        self.assertIs(hand.events[0]["partial"], True)

    def test_fold_badge_or_missing_cards_is_no_pre_blind_frame(self):
        for change in ({"cards": False}, {"badge": "fold"}, {"badge": "allin"}):
            with self.subTest(change=change):
                hand = history.HandHistory("s:4", ["Kd", "6d"])
                first = frame("t1", None, 0, False)
                first["seats"]["BL"].update(change)
                hand.observe(first)
                self.assertIs(hand.events[0]["partial"], True)

    def test_unknown_blind_seats_are_no_pre_blind_frame(self):
        hand = history.HandHistory("s:5", ["Kd", "6d"])
        first = frame("t1", None, 0, False)
        first["dealer"] = None
        hand.observe(first)
        self.assertEqual(hand.events[0]["type"], "hand_start")

    def test_at_most_two_frames_are_skipped(self):
        # A short blind that never completes must not hold the journal back.
        hand = history.HandHistory("s:6", ["Kd", "6d"])
        for n in range(history.PRE_BLIND_MAX_FRAMES):
            self.assertEqual(
                hand.observe(frame(f"t{n}", None, 0, False, BR=300 + n)), []
            )
        hand.observe(frame("t9", None, 0, False, BR=400))
        self.assertEqual(hand.events[0]["type"], "hand_start")
        self.assertIs(hand.events[0]["partial"], True)


if __name__ == "__main__":
    unittest.main()
