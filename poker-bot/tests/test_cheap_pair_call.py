"""A pair with one of our cards calls up to 10% on any street (agreed 2026-11-18, rule audit)."""

import unittest

from pokerbot.poker import strategy

# The model knew the hand, so the 8% wide call (unknown equity only) did not apply.
KNOWN = {"equity": {"known": True}, "eff_low": 40000}


def decide(hole, board, call, pot, opponents, **ctx):
    return strategy.decide(
        hole, board, call, pot, 500, "BB", 5, False, opponents, dict(KNOWN, **ctx)
    )


class CheapPairCallTest(unittest.TestCase):
    def test_jd9d_river_calls_nine_percent(self):
        # 18.11 12:45: folded 500 into 4995 on 2d-2s-7h-Jc-Ks; Qs6s and 7c3h were beaten.
        action, why, _ = decide(
            ["Jd", "9d"], ["2d", "2s", "7h", "Jc", "Ks"], 500, 4995, 2
        )
        self.assertEqual(action, "call", why)
        self.assertIn("cheap pair price9.1%", why)

    def test_td9h_turn_calls_six_percent(self):
        # 16.11 18:06: folded 500 into 7495 on Ts-3d-Ks-5d against three; AcQs and 9s6c lost.
        action, why, _ = decide(["Td", "9h"], ["Ts", "3d", "Ks", "5d"], 500, 7495, 3)
        self.assertEqual(action, "call", why)

    def test_no_pair_and_dearer_bets_keep_folding(self):
        # 15.11 19:19 AdTd on 2h-4d-5s-2s-6c: 8.7% without a pair of ours.
        air = decide(["Ad", "Td"], ["2h", "4d", "5s", "2s", "6c"], 1000, 10450, 2)
        self.assertEqual(air[0], "fold")
        dear = decide(["Jd", "9d"], ["2d", "2s", "7h", "Jc", "Ks"], 700, 4995, 2)
        self.assertEqual(dear[0], "fold")  # 12.3%

    def test_second_middle_pair_call_on_a_scary_turn_keeps_folding(self):
        # Review 2026-11-18: Jd9c called the flop on Ks-Jc-2s; the 7s turn makes pair_mid weak.
        action, why, _ = decide(
            ["Jd", "9c"],
            ["Ks", "Jc", "2s", "7s"],
            500,
            4995,
            2,
            prev_street_action="call",
        )
        self.assertEqual(action, "fold", why)
        # The first call on that turn is still cheap.
        self.assertEqual(
            decide(["Jd", "9c"], ["Ks", "Jc", "2s", "7s"], 500, 4995, 2)[0], "call"
        )

    def test_the_lifted_eff_low_cap_keeps_the_second_call_guard(self):
        # Review 2026-11-18: eff_low 600, 500 into 7495 (6.3%), unknown equity: the 8% wide call
        # was reachable once the cap no longer blocked it.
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
        # Review 2026-11-18: multiway a tied bettor leaves villain None.
        equity = {"known": True, "assumptions": {"TL": {"profile": "nit"}, "TR": {}}}
        action, _, _ = decide(
            ["Jd", "9d"], ["2d", "2s", "7h", "Jc", "Ks"], 500, 4995, 2, equity=equity
        )
        self.assertEqual(action, "fold")

    def test_a_proven_money_ev_keeps_priority(self):
        # A proven negative closing-call EV is stronger evidence than the price rule.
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
