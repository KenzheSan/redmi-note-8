"""Agreed 2026-11-18 (user: "я разрешаю Алл ины"): one pair commits at a read SPR <= 1.

A1: heads-up top pair with a good kicker or an overpair, flop/turn, free action, read eff <= pot ->
All-in. A2: a half-pot one-pair bet at SPR 1-2 leaves SPR <= 1, so the next street (river included,
after our delivered turn bet) shoves. 13-18.11 one pair bet at SPR <= 2 on the flop/turn won 12 of 12
(+348 BB); our postflop all-ins won 18 of 19 (+524 BB)."""

import unittest

from pokerbot.poker import strategy as st
from pokerbot.poker import varied_lines
from tests.test_varied_lines import baseline, context

BB = 500


def free(hole, board, pot, eff, opponents=1, **ctx):
    return st.postflop(
        hole, board, 0, pot, False, opponents, dict(bb=BB, eff=eff, eff_low=eff, **ctx)
    )


class TestSprCommit(unittest.TestCase):
    def test_kj_line_turn_bet_then_river_shove(self):
        # 15.11 14:17 KdJc SB vs1: flop Qs-9s-Kc 3507 into 7015 (eff 20350), turn 5335 into 13950
        # (eff 16850, SPR 1.2), river shove 11550 into 24550 won +24.3 BB.
        turn = free(["Kd", "Jc"], ["Qs", "9s", "Kc", "3d"], 13950, 16850)
        self.assertNotEqual(turn[0], "allin")  # SPR 1.2: still the bounded bet
        river = free(
            ["Kd", "Jc"],
            ["Qs", "9s", "Kc", "3d", "7d"],
            24550,
            11550,
            turn_bet_delivered=True,
        )
        self.assertEqual(river[::2], ("allin", 11550))
        self.assertIn("spr commit", river[1])

    def test_a2_bounded_bet_at_spr_two_leaves_spr_one(self):
        # The pot-control bet at SPR 1-2 already leaves eff <= pot after a call.
        for pot, eff in ((13950, 16850), (10000, 20000), (7015, 13000)):
            with self.subTest(pot=pot, eff=eff):
                action, why, amount = free(
                    ["Kd", "Jc"], ["Qs", "9s", "Kc", "3d"], pot, eff
                )
                scene = context(
                    hole=["Kd", "Jc"],
                    board=["Qs", "9s", "Kc", "3d"],
                    pot_low=pot,
                    eff=eff,
                    eff_low=eff,
                    bb=BB,
                    opponents=["TR"],
                )
                result = varied_lines.evaluate(
                    scene, dict(baseline(action, amount), reason=why)
                )
                bet = result["amount"]
                self.assertEqual(result["action"], "raise")
                self.assertLessEqual(eff - bet, pot + 2 * bet)

    def test_overpair_and_good_top_pair_shove_at_spr_one(self):
        for hole, board in (
            (
                ["Ah", "Ac"],
                ["Jd", "5c", "4s"],
            ),  # the user's AA on J-5-4 (18.11), heads-up
            (["Ah", "Ks"], ["4c", "Ad", "3d", "6c"]),  # 17.11 14:06 AK turn, +35.6 BB
        ):
            with self.subTest(hole=hole):
                action, why, amount = free(hole, board, 20000, 15000)
                self.assertEqual((action, amount), ("allin", 15000))
                self.assertIn("spr commit", why)

    def test_outside_the_rule_nothing_shoves(self):
        aa, flop = ["Ah", "Ac"], ["Jd", "5c", "4s"]
        cases = (
            dict(hole=aa, board=flop, pot=20000, eff=25000),  # SPR above 1
            dict(hole=aa, board=flop, pot=20000, eff=15000, opponents=2),  # multiway
            dict(hole=aa, board=flop, pot=20000, eff=15000, villain="nit"),
            dict(hole=aa, board=flop, pot=20000, eff=15000, villain="reg"),
            dict(
                hole=["Ad", "Ts"], board=["Ah", "9c", "2d"], pot=10000, eff=9000
            ),  # weak kicker
            dict(
                hole=["9h", "9d"], board=["Kd", "8c", "2s"], pot=10000, eff=9000
            ),  # middle pair
            # River without our turn bet (15.11 05:19 AKs checked flop and turn): no plan to finish.
            dict(
                hole=["As", "Ks"],
                board=["3h", "9h", "5d", "Tc", "Ad"],
                pot=29050,
                eff=27850,
            ),
        )
        for case in cases:
            with self.subTest(case=case):
                case = dict(case)
                result = free(
                    case.pop("hole"),
                    case.pop("board"),
                    case.pop("pot"),
                    case.pop("eff"),
                    **case,
                )
                self.assertNotIn("spr commit", result[1])

    def test_review_river_needs_a_delivered_turn_bet(self):
        # An attempted but undelivered turn bet (prev_street_action raise) proves no plan.
        river = free(
            ["Kd", "Jc"],
            ["Qs", "9s", "Kc", "3d", "7d"],
            24550,
            11550,
            prev_street_action="raise",
        )
        self.assertNotIn("spr commit", river[1])

    def test_review_multiway_set_below_two_pots_keeps_the_old_all_in(self):
        # Review 2026-11-18: 3/4 at SPR 1.7 would leave 0.25-0.5 SPR behind; the pot-sized bet
        # stays and bet() turns it into the old All-in. Deeper, 3/4.
        action, _, amount = free(
            ["7h", "4c"], ["Ad", "7s", "4h"], 10000, 17000, opponents=2
        )
        self.assertEqual((action, amount), ("allin", 17000))
        action, _, amount = free(
            ["7h", "4c"], ["Ad", "7s", "4h"], 10000, 40000, opponents=2
        )
        self.assertEqual((action, amount), ("raise", 7500))

    def test_review_other_windows_keep_the_shove_and_it_is_not_repeated(self):
        # Ah Ks on Kd-7c-2s-4h after a checked flop as the aggressor: _delayed refused and checked.
        hole, board = ["Ah", "Ks"], ["Kd", "7c", "2s", "4h"]
        action, why, amount = free(
            hole, board, 20000, 15000, prev_street_action="check"
        )
        self.assertEqual((action, amount), ("allin", 15000))
        scene = context(
            hole=hole,
            board=board,
            pot_low=20000,
            eff=15000,
            eff_low=15000,
            bb=BB,
            opponents=["TR"],
            aggressor=True,
            prev_street_action="check",
        )
        result = varied_lines.evaluate(
            scene, dict(baseline(action, amount), reason=why)
        )
        self.assertEqual((result["action"], result["line"]), ("allin", "spr_commit"))
        # The loop keeps the c-bet window away from it by the marker.
        self.assertIn(st.SPR_COMMIT, why)
        # A second attempt on the same street is not a new shove.
        again = free(hole, board, 20000, 15000, raised_this_street=True)
        self.assertNotIn("spr commit", again[1])

    def test_a_lower_bound_never_proves_the_commitment(self):
        action, why, _ = st.postflop(
            ["Ah", "Ac"],
            ["Jd", "5c", "4s"],
            0,
            20000,
            False,
            1,
            dict(bb=BB, eff=None, eff_low=15000),
        )
        self.assertNotIn("spr commit", why)
        self.assertNotEqual(action, "allin")


if __name__ == "__main__":
    unittest.main()
