"""AQo, AJs and KQs call a station's open instead of 3-betting it (agreed with the user 05.12).

Backlog item 34, handoff item 11. Since 26.10 these hands 3-bet a station's raise up to 4 BB
(ranges.THREE_BET_VS_STATION). Journal 13.11-05.12, 5-max: 9 such 3-bets with the current range,
-104 BB; with the two older TT 3-bets 11 hands, -109.6 BB, -10.0 +- 4.4 BB a hand, 3 won. A station
almost never folds to the 3-bet; missing the flop the bot checks and folds to a bet (no bluff
against a station), losing the whole ~10 BB 3-bet where a call loses ~3 BB. AQs keeps the 3-bet,
a maniac keeps the 26.10 3-bets, AQo out of position calls too (the user's choice). Real hands
from history.jsonl and the archives."""

import unittest

from pokerbot.poker import hand_story, preflop, rule_report
from pokerbot.poker import strategy as st

HOLES = {"AQo": ["Ah", "Qd"], "AJs": ["Ah", "Jh"], "KQs": ["Kh", "Qh"]}

REAL_STATION_3BETS = {
    "AQo CO 15.11 05:27": ("AQo", "CO", 1500, 2245, 500, dict(eff_low=92151), 1),
    "AQo CO 16.11 10:47": ("AQo", "CO", 1750, 2495, 500, dict(eff_low=116500), 1),
    "AJs CO 19.11 18:40": ("AJs", "CO", 1750, 2495, 500, dict(eff_low=40550), 1),
    "AJs BTN 21.11 02:35": ("AJs", "BTN", 650, 1145, 200, dict(eff_low=19550), 1),
    "KQs SB 26.11 12:01": (
        "KQs",
        "SB",
        1500,
        2495,
        500,
        dict(eff_low=41696, live_behind=1),
        2,
    ),
    "AQo BB 27.11 19:23": (
        "AQo",
        "BB",
        1750,
        3495,
        500,
        dict(eff_low=26601, live_behind=1),
        2,
    ),
    "AQo CO 02.12 06:13": (
        "AQo",
        "CO",
        1500,
        2245,
        500,
        dict(eff_low=49750, live_behind=3),
        4,
    ),
    "AQo SB 02.12 20:46": (
        "AQo",
        "SB",
        1250,
        2745,
        500,
        dict(eff_low=30700, live_behind=2),
        3,
    ),
    "KQs SB 03.12 20:57": (
        "KQs",
        "SB",
        1500,
        2495,
        500,
        dict(eff_low=93751, live_behind=1),
        2,
    ),
}


def decide_real(name, villain):
    code, pos, call, pot, bb, ctx, opponents = REAL_STATION_3BETS[name]
    return st.decide(
        HOLES[code],
        [],
        call,
        pot,
        bb,
        pos,
        5,
        False,
        opponents,
        dict(ctx, villain=villain),
    )


def open_of(hole, pos, villain, call=6000, pot=9000):
    return preflop.preflop(hole, call, 2000, pos, 5, pot, {"villain": villain})


class TestStationOpenCalled(unittest.TestCase):
    def test_real_station_3bets_now_call(self):
        for name in REAL_STATION_3BETS:
            with self.subTest(name):
                action, why, size = decide_real(name, "station")
                self.assertEqual((action, size), ("call", 0), why)
                self.assertIn(preflop.STATION_CALL, why)
                self.assertNotIn("3bet", why)

    def test_every_position_calls_with_the_three_hands(self):
        for code, hole in HOLES.items():
            for pos in ("MP", "CO", "BTN", "SB", "BB"):
                with self.subTest(code=code, pos=pos):
                    self.assertEqual(
                        open_of(hole, pos, "station"),
                        ("call", f"{code} {pos}{preflop.STATION_CALL}", 0),
                    )

    def test_aqs_keeps_the_value_3bet(self):
        for pos in ("MP", "CO", "BTN", "SB", "BB"):
            with self.subTest(pos=pos):
                action, why, size = open_of(["Ah", "Qh"], pos, "station")
                self.assertEqual(action, "raise", why)
                self.assertGreater(size, 6000)
                self.assertNotIn(preflop.STATION_CALL, why)


class TestOtherLinesUnchanged(unittest.TestCase):
    def test_maniac_keeps_the_3bets(self):
        for hole in (*HOLES.values(), ["Th", "Td"], ["Jh", "Jd"]):
            with self.subTest(hole=hole):
                action, why, _ = open_of(hole, "CO", "maniac")
                self.assertEqual(action, "raise", why)
                self.assertIn("3bet vs maniac", why)

    def test_unknown_regular_and_nit_keep_their_answers(self):
        expected = {
            (None, "SB"): "fold",
            (None, "CO"): "call",
            ("reg", "CO"): "call",
            ("nit", "CO"): "fold",
        }
        for (villain, pos), action in expected.items():
            with self.subTest(villain=villain, pos=pos):
                result = open_of(HOLES["AQo"], pos, villain)
                self.assertEqual(result[0], action, result[1])
                self.assertNotIn(preflop.STATION_CALL, result[1])

    def test_real_hands_against_an_unknown_keep_no_station_call(self):
        for name in REAL_STATION_3BETS:
            with self.subTest(name):
                why = decide_real(name, None)[1]
                self.assertNotIn(preflop.STATION_CALL, why)
                self.assertNotIn("3bet vs station", why)

    def test_raise_above_four_big_blinds_answers_as_before(self):
        for code, hole in HOLES.items():
            with self.subTest(code=code):
                station = open_of(hole, "CO", "station", call=10000, pot=13000)
                unknown = open_of(hole, "CO", None, call=10000, pot=13000)
                self.assertEqual(station[0], unknown[0])
                self.assertNotIn(preflop.STATION_CALL, station[1])

    def test_our_reraised_open_is_not_this_rule(self):
        for code, hole in HOLES.items():
            with self.subTest(code=code):
                ctx = {"villain": "station", "aggressor": True}
                why = preflop.preflop(hole, 4000, 2000, "CO", 5, 15000, ctx)[1]
                self.assertNotIn(preflop.STATION_CALL, why)

    def test_small_blind_against_a_late_station_open_calls(self):
        ctx = dict(
            aggressor=False,
            eff=None,
            villain="station",
            single_raise=True,
            bets_above_blind=1,
            bets_below_blind=0,
            bets_at_blind=1,
            journal_position="SB",
            opener_position="CO",
            top_bet_high=1500,
            owed_low=1250,
            owed_high=1250,
            hero_stack_low=100000,
            eff_low=47950,
        )
        self.assertEqual(
            preflop.preflop(["As", "Qd"], 1250, 500, "SB", 5, 2245, ctx),
            ("call", f"AQo SB{preflop.STATION_CALL}", 0),
        )
        action, why, _ = preflop.preflop(
            ["As", "Qd"], 1250, 500, "SB", 5, 2245, dict(ctx, villain=None)
        )
        self.assertEqual(action, "raise", why)
        self.assertIn(preflop.SB_LATE_OPEN_3BET, why)


class TestStationCallReported(unittest.TestCase):
    def test_rule_report_counts_the_call(self):
        row = rule_report.rule_of(
            {"why": f"AQo SB{preflop.STATION_CALL}", "street": "preflop"}
        )
        self.assertIsNotNone(row)
        self.assertEqual(row[0], "station_call")
        self.assertEqual(row[3], ("call",))
        self.assertIsNone(
            rule_report.rule_of({"why": "AQo SB 3bet vs station", "street": "preflop"})
        )

    def test_game_log_names_the_call(self):
        self.assertEqual(
            hand_story.reason(f"AQo SB{preflop.STATION_CALL}"), "колл против станции"
        )


if __name__ == "__main__":
    unittest.main()
