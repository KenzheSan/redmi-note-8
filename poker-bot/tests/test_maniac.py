"""Session 2026-10-26 17:36: a player raising 52% preflop was labelled a station (agreed fixes)."""

import unittest

from pokerbot.poker import players, preflop
from pokerbot.poker import strategy as st

BB = 20000
VASYA = {
    "hands": 40,
    "vpip": 25,
    "vpip_hands": 40,
    "vpip_unknown": 133,
    "pfr": 16,
    "pfr_hands": 31,
    "pfr_unknown": 142,
}


class TestManiacLabel(unittest.TestCase):
    def test_frequent_raiser_is_a_maniac_not_a_station(self):
        self.assertEqual(players.kind({"vasya": dict(VASYA)}, "vasya"), "maniac")

    def test_known_pfr_share_alone_does_not_make_a_maniac(self):
        db = {
            "t1mkyz": {
                "hands": 19,
                "vpip": 19,
                "vpip_hands": 19,
                "pfr": 5,
                "pfr_hands": 5,
            }
        }
        self.assertEqual(players.kind(db, "t1mkyz"), "station")

    def test_too_few_chances_give_no_maniac_label(self):
        db = {
            "instead": {
                "hands": 4,
                "vpip": 3,
                "vpip_hands": 4,
                "pfr": 2,
                "pfr_hands": 3,
            }
        }
        self.assertIsNone(players.kind(db, "instead"))
        db = {"vasya": dict(VASYA, vpip_hands=14, vpip=9, pfr=8)}
        self.assertIsNone(players.kind(db, "vasya"))


class TestVsManiac(unittest.TestCase):
    def test_tens_call_a_maniac_3bet_out_of_position(self):
        ctx = {"aggressor": True, "shown_call": 252000}
        hand = (["Td", "Tc"], 192050, BB, "SB", 5, 311500)
        self.assertEqual(
            preflop.preflop(*hand, dict(ctx, villain="maniac")),
            ("call", "TT SB vs maniac 3bet", 0),
        )
        self.assertEqual(preflop.preflop(*hand, ctx)[0], "fold")

    def test_value_3bets_against_a_maniac_open(self):
        for hole in (["Td", "Tc"], ["Ah", "Qd"], ["Ah", "Jh"], ["Kh", "Qh"]):
            with self.subTest(hole=hole):
                action, why, size = preflop.preflop(
                    hole, 60000, BB, "BTN", 5, 90000, {"villain": "maniac"}
                )
                self.assertEqual((action, size), ("raise", 180000))
                self.assertIn("3bet vs maniac", why)
        action, why, _ = preflop.preflop(
            ["Td", "Tc"],
            100000,
            BB,
            "BTN",
            5,
            130000,
            {
                "villain": "maniac",
                "single_raise": True,
                "top_bet_high": 100000,
                "other_bets_low": 30000,
            },
        )
        self.assertEqual(action, "call")
        self.assertIn("vs big raise pair", why)
        self.assertEqual(
            preflop.preflop(
                ["Td", "Tc"], 220000, BB, "BTN", 5, 250000, {"villain": "maniac"}
            )[0],
            "fold",
        )

    def test_maniac_3bet_that_commits_the_stack_is_not_called(self):
        ctx = {
            "aggressor": True,
            "shown_call": 290000,
            "villain": "maniac",
            "eff": 260000,
        }
        self.assertEqual(
            preflop.preflop(["9h", "9d"], 230050, BB, "SB", 5, 350000, ctx)[0], "fold"
        )

    def test_maniac_3bet_above_15bb_still_folds_tens(self):
        ctx = {"aggressor": True, "shown_call": 320000, "villain": "maniac"}
        self.assertEqual(
            preflop.preflop(["Td", "Tc"], 260050, BB, "SB", 5, 380000, ctx)[0], "fold"
        )

    def test_no_thin_middle_pair_river_bet_into_a_maniac(self):
        board = ["Jc", "9d", "2s", "Qd", "6c"]
        self.assertEqual(
            st.postflop(
                ["Kc", "Js"], board, 0, 450500, False, 1, {"villain": "maniac"}
            )[0],
            "check",
        )


class TestBigBlindCheapDefence(unittest.TestCase):
    def test_offsuit_connector_calls_a_cheap_price(self):
        self.assertEqual(
            st.decide(["8h", "7d"], [], 20050, 109500, BB, "BB", 5),
            ("call", "87o BB", 0),
        )
        self.assertFalse(st.pre_check_fold(["8h", "7d"], [], "BB", 5))

    def test_offsuit_connector_folds_a_normal_price(self):
        self.assertEqual(
            st.decide(["Th", "9s"], [], 27050, 76950, BB, "BB", 5, False, 2)[0], "fold"
        )
        proven = {"single_raise": True, "eff_low": 50 * BB}
        self.assertEqual(
            st.decide(["Th", "9s"], [], 27050, 76950, BB, "BB", 5, False, 1, proven)[0],
            "call",
        )


if __name__ == "__main__":
    unittest.main()


class TestNoteReads(unittest.TestCase):
    """Session 2026-10-26 19:08: the user's reads of the table, by in-app note."""

    def test_notes_name_the_kind(self):
        self.assertEqual(players.note_kind("Jit"), "maniac")
        self.assertEqual(players.note_kind("vasya"), "maniac")
        self.assertEqual(players.note_kind("tochka"), "reg")
        self.assertEqual(players.note_kind("ufl"), "reg")
        self.assertEqual(players.note_kind("fiolet"), "reg")
        self.assertIsNone(players.note_kind("/as"))
        self.assertIsNone(players.note_kind(None))

    def test_note_wins_over_missing_name(self):
        from pokerbot.engine import tracking
        from pokerbot.engine.state import SessionState

        info = {"TL": {"name": None, "label": "tochka", "bet": 0}}
        self.assertEqual(
            tracking.villain_kind(SessionState(), ["Tc"], info, ["TL"]), "reg"
        )


class TestPostflopVsManiac(unittest.TestCase):
    def test_ace_high_floats_a_half_pot_flop_bet(self):
        action, why, _ = st.postflop(
            ["As", "Jh"],
            ["6c", "3h", "5s"],
            45000,
            134500,
            False,
            1,
            {"villain": "maniac", "bb": BB, "eff": 2475000},
        )
        self.assertEqual((action, why.endswith("ace-high float")), ("call", True))

    def test_ace_high_folds_a_pot_bet_and_the_turn(self):
        ctx = {"villain": "maniac", "bb": BB, "eff": 2475000}
        self.assertEqual(
            st.postflop(["As", "Jh"], ["6c", "3h", "5s"], 90000, 179500, False, 1, ctx)[
                0
            ],
            "fold",
        )
        self.assertEqual(
            st.postflop(
                ["As", "Jh"], ["6c", "3h", "5s", "Kd"], 45000, 134500, False, 1, ctx
            )[0],
            "fold",
        )

    def test_ace_high_folds_against_an_unknown(self):
        self.assertEqual(
            st.postflop(
                ["As", "Jh"], ["6c", "3h", "5s"], 45000, 134500, False, 1, {"bb": BB}
            )[0],
            "fold",
        )

    def test_middle_pair_catches_a_half_pot_river_bet(self):
        board = ["Jc", "9d", "2s", "Qd", "6c"]
        ctx = {"villain": "maniac", "bb": BB, "eff": 2000000}
        self.assertEqual(
            st.postflop(["Kc", "Js"], board, 200000, 600000, False, 1, ctx)[0], "call"
        )
        self.assertEqual(
            st.postflop(["Kc", "Js"], board, 400000, 800000, False, 1, ctx)[0], "fold"
        )

    def test_value_bets_like_a_station(self):
        board = ["6c", "Kd", "2s", "8h", "Ac"]
        ctx = {"villain": "maniac", "bb": BB, "eff": 4000000}
        self.assertEqual(
            st.postflop(["6s", "6d"], board, 0, 400000, False, 1, ctx)[2], 500000
        )

    def test_no_air_cbet(self):
        self.assertEqual(
            st.postflop(
                ["Ah", "Kd"],
                ["Qs", "7d", "2c"],
                0,
                90000,
                True,
                1,
                {"villain": "maniac", "bb": BB},
            )[0],
            "check",
        )


class TestPostflopVsReg(unittest.TestCase):
    def test_no_thin_top_pair_river_bet(self):
        board = ["Kd", "9c", "4s", "2h", "7d"]
        self.assertEqual(
            st.postflop(
                ["Ks", "Qd"], board, 0, 300000, False, 1, {"villain": "reg", "bb": BB}
            )[0],
            "check",
        )

    def test_top_pair_folds_to_a_raise(self):
        board = ["Kd", "9c", "4s"]
        ctx = {
            "villain": "reg",
            "bb": BB,
            "eff": 3000000,
            "bet_delivered_this_street": True,
        }
        self.assertEqual(
            st.postflop(["Ks", "Qd"], board, 120000, 360000, False, 1, ctx)[0], "fold"
        )
