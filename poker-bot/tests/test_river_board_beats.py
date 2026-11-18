"""18.11 hands: trips on a four-flush river and a station's min-raise of an overpair."""

import unittest

from pokerbot.poker import strategy

QS4C_RIVER = ["4h", "5h", "4d", "3h", "7h"]


class BoardBeatsStrongTest(unittest.TestCase):
    def test_helper(self):
        self.assertTrue(strategy.board_beats_made(["Qs", "4c"], QS4C_RIVER))
        # Our own flush or full house is not beaten by one card of the suit.
        self.assertFalse(strategy.board_beats_made(["Ah", "4c"], QS4C_RIVER))
        self.assertFalse(strategy.board_beats_made(["5c", "4c"], QS4C_RIVER))
        # A dry river keeps the set strong.
        self.assertFalse(
            strategy.board_beats_made(["Qs", "Qc"], ["Qd", "8h", "2c", "Ks", "3d"])
        )
        # Two pair on four to a straight.
        self.assertTrue(
            strategy.board_beats_made(["Jc", "9d"], ["Js", "9h", "Tc", "8s", "2d"])
        )

    def test_qs4c_river_checks_instead_of_betting(self):
        # 14:09: bet 28687 into 38250 against two players, was raised and paid (-131.7 BB).
        action, why, _ = strategy.decide(
            ["Qs", "4c"],
            QS4C_RIVER,
            0,
            38250,
            500,
            "SB",
            5,
            False,
            2,
            {"eff_low": 55250},
        )
        self.assertEqual(action, "check")
        self.assertIn("board beats strong", why)

    def test_qs4c_small_bet_is_paid_big_bet_folds(self):
        ctx = {"eff_low": 55250}
        small = strategy.decide(
            ["Qs", "4c"], QS4C_RIVER, 9000, 38250 + 9000, 500, "SB", 5, False, 1, ctx
        )
        self.assertEqual(small[0], "call")
        big = strategy.decide(
            ["Qs", "4c"], QS4C_RIVER, 38000, 38250 + 38000, 500, "SB", 5, False, 1, ctx
        )
        self.assertEqual(big[0], "fold")

    def test_a_raise_of_our_bet_folds(self):
        ctx = {
            "eff_low": 55250,
            "villain": "station",
            "bet_delivered_this_street": True,
        }
        action, _, _ = strategy.decide(
            ["Qs", "4c"], QS4C_RIVER, 27150, 129500, 500, "SB", 5, False, 2, ctx
        )
        self.assertEqual(action, "fold")

    def test_a_cheap_raise_by_an_unknown_player_folds(self):
        # Review 2026-11-18: pair_scary alone called a 2000 raise into 30000.
        ctx = {"eff_low": 55250, "bet_delivered_this_street": True}
        action, why, _ = strategy.decide(
            ["Qs", "4c"], QS4C_RIVER, 2000, 30000, 500, "SB", 5, False, 1, ctx
        )
        self.assertEqual(action, "fold")
        self.assertIn("board beats strong raised", why)  # the decide() veto

    def test_the_raise_veto_comes_before_the_equity_call(self):
        # Review 2026-11-18: a known required equity result returned a call before the veto.
        ctx = {
            "eff_low": 55250,
            "bet_delivered_this_street": True,
            "equity": {
                "required": True,
                "known": True,
                "call_ev": 5000.0,
                "stderr_return": 10.0,
                "call_cost": 2000,
                "hole": ["Qs", "4c"],
                "board": QS4C_RIVER,
            },
        }
        action, why, _ = strategy.decide(
            ["Qs", "4c"], QS4C_RIVER, 2000, 30000, 500, "SB", 5, False, 1, ctx
        )
        self.assertEqual(action, "fold", why)
        ctx.pop("bet_delivered_this_street")
        self.assertEqual(
            strategy.decide(
                ["Qs", "4c"], QS4C_RIVER, 2000, 30000, 500, "SB", 5, False, 1, ctx
            )[0],
            "call",
        )

    def test_dry_river_set_still_bets(self):
        action, _, _ = strategy.decide(
            ["Qs", "Qc"],
            ["Qd", "8h", "2c", "Ks", "3d"],
            0,
            20000,
            500,
            "BTN",
            5,
            True,
            2,
            {},
        )
        self.assertEqual(action, "raise")


class StationMinRaiseTest(unittest.TestCase):
    CTX = {"villain": "station", "bet_delivered_this_street": True, "shown_call": 7450}

    def test_kk_pays_a_station_min_raise(self):
        # 13:15: our 5020 into 9950 was raised to ~7450; we folded 2475 into 22450 (10%).
        action, why, _ = strategy.decide(
            ["Ks", "Kh"],
            ["4h", "3s", "Th"],
            2475,
            22450,
            500,
            "BTN",
            5,
            True,
            1,
            self.CTX,
        )
        self.assertEqual(action, "call", why)

    def test_a_big_station_raise_still_folds(self):
        ctx = dict(self.CTX, shown_call=20000)
        action, why, _ = strategy.decide(
            ["Ks", "Kh"], ["4h", "3s", "Th"], 15000, 35000, 500, "BTN", 5, True, 1, ctx
        )
        self.assertEqual((action, why.endswith("raised by station")), ("fold", True))

    def test_weak_kicker_still_folds_a_cheap_raise(self):
        # Review 2026-11-18: 'weak kicker raised on turn' covers only unknown villains.
        for villain in ("station", "reg"):
            with self.subTest(villain=villain):
                action, _, _ = strategy.decide(
                    ["Kd", "6h"],
                    ["Ks", "2h", "Jd", "8c"],
                    2475,
                    22450,
                    500,
                    "BTN",
                    5,
                    True,
                    1,
                    dict(self.CTX, villain=villain),
                )
                self.assertEqual(action, "fold")

    def test_scary_board_pair_still_folds_to_any_station_raise(self):
        action, _, _ = strategy.decide(
            ["Ks", "Kh"],
            ["4h", "3h", "Th"],
            2475,
            22450,
            500,
            "BTN",
            5,
            True,
            1,
            self.CTX,
        )
        self.assertEqual(action, "fold")


if __name__ == "__main__":
    unittest.main()
