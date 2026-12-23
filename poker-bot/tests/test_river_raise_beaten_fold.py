"""Agreed 2026-12-23: a beatable river full house folds to an expensive raise of our opening bet."""

import unittest

from pokerbot.poker import strategy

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
VILLAIN_BET = dict(HERO_BET, seat="BL")
RIVER_GAP = dict(type="gap", street="river", reason="unread_bet", seat="BL")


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


def folds(*args, **ctx):
    action, why, _ = decide(*args, **ctx)
    return action == "fold" and strategy.RIVER_RAISE_BEATEN_FOLD in why


class RiverRaiseBeatenFoldTest(unittest.TestCase):
    def test_real_lost_river_call_now_folds(self):
        action, why, _ = decide(LOST_HOLE, LOST_BOARD)
        self.assertEqual(action, "fold")
        self.assertIn(strategy.RIVER_RAISE_BEATEN_FOLD, why)
        self.assertIn("beaten17.2%", why)
        self.assertIn("price33%", why)

    def test_cheap_raise_keeps_the_call(self):
        def priced(call, pot):
            return dict(
                call=call,
                pot=pot,
                shown_call=27450 + call,
                owed_low=call,
                owed_high=call,
            )

        self.assertFalse(folds(LOST_HOLE, LOST_BOARD, **priced(50000, 200000)))
        self.assertTrue(folds(LOST_HOLE, LOST_BOARD, **priced(50100, 200000)))
        action, _, _ = decide(LOST_HOLE, LOST_BOARD, **priced(5000, 219500))
        self.assertEqual(action, "call")

    def test_raise_above_our_stack_is_priced_on_the_matched_pot(self):
        stack = 109550
        for to in (137000, 300000, 527500):
            for call in (stack, to - 27450):
                with self.subTest(to=to, call=call):
                    action, why, _ = decide(
                        LOST_HOLE,
                        LOST_BOARD,
                        call,
                        55050 + 27450 + to,
                        shown_call=to,
                        hero_stack_low=stack,
                        owed_low=to - 27450,
                        owed_high=to - 27450,
                    )
                    self.assertEqual(action, "fold")
                    self.assertIn("price33%", why)

    def test_unknown_own_bet_keeps_the_table_price(self):
        _, why, _ = decide(LOST_HOLE, LOST_BOARD, hero_bet_low=None)
        self.assertIn("price33%", why)

    def test_positive_call_ev_does_not_skip_the_fold(self):
        equity = {
            "required": True,
            "known": True,
            "call_ev": 50000.0,
            "stderr_return": 1.0,
            "call_cost": LOST_CALL,
        }
        self.assertTrue(folds(LOST_HOLE, LOST_BOARD, equity=equity))

    def test_only_full_houses_are_folded(self):
        for hole, board in (
            ("8h 4h", "9h 7h 2h Kh 3h"),
            ("Ks 2s", "Kd Qd Jd 2h 9d"),
            ("9c 9s", "9d Qd Jd 2h 8d"),
        ):
            with self.subTest(hole=hole):
                self.assertFalse(folds(hole, board))

    def test_maniac_and_station_keep_the_call(self):
        for kind in ("maniac", "station"):
            with self.subTest(kind=kind):
                self.assertFalse(folds(LOST_HOLE, LOST_BOARD, villain=kind))

    def test_opponent_bet_without_our_delivered_bet_unchanged(self):
        self.assertFalse(
            folds(
                LOST_HOLE,
                LOST_BOARD,
                bet_delivered_this_street=False,
                raised_this_street=False,
            )
        )

    def test_bet_not_seen_on_the_table_keeps_the_call(self):
        for events in ([], [dict(HERO_BET, to=0)], [dict(HERO_BET, street="turn")]):
            with self.subTest(events=events):
                self.assertFalse(folds(LOST_HOLE, LOST_BOARD, history_events=events))

    def test_our_chips_logged_as_contribution_count_as_the_bet(self):
        ours = dict(HERO_BET, action="contribution", certainty="unknown")
        self.assertTrue(folds(LOST_HOLE, LOST_BOARD, history_events=[ours]))

    def test_gaps_about_our_own_chips_do_not_hide_the_bet(self):
        ours = dict(HERO_BET, action="contribution", certainty="unknown")
        events = [
            dict(RIVER_GAP, reason="street_end_unobserved", seat=None),
            dict(RIVER_GAP, seat="ME"),
            dict(RIVER_GAP, reason="unknown_action", seat="ME"),
            ours,
        ]
        self.assertTrue(folds(LOST_HOLE, LOST_BOARD, history_events=events))

    def test_contribution_after_opponent_wager_or_gap_keeps_the_call(self):
        ours = dict(HERO_BET, action="contribution", certainty="unknown")
        for events in ([VILLAIN_BET, ours], [RIVER_GAP, ours]):
            with self.subTest(events=events):
                self.assertFalse(folds(LOST_HOLE, LOST_BOARD, history_events=events))

    def test_reraise_of_our_raise_keeps_the_call(self):
        ours = dict(HERO_BET, action="raise", to=60000)
        for events in ([ours], [HERO_BET, ours]):
            with self.subTest(events=events):
                self.assertFalse(folds(LOST_HOLE, LOST_BOARD, history_events=events))

    def test_committed_stack_keeps_the_call(self):
        self.assertFalse(folds(LOST_HOLE, LOST_BOARD, eff=60000))

    def test_multiway_unchanged(self):
        self.assertFalse(folds(LOST_HOLE, LOST_BOARD, opponents=2))

    def test_hands_beaten_below_threshold_keep_the_call(self):
        for hole, board in (
            ("Ah 6s", "5d 5s 4d Ac 5h"),
            ("As Jh", "Tc Kc Th Ad Ts"),
            ("Kh Kd", "Qd Ks Kc 2d Qs"),
        ):
            with self.subTest(hole=hole):
                self.assertFalse(folds(hole, board))

    def test_turn_unchanged(self):
        self.assertFalse(folds(LOST_HOLE, "Qd Ks Kc 2d", 20000, 60000))


if __name__ == "__main__":
    unittest.main()
