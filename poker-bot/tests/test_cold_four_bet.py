"""Real 4-bet hands and narrow commitment boundaries (2026-11-11)."""

import unittest
from copy import deepcopy

from pokerbot.poker import strategy
from tests import test_cbet_runtime as runtime_tests


def snapshot(frame, bets, board=None, actor="ME"):
    return dict(
        type="snapshot",
        street="flop" if board else "preflop",
        frame=frame,
        board=board or [],
        dealer="TR",
        actor=actor,
        seat_order=["TL", "TR", "BR", "ME", "BL"],
        seats={
            n: dict(bet=v, bet_step=1, cards=True, label=n) for n, v in bets.items()
        },
    )


def wager(frame, seat, to):
    return dict(
        type="action",
        street="preflop",
        frame=frame,
        seat=seat,
        action="raise",
        to=to,
        certainty="inferred",
    )


def cold_history(flop=False):
    # 24ac4f7d590f:18: blind posting and a transient CO read do not hide a raise.
    bets = dict(TL=0, TR=0, BR=2500, ME=5000, BL=0)
    events = [snapshot(2, bets), wager(3, "BL", 17500)]
    bets = dict(bets, BL=17500)
    events += [
        snapshot(3, bets),
        dict(
            type="gap",
            street="preflop",
            frame=4,
            reason="unknown_action",
            seat="TL",
            to=6560,
        ),
    ]
    events += [
        snapshot(4, dict(bets, TL=6560)),
        snapshot(5, dict(bets, TL=17500)),
        wager(6, "TR", 56200),
        snapshot(6, dict(bets, TL=17500, TR=56200)),
    ]
    if flop:
        events += [
            dict(type="input_sent", street="preflop", action="raise"),
            wager(7, "ME", 226000),
            snapshot(7, dict(bets, TL=17500, TR=56200, ME=226000)),
            snapshot(9, {n: 0 for n in bets}),
            snapshot(10, {n: 0 for n in bets}, ["7c", "Qc", "8d"]),
        ]
    for event in events:
        record = event.get("seats", {}).get("ME", {})
        if record.get("bet") == 5000:
            record.update(bet_step=10, bet_exact=False)
    return events


class TestColdFourBet(unittest.TestCase):
    def preflop(self, events=None, eff=None, eff_low=657987, **ctx):
        return strategy.decide(
            ["Ad", "Kh"],
            [],
            51205,
            98650,
            5000,
            "BB",
            5,
            opponents=3,
            ctx=dict(
                history_events=cold_history() if events is None else events,
                eff=eff,
                eff_low=eff_low,
                **ctx,
            ),
        )

    def flop(
        self, hole=None, board=None, call=0, pot=489500, eff=432500, events=None, **ctx
    ):
        return strategy.decide(
            hole or ["Ad", "Kh"],
            board or ["7c", "Qc", "8d"],
            call,
            pot,
            5000,
            "BB",
            5,
            True,
            ctx.pop("opponents", 1),
            dict(
                eff=eff,
                history_events=cold_history(True) if events is None else events,
                **ctx,
            ),
        )

    def test_real_cold_four_bet_is_140500_not_a_shove(self):
        self.assertEqual(self.preflop(), ("raise", "AKo BB 4bet", 140500))

    def test_real_flop_free_ak_shoves(self):
        self.assertEqual(self.flop()[::2], ("allin", 432500))

    def test_real_aggressor_ak_uses_same_three_x_then_commits(self):
        # 63c6c0a437f7:20, seq28: displayed Call=67500, increment=52550.
        result = strategy.decide(
            ["Ad", "Kh"],
            [],
            52550,
            104500,
            5000,
            "MP",
            5,
            True,
            2,
            dict(eff_low=320450, shown_call=67500),
        )
        self.assertEqual(result, ("allin", "AKo MP 4bet commit", 320450))

    def test_real_kk_unknown_depth_keeps_four_bet(self):
        # 5c1c9ce2c569:8, seq28: own open=15000, SB 3-bet=25000.
        result = strategy.decide(
            ["Kh", "Kc"],
            [],
            10050,
            64950,
            5000,
            "MP",
            5,
            True,
            2,
            dict(shown_call=25000),
        )
        self.assertEqual(result, ("raise", "KK MP 4bet", 90000))

    def test_commit_threshold_inclusive_and_read_depth_takes_priority(self):
        self.assertEqual(self.preflop(eff_low=421500)[::2], ("allin", 421500))
        self.assertEqual(self.preflop(eff_low=421501)[::2], ("raise", 140500))
        self.assertEqual(self.preflop(eff=657987, eff_low=300000)[0], "raise")
        self.assertEqual(self.preflop(eff_low=None)[::2], ("raise", 140500))

    def test_in_position_cold_four_bet_uses_two_point_two(self):
        events = cold_history()
        for event in events:
            if event.get("type") == "snapshot":
                event["seats"]["ME"].update(bet=0, bet_step=1, bet_exact=True)
        result = strategy.decide(
            ["Ad", "Kh"],
            [],
            56200,
            98650,
            5000,
            "CO",
            5,
            ctx=dict(eff_low=657987, history_events=events),
        )
        self.assertEqual(result, ("raise", "AKo CO 4bet", 123640))

    def test_short_stack_and_big_raise_keep_previous_rules(self):
        self.assertEqual(self.preflop(eff=60000)[1], "AKo BB short12bb reshove")
        self.assertEqual(
            strategy.decide(
                ["Ad", "Kh"],
                [],
                80000,
                120000,
                5000,
                "BB",
                5,
                ctx=dict(eff_low=100000, history_events=cold_history()),
            ),
            ("call", "AKo BB vs big raise", 0),
        )

    def test_ordinary_three_bet_does_not_use_third_stack_commit(self):
        self.assertEqual(
            self.preflop(events=[], eff_low=300000), ("raise", "AKo BB 3bet", 224820)
        )

    def test_nonpremium_cold_reraise_keeps_its_previous_decision(self):
        result = strategy.decide(
            ["Jh", "Jd"],
            [],
            51205,
            98650,
            5000,
            "BB",
            5,
            ctx=dict(eff_low=657987, history_events=cold_history()),
        )
        self.assertEqual(result[0], "fold")

    def test_missing_or_ambiguous_history_keeps_old_sizing(self):
        for events in (
            [],
            cold_history()[1:],
            cold_history()
            + [dict(type="gap", street="preflop", reason="capture_lost")],
        ):
            self.assertEqual(self.preflop(events), ("raise", "AKo BB 3bet", 224820))

    def test_unknown_depth_or_spr_one_keeps_flop_check(self):
        for eff in (None, 489500, 500000):
            self.assertEqual(self.flop(eff=eff)[0], "check")

    def test_ak_facing_real_shove_keeps_fold(self):
        self.assertEqual(self.flop(call=433000, pot=923500, eff=None)[0], "fold")

    def test_top_pair_and_strong_call_instead_of_reraise(self):
        for hole in (["As", "Qh"], ["Kh", "Kd"], ["Qs", "Qh"]):
            self.assertEqual(self.flop(hole=hole, call=400000, pot=889500)[0], "call")

    def test_paired_board_ak_shoves_without_counting_board_pair_as_hero_pair(self):
        self.assertEqual(self.flop(board=["7c", "Qc", "7d"])[0], "allin")

    def test_no_repeat_after_check_or_raise_attempt(self):
        for ctx in (dict(raised_this_street=True), dict(checked_this_street=True)):
            self.assertEqual(self.flop(**ctx)[0], "check")

    def test_history_check_prevents_repeat_even_without_runtime_flag(self):
        events = cold_history(True) + [
            dict(type="input_sent", street="flop", action="check")
        ]
        self.assertEqual(self.flop(events=events)[0], "check")

    def test_trip_board_does_not_count_as_unpaired_ak_window(self):
        self.assertNotIn("4bet flop commit AK", self.flop(board=["7c", "7s", "7d"])[1])

    def test_unknown_cards_bank_or_price_never_add_paid_action(self):
        for kwargs in (dict(hole=["?", "Kh"]), dict(pot=None), dict(call=None)):
            self.assertNotIn(self.flop(**kwargs)[0], ("raise", "allin", "call"))

    def test_free_top_pair_on_flush_board_still_commits(self):
        self.assertEqual(
            self.flop(hole=["As", "Qh"], board=["7c", "Qc", "8c"])[0], "allin"
        )

    def test_negative_ev_does_not_replace_value_commit_call(self):
        self.assertEqual(
            self.flop(
                hole=["Qs", "Qh"],
                call=400000,
                pot=889500,
                equity=dict(
                    required=True,
                    known=True,
                    call_ev=-100000,
                    stderr_return=1,
                    call_cost=400000,
                ),
            )[0],
            "call",
        )

    def test_another_preflop_raiser_cancels_flop_window(self):
        events = cold_history(True)
        events[-2:-2] = [
            wager(8, "TR", 500000),
            snapshot(8, dict(TL=17500, TR=500000, BR=2500, ME=226000, BL=17500)),
        ]
        self.assertEqual(self.flop(events=events)[0], "check")

    def test_multipot_and_unproved_four_bet_do_not_shove(self):
        self.assertEqual(self.flop(opponents=2)[0], "check")
        self.assertEqual(self.flop(events=[])[0], "check")

    def test_middle_pair_after_attempt_keeps_existing_decision(self):
        args = (["Jh", "Jd"], ["7c", "Qc", "8d"], 0, 489500, 5000, "BB", 5, True, 1)
        ctx = dict(eff=432500, raised_this_street=True)
        self.assertEqual(
            strategy.decide(*args, ctx=dict(ctx, history_events=cold_history(True))),
            strategy.decide(*args, ctx=ctx),
        )

    def test_identity_change_invalidates_evidence(self):
        events = deepcopy(cold_history())
        events.insert(
            -2, dict(type="gap", street="preflop", reason="player_changed", seat="TR")
        )
        self.assertEqual(self.preflop(events)[1], "AKo BB 3bet")

    def test_old_accepted_frame_never_grants_new_cold_rule(self):
        self.assertEqual(self.preflop(four_bet_current=False)[1], "AKo BB 3bet")
        self.assertEqual(self.flop(four_bet_current=False)[0], "check")

    def test_explicit_money_conflicts_never_grant_flop_commit(self):
        for reason in (
            "amount_conflict",
            "pot_mismatch",
            "bet_regressed",
            "call_mismatch",
            "all_in_closure_invalidated",
            "money_frame_deferred",
        ):
            with self.subTest(reason=reason):
                pots = dict(required=True, known=False, reasons=[reason])
                self.assertEqual(self.flop(pots=pots)[0], "check")
                self.assertNotIn(
                    "4bet flop commit",
                    self.flop(hole=["As", "Qh"], call=400000, pot=889500, pots=pots)[1],
                )

    def test_same_player_price_correction_does_not_prove_second_raise(self):
        events = cold_history()
        events[-2]["seat"] = "BL"
        events[-1]["seats"]["BL"]["bet"] = 56200
        events[-1]["seats"]["TR"]["bet"] = 0
        self.assertEqual(self.preflop(events)[1], "AKo BB 3bet")

    def test_current_price_must_match_proven_three_bet(self):
        result = strategy.decide(
            ["Ad", "Kh"],
            [],
            70000,
            98650,
            5000,
            "BB",
            5,
            ctx=dict(eff_low=400000, history_events=cold_history()),
        )
        self.assertEqual(result, ("raise", "AKo BB 3bet", 300000))

    def test_amount_conflict_prevents_new_preflop_commit(self):
        ctx = dict(pots=dict(required=False, known=False, reasons=["amount_conflict"]))
        self.assertEqual(self.preflop(eff_low=400000, **ctx)[1], "AKo BB 3bet")
        result = strategy.decide(
            ["Ad", "Kh"],
            [],
            52550,
            104500,
            5000,
            "MP",
            5,
            True,
            2,
            dict(eff_low=320450, shown_call=67500, **ctx),
        )
        self.assertEqual(result, ("raise", "AKo MP 4bet", 217500))

    def test_snapshot_amount_conflict_invalidates_raise_evidence(self):
        events = cold_history()
        events[-1]["amount_recovery"] = dict(conflicts=["TR:stack:display_mismatch"])
        self.assertEqual(self.preflop(events, eff_low=400000)[1], "AKo BB 3bet")

    def test_collected_preflop_cannot_grant_a_new_cold_raise(self):
        events = cold_history() + [snapshot(9, dict(TL=0, TR=0, BR=0, ME=0, BL=0))]
        result = strategy.decide(
            ["Ad", "Kh"],
            [],
            56200,
            98650,
            5000,
            "BB",
            5,
            ctx=dict(eff_low=400000, history_events=events),
        )
        self.assertEqual(result[1], "AKo BB 3bet")

    def test_incomplete_blind_ledger_does_not_undo_price_proof(self):
        self.assertEqual(
            self.preflop(
                pots=dict(
                    required=False,
                    known=False,
                    reasons=["call_mismatch", "contributions_unknown"],
                )
            )[::2],
            ("raise", 140500),
        )


class TestColdFourBetRuntime(unittest.TestCase):
    def test_unaccepted_current_frame_cannot_grant_the_flop_shove(self):
        _, bet, tap, _ = runtime_tests.TestCbetRuntime().run_turn(
            ["Ad", "Kh"],
            board_cards=["7c", "Qc", "8d"],
            effective_stack=432500,
            pot=489500,
            bb=5000,
            opponents=["TR"],
            button="TR",
            varied_lines=True,
            hand_events=cold_history(True),
            stale=True,
        )
        bet.assert_not_called()
        self.assertEqual(tap.call_args.kwargs["action"], "check")

    def test_real_flop_allin_survives_all_free_action_policies(self):
        rows, bet, tap, _ = runtime_tests.TestCbetRuntime().run_turn(
            ["Ad", "Kh"],
            board_cards=["7c", "Qc", "8d"],
            effective_stack=432500,
            pot=489500,
            bb=5000,
            opponents=["TR"],
            button="TR",
            varied_lines=True,
            hand_events=cold_history(True),
        )
        self.assertEqual(bet.call_args.args[1], 432500)
        self.assertTrue(bet.call_args.kwargs["allin"])
        tap.assert_not_called()
        self.assertEqual(
            next(r for r in rows if r["type"] == "decision")["action"], "allin"
        )

    def test_already_checked_does_not_open_panel_again(self):
        _, bet, tap, _ = runtime_tests.TestCbetRuntime().run_turn(
            ["Ad", "Kh"],
            board_cards=["7c", "Qc", "8d"],
            effective_stack=432500,
            pot=489500,
            bb=5000,
            opponents=["TR"],
            button="TR",
            varied_lines=True,
            hand_events=cold_history(True),
            current_action="check",
        )
        bet.assert_not_called()
        self.assertEqual(tap.call_args.kwargs["action"], "check")
