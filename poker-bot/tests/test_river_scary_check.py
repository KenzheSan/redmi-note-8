"""One pair on a scary river checks heads-up instead of a thin half-pot bet (agreed with the user 29.11).

13-28.11: 24 such bets outside maniacs. Seven folded, six called and five raised; at the showdowns of
the hands that went on we were ahead once and behind seven times (`docs/reports/2026-11-28-rules-audit.md`,
backlog item 22). Only better hands paid, ~221 BB of bets. A maniac keeps the bet. The hands are real."""

import unittest

from pokerbot.poker import strategy as st

# hole, board, pot, aggressor, ctx — the river decisions that bet half the pot.
CHECKED = {
    # 25.11 22:54: Q-pair on 7-Q-4-4-J; Qs3s called.
    "QhTc 25.11": (
        ["Qh", "Tc"],
        ["7h", "Qd", "4c", "4s", "Js"],
        8215,
        False,
        {"eff": 27450},
    ),
    # 24.11 08:12: A-pair on A-5-5-K-T; Ah4d called.
    "Ad9d 24.11": (["Ad", "9d"], ["As", "5d", "5c", "Kh", "Tc"], 17050, True, {}),
    # 19.11 11:12: KK on 7-T-7-J-5 against a station; 7d5d called (-72 BB).
    "KsKc 19.11": (
        ["Ks", "Kc"],
        ["7c", "Ts", "7s", "Jd", "5c"],
        51150,
        True,
        {"villain": "station"},
    ),
    # 17.11 00:47: A-pair on K-K-A-Q-9 against a station; Ad2s called.
    "As9s 17.11": (
        ["As", "9s"],
        ["Kc", "Kh", "Ac", "Qd", "9d"],
        56250,
        True,
        {"villain": "station", "eff": 120500},
    ),
    # 10:51 Ac9d on 4-7-Q-A-7, the hand the 2026-11-07 bet was agreed on.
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
        # 28.11 21:45: A-pair on 4-2-A-Q-2 against a maniac bet 6225 into 12450 and he folded.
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
        # 24.11 18:40 (17f378fbb815:67): Q9 on 5-7-9-Q-7 is two own pairs, not one pair; it bet 2507
        # into 5015 against a station and he folded. Against a nit or a regular the river stays a
        # check, as before 29.11 (review 2026-11-29: the bet must not appear there).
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
        # pair_scary pays a river bet up to half the pot (agreed rule), not more.
        hole, board = ["Qh", "Tc"], ["7h", "Qd", "4c", "4s", "Js"]
        self.assertEqual(st.postflop(hole, board, 2000, 10215, False, 1, {})[0], "call")
        self.assertEqual(st.postflop(hole, board, 8215, 16430, False, 1, {})[0], "fold")


if __name__ == "__main__":
    unittest.main()
