"""One pair's flop/turn pot-control bet is sized by opponent and board (agreed with the user 2026-11-17).

37 shown callers of these bets 7-17 Nov held a worse pair 65% of the time and, on draw boards, a draw
30%. A draw board or a station/maniac gets 3/4 pot, an unknown opponent 2/3, a nit or regular the old
half pot. Half the pot stays allowed up to half the depth instead of a third of it, so a bet never
nears a shove. Later on 17 Nov the one-pair SPR All-in exception was removed; these bets stay bounded.
Scenes are the recorded varied_policy evidence of the hands below."""

import unittest

from pokerbot.poker import strategy, varied_lines
from tests.test_varied_lines import baseline, context


def bet(hole, board, pot, original, **changes):
    scene = context(
        hole=hole,
        board=board,
        pot_low=pot,
        bb=500,
        eff=None,
        eff_low=None,
        history_complete=False,
    )
    scene.update(changes)
    result = varied_lines.evaluate(scene, baseline("raise", original))
    return result["action"], result["amount"], result["max_amount"]


class TestRealHands(unittest.TestCase):
    def test_qq_against_the_nut_flush_draw_bets_three_quarters(self):
        # 16.11 10:50 QhQd on 2h-Th-9c two-way: 4975 (1/2) let AhKh call; lost 55.6 BB.
        flop = bet(
            ["Qh", "Qd"],
            ["2h", "Th", "9c"],
            9950,
            7462,
            eff_low=24601,
            hero_stack_low=89750,
            opponents=["TL", "BL"],
        )
        self.assertEqual(flop[:2], ("raise", 7462))
        # The turn (3s), heads-up with the station, depth unread: 6332 (32%) -> 9500 (47%).
        turn = bet(
            ["Qh", "Qd"],
            ["2h", "Th", "9c", "3s"],
            20050,
            15037,
            hero_stack_low=84750,
            opponents=["TL"],
            villain="station",
        )
        self.assertEqual(turn, ("raise", 9500, 10000))

    def test_tt_on_a_two_diamond_flop(self):
        # 16.11 12:30 TsTd on 3c-9d-2d two-way, depth unread: 4022 (1/2) -> 6033 (3/4); Ad8d called.
        self.assertEqual(
            bet(
                ["Ts", "Td"],
                ["3c", "9d", "2d"],
                8045,
                6033,
                hero_stack_low=41150,
                opponents=["TL", "BR"],
            )[:2],
            ("raise", 6033),
        )

    def test_aa_against_the_station_at_1000(self):
        # 17.11 00:05 AhAc vs the station on 5h-9s-Kd, then 8h: 9475 -> 12666 and 12666 -> 18073.
        flop = bet(
            ["Ah", "Ac"],
            ["5h", "9s", "Kd"],
            18950,
            14212,
            bb=1000,
            hero_stack_low=210500,
            opponents=["BR"],
            villain="station",
        )
        self.assertEqual(flop[:2], ("raise", 12666))
        turn = bet(
            ["Ah", "Ac"],
            ["5h", "9s", "Kd", "8h"],
            38050,
            28537,
            bb=1000,
            hero_stack_low=200500,
            opponents=["BR"],
            villain="station",
        )
        self.assertEqual(turn, ("raise", 18073, 19025))


class TestShares(unittest.TestCase):
    def test_share_by_opponent_and_board(self):
        dry, wet = ["Kd", "7c", "2s"], ["Kd", "7d", "2s"]
        self.assertEqual(strategy.pot_control_share(dry, None), 2 / 3)
        self.assertEqual(strategy.pot_control_share(wet, None), 0.75)
        self.assertEqual(strategy.pot_control_share(dry, "station"), 0.75)
        self.assertEqual(strategy.pot_control_share(dry, "maniac"), 0.75)
        for villain in ("nit", "reg"):
            self.assertEqual(strategy.pot_control_share(wet, villain), 0.5)

    def test_draw_boards(self):
        self.assertTrue(strategy.draw_board(["9h", "8d", "2c"]))  # straight-ish
        self.assertTrue(strategy.draw_board(["Kh", "7h", "2c"]))  # two of a suit
        self.assertTrue(strategy.draw_board(["Kh", "7h", "2h"]))  # monotone
        self.assertFalse(strategy.draw_board(["Kd", "7c", "2s"]))
        self.assertFalse(strategy.draw_board(["Kd", "Kc", "2s"]))

    def test_a_dry_board_against_an_unknown_bets_two_thirds(self):
        action, amount, _ = bet(
            ["Ac", "Kd"],
            ["Kh", "7c", "2s"],
            9000,
            6750,
            eff=90000,
            eff_low=90000,
            opponents=["TR"],
        )
        self.assertEqual((action, amount), ("raise", 6000))

    def test_nit_and_regular_keep_half_pot_and_a_third_of_depth(self):
        for villain in ("nit", "reg"):
            with self.subTest(villain=villain):
                self.assertEqual(
                    bet(
                        ["Qh", "Qd"],
                        ["2h", "Th", "9c"],
                        9950,
                        7462,
                        eff_low=24601,
                        opponents=["TL"],
                        villain=villain,
                    ),
                    ("raise", 4975, 8200),
                )

    def test_half_the_depth_only_above_the_pot(self):
        # Deeper than the 40000 pot: up to half the pot; SPR <= 1 without the shove keeps a third
        # (review 2026-11-17: half the stack would commit without shoving).
        for depth, expected in ((60000, 20000), (40000, 13333), (9000, 3000)):
            with self.subTest(depth=depth):
                action, amount, cap = bet(
                    ["Ac", "Kd"],
                    ["Kh", "7c", "2s"],
                    40000,
                    30000,
                    eff=depth,
                    eff_low=depth,
                    opponents=["TR", "BL"],
                )
                self.assertEqual((action, cap), ("raise", expected))
                self.assertLessEqual(amount, depth // 2)

    def test_default_path_keeps_the_minimum_and_lower_bound_guards(self):
        # Review 2026-11-17: the unknown-opponent path still checks below the BB and caps a
        # lower bound without shoving. With our stack unread there is no absolute limit, so eff_low
        # alone bounds the bet; since 2026-11-18 an unread eff gets half of it like an unknown depth.
        action, _, _ = bet(
            ["Kc", "Td"], ["Kd", "7c", "2s"], 1400, 1050, bb=1000, eff_low=164487
        )
        self.assertEqual(action, "check")
        action, amount, cap = bet(
            ["Ac", "Kd"], ["6h", "Ah", "2d"], 30000, 22500, eff_low=9000
        )
        self.assertEqual((action, cap), ("raise", 4500))
        self.assertLessEqual(amount, 4500)

    def test_a_regular_among_several_opponents_keeps_the_half_pot(self):
        # Review 2026-11-17: AA on K-7-2, pot 12000, two opponents and no single villain; a
        # confirmed regular among them keeps the old half pot (6000, not 8000).
        kinds = {"TR": dict(kind="reg"), "BL": dict(kind=None)}
        action, amount, _ = bet(
            ["Ah", "Ad"],
            ["Kh", "7c", "2s"],
            12000,
            9000,
            eff=90000,
            eff_low=90000,
            opponents=["TR", "BL"],
            opponent_kinds=kinds,
        )
        self.assertEqual((action, amount), ("raise", 6000))
        kinds["TR"] = dict(kind="station")
        self.assertEqual(
            bet(
                ["Ah", "Ad"],
                ["Kh", "7c", "2s"],
                12000,
                9000,
                eff=90000,
                eff_low=90000,
                opponents=["TR", "BL"],
                opponent_kinds=kinds,
            )[1],
            8000,
        )

    def test_ace_low_boards_are_draw_boards(self):
        self.assertTrue(strategy.draw_board(["Ah", "3c", "9d"]))
        self.assertTrue(strategy.draw_board(["As", "2c", "8d"]))

    def test_the_bet_never_exceeds_the_strategy_size(self):
        # Three opponents keep the strategy's half pot; the share only caps.
        action, amount, _ = bet(
            ["Ac", "Kd"],
            ["Kh", "7d", "2s"],
            9000,
            4500,
            eff=90000,
            eff_low=90000,
            opponents=["TL", "TR", "BR"],
        )
        self.assertEqual((action, amount), ("raise", 4500))


class TestSprCommit(unittest.TestCase):
    """At a read depth no bigger than the pot, heads-up, the strategy's one-pair value All-in stays
    (agreed with the user 2026-11-17); before, pot control cut it to a third of the depth."""

    HANDS = (
        # time, hole, board, pot, eff, bb; the real result with the cut bet in the comment
        ("14.11 11:53", ["Jd", "Jc"], ["4s", "4h", "6c"], 24450, 22250, 1000),  # +12.5
        ("15.11 04:29", ["Qs", "Qh"], ["Jd", "8c", "9s"], 39550, 38950, 500),  # +113
        (
            "15.11 05:35",
            ["Js", "Jd"],
            ["9c", "8d", "8s", "5c"],
            41950,
            36150,
            500,
        ),  # +43.5
        (
            "15.11 06:40",
            ["As", "Kd"],
            ["Ks", "Jh", "7c", "Jd"],
            18650,
            8885,
            500,
        ),  # +40
        (
            "15.11 14:11",
            ["As", "Qs"],
            ["Ad", "2h", "6c", "Ts"],
            11150,
            3455,
            500,
        ),  # +18.2
        (
            "15.11 14:59",
            ["As", "8s"],
            ["Qs", "9c", "Ah", "5c"],
            12950,
            12950,
            500,
        ),  # -25.4
        (
            "15.11 19:04",
            ["Jd", "Jc"],
            ["8c", "2c", "Td", "6s"],
            14350,
            6395,
            500,
        ),  # +25.9
    )

    def commit(self, hole, board, pot, eff, bb, changes=None):
        scene = context(
            hole=hole,
            board=board,
            pot_low=pot,
            eff=eff,
            eff_low=eff,
            bb=bb,
            opponents=["TR"],
        )
        scene.update(changes or {})
        original = dict(
            baseline("allin", eff), reason="pair_top turn dry vs1 outs4 value allin"
        )
        return varied_lines.evaluate(scene, original)

    def test_real_low_spr_one_pair_hands_keep_a_bounded_bet(self):
        for when, hole, board, pot, eff, bb in self.HANDS:
            with self.subTest(when=when):
                result = self.commit(hole, board, pot, eff, bb)
                self.assertEqual(result["action"], "raise")
                self.assertEqual(result["max_amount"], eff // 3)
                self.assertEqual(result["amount"], (eff // 3) * 95 // 100)
                self.assertIn("one_pair_bounded", result["reasons"])
                self.assertNotIn("spr_commit", result["reasons"])

    def test_deeper_multiway_careful_or_unproven_keep_the_bounded_bet(self):
        hole, board = ["Qs", "Qh"], ["Jd", "8c", "9s"]
        for eff, changes in (
            (40000, {}),  # deeper than the 39550 pot
            (38950, dict(opponents=["TR", "BL"])),
            (38950, dict(villain="nit")),
            (38950, dict(villain="reg")),
            (38950, dict(eff=None)),  # only a lower bound
        ):
            with self.subTest(eff=eff, changes=changes):
                result = self.commit(hole, board, 39550, eff, 500, changes)
                self.assertNotEqual(result["action"], "allin")
                self.assertNotIn("spr_commit", result["reasons"])

    def test_a_regular_by_profile_blocks_the_commit(self):
        result = self.commit(
            ["Qs", "Qh"],
            ["Jd", "8c", "9s"],
            39550,
            38950,
            500,
            dict(opponent_kinds={"TR": dict(kind="reg")}),
        )
        self.assertNotIn("spr_commit", result["reasons"])

    def test_a_non_value_or_mismatched_all_in_is_not_kept(self):
        scene = context(
            hole=["Qs", "Qh"],
            board=["Jd", "8c", "9s"],
            pot_low=39550,
            eff=38950,
            eff_low=38950,
            bb=500,
            opponents=["TR"],
        )
        for original in (
            dict(baseline("allin", 38950), reason="semi-bluff allin"),
            dict(baseline("allin", 30000), reason="pair_top flop value allin"),
            dict(baseline("allin", 38950, 30000), reason="pair_top flop value allin"),
        ):
            with self.subTest(original=original):
                result = varied_lines.evaluate(scene, original)
                self.assertNotIn("spr_commit", result["reasons"])


if __name__ == "__main__":
    unittest.main()
