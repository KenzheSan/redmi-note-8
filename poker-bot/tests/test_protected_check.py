"""A set or two own pairs acting first checks half the time on the flop and heads-up on the turn."""

import unittest

from pokerbot.poker import hand_story, rule_report, varied_lines


def scene(hand_id, hole, board, opponents=("BL",), kind=None, prev=None, **changes):
    value = dict(
        hole=list(hole),
        board=list(board),
        call=0,
        call_known=True,
        free_action_known=True,
        pot_low=3745,
        eff=38750,
        eff_low=38750,
        bb=500,
        opponents=list(opponents),
        opponent_kinds={
            seat: {"kind": kind, "identity_confirmed": True} for seat in opponents
        },
        attempted=False,
        checked_this_street=False,
        blocked=False,
        hand_id=hand_id,
        aggressor=True,
        history_complete=False,
        participation_known=True,
        possible_all_in=False,
        trap_possible_all_in=False,
        money_conflicts=[],
        trap_money_conflicts=[],
        hero_first=True,
        last_to_act=False,
        villain=kind,
        identity_confirmed=False,
        prev_street_action=prev,
        rule_action="raise",
    )
    value.update(changes)
    return value


def bet(amount=2808, street="flop"):
    return dict(
        action="raise",
        amount=amount,
        max_amount=None,
        reason=f"strong {street} wet vs1 outs4 value sized",
    )


TURN_CHECKS = (
    ("9b6641b486dd:1", ["Qh", "8d"], ["8s", "Qc", "5d", "Kh"], "raise"),
    ("a53c00f67df7:120", ["Jh", "Jd"], ["7s", "9s", "Kc", "Jc"], "check"),
    ("066a6164178c:8", ["Qc", "Jd"], ["Qh", "8s", "3s", "Jc"], "raise"),
    ("7318badf417b:129", ["6s", "5c"], ["5d", "6c", "Ks", "8s"], "raise"),
)
TURN_BETS = (
    ("698db5b983a4:175", ["Th", "7d"], ["4c", "Td", "6s", "7s"]),
    ("ac46528370fc:30", ["Ad", "Qd"], ["9h", "Qs", "Ah", "3c"]),
)


class TestProtectedCheck(unittest.TestCase):
    def test_real_flop_two_pair_now_checks(self):
        result = varied_lines.evaluate(
            scene("2dbf3fef8488:84", ["Qc", "Js"], ["Qd", "Jd", "8c"]), bet()
        )
        self.assertEqual(result["mix"]["window"], "check_raise_trap")
        self.assertGreater(result["mix"]["sample"], 1 / 3)
        self.assertEqual(result["action"], "check")

    def test_real_turn_sets_and_two_pairs_check_half_the_time(self):
        for hand_id, hole, board, prev in TURN_CHECKS:
            with self.subTest(hand_id=hand_id):
                result = varied_lines.evaluate(
                    scene(hand_id, hole, board, prev=prev), bet(street="turn")
                )
                self.assertEqual(result["mix"]["window"], "turn_check_raise_trap")
                self.assertEqual(result["action"], "check")
        for hand_id, hole, board in TURN_BETS:
            with self.subTest(hand_id=hand_id):
                result = varied_lines.evaluate(
                    scene(hand_id, hole, board, prev="raise"), bet(street="turn")
                )
                self.assertEqual(result["mix"]["window"], "turn_check_raise_trap")
                self.assertEqual(result["action"], "raise")

    def test_a_set_checked_on_the_flop_bets_the_turn(self):
        result = varied_lines.evaluate(
            scene(
                "6ea7c6ee6872:157", ["Js", "Jh"], ["Jc", "Qh", "4s", "3d"], prev="check"
            ),
            bet(4622, street="turn"),
        )
        self.assertEqual(result["action"], "raise")
        self.assertNotEqual(
            (result.get("mix") or {}).get("window"), "turn_check_raise_trap"
        )

    def test_frequency_is_one_in_two_on_both_streets(self):
        for hole, board in (
            (["Qc", "Js"], ["Qd", "Jd", "8c"]),
            (["Qh", "8d"], ["8s", "Qc", "5d", "Kh"]),
        ):
            with self.subTest(board=board):
                results = [
                    varied_lines.evaluate(
                        scene(f"s:{i}", hole, board, prev="raise"), bet()
                    )
                    for i in range(400)
                ]
                checks = sum(r["action"] == "check" for r in results)
                self.assertTrue(170 <= checks <= 230, checks)
                for r in results:
                    self.assertEqual(r["action"] == "check", r["mix"]["sample"] < 0.5)

    def test_turn_window_limits(self):
        hand_id, hole, board, _ = TURN_CHECKS[0]
        for changes in (
            dict(opponents=("BL", "TR")),
            dict(kind="station"),
            dict(kind="nit"),
            dict(board=["8s", "Qc", "5d", "8h"], hole=["Qh", "5c"]),
            dict(board=["8s", "Qs", "5s", "Kh"]),
            dict(money_conflicts=["pot_mismatch"]),
            dict(trap_possible_all_in=True, possible_all_in=True),
            dict(hero_first=False),
            dict(hole=["Ah", "Kd"]),
        ):
            with self.subTest(changes=changes):
                values = dict(hole=hole, board=board)
                values.update(changes)
                result = varied_lines.evaluate(
                    scene(hand_id, prev="raise", **values), bet(street="turn")
                )
                self.assertNotEqual(
                    (result.get("mix") or {}).get("window"), "turn_check_raise_trap"
                )

    def test_reports_name_both_traps(self):
        keys = [row[0] for row in rule_report.RULES]
        self.assertLess(
            keys.index("turn_check_raise_trap"), keys.index("check_raise_trap")
        )
        rows = [
            dict(
                type="decision",
                hand_id="t:1",
                street="turn",
                action="check",
                why="varied-lines-v1 turn_check_raise_trap mixed_check was[strong turn dry vs1 value]",
            ),
            dict(type="input_sent", hand_id="t:1", action="check"),
        ]
        self.assertIn("turn_check_raise_trap", rule_report.summarize(rows))
        self.assertIn("turn_check_raise_trap", hand_story.POLICY_NAMES)
        keep = [row[0] for row in rule_report.RULES if "keep_bet" in row[2]]
        self.assertEqual(keep, ["turn_check_raise_trap_bet", "check_raise_trap_bet"])
        rows = [
            dict(
                type="decision",
                hand_id="t:2",
                street="turn",
                action="raise",
                why="varied-lines-v1 turn_check_raise_trap mixed_keep_bet was[strong turn dry vs1 value]",
            ),
            dict(type="input_sent", hand_id="t:2", action="raise"),
        ]
        self.assertIn("turn_check_raise_trap_bet", rule_report.summarize(rows))
        for line in ("check_raise_trap", "turn_check_raise_trap"):
            self.assertNotIn("ловушка", hand_story.POLICY_NAMES[line])

    def test_no_second_street_in_a_row_after_a_slow_played_strong_hand(self):
        hand_id, hole, board, _ = TURN_CHECKS[0]
        for prev in ("check", "call", None):
            with self.subTest(prev=prev):
                result = varied_lines.evaluate(
                    scene(hand_id, ["Qh", "Qd"], ["8s", "Qc", "5d", "Kh"], prev=prev),
                    bet(street="turn"),
                )
                self.assertNotEqual(
                    (result.get("mix") or {}).get("window"), "turn_check_raise_trap"
                )
        river = ["8s", "Qc", "5d", "Kh", "2c"]
        for i in range(200):
            result = varied_lines.evaluate(
                scene(f"r:{i}", hole, river, prev="check"), bet(street="river")
            )
            self.assertNotEqual(
                (result.get("mix") or {}).get("window"), "river_strong_check"
            )
        kept = [
            varied_lines.evaluate(
                scene(f"r:{i}", hole, river, prev="raise"), bet(street="river")
            )
            for i in range(200)
        ]
        self.assertTrue(any(r["action"] == "check" for r in kept))

    def test_turn_needs_depth_and_no_straight_board_or_regular(self):
        hand_id, hole, board, _ = TURN_CHECKS[0]
        for changes in (
            dict(eff=5000, eff_low=5000),
            dict(eff=None, eff_low=None),
            dict(kind="reg"),
            dict(hole=["Jh", "9d"], board=["9s", "Tc", "Jd", "Qh"]),
        ):
            with self.subTest(changes=changes):
                values = dict(hole=hole, board=board)
                values.update(changes)
                result = varied_lines.evaluate(
                    scene(hand_id, prev="raise", **values), bet(street="turn")
                )
                self.assertNotEqual(
                    (result.get("mix") or {}).get("window"), "turn_check_raise_trap"
                )


if __name__ == "__main__":
    unittest.main()
