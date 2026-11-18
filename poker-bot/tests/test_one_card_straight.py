"""One-card straight value rules agreed 2026-11-10, including runtime policies."""

import unittest

from pokerbot.poker import strategy, turn_value_policy
from tests import test_cbet_runtime


class TestOneCardStraight(unittest.TestCase):
    def decide(self, hole, board, call=0, opponents=1, **ctx):
        return strategy.decide(
            hole.split(),
            board.split(),
            call,
            10000 + call,
            1000,
            opponents=opponents,
            ctx=dict(eff=100000, **ctx),
        )

    def test_real_top_flush_threat(self):
        result = self.decide("Ac 2d", "Td Ks 5d Js Qd")
        self.assertEqual((result[0], result[2]), ("raise", 5000))
        self.assertIn("one-card straight top threat=flush", result[1])

    def test_top_without_threat_uses_strong(self):
        result = self.decide("Ac 2d", "Td Ks 5h Js Qc")
        # Heads-up river strong bets 1/2 since 2026-11-18 (was 3/4 on this scary board).
        self.assertEqual((result[0], result[2]), ("raise", 5000))
        self.assertIn("strong", result[1])
        self.assertEqual(self.decide("Ac 2d", "Td Ks 5h Js Qc", 6000)[0], "raise")
        self.assertEqual(
            self.decide("Ac 2d", "Td Ks 5h Js Qc", 6000, raised_this_street=True)[0],
            "call",
        )

    def test_real_low_flush_threat(self):
        result = self.decide("Tc 9c", "Qh 8d Td Jd", opponents=2)
        self.assertEqual((result[0], result[2]), ("raise", 4000))
        self.assertIn("one-card straight low threat=flush", result[1])

    def test_low_facing_bets(self):
        for call, action in ((5001, "fold"), (5000, "call"), (2000, "call")):
            with self.subTest(call=call):
                self.assertEqual(
                    self.decide("Tc 9c", "Qh 8d Td Jd", call, 2)[0], action
                )

    def test_paired_board(self):
        for hole, size in (("Ac 2d", 5000), ("9c 2d", 4000)):
            self.assertEqual(self.decide(hole, "Th Js Qd Kc Kh")[2], size)
            self.assertEqual(self.decide(hole, "Th Js Qd Kc Kh", 5001)[0], "fold")

    def test_real_one_card_flush_unchanged(self):
        self.assertEqual(self.decide("Qc 4d", "Jc 4c 7d 9c 8c")[0], "check")

    def test_severe_threat_checks(self):
        for board in ("Th Jh Qh Kh 3d", "Th Jh Qh Kc Kd"):
            self.assertEqual(self.decide("Ac 2d", board)[0], "check")

    def test_two_card_straight_keeps_value_raise(self):
        self.assertEqual(self.decide("Kh Tc", "Qh 9c 8s Jd", 2000)[0], "raise")

    def test_low_without_threat(self):
        self.assertEqual(self.decide("Tc 9c", "Qh 8d Ts Js")[2], 5000)

    def test_board_straight_and_flop_outside_rule(self):
        for hole, board in (("2c 3d", "Th Js Qd Kc Ah"), ("Ah 2d", "Th Js Qd")):
            self.assertNotIn("one-card straight", self.decide(hole, board)[1])

    def test_turn_value_does_not_cancel_straight(self):
        self.assertFalse(
            turn_value_policy.checks(
                ["Tc", "9c"], ["Qh", "8d", "Td", "Jd"], {"hs": 0.1}
            )
        )

    def test_wheel_is_low_and_unseen_flush_does_not_hide_higher_straight(self):
        for hole, board in (("5c 2h", "Ac 2d 3s 4h"), ("9c 2h", "6d 7d 8d Td")):
            result = strategy.one_card_straight(hole.split(), board.split())
            self.assertFalse(result["top"])

    def test_turn_top_no_threat_uses_existing_strong_raise_guard(self):
        for attempted, action in ((False, "raise"), (True, "call")):
            result = self.decide(
                "Ac 2d", "Th Js Qd Kc", 2000, raised_this_street=attempted
            )
            self.assertEqual(result[0], action)

    def test_caps_and_existing_allin_threshold(self):
        for eff, expected in (
            (15000, ("raise", 6000)),
            (5000, ("allin", 5000)),
            (None, ("raise", 6000)),
        ):
            result = strategy.decide(
                ["Ac", "2d"],
                ["Td", "Ks", "5d", "Js", "Qd"],
                0,
                12000,
                1000,
                ctx={"eff": eff},
            )
            self.assertEqual((result[0], result[2]), expected)
        result = strategy.decide(
            ["Ac", "2d"],
            ["Td", "Ks", "5d", "Js", "Qd"],
            0,
            10000,
            1000,
            ctx={"eff_low": 11000},
        )
        self.assertEqual((result[0], result[2]), ("raise", 5000))

    def test_existing_station_raise_refusal_kept(self):
        self.assertEqual(
            self.decide(
                "Tc 9c",
                "Qh 8d Td Jd",
                1000,
                villain="station",
                bet_delivered_this_street=True,
            )[0],
            "fold",
        )

    def test_turn_policy_with_losing_range_preserves_new_bet(self):
        hole, board = ["Tc", "9c"], ["Qh", "8d", "Td", "Jd"]
        model = {"TR": [(("Ad", "Kd"), 1.0)]}
        value = turn_value_policy.hand_value.evaluate(
            hole, board, model, potentials=False
        )
        self.assertEqual(value["hs"], 0)
        result = turn_value_policy.evaluate(
            hole,
            board,
            0,
            "raise",
            True,
            {
                "hole": hole,
                "board": board,
                "model": {
                    "ranges": model,
                    "assumptions": {"TR": {"actions": [{"street": "flop"}]}},
                },
            },
            ["TR"],
            False,
            [],
            {"TR": 100000},
        )
        self.assertIsNone(result)

    def test_runtime_policies_keep_new_bets(self):
        # The harness mocks all screen, ADB and input operations; no device is used.
        harness = test_cbet_runtime.TestCbetRuntime()
        for hole, board, opponents, size in (
            (["Ac", "2d"], ["Td", "Ks", "5d", "Js", "Qd"], ["TR"], 1500),
            (["Tc", "9c"], ["Qh", "8d", "Td", "Jd"], ["TR", "BR"], 1200),
            (["Tc", "9c"], ["Qh", "8d", "Td", "Jd"], ["TR"], 1200),
        ):
            for varied in (False, True):
                with self.subTest(board=board, varied=varied, opponents=opponents):
                    _, bet, tap, _ = harness.run_turn(
                        hole,
                        board_cards=board,
                        opponents=opponents,
                        varied_lines=varied,
                        aggressor=False,
                    )
                    bet.assert_called_once()
                    self.assertEqual(bet.call_args.args[1], size)
                    tap.assert_not_called()
