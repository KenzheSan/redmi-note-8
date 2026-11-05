"""Card equity must not depend on exact chip accounting; unknown money cannot become chip EV."""

import gzip
import json
import unittest
from pathlib import Path
from unittest import mock

from pokerbot.poker import analysis, history, range_replay, strategy
from tests import test_analysis
from tests.test_pots import snapshot


def recorded_tt():
    with gzip.open(
        Path(__file__).parent / "fixtures" / "tt-equity-prefix.json.gz", "rt"
    ) as source:
        fixture = json.load(source)
    hand = history.HandHistory(fixture["hand_id"], fixture["hole"])
    for frame in fixture["snapshots"]:
        hand.observe(frame)
    return hand


class TestShowdownEquity(unittest.TestCase):
    def test_recorded_tt_computes_real_equity_despite_rounded_pot(self):
        hand = recorded_tt()
        before = hand.pot_ledger.context(0)
        self.assertFalse(before["known"])
        result = analysis.context(
            hand,
            ["Ts", "Td"],
            ["Qc", "Kh", "6c"],
            0,
            seat_order=["TL", "TR", "BR", "ME", "BL"],
        )
        self.assertTrue(result["known"], result["reasons"])
        self.assertEqual(result["scope"], "showdown")
        self.assertFalse(result["money_known"])
        self.assertFalse(result["required"])
        self.assertGreaterEqual(result["samples"], 512)
        self.assertGreaterEqual(result["equity"], 0)
        self.assertLessEqual(result["equity"], 1)
        self.assertEqual(hand.decision_ranges["opponents"], ["TR"])
        self.assertIn("initial_pot_rounded", result["money_reasons"])
        for field in (
            "call_cost",
            "call_ev",
            "expected_return",
            "eligible_pot_after_call",
            "pot_odds",
            "stderr_return",
        ):
            self.assertIsNone(result[field], field)
        self.assertEqual(result["per_pot"], [])
        self.assertGreaterEqual(result["stderr_equity"], 0)
        self.assertEqual(hand.pot_ledger.context(0), before)

    def test_showdown_equity_cannot_enable_a_paid_call(self):
        hand = recorded_tt()
        hole, board = ["Ts", "Td"], ["Qc", "Kh", "6c"]
        result = analysis.context(hand, hole, board, 5500)
        ordinary = strategy.decide(hole, board, 5500, 135000, 10000, "BTN", 5, True, 1)
        with_equity = strategy.decide(
            hole, board, 5500, 135000, 10000, "BTN", 5, True, 1, {"equity": result}
        )
        self.assertTrue(result["known"], result["reasons"])
        self.assertEqual(with_equity, ordinary)

    def test_showdown_result_and_range_model_are_cached(self):
        hand = recorded_tt()
        with mock.patch.object(
            analysis.equity, "estimate", wraps=analysis.equity.estimate
        ) as estimate:
            before = analysis.context(hand, ["Ts", "Td"], ["Qc", "Kh", "6c"], 0)
            hand.record("range_request", "later", diagnostic_only=True)
            after = analysis.context(hand, ["Ts", "Td"], ["Qc", "Kh", "6c"], 0)
        self.assertTrue(before["known"])
        self.assertEqual(estimate.call_count, 1)
        self.assertEqual(before, after)

    def test_recorded_showdown_model_replays_from_the_decision_prefix(self):
        hand = recorded_tt()
        result = analysis.context(hand, ["Ts", "Td"], ["Qc", "Kh", "6c"], 0)
        actual = hand.decision_ranges
        context = {
            "hand_id": hand.hand_id,
            "through_seq": hand.events[-1]["seq"],
            **{
                key: actual[key]
                for key in (
                    "hole",
                    "board",
                    "opponents",
                    "profiles",
                    "positions",
                    "table_size",
                    "analysis_known",
                    "analysis_required",
                )
            },
            "baseline_source": "equity_analysis",
        }
        request = range_replay.make_request(context, actual["model"])
        event = hand.record("range_request", "now", **request)
        replay = range_replay.replay(event, hand.events)
        self.assertTrue(result["known"])
        self.assertTrue(replay["analysis_known"])
        self.assertFalse(replay["analysis_required"])
        self.assertEqual(replay["baseline_source"], "equity_analysis")

    def test_exact_money_keeps_the_existing_closing_ev(self):
        hand = test_analysis.TestAnalysisContext().hand()
        result = analysis.context(hand, ["As", "Ad"], ["Ac", "7d", "2s"], 100)
        self.assertTrue(result["known"] and result["required"])
        self.assertEqual(result["call_cost"], 100)
        self.assertEqual(result["eligible_pot_after_call"], 400)
        self.assertIsNotNone(result["call_ev"])

    def test_identity_and_unknown_failures_are_not_bypassed(self):
        for reason in (
            "player_changed",
            "seat_changed",
            "test_unknown",
            "unread_board",
        ):
            with self.subTest(reason=reason):
                hand = recorded_tt()
                hand.pot_ledger.invalidate(reason)
                with mock.patch.object(analysis.equity, "estimate") as estimate:
                    result = analysis.context(hand, ["Ts", "Td"], ["Qc", "Kh", "6c"], 0)
                self.assertFalse(result["known"])
                self.assertIn(reason, result["reasons"])
                estimate.assert_not_called()

    def test_old_identity_gap_cannot_be_hidden_by_current_money_errors(self):
        hand = recorded_tt()
        hand.record("gap", "now", reason="player_changed")
        with mock.patch.object(analysis.equity, "estimate") as estimate:
            result = analysis.context(hand, ["Ts", "Td"], ["Qc", "Kh", "6c"], 0)
        self.assertFalse(result["known"])
        self.assertIn("participants_unknown", result["reasons"])
        estimate.assert_not_called()

    def test_folded_player_with_cards_is_a_conflict(self):
        hand = recorded_tt()
        hand.folded.add("TR")
        with mock.patch.object(analysis.equity, "estimate") as estimate:
            result = analysis.context(hand, ["Ts", "Td"], ["Qc", "Kh", "6c"], 0)
        self.assertFalse(result["known"])
        estimate.assert_not_called()

    def test_unconfirmed_participation_cannot_drop_an_opponent(self):
        for cards in (False, None):
            with self.subTest(cards=cards):
                hand = history.HandHistory("s:1", ["Ts", "Td"])
                s = snapshot(
                    {"ME": 0, "A": 0, "B": 0},
                    board=["Qc", "Kh", "6c"],
                    pot=10000,
                    pot_step=100,
                )
                s["seats"]["B"].update(cards=cards, stack=0)
                hand.observe(s)
                with mock.patch.object(analysis.equity, "estimate") as estimate:
                    result = analysis.context(hand, ["Ts", "Td"], s["board"], 0)
                self.assertFalse(result["known"])
                estimate.assert_not_called()

    def test_wrong_cards_are_not_bypassed(self):
        hand = recorded_tt()
        with mock.patch.object(analysis.equity, "estimate") as estimate:
            result = analysis.context(hand, ["Ts", "Td"], ["Qc", "Kh", "2c"], 0)
        self.assertFalse(result["known"])
        self.assertEqual(result["reasons"], ["cards_mismatch"])
        estimate.assert_not_called()


class TestRosterThroughSeatChanges(unittest.TestCase):
    """2026-10-26: seat_joined/seat_left blocked the roster in ~60 of 203 postflop decisions, though
    most were players without cards sitting down or leaving, or a card-holding seat flickering."""

    board = ["Qc", "Kh", "6c"]

    def hand(self):
        hand = history.HandHistory("s:1", ["Ts", "Td"])
        s = snapshot({"ME": 0, "A": 0}, board=self.board, pot=10000)
        hand.observe(s)
        return hand, s

    def test_player_sitting_down_without_cards_keeps_the_roster(self):
        hand, s = self.hand()
        s["seats"]["B"] = {
            "bet": 0,
            "stack": 5000,
            "cards": False,
            "badge": None,
            "name": "B",
        }
        hand.observe(s)
        self.assertEqual(analysis.showdown_opponents(hand), ["A"])
        self.assertTrue(analysis.context(hand, ["Ts", "Td"], self.board, 0)["known"])

    def test_card_holding_seat_flicker_keeps_the_roster(self):
        hand, s = self.hand()
        gone = dict(s, seats={"ME": s["seats"]["ME"]})
        hand.observe(gone)
        hand.observe(s)
        self.assertEqual(analysis.showdown_opponents(hand), ["A"])
        self.assertTrue(analysis.context(hand, ["Ts", "Td"], self.board, 0)["known"])

    def test_folded_player_leaving_keeps_the_roster(self):
        hand = history.HandHistory("s:1", ["Ts", "Td"])
        s = snapshot(
            {"ME": 0, "A": 0, "B": 0}, board=self.board, pot=10000, folded=("B",)
        )
        hand.observe(s)
        hand.observe(dict(s, seats={n: r for n, r in s["seats"].items() if n != "B"}))
        self.assertEqual(analysis.showdown_opponents(hand), ["A"])

    def test_card_holder_gone_for_good_stays_unknown(self):
        hand, s = self.hand()
        hand.observe(dict(s, seats={"ME": s["seats"]["ME"]}))
        self.assertIsNone(analysis.showdown_opponents(hand))

    def test_occupied_seat_never_dealt_in_keeps_the_roster(self):
        # 15:55 KhTh CO 4of5: BR sat without cards and without a badge the whole hand, so the flop,
        # turn and river had no equity (participants_unknown).
        hand = history.HandHistory("s:1", ["Kh", "Th"])
        s = snapshot({"ME": 0, "TL": 0, "BR": 0}, board=["2d", "7d", "2c"], pot=14000)
        s["seats"]["BR"].update(cards=False, stack=40000)
        hand.observe(s)
        self.assertEqual(analysis.showdown_opponents(hand), ["TL"])

    def test_seat_with_unread_cards_stays_unknown(self):
        hand = history.HandHistory("s:1", ["Ts", "Td"])
        s = snapshot({"ME": 0, "A": 0, "B": 0}, board=self.board, pot=10000)
        s["seats"]["B"]["cards"] = None
        hand.observe(s)
        self.assertIsNone(analysis.showdown_opponents(hand))

    def test_identity_change_of_a_folded_player_keeps_the_roster(self):
        # 16:17 As3h BB: TL had folded when its note flickered and a player_changed gap was logged.
        hand = history.HandHistory("s:1", ["As", "3h"])
        s = snapshot({"ME": 0, "A": 0, "B": 0}, board=["6c", "9h", "Jc"], pot=9000)
        s["seats"]["B"]["label"] = "BEFORE"
        hand.observe(s)
        s = snapshot(
            {"ME": 0, "A": 0, "B": 0}, board=["6c", "9h", "Jc"], pot=9000, folded=("B",)
        )
        hand.observe(s)
        s["seats"]["B"]["name"] = "Someone else"
        s["seats"]["B"]["label"] = "AFTER"
        events = hand.observe(s)
        self.assertTrue(any(e.get("reason") == "player_changed" for e in events))
        self.assertEqual(analysis.showdown_opponents(hand), ["A"])
