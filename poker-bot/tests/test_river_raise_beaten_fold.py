"""Agreed 2026-12-23: a beatable river 'strong' hand folds to a raise of our delivered bet."""

import unittest

from pokerbot.poker import facing_bet, strategy

LOST_HOLE, LOST_BOARD = "2h 2c", "Qd Ks Kc 2d Qs"
LOST_CALL, LOST_POT = 109550, 219500
HERO_BET = dict(
    type="action",
    street="river",
    seat="ME",
    action="bet",
    to=27500,
    certainty="inferred",
)


def decide(hole, board, call=LOST_CALL, pot=LOST_POT, opponents=1, **ctx):
    base = {
        "hero_stack_low": 333500,
        "hero_bet_low": 27450,
        "owed_low": 108901,
        "owed_high": 110549,
        "shown_call": 137000,
        "bet_delivered_this_street": True,
        "raised_this_street": True,
        "history_events": [HERO_BET],
    }
    return strategy.decide(
        hole.split(),
        board.split(),
        call,
        pot,
        2000,
        "BTN",
        5,
        False,
        opponents,
        dict(base, **ctx),
    )


class RiverRaiseBeatenFoldTest(unittest.TestCase):
    def test_real_lost_river_call_now_folds(self):
        action, why, _ = decide(LOST_HOLE, LOST_BOARD)
        self.assertEqual(action, "fold")
        self.assertIn(facing_bet.RIVER_RAISE_BEATEN_FOLD, why)
        self.assertIn("beaten17.2%", why)

    def test_maniac_and_station_keep_the_call(self):
        for kind in ("maniac", "station"):
            with self.subTest(kind=kind):
                action, why, _ = decide(LOST_HOLE, LOST_BOARD, villain=kind)
                self.assertEqual(action, "call")
                self.assertNotIn(facing_bet.RIVER_RAISE_BEATEN_FOLD, why)

    def test_opponent_bet_without_our_delivered_bet_unchanged(self):
        action, why, _ = decide(
            LOST_HOLE,
            LOST_BOARD,
            bet_delivered_this_street=False,
            raised_this_street=False,
        )
        self.assertNotIn(facing_bet.RIVER_RAISE_BEATEN_FOLD, why)
        self.assertNotEqual(action, "fold")

    def test_bet_not_seen_on_the_table_keeps_the_call(self):
        for events in ([], [dict(HERO_BET, to=0)], [dict(HERO_BET, street="turn")]):
            with self.subTest(events=events):
                action, why, _ = decide(LOST_HOLE, LOST_BOARD, history_events=events)
                self.assertEqual(action, "call")
                self.assertNotIn(facing_bet.RIVER_RAISE_BEATEN_FOLD, why)

    def test_reraise_of_our_raise_keeps_the_call(self):
        ours = dict(HERO_BET, action="raise", to=60000)
        for events in ([ours], [HERO_BET, ours]):
            with self.subTest(events=events):
                action, why, _ = decide(LOST_HOLE, LOST_BOARD, history_events=events)
                self.assertEqual(action, "call")
                self.assertNotIn(facing_bet.RIVER_RAISE_BEATEN_FOLD, why)

    def test_committed_stack_keeps_the_call(self):
        action, why, _ = decide(LOST_HOLE, LOST_BOARD, eff=60000)
        self.assertEqual(action, "call")
        self.assertNotIn(facing_bet.RIVER_RAISE_BEATEN_FOLD, why)

    def test_multiway_unchanged(self):
        _, why, _ = decide(LOST_HOLE, LOST_BOARD, opponents=2)
        self.assertNotIn(facing_bet.RIVER_RAISE_BEATEN_FOLD, why)

    def test_hands_beaten_below_threshold_keep_the_call(self):
        for hole, board in (
            ("Ah 6s", "5d 5s 4d Ac 5h"),
            ("As Jh", "Tc Kc Th Ad Ts"),
            ("Kh Kd", "Qd Ks Kc 2d Qs"),
        ):
            with self.subTest(hole=hole):
                _, why, _ = decide(hole, board)
                self.assertNotIn(facing_bet.RIVER_RAISE_BEATEN_FOLD, why)

    def test_turn_unchanged(self):
        _, why, _ = decide(LOST_HOLE, "Qd Ks Kc 2d", 20000, 60000)
        self.assertNotIn(facing_bet.RIVER_RAISE_BEATEN_FOLD, why)


if __name__ == "__main__":
    unittest.main()
