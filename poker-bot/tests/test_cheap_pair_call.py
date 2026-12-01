"""A pair with one of our cards calls up to 10% on any street (agreed 2026-11-18, rule audit)."""

import unittest

from pokerbot.poker import strategy

KNOWN = {"equity": {"known": True}, "eff_low": 40000}


def decide(hole, board, call, pot, opponents, **ctx):
    return strategy.decide(
        hole, board, call, pot, 500, "BB", 5, False, opponents, dict(KNOWN, **ctx)
    )


class CheapPairCallTest(unittest.TestCase):
    def test_jd9d_river_calls_nine_percent(self):
        action, why, _ = decide(
            ["Jd", "9d"], ["2d", "2s", "7h", "Jc", "Ks"], 500, 4995, 2
        )
        self.assertEqual(action, "call", why)
        self.assertIn("cheap pair price9.1%", why)

    def test_td9h_turn_calls_six_percent(self):
        action, why, _ = decide(["Td", "9h"], ["Ts", "3d", "Ks", "5d"], 500, 7495, 3)
        self.assertEqual(action, "call", why)

    def test_no_pair_and_dearer_bets_keep_folding(self):
        air = decide(["Ad", "Td"], ["2h", "4d", "5s", "2s", "6c"], 1000, 10450, 2)
        self.assertEqual(air[0], "fold")
        dear = decide(["Jd", "9d"], ["2d", "2s", "7h", "Jc", "Ks"], 700, 4995, 2)
        self.assertEqual(dear[0], "fold")

    def test_second_middle_pair_call_on_a_scary_turn_keeps_folding(self):
        action, why, _ = decide(
            ["Jd", "9c"],
            ["Ks", "Jc", "2s", "7s"],
            500,
            4995,
            2,
            prev_street_action="call",
        )
        self.assertEqual(action, "fold", why)
        self.assertEqual(
            decide(["Jd", "9c"], ["Ks", "Jc", "2s", "7s"], 500, 4995, 2)[0], "call"
        )

    def test_the_lifted_eff_low_cap_keeps_the_second_call_guard(self):
        action, why, _ = strategy.decide(
            ["Jd", "9c"],
            ["Ks", "Jc", "2s", "7s"],
            500,
            7495,
            500,
            "BB",
            5,
            False,
            2,
            {"eff_low": 600, "prev_street_action": "call"},
        )
        self.assertEqual(action, "fold", why)

    def test_a_nit_among_the_model_profiles_folds(self):
        equity = {"known": True, "assumptions": {"TL": {"profile": "nit"}, "TR": {}}}
        action, _, _ = decide(
            ["Jd", "9d"], ["2d", "2s", "7h", "Jc", "Ks"], 500, 4995, 2, equity=equity
        )
        self.assertEqual(action, "fold")

    def test_a_proven_money_ev_keeps_priority(self):
        board = ["2d", "2s", "7h", "Jc", "Ks"]
        equity = {
            "required": True,
            "known": True,
            "call_ev": -100.0,
            "stderr_return": 1.0,
            "call_cost": 500,
            "hole": ["Jd", "9d"],
            "board": board,
        }
        action, why, _ = decide(["Jd", "9d"], board, 500, 4995, 2, equity=equity)
        self.assertEqual(action, "fold")
        self.assertIn("equity EV", why)

    def test_nit_and_a_raise_of_our_bet_keep_folding(self):
        hand = (["Jd", "9d"], ["2d", "2s", "7h", "Jc", "Ks"], 500, 4995, 2)
        self.assertEqual(decide(*hand, villain="nit")[0], "fold")
        self.assertEqual(decide(*hand, bet_delivered_this_street=True)[0], "fold")


if __name__ == "__main__":
    unittest.main()
