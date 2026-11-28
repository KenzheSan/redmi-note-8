"""Turn probes with draws from saved hands, agreed with the user 2026-11-16."""

import unittest

from pokerbot.poker import session_report
from pokerbot.poker import strategy as st
from tests import test_cbet_runtime as scenes

# time, hole, board, pot, bb, eff, eff_low, hero_stack_low, outs
HANDS = (
    # 10.11 00:00, 63c6c0a437f7:241, decision seq=37.
    (
        "10.11 00:00",
        ["Ks", "9h"],
        ["2s", "3s", "Qc", "Ts"],
        12450,
        5000,
        89950,
        89950,
        690500,
        12,
    ),
    # 10.11 01:34, 63c6c0a437f7:381, decision seq=43.
    (
        "10.11 01:34",
        ["6d", "2h"],
        ["7d", "Qs", "Td", "Jd"],
        12450,
        5000,
        373500,
        373500,
        897500,
        9,
    ),
    # 11.11 18:19, 24f7b0fe7c40:6, decision seq=46.
    (
        "11.11 18:19",
        ["Qc", "Js"],
        ["9h", "Td", "7s", "4h"],
        12450,
        5000,
        22950,
        22950,
        22950,
        8,
    ),
    # 14.11 13:00, 08dd9001d589:46, decision seq=51: classify() calls bottom pair + FD a draw.
    (
        "14.11 13:00",
        ["Jc", "5c"],
        ["Th", "5d", "Ac", "7c"],
        1245,
        500,
        None,
        None,
        170500,
        9,
    ),
    # 15.11 02:36, 0b4e47e1c047:18, decision seq=52.
    (
        "15.11 02:36",
        ["5d", "2s"],
        ["Ks", "6d", "9d", "8d"],
        1245,
        500,
        42550,
        42550,
        93250,
        12,
    ),
    # 15.11 14:34, 6fa45838859a:211, decision seq=50.
    (
        "15.11 14:34",
        ["As", "Th"],
        ["4h", "9h", "3h", "4d"],
        1245,
        500,
        None,
        None,
        33050,
        9,
    ),
)
MARKER = " turn probe semi-bluff"


def probe(hand=HANDS[0], *, aggressor=False, opponents=1, call=0, pot=None, **changes):
    _, hole, board, saved_pot, bb, eff, eff_low, hero_stack, _ = hand
    ctx = dict(
        bb=bb,
        eff=eff,
        eff_low=eff_low,
        hero_stack_low=hero_stack,
        prev_street_action="check",
        villain=None,
    )
    ctx.update(changes)
    return st.postflop(
        hole, board, call, saved_pot if pot is None else pot, aggressor, opponents, ctx
    )


class TestTurnProbe(unittest.TestCase):
    def test_six_real_checked_draws_now_bet_three_quarters(self):
        for hand in HANDS:
            with self.subTest(time=hand[0]):
                self.assertEqual(st.outs(hand[1], hand[2]), hand[-1])
                action, why, size = probe(hand)
                self.assertEqual((action, size), ("raise", int(hand[3] * 0.75)))
                self.assertIn(MARKER, why)

    def test_preflop_aggressor_keeps_delayed_cbet(self):
        action, why, size = probe(aggressor=True)
        self.assertEqual((action, size), ("raise", 6225))
        self.assertIn("delayed c-bet", why)
        self.assertNotIn(MARKER, why)

    def test_paid_or_unknown_flop_and_repeated_attempt_keep_check(self):
        for changes in (
            dict(prev_street_action="call"),
            dict(prev_street_action="raise"),
            dict(prev_street_action=None),
            dict(raised_this_street=True),
        ):
            with self.subTest(**changes):
                self.assertEqual(probe(**changes)[0], "check")

    def test_multiway_station_and_maniac_keep_check(self):
        for changes in (
            dict(opponents=2),
            dict(villain="station"),
            dict(villain="maniac"),
        ):
            with self.subTest(**changes):
                self.assertEqual(probe(**changes)[0], "check")

    def test_real_station_draw_stays_check(self):
        # 15.11 05:15, 0b4e47e1c047:261: 6s4d on 2d-Qd-8d-Ah, nine outs.
        hand = (
            "15.11 05:15",
            ["6s", "4d"],
            ["2d", "Qd", "8d", "Ah"],
            995,
            500,
            None,
            85301,
            188500,
            9,
        )
        self.assertEqual(probe(hand, villain="station")[0], "check")

    def test_air_and_gutshot_keep_check(self):
        for hole, board in (
            (["Ac", "7s"], ["Td", "2h", "Kh", "9c"]),  # 09.11 15:57, no draw.
            (["3h", "2s"], ["Qc", "As", "5c", "8s"]),  # 07.11 22:40, four outs.
        ):
            with self.subTest(hole=hole):
                hand = ("saved", hole, board, 12450, 5000, 227500, None, 470500, 0)
                self.assertEqual(probe(hand)[0], "check")

    def test_pairs_and_made_hands_keep_their_rules(self):
        for hole, board, expected in (
            (["7s", "4d"], ["3d", "Ad", "7c", "Ah"], "check"),  # 09.11 21:40.
            (["Kc", "5d"], ["4c", "8d", "7s", "Kd"], "raise"),  # 12.11 13:13.
            (["Ah", "2d"], ["4s", "As", "8c", "2s"], "raise"),  # 07.11 22:12.
        ):
            with self.subTest(hole=hole):
                hand = ("saved", hole, board, 12450, 5000, 227500, None, 470500, 0)
                action, why, _ = probe(hand)
                self.assertEqual(action, expected)
                self.assertNotIn(MARKER, why)

    def test_only_free_turns(self):
        self.assertNotIn(MARKER, probe(call=500)[1])
        for board in (HANDS[0][2][:3], HANDS[0][2] + ["8d"]):
            hand = list(HANDS[0])
            hand[2] = board
            # The turn probe never fires off the turn. On the river the same checked previous street
            # now allows the 2026-11-29 river bluff (tests/test_river_delayed_bluff.py).
            self.assertNotIn(MARKER, probe(hand)[1])
        flop = list(HANDS[0])
        flop[2] = HANDS[0][2][:3]
        self.assertEqual(probe(flop)[0], "check")

    def test_known_and_remembered_depth_cap_without_allin(self):
        action, why, size = probe(eff=16000, eff_low=None)
        self.assertEqual((action, size), ("raise", 8000))
        self.assertIn(MARKER, why)
        # 2026-11-18: half of eff_low 16000 is below the unknown-depth cap, which applies instead:
        # the same bet as with the depth unread.
        self.assertEqual(
            probe(eff=None, eff_low=16000)[::2], probe(eff=None, eff_low=None)[::2]
        )
        self.assertEqual(probe(eff=None, eff_low=16000)[0], "raise")

    def test_unknown_depth_checks_instead_of_shrinking(self):
        # Same real draw, with depth unread and a larger pot: 6750 cannot fit 95% of 6666.
        unknown = dict(eff=None, eff_low=None, bb=500, hero_stack_low=100000)
        self.assertEqual(probe(pot=6000, **unknown)[::2], ("raise", 4500))
        action, why, size = probe(pot=9000, **unknown)
        self.assertEqual((action, size), ("check", 0))
        self.assertIn("over unknown-depth cap", why)
        # Even below the full 6666 cap, 6600 is above its existing 95% execution margin.
        self.assertEqual(probe(pot=8800, **unknown)[0], "check")
        for changes in (dict(hero_stack_low=None), dict(bb=None)):
            self.assertEqual(probe(pot=6000, **dict(unknown, **changes))[0], "check")

    def test_unknown_depth_uses_our_smaller_stack(self):
        self.assertEqual(
            probe(eff=None, eff_low=None, hero_stack_low=10000)[0], "check"
        )

    def test_session_report_has_its_own_label(self):
        self.assertEqual(
            session_report._decision_reason(dict(street="turn", why="draw" + MARKER)),
            "проба на тёрне с дро после прочеканного флопа",
        )


class TestTurnProbeRuntime(unittest.TestCase):
    run_turn = scenes.TestCbetRuntime.run_turn

    def test_known_depth_limit_reaches_executor(self):
        # 11.11 18:19 QcJs on 9h-Td-7s-4h: use the real size and stack, all I/O mocked.
        rows, bet, tap, _ = self.run_turn(
            ["Qc", "Js"],
            board_cards=["9h", "Td", "7s", "4h"],
            pot=12450,
            bb=5000,
            effective_stack=22950,
            previous_action="check",
            aggressor=False,
            varied_lines=True,
            button="TR",
        )
        bet.assert_called_once()
        self.assertEqual(bet.call_args.args[1], 9337)
        self.assertEqual(bet.call_args.kwargs["max_amount"], 11475)
        self.assertFalse(bet.call_args.kwargs["allin"])
        self.assertIn(MARKER, next(e for e in rows if e["type"] == "decision")["why"])
        tap.assert_not_called()

    def test_unknown_depth_limit_and_refusal_reach_executor(self):
        # 14.11 13:00 Jc5c on Th-5d-Ac-7c: the real 1245 pot fits; an enlarged one does not.
        for pot, expected in ((1245, "raise"), (9000, "check")):
            with self.subTest(pot=pot):
                rows, bet, tap, _ = self.run_turn(
                    ["Jc", "5c"],
                    board_cards=["Th", "5d", "Ac", "7c"],
                    pot=pot,
                    bb=500,
                    effective_stack=None,
                    previous_action="check",
                    aggressor=False,
                    varied_lines=True,
                    button="TR",
                )
                decision = next(e for e in rows if e["type"] == "decision")
                self.assertEqual(decision["action"], expected)
                if expected == "raise":
                    # The shared scene reads our stack as 10000: a third of min(20000, 10000).
                    self.assertEqual(bet.call_args.args[1], 933)
                    self.assertEqual(bet.call_args.kwargs["max_amount"], 3333)
                    tap.assert_not_called()
                else:
                    bet.assert_not_called()
                    self.assertEqual(tap.call_args.kwargs["action"], "check")


if __name__ == "__main__":
    unittest.main()
