"""Heads-up air c-bet on any dry flop against unknown players and stations (agreed 2026-11-27).

The size is the 18.11 one-size-per-board rule (strategy.hu_bet_share): 2/3 pot, 3/4 on a draw board.

Pool responses to our heads-up flop c-bets 13-26.11 (history.jsonl and archives): dry low flops
folded 52% (30 of 58), dry Q+ flops 51% (31 of 61), stations on dry flops 50% (22 of 44); bets of
1/2-2/3 pot folded about half the time, up to 0.4 pot only 32%. Replay 13-26.11: see
docs/strategy.md (rule of 27.11) for the decisions that change.
Decisions below are real flop checks from history.jsonl, our stack from the decision frame.
"""

import unittest

from pokerbot.poker import strategy


def decide(
    hole,
    board,
    pot,
    bb,
    villain,
    eff=None,
    eff_low=None,
    hero_stack_low=None,
    villain_reason=None,
    villain_aggressive_preflop=False,
    pots=None,
):
    # A confirmed opponent: an unclassified one has too few hands, a station is classified.
    if villain_reason is None:
        villain_reason = "classified" if villain else "too_few_known_hands"
    ctx = {
        "eff": eff,
        "eff_low": eff_low,
        "villain": villain,
        "villain_reason": villain_reason,
        "villain_aggressive_preflop": villain_aggressive_preflop,
        **({"pots": pots} if pots is not None else {}),
        "hero_stack_low": hero_stack_low,
        "equity": {"known": False},
    }
    return strategy.decide(
        hole, board, 0, pot, bb, aggressor=True, opponents=1, ctx=ctx
    )


# 26.11 11:12:51 8be80e92e050:141, KhJs on Ts-7c-3c against an unknown player, eff_low 33101.
KJ_LOW = (["Kh", "Js"], ["Ts", "7c", "3c"], 3495, 500)
# 24.11 19:36:44 17f378fbb815:150, KhQd on 3s-2d-9h against an unknown player, eff_low 53701.
KQ_LOW = (["Kh", "Qd"], ["3s", "2d", "9h"], 5515, 500)
# 25.11 12:00:59 677b619a65de:167, KhJs on 2c-4d-4c against a station, depth unknown, our 134000.
KJ_STATION = (["Kh", "Js"], ["2c", "4d", "4c"], 8235, 500)
# 24.11 19:50:30 17f378fbb815:174, KsJh on 5d-7c-5c against a maniac, eff_low 90650.
KJ_MANIAC = (["Ks", "Jh"], ["5d", "7c", "5c"], 3495, 500)


class TestHuCbetDryFlop(unittest.TestCase):
    def test_low_dry_flop_against_unknown_bets_the_board_size(self):
        for case, eff_low in ((KJ_LOW, 33101), (KQ_LOW, 53701)):
            hole, board, pot, bb = case
            with self.subTest(hole=hole):
                action, why, amount = decide(
                    hole, board, pot, bb, None, eff_low=eff_low
                )
                self.assertEqual(action, "raise", why)
                self.assertIn("bluff c-bet", why)
                self.assertEqual(amount, int(pot * strategy.hu_bet_share(board)))

    def test_dry_flop_against_a_station_bets_the_board_size(self):
        hole, board, pot, bb = KJ_STATION
        action, why, amount = decide(
            hole, board, pot, bb, "station", hero_stack_low=134000
        )
        self.assertEqual(action, "raise", why)
        self.assertIn("bluff c-bet", why)
        self.assertEqual(amount, int(pot * strategy.hu_bet_share(board)))

    def test_maniac_regular_and_nit_keep_the_old_rule(self):
        # A maniac raised 3 of 7 c-bets; regulars and nits were not part of the agreement.
        hole, board, pot, bb = KJ_MANIAC
        self.assertEqual(
            decide(hole, board, pot, bb, "maniac", eff_low=90650)[0], "check"
        )
        hole, board, pot, bb = KJ_LOW
        for villain in ("reg", "nit"):
            with self.subTest(villain=villain):
                self.assertEqual(
                    decide(hole, board, pot, bb, villain, eff_low=33101)[0], "check"
                )

    def test_a_pair_with_showdown_value_still_checks(self):
        # Replay 13-26.11: 5 of 56 new c-bets held a pair (13.11 17:09 8s8c on 5c-Jd-Th, 16.11 03:33
        # 9s9d on Qc-As-Ac against a station). A regular checks such a hand back for its showdown
        # value; the bluff fallback keeps pairs checking too.
        self.assertEqual(
            decide(["8s", "8c"], ["5c", "Jd", "Th"], 1682, 200, None, eff_low=30000)[0],
            "check",
        )
        self.assertEqual(
            decide(
                ["9s", "9d"], ["Qc", "As", "Ac"], 3650, 500, "station", eff_low=30000
            )[0],
            "check",
        )

    def test_unread_or_unconfirmed_opponent_keeps_the_check(self):
        # Review 2026-11-27: villain None is also an unread label or an unconfirmed identity, behind
        # which a regular or a maniac may sit; only a confirmed unclassified player is "unknown".
        hole, board, pot, bb = KJ_LOW
        for reason in ("label_unread", "identity_unconfirmed", "ambiguous_opponent"):
            with self.subTest(reason=reason):
                action, _, _ = decide(
                    hole, board, pot, bb, None, eff_low=33101, villain_reason=reason
                )
                self.assertEqual(action, "check")
        action, _, _ = decide(
            hole,
            board,
            pot,
            bb,
            None,
            eff_low=33101,
            villain_reason="unclassified_statistics",
        )
        self.assertEqual(action, "raise")

    def test_a_cut_down_bluff_into_a_station_checks(self):
        # Review 2026-11-27: at a low SPR the bluff limit (half of a read eff) would cut the 2/3 pot
        # bluff into a small bet a station calls; the new air c-bet checks instead.
        hole, board, pot, bb = KJ_STATION
        action, why, _ = decide(hole, board, pot, bb, "station", eff=pot)
        self.assertEqual(action, "check")
        self.assertIn("bluff cut by depth", why)
        self.assertNotIn(strategy.BLUFF_CBET, why)

    def test_a_bet_without_headroom_under_the_limit_checks(self):
        # Review xhigh 2026-11-27: the executor caps the bet at bluff_limit; without the 5% headroom
        # it may send the Pot 50% preset instead of the board size. eff 8400: limit 4200, 2/3 of 6000
        # is 4000 > 95% of 4200.
        hole, board = ["Qd", "Jc"], ["Ks", "7h", "2d"]
        self.assertEqual(strategy.hu_bet_share(board), strategy.DRY_BOARD_BET_SHARE)
        action, why, _ = decide(hole, board, 6000, 500, "station", eff=8400)
        self.assertEqual(action, "check")
        self.assertIn("bluff cut by depth", why)
        self.assertNotIn(strategy.BLUFF_CBET, why)

    def test_a_station_raising_like_a_maniac_keeps_the_check(self):
        # Review xhigh 2026-11-27, agreed: a maniac label needs 15 hands, a station 10; a station whose
        # preflop raise share is above players.MANIAC_PFR gets no air c-bet (about 15% of the spots).
        hole, board, pot, bb = KJ_STATION
        action, _, _ = decide(
            hole,
            board,
            pot,
            bb,
            "station",
            hero_stack_low=134000,
            villain_aggressive_preflop=True,
        )
        self.assertEqual(action, "check")

    def test_aggressive_preflop_share_uses_the_maniac_threshold(self):
        from pokerbot.poker import players

        db = {"label:bot1": {"vpip_hands": 12, "vpip": 9, "pfr_hands": 12, "pfr": 7}}
        self.assertEqual(players.kind(db, "label:bot1"), "station")
        self.assertTrue(players.aggressive_preflop(db, "label:bot1"))
        db["label:bot1"]["pfr"] = 2
        self.assertFalse(players.aggressive_preflop(db, "label:bot1"))
        self.assertFalse(players.aggressive_preflop(db, "label:none"))

    def test_new_air_cbet_carries_the_size_floor_marker(self):
        # Review 2026-11-27 (P2): the executor must not send a smaller preset for the new spots; the
        # marker asks the loop for the 90% floor (old path bluffs keep their plain minimum).
        hole, board, pot, bb = KJ_LOW
        _, why, _ = decide(hole, board, pot, bb, None, eff_low=33101)
        self.assertIn(strategy.AIR_CBET_FLOOR, why)
        _, why, _ = decide(
            ["Kh", "Js"], ["Qs", "7h", "2d"], 3495, 500, "reg", eff_low=33101
        )
        self.assertIn(strategy.BLUFF_CBET, why)
        self.assertNotIn(strategy.AIR_CBET_FLOOR, why)

    def test_a_ledger_all_in_seat_keeps_the_check(self):
        # Review 2026-11-27 (P3): an all-in player whose card backs are lost still shares the pot.
        hole, board, pot, bb = KJ_LOW
        action, _, _ = decide(
            hole, board, pot, bb, None, eff_low=33101, pots={"all_in": ["TR"]}
        )
        self.assertEqual(action, "check")
        action, _, _ = decide(
            hole, board, pot, bb, None, eff_low=33101, pots={"all_in": []}
        )
        self.assertEqual(action, "raise")

    def test_the_loop_asks_the_executor_for_the_floor(self):
        from pokerbot.engine import actions, turn_execution

        why = "weak flop dry vs1" + strategy.BLUFF_CBET + strategy.AIR_CBET_FLOOR
        self.assertEqual(
            turn_execution.raise_minimum("raise", 4000, 500, why, False),
            4000 * actions.VALUE_RAISE_MIN_PERCENT // 100,
        )
        self.assertEqual(
            turn_execution.raise_minimum(
                "raise", 4000, 500, "weak flop dry vs1 bluff c-bet", False
            ),
            500,
        )

    def test_air_cbet_marker_follows_only_the_submitted_flop(self):
        from types import SimpleNamespace
        from unittest import mock

        from pokerbot.engine import decision_context, turn_execution
        from pokerbot.engine.state import SessionState
        from pokerbot.engine.turn_policies import TurnDecision

        # a5fa7d940f03:4, 27.11 at 16:16:55.
        hole, flop = ["Ad", "4d"], ["3d", "7h", "8s"]
        action = TurnDecision(*decide(hole, flop, 6275, 500, None, eff=43650))
        self.assertEqual((action.action, action.amount), ("raise", 4706))
        for result, call, submitted in (
            ("raised via slider=4706", 0, True),
            ("cancelled", 0, False),
            ("raised via slider=4706", 500, False),
        ):
            with self.subTest(result=result, call=call):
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
                        flop,
                        {"call": call},
                        action,
                        button=None,
                        final="raise",
                        call=call,
                        bb=500,
                        eff=43650,
                        raise_checks_freshness=False,
                        float_applied=False,
                    )
                for turn_board, expected in (
                    (flop + ["Qs"], submitted),
                    (["2c", *flop[1:], "Qs"], False),
                ):
                    ctx, _, _ = decision_context.build(
                        session,
                        SimpleNamespace(),
                        turn_board,
                        {"call": 0, "pot": 15550},
                        history_hand=None,
                        seat_info={},
                        in_hand=["BL"],
                        eff=38950,
                        bb=500,
                    )
                    self.assertEqual(ctx["flop_air_cbet"], expected)

    def test_wet_flop_air_still_checks(self):
        # 35% folds to 2/3-3/4 on wet flops (62 bets): air keeps checking there.
        action, _, _ = decide(
            ["Kh", "Js"], ["9h", "8h", "4c"], 3495, 500, None, eff_low=33101
        )
        self.assertEqual(action, "check")

    def test_station_value_hands_keep_their_lines(self):
        # Only air changes: top pair against a station keeps its own value bet (as on main).
        hole, board, pot, bb = (["Kh", "Td"], ["Ts", "7c", "3c"], 3495, 500)
        self.assertEqual(
            decide(hole, board, pot, bb, "station", eff_low=33101),
            ("raise", "pair_top flop dry vs1 station value", 2621),
        )

    def test_unknown_depth_cap_still_checks_a_bluff_that_does_not_fit(self):
        # bounded_bluff is unchanged: without depth and our stack the bluff checks.
        hole, board, pot, bb = KJ_STATION
        action, why, _ = decide(hole, board, pot, bb, "station")
        self.assertEqual(action, "check")
        self.assertIn("stack limit unknown", why)


if __name__ == "__main__":
    unittest.main()
