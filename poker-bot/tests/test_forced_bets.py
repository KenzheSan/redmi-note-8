"""Posted-blind proof from raw 5K/10K/15K observations; no phone needed."""

import gzip
import json
import unittest
from copy import deepcopy
from pathlib import Path

from pokerbot.poker import forced_bets, history, pots


def rounded(record, field, value, step):
    record.update({field: value, field + "_exact": False, field + "_step": step})


def blind_frame():
    """Five-seat layout: the button at TR posts blinds at BR and ME."""
    snapshot = {
        "time": "now",
        "board": [],
        "seat_order": ["TL", "TR", "BR", "ME", "BL"],
        "dealer": "TR",
        "bb": 10000,
        "pot": 15000,
        "pot_step": 100,
        "at_start": False,
        "seats": {
            seat: {
                "name": seat,
                "cards": True,
                "badge": None,
                "stack": stack,
                "stack_step": 1000,
                "stack_exact": False,
                "bet": 0,
                "bet_step": 1,
                "bet_exact": True,
            }
            for seat, stack in (
                ("TL", 73000),
                ("TR", 93000),
                ("BR", 67000),
                ("ME", 118000),
                ("BL", 318000),
            )
        },
    }
    rounded(snapshot["seats"]["BR"], "bet", 5000, 10)
    rounded(snapshot["seats"]["ME"], "bet", 10000, 100)
    return snapshot


class TestForcedBetsLedger(unittest.TestCase):
    def test_recorded_free_bb_frame_initializes_exact_posted_blinds(self):
        with gzip.open(
            Path(__file__).parent / "fixtures" / "posted-blinds.json.gz", "rt"
        ) as source:
            raw = json.load(source)["snapshot"]
        # Runtime supplies the observed five-seat layout; old journal snapshots lack it.
        raw["seat_order"] = ["TL", "TR", "BR", "ME", "BL"]
        ledger = pots.PotLedger()
        normalized = ledger.observe(raw)
        money = ledger.context(0)
        self.assertTrue(money["known"], money["reasons"])
        self.assertEqual(
            money["contributions"], {"TL": 0, "TR": 0, "BR": 5000, "ME": 10000, "BL": 0}
        )
        self.assertEqual(normalized["pot_step"], 1)
        self.assertEqual(len(ledger.amount_recovery["recoveries"]), 3)
        self.assertEqual(ledger.last_good_raw, raw)

    def test_ledger_accepts_proven_blinds_without_promoting_raw_stacks(self):
        raw = blind_frame()
        ledger = pots.PotLedger()
        normalized = ledger.observe(raw)
        money = ledger.context(0)
        self.assertTrue(money["known"], money["reasons"])
        self.assertEqual(
            money["contributions"], {"TL": 0, "TR": 0, "BR": 5000, "ME": 10000, "BL": 0}
        )
        self.assertEqual(normalized["pot_step"], 1)
        self.assertEqual(len(ledger.amount_recovery["recoveries"]), 3)
        self.assertEqual(ledger.last_good_raw, raw)
        self.assertEqual(ledger.all_in, set())
        self.assertTrue(all(stack is None for stack in ledger.stacks.values()))
        self.assertFalse(ledger.amounts._totals)
        self.assertEqual(raw["pot_step"], 100)

    def test_history_records_seat_order_and_blind_provenance(self):
        raw = blind_frame()
        hand = history.HandHistory("s:1", ["Ts", "Td"])
        events = hand.observe(raw)
        recorded = next(event for event in events if event["type"] == "snapshot")
        self.assertEqual(recorded["seat_order"], raw["seat_order"])
        self.assertEqual(recorded["pot_step"], 1)
        self.assertEqual(len(recorded["amount_recovery"]["recoveries"]), 3)
        self.assertFalse(hand.partial)

    def test_missing_order_and_permanent_failure_cannot_recover_blinds(self):
        for reason in ("missing_order", "player_changed"):
            with self.subTest(reason=reason):
                raw = blind_frame()
                ledger = pots.PotLedger()
                if reason == "missing_order":
                    del raw["seat_order"]
                else:
                    ledger.invalidate(reason)
                self.assertEqual(ledger.observe(raw), raw)
                self.assertFalse(ledger.context(0)["known"])
                self.assertEqual(ledger.amount_recovery["recoveries"], [])


class TestForcedBets(unittest.TestCase):
    def assert_unchanged(self, snapshot):
        before = deepcopy(snapshot)
        normalized, recoveries = forced_bets.recover(snapshot)
        self.assertEqual(normalized, before)
        self.assertEqual(snapshot, before)
        self.assertIsNot(normalized, snapshot)
        self.assertEqual(recoveries, [])

    def test_recovers_real_5k_10k_blinds_and_15k_pot(self):
        snapshot = blind_frame()
        normalized, recoveries = forced_bets.recover(snapshot)
        self.assertIs(normalized["at_start"], True)
        self.assertEqual(
            recoveries,
            [
                {
                    "seat": "BR",
                    "field": "bet",
                    "before": 5000,
                    "value": 5000,
                    "step": 10,
                    "reason": "posted_blind",
                },
                {
                    "seat": "ME",
                    "field": "bet",
                    "before": 10000,
                    "value": 10000,
                    "step": 100,
                    "reason": "posted_blind",
                },
                {
                    "seat": None,
                    "field": "pot",
                    "before": 15000,
                    "value": 15000,
                    "step": 100,
                    "reason": "posted_blind_pot",
                },
            ],
        )
        for seat in ("BR", "ME"):
            self.assertIs(normalized["seats"][seat]["bet_exact"], True)
            self.assertEqual(normalized["seats"][seat]["bet_step"], 1)
        self.assertIs(normalized["pot_exact"], True)
        self.assertEqual(normalized["pot_step"], 1)

    def test_side_pot_evidence_cannot_be_promoted_to_ordinary_blinds(self):
        for side_pots in (True, [5000], {"amount": 5000}):
            with self.subTest(side_pots=side_pots):
                raw = blind_frame()
                raw["side_pots"] = side_pots
                self.assert_unchanged(raw)
                ledger = pots.PotLedger()
                self.assertEqual(ledger.observe(raw), raw)
                self.assertFalse(ledger.context(0)["known"])

    def test_preserves_raw_and_deep_copies_unrelated_data(self):
        snapshot = blind_frame()
        snapshot["evidence"] = {"ocr": ["5K", "10K", "15K"]}
        before = deepcopy(snapshot)
        normalized, _ = forced_bets.recover(snapshot)
        self.assertEqual(snapshot, before)
        normalized["evidence"]["ocr"].append("changed")
        normalized["seats"]["TL"]["name"] = "changed"
        self.assertEqual(snapshot, before)
        for seat, raw in snapshot["seats"].items():
            for field in ("stack", "stack_step", "stack_exact", "cards", "badge"):
                self.assertEqual(normalized["seats"][seat][field], raw[field])

    def test_heads_up_dealer_posts_small_blind(self):
        snapshot = blind_frame()
        snapshot["seats"] = {
            "TR": snapshot["seats"]["BR"],
            "BL": snapshot["seats"]["ME"],
        }
        normalized, recoveries = forced_bets.recover(snapshot)
        self.assertIs(normalized["at_start"], True)
        self.assertEqual([r["seat"] for r in recoveries], ["TR", "BL", None])

    def test_multiway_skips_empty_places_in_explicit_order(self):
        snapshot = blind_frame()
        snapshot["seat_order"] = ["TL", "TR", "T3", "BR", "ME", "B4", "BL"]
        normalized, recoveries = forced_bets.recover(snapshot)
        self.assertIs(normalized["at_start"], True)
        self.assertEqual([r["seat"] for r in recoveries], ["BR", "ME", None])

    def test_positions_wrap_around_order_and_ignore_dict_iteration_order(self):
        snapshot = blind_frame()
        snapshot["seat_order"] = ["BR", "ME", "BL", "TL", "TR"]
        snapshot["seats"] = dict(reversed(list(snapshot["seats"].items())))
        normalized, recoveries = forced_bets.recover(snapshot)
        self.assertIs(normalized["at_start"], True)
        self.assertEqual([r["seat"] for r in recoveries], ["BR", "ME", None])

    def test_already_exact_fields_are_not_rewritten_or_reported(self):
        snapshot = blind_frame()
        snapshot["seats"]["BR"].update(bet_exact=True, bet_step=1)
        snapshot["pot_step"] = 1
        normalized, recoveries = forced_bets.recover(snapshot)
        self.assertEqual(normalized["seats"]["BR"], snapshot["seats"]["BR"])
        self.assertEqual(normalized["pot"], 15000)
        self.assertNotIn("pot_exact", normalized)
        self.assertEqual([r["seat"] for r in recoveries], ["ME"])
        self.assertIs(normalized["at_start"], True)

    def test_all_exact_proof_sets_at_start_without_recoveries(self):
        snapshot = blind_frame()
        for rec in snapshot["seats"].values():
            rec.pop("bet_exact")
            rec.pop("bet_step")
        snapshot["pot_step"] = 1
        normalized, recoveries = forced_bets.recover(snapshot)
        self.assertEqual(recoveries, [])
        self.assertIs(normalized["at_start"], True)
        self.assertEqual(normalized["seats"], snapshot["seats"])
        self.assertNotIn("pot_exact", normalized)

    def test_even_bb_does_not_require_rounded_values_to_be_bb_multiples(self):
        snapshot = blind_frame()
        snapshot["bb"] = 10002
        rounded(snapshot["seats"]["BR"], "bet", 5001, 3)
        rounded(snapshot["seats"]["ME"], "bet", 10002, 3)
        rounded(snapshot, "pot", 15003, 3)
        normalized, recoveries = forced_bets.recover(snapshot)
        self.assertEqual([r["value"] for r in recoveries], [5001, 10002, 15003])
        self.assertIs(normalized["at_start"], True)

    def test_recovers_proven_values_inside_display_bounds(self):
        snapshot = blind_frame()
        snapshot["bb"] = 10002
        normalized, recoveries = forced_bets.recover(snapshot)
        self.assertEqual([r["before"] for r in recoveries], [5000, 10000, 15000])
        self.assertEqual([r["value"] for r in recoveries], [5001, 10002, 15003])
        self.assertIs(normalized["at_start"], True)

    def test_accepts_positive_exact_stacks_without_precision_metadata(self):
        snapshot = blind_frame()
        for rec in snapshot["seats"].values():
            rec.pop("stack_exact")
            rec.pop("stack_step")
        normalized, recoveries = forced_bets.recover(snapshot)
        self.assertIs(normalized["at_start"], True)
        self.assertEqual(len(recoveries), 3)

    def test_rejects_missing_or_incorrect_dealer(self):
        for dealer in (None, "missing", "TL", "ME", "BL"):
            with self.subTest(dealer=dealer):
                snapshot = blind_frame()
                snapshot["dealer"] = dealer
                self.assert_unchanged(snapshot)

    def test_rejects_invalid_or_incorrect_bb(self):
        for bb in (None, 0, -10000, 9999, 10200, True, 10000.0, "10000"):
            with self.subTest(bb=bb):
                snapshot = blind_frame()
                snapshot["bb"] = bb
                self.assert_unchanged(snapshot)

    def test_rejects_unread_or_nonempty_board(self):
        for board in (None, (), "", ["Ah", "Kd", "2c"]):
            with self.subTest(board=board):
                snapshot = blind_frame()
                snapshot["board"] = board
                self.assert_unchanged(snapshot)
        snapshot = blind_frame()
        del snapshot["board"]
        self.assert_unchanged(snapshot)

    def test_rejects_missing_malformed_or_ambiguous_seat_order(self):
        for order in (
            None,
            (),
            "TL TR BR ME BL",
            [],
            ["TL", "TR", "BR", "BL"],
            ["TL", "TR", "BR", "ME", "ME", "BL"],
            ["TL", "TR", "BR", "ME", "BL", []],
        ):
            with self.subTest(order=order):
                snapshot = blind_frame()
                snapshot["seat_order"] = order
                self.assert_unchanged(snapshot)
        snapshot = blind_frame()
        del snapshot["seat_order"]
        self.assert_unchanged(snapshot)

    def test_rejects_less_than_two_occupied_seats_and_malformed_records(self):
        for seats in ({}, {"TR": {}}, [], {"TR": None, "BR": {}}, None):
            with self.subTest(seats=seats):
                snapshot = blind_frame()
                snapshot["seats"] = seats
                self.assert_unchanged(snapshot)

    def test_rejects_folded_or_unread_cards_for_every_occupied_seat(self):
        for seat in blind_frame()["seats"]:
            for cards in (False, None, 1, "yes"):
                with self.subTest(seat=seat, cards=cards):
                    snapshot = blind_frame()
                    snapshot["seats"][seat]["cards"] = cards
                    self.assert_unchanged(snapshot)

    def test_rejects_any_action_badge_including_allin(self):
        for seat in blind_frame()["seats"]:
            for badge in ("fold", "check", "call", "raise", "allin", "", False):
                with self.subTest(seat=seat, badge=badge):
                    snapshot = blind_frame()
                    snapshot["seats"][seat]["badge"] = badge
                    self.assert_unchanged(snapshot)

    def test_rejects_zero_unknown_or_conflicting_stack(self):
        for seat in blind_frame()["seats"]:
            for patch in (
                {"stack": 0, "stack_step": 1, "stack_exact": True},
                {"stack": 0},
                {"stack": None},
                {"stack_step": 0},
                {"stack": 1, "stack_step": 2},
                {"stack": 1000, "stack_step": 2000},
                {"stack": -1},
            ):
                with self.subTest(seat=seat, patch=patch):
                    snapshot = blind_frame()
                    snapshot["seats"][seat].update(patch)
                    self.assert_unchanged(snapshot)

    def test_rejects_other_seat_bets_including_small_non_bb_multiple(self):
        for seat in ("TL", "TR", "BL"):
            for patch in (
                {"bet": 1},
                {"bet": 10000},
                {"bet": None},
                {"bet_exact": False, "bet_step": 10},
                {"bet_step": 0},
            ):
                with self.subTest(seat=seat, patch=patch):
                    snapshot = blind_frame()
                    snapshot["seats"][seat].update(patch)
                    self.assert_unchanged(snapshot)

    def test_rejects_missing_conflicting_or_incompatible_blind(self):
        for seat in ("BR", "ME"):
            for patch in (
                {"bet": None},
                {"bet_step": 0},
                {"bet": 0, "bet_step": 1, "bet_exact": True},
                {"bet": 15000, "bet_step": 1, "bet_exact": True},
                {"bet": 3000, "bet_step": 10},
            ):
                with self.subTest(seat=seat, patch=patch):
                    snapshot = blind_frame()
                    snapshot["seats"][seat].update(patch)
                    self.assert_unchanged(snapshot)

    def test_rejects_ambiguous_small_blind_interval_containing_a_call(self):
        snapshot = blind_frame()
        rounded(snapshot["seats"]["BR"], "bet", 10000, 10000)
        self.assert_unchanged(snapshot)

    def test_rejects_ambiguous_big_blind_interval_containing_legal_raises(self):
        snapshot = blind_frame()
        # 20K/step20K covers the blind, 20K and 20,001-chip raises.
        rounded(snapshot["seats"]["ME"], "bet", 20000, 20000)
        self.assert_unchanged(snapshot)

    def test_rejects_invalid_or_incompatible_pot(self):
        for patch in (
            {"pot": None},
            {"pot_step": 0},
            {"pot": 15001, "pot_step": 1},
            {"pot": 14000},
            {"pot": 15001},
            {"pot": 0},
        ):
            with self.subTest(patch=patch):
                snapshot = blind_frame()
                snapshot.update(patch)
                self.assert_unchanged(snapshot)

    def test_accepts_exact_pot_and_preserves_it(self):
        snapshot = blind_frame()
        snapshot.update(pot_exact=True, pot_step=1)
        normalized, recoveries = forced_bets.recover(snapshot)
        self.assertEqual([r["field"] for r in recoveries], ["bet", "bet"])
        self.assertEqual(normalized["pot"], snapshot["pot"])
        self.assertIs(normalized["pot_exact"], True)
        self.assertEqual(normalized["pot_step"], 1)

    def test_accepts_explicitly_rounded_pot(self):
        snapshot = blind_frame()
        snapshot["pot_exact"] = False
        normalized, recoveries = forced_bets.recover(snapshot)
        self.assertIs(normalized["pot_exact"], True)
        self.assertEqual(len(recoveries), 3)

    def test_rejects_malformed_exact_flags_for_every_amount(self):
        for seat, field in (
            ("TL", "bet"),
            ("BR", "bet"),
            ("ME", "stack"),
            (None, "pot"),
        ):
            for flag in (None, 0, 1, "true", [], {}):
                with self.subTest(seat=seat, field=field, flag=flag):
                    snapshot = blind_frame()
                    record = snapshot if seat is None else snapshot["seats"][seat]
                    record[field + "_exact"] = flag
                    self.assert_unchanged(snapshot)

    def test_rejects_malformed_steps_for_every_amount(self):
        for seat, field in (
            ("TL", "bet"),
            ("BR", "bet"),
            ("ME", "stack"),
            (None, "pot"),
        ):
            for step in (None, 0, -1, True, False, 1.0, "1"):
                with self.subTest(seat=seat, field=field, step=step):
                    snapshot = blind_frame()
                    record = snapshot if seat is None else snapshot["seats"][seat]
                    record[field + "_step"] = step
                    self.assert_unchanged(snapshot)

    def test_rejects_conflicting_flag_and_step_for_every_amount(self):
        for seat, field in (
            ("TL", "bet"),
            ("BR", "bet"),
            ("ME", "stack"),
            (None, "pot"),
        ):
            for exact, step in ((True, 10), (False, 1)):
                with self.subTest(seat=seat, field=field, exact=exact, step=step):
                    snapshot = blind_frame()
                    record = snapshot if seat is None else snapshot["seats"][seat]
                    record.update({field + "_exact": exact, field + "_step": step})
                    self.assert_unchanged(snapshot)


if __name__ == "__main__":
    unittest.main()
