"""Agreed 2026-11-18: against an aggressive player a good one pair checks half of its free turns and
rivers heads-up on a dry board, so the opponent bets into it; the existing pair_top answer then
calls a bet up to the pot. 13-18.11 we bet all 47 such turns/rivers (0 checks), and players who are
aggressive after the flop bet 8 of 9 times after our check. Wet boards, stations, nits and regulars
keep the bet."""

import unittest

from pokerbot.poker import strategy, varied_lines

AGGRESSIVE = {"fold": 6, "check": 6, "call": 0, "bet": 8, "raise": 2, "unknown": 4}


def scene(**changes):
    value = dict(
        hole=["As", "Qs"],
        board=["Ad", "2h", "6c", "Ts"],
        call=0,
        call_known=True,
        free_action_known=True,
        pot_low=11150,
        eff=40000,
        eff_low=40000,
        hero_stack_low=60000,
        bb=500,
        opponents=["BL"],
        opponent_kinds={"BL": {"kind": None, "identity_confirmed": True}},
        attempted=False,
        checked_this_street=False,
        blocked=False,
        hand_id="6fa45838859a:181",
        aggressor=True,
        prev_street_action="raise",
        history_complete=False,
        participation_known=False,
        possible_all_in=None,
        trap_possible_all_in=False,
        money_conflicts=[],
        trap_money_conflicts=["pot_mismatch"],
        villain=None,
        villain_postflop=dict(AGGRESSIVE),
        hero_first=True,
    )
    value.update(changes)
    return value


def bet(amount=5500, reason="pair_top turn dry vs1 value"):
    return dict(action="raise", amount=amount, max_amount=None, reason=reason)


def choices(**changes):
    return [
        varied_lines.evaluate(scene(hand_id=f"s:{i}", **changes), bet())
        for i in range(300)
    ]


def checks(**changes):
    return sum(r["action"] == "check" for r in choices(**changes))


class TestInduceCheck(unittest.TestCase):
    def test_aggressive_player_gets_half_of_the_turns_checked(self):
        results = choices()
        self.assertTrue(120 <= sum(r["action"] == "check" for r in results) <= 180)
        for r in results:
            self.assertEqual(r["mix"]["window"], "induce_check")
            self.assertEqual(r["action"] == "check", r["mix"]["sample"] < 0.5)
            if r["action"] == "check":
                self.assertIn("mixed_check", r["reasons"])
            else:
                self.assertEqual(r["amount"], 5500)
        real = varied_lines.evaluate(scene(), bet())
        self.assertEqual(real, varied_lines.evaluate(scene(), bet()))

    def test_river_mixes_too_and_missed_flush_draws_stay_dry(self):
        self.assertTrue(120 <= checks(board=["Ad", "2h", "6c", "Ts", "3s"]) <= 180)

    def test_overpair_mixes(self):
        self.assertTrue(
            120 <= checks(hole=["Kh", "Kd"], board=["Qd", "2h", "7c", "3s"]) <= 180
        )

    def test_maniac_needs_no_counts(self):
        self.assertTrue(120 <= checks(villain="maniac", villain_postflop=None) <= 180)

    def test_wet_boards_keep_the_bet(self):
        for board in (
            ["9s", "Kc", "Ad", "9c"],
            ["2h", "Th", "9c", "3s"],
            ["Ad", "Jh", "Tc", "2s"],
            ["Ad", "2h", "6h", "Ts", "9h"],
            ["Ad", "2h", "6c", "Ts", "6d"],
        ):
            with self.subTest(board=board):
                hole = ["As", "Qd"] if board[0] == "Ad" else ["Ac", "Qd"]
                self.assertEqual(checks(hole=hole, board=board), 0)

    def test_weak_kicker_two_pair_and_flop_keep_the_bet(self):
        self.assertEqual(checks(hole=["As", "4d"]), 0)
        self.assertEqual(checks(hole=["As", "Td"]), 0)
        self.assertEqual(checks(board=["Ad", "2h", "6c"]), 0)

    def test_station_nit_regular_and_passive_players_keep_the_bet(self):
        self.assertEqual(checks(villain="station"), 0)
        for kind in ("nit", "reg"):
            with self.subTest(kind=kind):
                self.assertEqual(checks(villain=kind), 0)
                self.assertEqual(
                    checks(opponent_kinds={"BL": {"kind": kind}}),
                    0,
                )
        passive = dict(AGGRESSIVE, bet=3, raise_=0)
        passive["raise"] = passive.pop("raise_")
        self.assertEqual(checks(villain_postflop=passive), 0)
        few = {"check": 3, "call": 0, "bet": 4, "raise": 0}
        self.assertEqual(checks(villain_postflop=few), 0)
        self.assertEqual(checks(villain_postflop=None), 0)

    def test_last_to_act_keeps_the_bet(self):
        self.assertEqual(checks(hero_first=False), 0)
        self.assertEqual(checks(hero_first=None), 0)
        self.assertEqual(
            checks(hero_first=False, board=["Ad", "2h", "6c", "Ts", "3s"]), 0
        )

    def test_multiway_and_all_in_keep_the_bet(self):
        self.assertEqual(checks(opponents=["BL", "TR"]), 0)
        self.assertEqual(checks(trap_possible_all_in=True), 0)
        self.assertEqual(checks(trap_possible_all_in=None), 0)

    def test_thresholds(self):
        self.assertEqual(varied_lines.INDUCE_CHECK_FREQUENCY, 0.5)
        border = {"check": 5, "call": 1, "bet": 5, "raise": 0}
        self.assertTrue(varied_lines.aggressive_postflop(border))
        self.assertFalse(varied_lines.aggressive_postflop(dict(border, call=2)))
        self.assertFalse(varied_lines.aggressive_postflop({"check": 3, "bet": 4}))

    def test_real_low_spr_keeps_the_shove(self):
        result = varied_lines.evaluate(
            scene(eff=3455, eff_low=3455, hand_id="s:1"),
            dict(
                action="allin",
                amount=3455,
                max_amount=None,
                reason=f"pair_top turn vs1{strategy.SPR_COMMIT} value allin",
            ),
        )
        self.assertEqual(result["line"], "spr_commit")
        self.assertEqual(result["action"], "allin")

    def test_after_the_check_a_pot_sized_bet_is_called(self):
        hole, board = ["As", "Qs"], ["Ad", "2h", "6c", "Ts"]
        action, why, _ = strategy.postflop(
            hole,
            board,
            11150,
            22300,
            aggressor=True,
            opponents=1,
            ctx=dict(prev_street_action="raise", eff=40000, eff_low=40000, bb=500),
        )
        self.assertEqual(action, "call", why)


class TestInduceCheckRuntime(unittest.TestCase):
    def test_loop_passes_the_villain_postflop_counts(self):
        from tests import test_cbet_runtime as scenes

        detail = {
            "seat": "TR",
            "profile_id": "label:bot176",
            "reason": "too_few_known_hands",
            "postflop_observed": dict(AGGRESSIVE),
            "after_check": {"bet": 2, "check": 0},
        }
        rows, _, _, _ = scenes.TestCbetRuntime().run_turn(
            ["As", "Qs"],
            board_cards=["Ad", "2h", "6c", "Ts"],
            varied_lines=True,
            villain_detail=detail,
            baseline_decision=("raise", "pair_top turn dry vs1 value", 1000),
            analysis_result=dict(known=False, required=False, reasons=["unknown"]),
        )
        policy = next(r for r in rows if r["type"] == "varied_policy")
        self.assertEqual(policy["evidence"]["villain_postflop"], AGGRESSIVE)


if __name__ == "__main__":
    unittest.main()
