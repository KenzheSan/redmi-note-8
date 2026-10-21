"""Only demonstrably closing calls may use showdown equity for decisions."""
from copy import deepcopy
import unittest
from unittest import mock

import analysis
import history
import pots
import strategy
import vision
from tests.test_pots import snapshot


def money(bets, stacks, call, folded=()):
    r = pots.call_context(bets, bets, stacks, folded, "ME", call,
                         all_in={n for n, s in stacks.items() if s == 0})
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
        self.assertFalse(analysis.closed_call(["Qh", "8h", "2c", "7d", "3s"], m, stacks))

    def test_preflop_free_check_and_unknown_money_are_never_required(self):
        for board, m in (([], {"known": True, "call_cost": 100}),
                         (["Qh", "8h", "2c"], {"known": True, "call_cost": 0}),
                         (["Qh", "8h", "2c"], {"known": False, "call_cost": 100})):
            self.assertFalse(analysis.closed_call(board, m, {"ME": 100, "A": 0}))


class TestAnalysisContext(unittest.TestCase):
    hole = ["As", "Ad"]
    board = ["Ac", "7d", "2s"]

    def hand(self):
        h = history.HandHistory("s:1", self.hole)
        h.observe(snapshot({"ME": 100, "A": 100}, {"ME": 1000, "A": 100}))
        h.observe(snapshot({"ME": 0, "A": 100}, {"ME": 1000, "A": 0}, board=self.board, pot=300))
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
            repeated = analysis.context(h, self.hole, self.board, 100, seat_order=["A", "ME"])
        estimate.assert_not_called()
        self.assertEqual(r, repeated)

    def test_changed_profile_or_state_does_not_reuse_cached_result(self):
        h = self.hand()
        analysis.context(h, self.hole, self.board, 100)
        with mock.patch.object(analysis.equity, "estimate", wraps=analysis.equity.estimate) as estimate:
            analysis.context(h, self.hole, self.board, 100, profiles={"A": "nit"})
        estimate.assert_called_once()

    def test_nine_seat_positions_match_existing_vision_mapping(self):
        order = [n for n, _, _ in vision.SEATS_9]
        h = history.HandHistory("s:1", self.hole)
        h.observe(snapshot(dict.fromkeys(order, 100), table_size=9, dealer=order[0]))
        positions = analysis._positions(h, order)
        self.assertEqual([positions[n] for n in order], ["BTN", "SB", "BB", "EP", "EP", "EP", "MP", "MP", "CO"])

    def test_original_table_size_is_passed_to_range_builder(self):
        h = self.hand()
        h.events[0]["table_size"] = 9
        with mock.patch.object(analysis.opponent_ranges, "build", wraps=analysis.opponent_ranges.build) as build:
            analysis.context(h, self.hole, self.board, 100)
        self.assertEqual(build.call_args.kwargs.get("table_size"), 9)

    def test_corrected_raw_stack_cannot_reuse_closed_call_flag(self):
        h = history.HandHistory("s:1", self.hole)
        h.observe(snapshot({"ME": 100, "A": 100}, {"ME": 100, "A": None}))
        h.observe(snapshot({"ME": 0, "A": 100}, {"ME": 100, "A": None}, board=self.board, pot=300))
        first = analysis.context(h, self.hole, self.board, 100)
        self.assertTrue(first["required"])
        h.observe(snapshot({"ME": 0, "A": 100}, {"ME": 200, "A": None}, board=self.board, pot=300))
        corrected = analysis.context(h, self.hole, self.board, 100)
        self.assertFalse(corrected["required"])

    def test_corrected_opponent_all_in_blocks_full_runout_equity_on_flop_and_turn(self):
        for board in (self.board, self.board + ["8c"]):
            with self.subTest(board=board):
                h = history.HandHistory("s:1", self.hole)
                h.observe(snapshot({"ME": 100, "A": 100}, {"ME": 1000, "A": 100}))
                if len(board) == 4:
                    h.observe(snapshot({"ME": 0, "A": 0}, {"ME": 1000, "A": 100}, board=self.board, pot=200))
                h.observe(snapshot({"ME": 0, "A": 100}, {"ME": 1000, "A": 0}, board=board, pot=300))
                original = analysis.context(h, self.hole, board, 100)
                self.assertTrue(original["known"] and original["required"])
                h.observe(snapshot({"ME": 0, "A": 100}, {"ME": 1000, "A": 2000}, board=board, pot=300))
                money = h.pot_ledger.context(100)
                self.assertFalse(analysis.closed_call(board, money, h.pot_ledger.stacks))
                with mock.patch.object(analysis.equity, "estimate") as estimate:
                    corrected = analysis.context(h, self.hole, board, 100)
                estimate.assert_not_called()
                self.assertFalse(corrected["known"])
                self.assertIn("all_in_stack_conflict", corrected["reasons"])
                action, why, _ = strategy.decide(self.hole, board, 100, 300, 10,
                                                ctx={"pots": money, "equity": corrected})
                self.assertEqual(action, "fold")
                self.assertIn("side_pot_unknown", why)

    def test_conflicting_all_in_allows_only_free_check_with_no_owed_chips(self):
        h = history.HandHistory("s:1", self.hole)
        h.observe(snapshot({"ME": 100, "A": 100}, {"ME": 1000, "A": 0}))
        h.observe(snapshot({"ME": 0, "A": 0}, {"ME": 1000, "A": 2000}, board=self.board, pot=200))
        money = h.pot_ledger.context(0)
        e = analysis.context(h, self.hole, self.board, 0)
        action, why, _ = strategy.decide(self.hole, self.board, 0, 200, 10, ctx={"pots": money, "equity": e})
        self.assertFalse(money["known"])
        self.assertEqual(action, "check")
        self.assertIn("side_pot_unknown", why)

    def test_new_hand_does_not_inherit_conflicting_all_in(self):
        h = self.hand()
        h.observe(snapshot({"ME": 0, "A": 100}, {"ME": 1000, "A": 2000}, board=self.board, pot=300))
        self.assertFalse(h.pot_ledger.context(100)["known"])
        next_hand = self.hand()
        self.assertTrue(next_hand.pot_ledger.context(100)["known"])

    def test_unknown_money_has_reason_and_no_simulation(self):
        h = history.HandHistory("s:1", self.hole)
        h.observe(snapshot({"ME": 0, "A": 100}, {"A": 0}, board=self.board, pot=100))
        with mock.patch.object(analysis.equity, "estimate") as estimate:
            r = analysis.context(h, self.hole, self.board, 100)
        estimate.assert_not_called()
        self.assertFalse(r["known"])
        self.assertIn("late_start", r["reasons"])

    def test_invalid_or_mismatched_cards_never_reuse_estimate(self):
        h = self.hand()
        analysis.context(h, self.hole, self.board, 100)
        for hole, board in ((["?s", "Ad"], self.board),
                            (self.hole, ["Ac", "7d", "3s"]),
                            (["Ks", "Kd"], self.board)):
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
        self.assertIn("A", analysis.context(h, self.hole, self.board, 100)["assumptions"])
