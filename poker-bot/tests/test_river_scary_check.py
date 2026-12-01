"""One pair on a scary river checks heads-up instead of a thin half-pot bet (agreed with the user 29.11).

13-28.11: 24 such bets outside maniacs. Seven folded, six called and five raised; at the showdowns of
the hands that went on we were ahead once and behind seven times (`docs/reports/2026-11-28-rules-audit.md`,
backlog item 22). Only better hands paid, ~221 BB of bets. A maniac keeps the bet. The hands are real."""

import unittest

from pokerbot.poker import strategy as st

CHECKED = {
    "QhTc 25.11": (
        ["Qh", "Tc"],
        ["7h", "Qd", "4c", "4s", "Js"],
        8215,
        False,
        {"eff": 27450},
    ),
    "Ad9d 24.11": (["Ad", "9d"], ["As", "5d", "5c", "Kh", "Tc"], 17050, True, {}),
    "KsKc 19.11": (
        ["Ks", "Kc"],
        ["7c", "Ts", "7s", "Jd", "5c"],
        51150,
        True,
        {"villain": "station"},
    ),
    "As9s 17.11": (
        ["As", "9s"],
        ["Kc", "Kh", "Ac", "Qd", "9d"],
        56250,
        True,
        {"villain": "station", "eff": 120500},
    ),
    "Ac9d 7.11": (
        ["Ac", "9d"],
        ["4s", "7h", "Qd", "Ad", "7s"],
        117500,
        True,
        {"eff": 215500},
    ),
}


class TestScaryRiverChecks(unittest.TestCase):
    def test_real_thin_value_bets_now_check(self):
        for name, (hole, board, pot, aggressor, ctx) in CHECKED.items():
            with self.subTest(name):
                action, why, _ = st.postflop(
                    hole, board, 0, pot, aggressor, 1, dict(ctx)
                )
                self.assertEqual(action, "check", why)
                self.assertTrue(why.startswith("pair_scary"), why)

    def test_a_maniac_still_gets_the_thin_bet(self):
        action, why, size = st.postflop(
            ["Ac", "Tc"],
            ["4c", "2c", "As", "Qs", "2h"],
            0,
            12450,
            True,
            1,
            {"villain": "maniac"},
        )
        self.assertEqual((action, size), ("raise", 6225))
        self.assertIn("thin value", why)

    def test_two_own_pairs_keep_the_bet_but_not_against_a_nit_or_a_regular(self):
        hole, board = ["Qh", "9h"], ["5h", "7d", "9d", "Qc", "7c"]
        action, why, size = st.postflop(
            hole, board, 0, 5015, False, 1, {"villain": "station"}
        )
        self.assertEqual((action, size), ("raise", 2507))
        self.assertIn("thin value", why)
        for villain in ("nit", "reg"):
            for hole, board in (
                (["Qh", "9h"], ["5h", "7d", "9d", "Qc", "7c"]),
                (["As", "Kd"], ["Ah", "Kc", "3s", "3d", "2h"]),
            ):
                with self.subTest(villain=villain, hole=hole):
                    self.assertEqual(
                        st.postflop(
                            hole, board, 0, 5015, False, 1, {"villain": villain}
                        )[0],
                        "check",
                    )

    def test_a_bet_after_the_check_keeps_the_old_answer(self):
        hole, board = ["Qh", "Tc"], ["7h", "Qd", "4c", "4s", "Js"]
        self.assertEqual(st.postflop(hole, board, 2000, 10215, False, 1, {})[0], "call")
        self.assertEqual(st.postflop(hole, board, 8215, 16430, False, 1, {})[0], "fold")


if __name__ == "__main__":
    unittest.main()
