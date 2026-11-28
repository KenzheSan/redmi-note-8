"""Only demonstrably closing calls may use showdown equity for decisions."""

import unittest
from copy import deepcopy
from unittest import mock

from pokerbot.poker import analysis, history, pots, strategy
from tests.test_pots import snapshot


def money(bets, stacks, call, folded=()):
    r = pots.call_context(
        bets,
        bets,
        stacks,
        folded,
        "ME",
        call,
        all_in={n for n, s in stacks.items() if s == 0},
    )
    r.update(street_bets=bets, all_in=[n for n, s in stacks.items() if s == 0])
    return r


class TestClosingCall(unittest.TestCase):
    def test_all_other_players_all_in_closes_flop_call(self):
        stacks = {"ME": 1000, "A": 0, "B": 0}
        m = money({"ME": 0, "A": 50, "B": 100}, stacks, 100)
        self.assertTrue(analysis.closed_call(["Qh", "8h", "2c"], m, stacks))

    def test_early_street_with_live_stacks_is_diagnostic_only(self):
        stacks = {"ME": 1000, "A": 500}
        m = money({"ME": 0, "A": 100}, stacks, 100)
        self.assertFalse(analysis.closed_call(["Qh", "8h", "2c"], m, stacks))

    def test_zero_stack_without_confirmed_status_cannot_close_the_flop(self):
        stacks = {"ME": 1000, "A": 0}
        m = money({"ME": 0, "A": 100}, stacks, 100)
        m["all_in"] = []
        m["all_in_states"] = {"ME": "active", "A": "pending"}
        self.assertFalse(analysis.closed_call(["Qh", "8h", "2c"], m, stacks))

    def test_river_can_close_independently_of_uncertain_zero(self):
        stacks = {"ME": 1000, "A": 0}
        m = money({"ME": 0, "A": 100}, stacks, 100)
        m["all_in"] = []
        self.assertTrue(analysis.closed_call(["Qh", "8h", "2c", "7d", "3s"], m, stacks))

    def test_hero_last_chips_heads_up_closes_turn(self):
        stacks = {"ME": 50, "A": 500}
        m = money({"ME": 0, "A": 100}, stacks, 50)
        self.assertTrue(analysis.closed_call(["Qh", "8h", "2c", "7d"], m, stacks))

    def test_hero_all_in_does_not_close_other_pending_call(self):
        stacks = {"ME": 50, "A": 500, "B": 500}
        m = money({"ME": 0, "A": 100, "B": 0}, stacks, 50)
        self.assertFalse(analysis.closed_call(["Qh", "8h", "2c"], m, stacks))

    def test_river_closes_when_all_live_opponents_already_matched(self):
        stacks = {"ME": 1000, "A": 500, "B": 500, "C": 0}
        m = money({"ME": 0, "A": 100, "B": 100, "C": 30}, stacks, 100)
        self.assertTrue(analysis.closed_call(["Qh", "8h", "2c", "7d", "3s"], m, stacks))

    def test_river_with_unmatched_live_opponent_does_not_close(self):
        stacks = {"ME": 1000, "A": 500, "B": 500}
        m = money({"ME": 0, "A": 100, "B": 0}, stacks, 100)
        self.assertFalse(
            analysis.closed_call(["Qh", "8h", "2c", "7d", "3s"], m, stacks)
        )

    def test_preflop_free_check_and_unknown_money_are_never_required(self):
        for board, m in (
            ([], {"known": True, "call_cost": 100}),
            (["Qh", "8h", "2c"], {"known": True, "call_cost": 0}),
            (["Qh", "8h", "2c"], {"known": False, "call_cost": 100}),
        ):
            self.assertFalse(analysis.closed_call(board, m, {"ME": 100, "A": 0}))


class TestAnalysisContext(unittest.TestCase):
    hole = ["As", "Ad"]
    board = ["Ac", "7d", "2s"]

    def hand(self):
        h = history.HandHistory("s:1", self.hole)
        h.observe(snapshot({"ME": 100, "A": 100}, {"ME": 1000, "A": 100}))
        h.observe(
            snapshot(
                {"ME": 0, "A": 100}, {"ME": 1000, "A": 0}, board=self.board, pot=300
            )
        )
        return h

    def test_context_uses_raw_ledger_and_survives_journal_events(self):
        h = self.hand()
        r = analysis.context(h, self.hole, self.board, 100, seat_order=["A", "ME"])
        self.assertTrue(r["required"])
        self.assertTrue(r["known"], r.get("reasons"))
        self.assertEqual(r["call_cost"], 100)
        self.assertEqual(r["eligible_pot_after_call"], 400)
        self.assertIn("A", r["assumptions"])
        with mock.patch.object(analysis.equity, "estimate") as estimate:
            h.record("decision", "now", action="fold")
            repeated = analysis.context(
                h, self.hole, self.board, 100, seat_order=["A", "ME"]
            )
        estimate.assert_not_called()
        self.assertEqual(r, repeated)

    def test_diagnostics_do_not_change_baseline_seed_or_ranges(self):
        from copy import deepcopy

        original = self.hand()
        diagnostic = deepcopy(original)
        diagnostic.record("range_prediction", "now", diagnostic_only=True)
        diagnostic.record("gap", "now", reason="decision_stale_after_ranges")
        diagnostic.record("range_request", "now", through_seq=1)
        diagnostic.record("range_request_skipped", "now", reason="invalid input")
        event = {
            "seat": "A",
            "action": "bet",
            "to": 100,
            "amount": 100,
            "certainty": "inferred",
        }
        original.record("action", "now", **event)
        diagnostic.record("action", "now", **event, sizing={"known": False})
        with mock.patch.object(
            analysis.equity, "estimate", return_value={"known": False}
        ) as estimate:
            before = analysis.context(original, self.hole, self.board, 100)
            before_seed = estimate.call_args.kwargs["seed"]
            after = analysis.context(diagnostic, self.hole, self.board, 100)
            after_seed = estimate.call_args.kwargs["seed"]
        self.assertEqual(before_seed, after_seed)
        self.assertEqual(before["assumptions"], after["assumptions"])

    def test_actual_range_context_keeps_the_exact_model_passed_to_equity(self):
        h = self.hand()
        with mock.patch.object(
            analysis.equity, "estimate", return_value={"known": False}
        ) as estimate:
            result = analysis.context(
                h,
                self.hole,
                self.board,
                100,
                profiles={"A": "nit"},
                seat_order=["A", "ME"],
            )
        snapshot = h.decision_ranges
        self.assertEqual(snapshot["model"]["ranges"], estimate.call_args.args[2])
        self.assertEqual(snapshot["model"]["assumptions"], result["assumptions"])
        self.assertEqual(snapshot["opponents"], ["A"])
        self.assertEqual(snapshot["profiles"], {"A": "nit"})
        self.assertEqual(snapshot["hole"], self.hole)
        self.assertEqual(snapshot["board"], self.board)
        self.assertFalse(snapshot["analysis_known"])
        self.assertTrue(snapshot["analysis_required"])

    def test_new_service_rows_and_metadata_do_not_change_seed_or_model(self):
        original = self.hand()
        diagnostic = deepcopy(original)
        diagnostic.record("new_diagnostic_note", "later", arbitrary={"a": 1})
        action = dict(seat="A", action="bet", to=100, amount=100, certainty="inferred")
        original.record("action", "now", **action)
        diagnostic.record("action", "later", **action, future_metadata={"a": 2})
        for event in diagnostic.events:
            event.update(frame=900, time="later", dry_run=True, session_id="different")
        calls = []
        with mock.patch.object(
            analysis.equity, "estimate", return_value={"known": False}
        ) as estimate:
            for hand in (original, diagnostic):
                result = analysis.context(hand, self.hole, self.board, 100)
                calls.append(
                    (estimate.call_args.args[2], estimate.call_args.kwargs["seed"])
                )
        self.assertEqual(calls[0], calls[1])
        self.assertEqual(result["seed_version"], "semantic-state-v1")

    def test_service_events_and_metadata_do_not_invalidate_equity_cache(self):
        hand = self.hand()
        with mock.patch.object(
            analysis.equity, "estimate", return_value={"known": False}
        ) as estimate:
            first = analysis.context(hand, self.hole, self.board, 100)
            hand.record("future_service_note", "later")
            for event in hand.events:
                event["debug_tag"] = "added later"
            second = analysis.context(hand, self.hole, self.board, 100)
        self.assertEqual(estimate.call_count, 1)
        self.assertEqual(first, second)

    def test_game_changes_still_change_seed(self):
        actions = [
            dict(
                type="action",
                street="preflop",
                seat="A",
                action="raise",
                to=100,
                amount=100,
                certainty="inferred",
            ),
            dict(
                type="action",
                street="preflop",
                seat="B",
                action="raise",
                to=200,
                amount=200,
                certainty="observed",
            ),
        ]
        changes = (
            actions,
            [dict(actions[0], amount=101), actions[1]],
            list(reversed(actions)),
            actions + [dict(type="gap", street="preflop", reason="capture_error")],
            actions + [dict(type="street", street="flop", board=self.board)],
            [dict(actions[0], certainty="unknown"), actions[1]],
        )
        seeds = []
        with mock.patch.object(
            analysis.equity, "estimate", return_value={"known": False}
        ) as estimate:
            for events in changes:
                hand = self.hand()
                for event in events:
                    hand.record(
                        event["type"],
                        "now",
                        **{k: v for k, v in event.items() if k != "type"},
                    )
                analysis.context(hand, self.hole, self.board, 100)
                seeds.append(estimate.call_args.kwargs["seed"])
        self.assertEqual(len(seeds), len(set(seeds)))

    def test_cached_result_restores_its_own_range_context(self):
        h = self.hand()
        analysis.context(h, self.hole, self.board, 100)
        original = h.decision_ranges
        analysis.context(h, self.hole, [], 100)
        self.assertIsNone(h.decision_ranges)
        with mock.patch.object(analysis.opponent_ranges, "build") as build:
            analysis.context(h, self.hole, self.board, 100)
        build.assert_not_called()
        self.assertEqual(h.decision_ranges, original)

    def test_unknown_or_mismatched_context_cannot_reuse_previous_model(self):
        for damaged in ("money", "cards"):
            h = self.hand()
            analysis.context(h, self.hole, self.board, 100)
            self.assertIsNotNone(h.decision_ranges)
            if damaged == "money":
                h.pot_ledger.invalidate("unknown")
                analysis.context(h, self.hole, self.board, 100)
            else:
                analysis.context(h, ["Kh", "Kd"], self.board, 100)
            with self.subTest(damaged=damaged):
                self.assertIsNone(h.decision_ranges)

    def test_changed_profile_or_state_does_not_reuse_cached_result(self):
        h = self.hand()
        analysis.context(h, self.hole, self.board, 100)
        with mock.patch.object(
            analysis.equity, "estimate", wraps=analysis.equity.estimate
        ) as estimate:
            analysis.context(h, self.hole, self.board, 100, profiles={"A": "nit"})
        estimate.assert_called_once()

    def test_nine_seat_positions_match_existing_vision_mapping(self):
        # The poker history keeps 9-max positions; the 5-max-only vision no longer has the seats.
        order = ["TL", "T2", "T3", "TR", "BR", "B4", "ME", "B2", "BL"]
        h = history.HandHistory("s:1", self.hole)
        h.observe(snapshot(dict.fromkeys(order, 100), table_size=9, dealer=order[0]))
        positions = analysis._positions(h, order)
        self.assertEqual(
            [positions[n] for n in order],
            ["BTN", "SB", "BB", "EP", "EP", "EP", "MP", "MP", "CO"],
        )

    def test_original_table_size_is_passed_to_range_builder(self):
        h = self.hand()
        h.events[0]["table_size"] = 9
        with mock.patch.object(
            analysis.opponent_ranges, "build", wraps=analysis.opponent_ranges.build
        ) as build:
            analysis.context(h, self.hole, self.board, 100)
        self.assertEqual(build.call_args.kwargs.get("table_size"), 9)

    def test_corrected_raw_stack_cannot_reuse_closed_call_flag(self):
        h = history.HandHistory("s:1", self.hole)
        h.observe(snapshot({"ME": 100, "A": 100}, {"ME": 100, "A": None}))
        h.observe(
            snapshot(
                {"ME": 0, "A": 100}, {"ME": 100, "A": None}, board=self.board, pot=300
            )
        )
        first = analysis.context(h, self.hole, self.board, 100)
        self.assertTrue(first["required"])
        h.observe(
            snapshot(
                {"ME": 0, "A": 100}, {"ME": 200, "A": None}, board=self.board, pot=300
            )
        )
        corrected = analysis.context(h, self.hole, self.board, 100)
        self.assertFalse(corrected["required"])

    def test_corrected_opponent_all_in_blocks_full_runout_equity_on_flop_and_turn(self):
        for board in (self.board, self.board + ["8c"]):
            with self.subTest(board=board):
                h = history.HandHistory("s:1", self.hole)
                h.observe(snapshot({"ME": 100, "A": 100}, {"ME": 1000, "A": 100}))
                if len(board) == 4:
                    h.observe(
                        snapshot(
                            {"ME": 0, "A": 0},
                            {"ME": 1000, "A": 100},
                            board=self.board,
                            pot=200,
                        )
                    )
                h.observe(
                    snapshot(
                        {"ME": 0, "A": 100}, {"ME": 1000, "A": 0}, board=board, pot=300
                    )
                )
                original = analysis.context(h, self.hole, board, 100)
                self.assertTrue(original["known"] and original["required"])
                h.observe(
                    snapshot(
                        {"ME": 0, "A": 100},
                        {"ME": 1000, "A": 2000},
                        board=board,
                        pot=300,
                    )
                )
                money = h.pot_ledger.context(100)
                self.assertFalse(
                    analysis.closed_call(board, money, h.pot_ledger.stacks)
                )
                self.assertTrue(money["known"])
                self.assertNotIn("A", money["all_in"])
                self.assertEqual(money["all_in_states"]["A"], "active")
                corrected = analysis.context(h, self.hole, board, 100)
                self.assertTrue(corrected["known"])
                self.assertFalse(corrected["required"])
                action, why, _ = strategy.decide(
                    self.hole,
                    board,
                    100,
                    300,
                    10,
                    ctx={"pots": money, "equity": corrected},
                )
                expected = strategy.decide(
                    self.hole, board, 100, 300, 10, ctx={"pots": money}
                )
                self.assertEqual((action, why), expected[:2])
                self.assertNotEqual(action, "fold")

    def test_uncertain_all_in_keeps_the_ordinary_free_action(self):
        h = history.HandHistory("s:1", self.hole)
        h.observe(snapshot({"ME": 100, "A": 100}, {"ME": 1000, "A": 0}))
        h.observe(
            snapshot(
                {"ME": 0, "A": 0}, {"ME": 1000, "A": 2000}, board=self.board, pot=200
            )
        )
        money = h.pot_ledger.context(0)
        e = analysis.context(h, self.hole, self.board, 0)
        action, why, _ = strategy.decide(
            self.hole, self.board, 0, 200, 10, ctx={"pots": money, "equity": e}
        )
        self.assertTrue(money["known"])
        self.assertFalse(e["required"])
        expected = strategy.decide(
            self.hole, self.board, 0, 200, 10, ctx={"pots": money}
        )
        self.assertEqual((action, why), expected[:2])

    def test_repeated_zero_after_counterobservation_cannot_reclose_the_flop(self):
        for correction_pot in (300, 999):
            with self.subTest(correction_pot=correction_pot):
                h = self.hand()
                self.assertTrue(
                    analysis.context(h, self.hole, self.board, 100)["required"]
                )
                h.observe(
                    snapshot(
                        {"ME": 0, "A": 100},
                        {"ME": 1000, "A": 100},
                        board=self.board,
                        pot=correction_pot,
                    )
                )
                h.observe(
                    snapshot(
                        {"ME": 0, "A": 100},
                        {"ME": 1000, "A": 0},
                        board=self.board,
                        pot=300,
                    )
                )
                money = h.pot_ledger.context(100)
                self.assertTrue(money["known"])
                self.assertNotIn("A", money["all_in"])
                self.assertEqual(money["all_in_states"]["A"], "pending")
                self.assertFalse(
                    analysis.closed_call(self.board, money, h.pot_ledger.stacks)
                )
                self.assertFalse(
                    analysis.context(h, self.hole, self.board, 100)["required"]
                )

    def test_new_hand_has_fresh_confirmation_evidence(self):
        h = self.hand()
        h.observe(
            snapshot(
                {"ME": 0, "A": 100}, {"ME": 1000, "A": 2000}, board=self.board, pot=300
            )
        )
        self.assertTrue(h.pot_ledger.context(100)["known"])
        self.assertNotIn("A", h.pot_ledger.context(100)["all_in"])
        next_hand = self.hand()
        self.assertTrue(next_hand.pot_ledger.context(100)["known"])
        self.assertIn("A", next_hand.pot_ledger.context(100)["all_in"])

    def test_unknown_money_has_showdown_equity_but_no_chip_ev(self):
        h = history.HandHistory("s:1", self.hole)
        h.observe(snapshot({"ME": 0, "A": 100}, {"A": 0}, board=self.board, pot=100))
        with mock.patch.object(
            analysis.equity, "estimate", wraps=analysis.equity.estimate
        ) as estimate:
            r = analysis.context(h, self.hole, self.board, 100)
        self.assertEqual(estimate.call_count, 1)
        self.assertTrue(r["known"], r["reasons"])
        self.assertEqual(r["scope"], "showdown")
        self.assertFalse(r["required"])
        self.assertIsNone(r["call_ev"])
        self.assertIn("late_start", r["money_reasons"])

    def test_invalid_or_mismatched_cards_never_reuse_estimate(self):
        h = self.hand()
        analysis.context(h, self.hole, self.board, 100)
        for hole, board in (
            (["?s", "Ad"], self.board),
            (self.hole, ["Ac", "7d", "3s"]),
            (["Ks", "Kd"], self.board),
        ):
            with self.subTest(hole=hole, board=board):
                r = analysis.context(h, hole, board, 100)
                self.assertFalse(r["known"])

    def test_preflop_does_not_run_equity(self):
        with mock.patch.object(analysis.equity, "estimate") as estimate:
            self.assertIsNone(analysis.context(self.hand(), self.hole, [], 100))
        estimate.assert_not_called()

    def test_cache_is_not_mutable_by_journal_consumer(self):
        h = self.hand()
        r = analysis.context(h, self.hole, self.board, 100)
        r["assumptions"].clear()
        self.assertIn("A", h.decision_ranges["model"]["assumptions"])
        self.assertIn(
            "A", analysis.context(h, self.hole, self.board, 100)["assumptions"]
        )
        self.assertIn("A", h.decision_ranges["model"]["assumptions"])


class TestRangeAdvice(unittest.TestCase):
    """Shadow advice: what the range model would do against a bet; it never changes the decision."""

    def result(self, equity=0.439, stderr=0.0, actions=(("river", "bet"),), skipped=()):
        return {
            "known": True,
            "hole": ["Ah", "Jc"],
            "board": ["4s", "Ks", "7s", "7h", "Qd"],
            "equity": equity,
            "stderr_equity": stderr,
            "assumptions": {
                "TR": {
                    "actions": [{"street": s, "action": a} for s, a in actions],
                    "skipped": list(skipped),
                }
            },
        }

    def advice(self, result, call=22500, pot=67450):
        return analysis.range_advice(result, ["Ah", "Jc"], result["board"], call, pot)

    def test_call_when_equity_beats_the_price(self):
        # 10:27 AhJc: 22500 into 67450 is a 25% price.
        self.assertEqual(
            self.advice(self.result()),
            {"action": "call", "equity": 0.439, "price": 0.2501},
        )
        self.assertEqual(self.advice(self.result(equity=0.2))["action"], "fold")

    def test_standard_error_counts_against_a_call(self):
        self.assertEqual(
            self.advice(self.result(equity=0.27, stderr=0.02))["action"], "fold"
        )

    def test_no_advice_without_the_bet_in_the_model(self):
        # 10:27 the real model had no villain action at all: random hands, no advice.
        self.assertIsNone(self.advice(self.result(actions=())))
        self.assertIsNone(self.advice(self.result(actions=(("turn", "bet"),))))
        self.assertIsNone(self.advice(self.result(skipped=("river:board_unknown",))))

    def test_no_advice_without_a_price_or_a_known_estimate(self):
        self.assertIsNone(self.advice(self.result(), call=0))
        self.assertIsNone(self.advice(self.result(), pot=None))
        self.assertIsNone(self.advice(dict(self.result(), known=False)))
        self.assertIsNone(self.advice(dict(self.result(), hole=["As", "Kd"])))
