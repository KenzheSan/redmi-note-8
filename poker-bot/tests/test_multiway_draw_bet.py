"""Three-way flop draw as the preflop raiser bets 2/3 pot every other hand (agreed with the user 29.11).

25-29.11 the bot checked all seven such draws (8+ outs, two opponents, our preflop raise, free flop).
The pool folded both opponents 39% to a three-way flop bet of 2/3-3/4 pot (107 bets), our own such
bets 50% (44). The user chose: every other hand, stations included, never against a maniac. The
strategy bets; varied_lines checks half of the hands and every hand with a maniac in. Real hands."""

import unittest

from pokerbot.poker import strategy, varied_lines

# hole, board, pot, ctx — three-way free flops as the preflop raiser (history.jsonl).
DRAWS = {
    # 25.11 23:15: QdTd on 8h-3d-7d, flush draw.
    "QdTd 25.11": (
        ["Qd", "Td"],
        ["8h", "3d", "7d"],
        7545,
        {"bb": 500, "hero_stack_low": 60000},
    ),
    # 27.11 23:01: KsQd on 3d-Jh-Th, open-ended.
    "KsQd 27.11": (
        ["Ks", "Qd"],
        ["3d", "Jh", "Th"],
        7535,
        {"bb": 500, "hero_stack_low": 60000},
    ),
    # 29.11 01:03: QcTc on 9c-Ad-2c, flush draw (made the flush, +60.2 BB).
    "QcTc 29.11": (
        ["Qc", "Tc"],
        ["9c", "Ad", "2c"],
        8035,
        {"bb": 500, "hero_stack_low": 60000},
    ),
}


def decide(hole, board, pot, ctx, opponents=2, aggressor=True):
    return strategy.postflop(hole, board, 0, pot, aggressor, opponents, dict(ctx))


def scene(**changes):
    value = dict(
        hole=["Qd", "Td"],
        board=["8h", "3d", "7d"],
        call=0,
        call_known=True,
        free_action_known=True,
        pot_low=7545,
        eff=None,
        eff_low=None,
        hero_stack_low=60000,
        bb=500,
        opponents=["TL", "TR"],
        opponent_kinds={
            "TL": {"kind": None, "identity_confirmed": True},
            "TR": {"kind": "station", "identity_confirmed": True},
        },
        attempted=False,
        checked_this_street=False,
        blocked=False,
        hand_id="multiway:1",
        aggressor=True,
        prev_street_action="raise",
        history_complete=False,
        participation_known=False,
        possible_all_in=None,
        trap_possible_all_in=False,
        money_conflicts=[],
        trap_money_conflicts=[],
        villain=None,
        villain_postflop=None,
        hero_first=True,
    )
    value.update(changes)
    return value


def baseline():
    action, why, size = decide(*DRAWS["QdTd 25.11"][:3], DRAWS["QdTd 25.11"][3])
    return dict(action=action, amount=size, max_amount=None, reason=why)


class TestMultiwayDrawStrategy(unittest.TestCase):
    def test_real_three_way_draws_bet_two_thirds(self):
        for name, (hole, board, pot, ctx) in DRAWS.items():
            with self.subTest(name):
                action, why, size = decide(hole, board, pot, ctx)
                self.assertEqual((action, size), ("raise", pot * 2 // 3), why)
                self.assertIn(strategy.MULTIWAY_DRAW, why)

    def test_other_spots_keep_the_check(self):
        hole, board, pot, ctx = DRAWS["QdTd 25.11"]
        with self.subTest("four players"):
            self.assertEqual(decide(hole, board, pot, ctx, opponents=3)[0], "check")
        with self.subTest("not the preflop raiser"):
            self.assertEqual(decide(hole, board, pot, ctx, aggressor=False)[0], "check")
        with self.subTest("no draw"):
            self.assertEqual(
                decide(["Qd", "2c"], ["8h", "3s", "7d"], pot, ctx)[0], "check"
            )
        with self.subTest("turn"):
            self.assertNotIn(
                strategy.MULTIWAY_DRAW,
                decide(hole, board + ["Kc"], pot, ctx)[1],
            )
        with self.subTest("already tried"):
            self.assertEqual(
                decide(hole, board, pot, dict(ctx, raised_this_street=True))[0], "check"
            )

    def test_unknown_depth_does_not_shrink_the_bet(self):
        # 27.11 16:24 Td9d: 2/3 of 11150 does not fit the unknown-depth cap at BB 500 -> check.
        action, why, _ = decide(
            ["Td", "9d"],
            ["7d", "4d", "Jh"],
            11150,
            {"bb": 500, "hero_stack_low": 60000},
        )
        self.assertEqual(action, "check")
        self.assertIn("over unknown-depth cap", why)


class TestMultiwayDrawMix(unittest.TestCase):
    def test_every_other_hand_bets_stations_included(self):
        results = [
            varied_lines.evaluate(scene(hand_id=f"m:{i}"), baseline())
            for i in range(400)
        ]
        checks = sum(r["action"] == "check" for r in results) / 400
        self.assertGreater(checks, 0.4)
        self.assertLess(checks, 0.6)
        mixed = next(r for r in results if r["action"] == "check")
        self.assertEqual(mixed["line"], "multiway_draw")
        self.assertEqual(mixed["mix"]["check_frequency"], 0.5)

    def test_a_maniac_in_the_pot_always_checks(self):
        kinds = {
            "TL": {"kind": None, "identity_confirmed": True},
            "TR": {"kind": "maniac", "identity_confirmed": True},
        }
        for i in range(100):
            result = varied_lines.evaluate(
                scene(hand_id=f"m:{i}", opponent_kinds=kinds), baseline()
            )
            self.assertEqual(result["action"], "check")

    def test_other_bets_are_not_touched(self):
        # A normal value bet multiway is no multiway draw bet.
        value = dict(
            action="raise",
            amount=3000,
            max_amount=None,
            reason="strong flop wet vs2 value",
        )
        result = varied_lines.evaluate(scene(hole=["8d", "8c"]), value)
        self.assertNotEqual(result["line"], "multiway_draw")


class TestReviewFixes(unittest.TestCase):
    """Review 2026-11-29 of the three-way draw bet."""

    def test_an_all_in_opponent_keeps_the_check(self):
        # A player who is all-in cannot fold: "both fold" no longer holds.
        hole, board, pot, ctx = DRAWS["QdTd 25.11"]
        self.assertEqual(
            decide(hole, board, pot, dict(ctx, pots={"all_in": True}))[0], "check"
        )

    def test_a_monotone_flop_keeps_the_check(self):
        # One card of the suit on a three-flush flop: the flush is often already made.
        hole, _, pot, ctx = DRAWS["QdTd 25.11"]
        self.assertEqual(decide(["Qc", "2h"], ["Kh", "8h", "4h"], pot, ctx)[0], "check")
        self.assertEqual(decide(["Ah", "Tc"], ["Kh", "8h", "4h"], pot, ctx)[0], "check")

    def test_a_regular_in_the_pot_always_checks(self):
        kinds = {
            "TL": {"kind": None, "identity_confirmed": True},
            "TR": {"kind": "reg", "identity_confirmed": True},
        }
        for i in range(100):
            result = varied_lines.evaluate(
                scene(hand_id=f"m:{i}", opponent_kinds=kinds), baseline()
            )
            self.assertEqual(result["action"], "check")

    def test_the_executor_keeps_at_least_90_percent(self):
        from pokerbot.engine import turn_execution

        why = "draw flop wet vs2 outs9" + strategy.MULTIWAY_DRAW
        self.assertEqual(
            turn_execution.raise_minimum("raise", 5030, 500, why, False), 4527
        )

    def test_no_turn_or_river_chain_after_the_three_way_bet(self):
        # After the three-way flop bet one player folded and one called: heads-up on the turn the
        # second barrel and the combo semi-bluff must not fire off that bet (review 2026-11-29).
        ctx = {
            "bb": 500,
            "eff": 40000,
            "eff_low": 40000,
            "hero_stack_low": 60000,
            "prev_street_action": "raise",
            "flop_bet_delivered": True,
            "flop_multiway_draw": True,
        }
        # 8 outs: the turn barrel.
        action, why, _ = strategy.postflop(
            ["Ks", "Qd"], ["3d", "Jh", "Th", "2c"], 0, 17600, True, 1, dict(ctx)
        )
        self.assertEqual(action, "check", why)
        # 12+ outs: the combo semi-bluff barrel.
        action, why, _ = strategy.postflop(
            ["Qd", "Td"], ["8h", "3d", "7d", "9c"], 0, 17600, True, 1, dict(ctx)
        )
        self.assertEqual(action, "check", why)
        # River after a checked turn bet from the flop alone: no "river bluff after our bet".
        river = dict(ctx, prev_street_action="raise", earlier_bet_delivered=True)
        self.assertEqual(
            strategy.river_bluff(
                ["Ks", "Qd"], ["3d", "Jh", "Th", "2c", "5s"], "weak", 1, False, river
            ),
            None,
        )
        # Without the marker the same turn still barrels (agreed 16.11 rule unchanged).
        self.assertEqual(
            strategy.postflop(
                ["Ks", "Qd"],
                ["3d", "Jh", "Th", "2c"],
                0,
                17600,
                True,
                1,
                dict(ctx, flop_multiway_draw=False),
            )[0],
            "raise",
        )

    def test_the_marker_follows_only_the_submitted_three_way_flop_bet(self):
        from types import SimpleNamespace
        from unittest import mock

        from pokerbot.engine import decision_context, turn_execution
        from pokerbot.engine.state import SessionState
        from pokerbot.engine.turn_policies import TurnDecision

        hole, board, pot, ctx = DRAWS["QdTd 25.11"]
        action = TurnDecision(*decide(hole, board, pot, ctx))
        for result, expected in (
            ("raised via slider=5030", True),
            ("cancelled", False),
        ):
            with self.subTest(result=result):
                session = SessionState(history=SimpleNamespace(hand=None))
                with (
                    mock.patch.object(
                        turn_execution.actions, "do_raise", return_value=result
                    ),
                    mock.patch.object(turn_execution.logger, "safe_log"),
                ):
                    turn_execution.execute(
                        session,
                        SimpleNamespace(dry_run=False),
                        {},
                        hole,
                        board,
                        {"call": 0},
                        action,
                        button=None,
                        final="raise",
                        call=0,
                        bb=500,
                        eff=None,
                        raise_checks_freshness=False,
                        float_applied=False,
                    )
                built, _, _ = decision_context.build(
                    session,
                    SimpleNamespace(),
                    board + ["9c"],
                    {"call": 0, "pot": 17600},
                    history_hand=None,
                    seat_info={},
                    in_hand=["TR"],
                    eff=None,
                    bb=500,
                )
                self.assertEqual(built["flop_multiway_draw"], expected)

    def test_the_session_report_names_the_bet(self):
        from pokerbot.poker import session_report

        text = session_report._decision_reason(
            {
                "type": "decision",
                "street": "flop",
                "action": "raise",
                "why": "draw flop wet vs2 outs9" + strategy.MULTIWAY_DRAW,
            }
        )
        self.assertIn("втроём", text)


if __name__ == "__main__":
    unittest.main()
