"""Offline prefixes cannot borrow future checks, cards, identities or chip readings."""

import gzip
import json
import unittest
from copy import deepcopy
from pathlib import Path

from pokerbot.poker import bluff_audit, history


def prefix(pot=300, stack=1000):
    seats = {
        "ME": {"stack": stack, "bet": 0, "cards": True, "name": None},
        "TL": {"stack": stack, "bet": 0, "cards": True, "name": "Bob", "label": "bob"},
    }
    preflop = deepcopy(seats)
    for record in preflop.values():
        record["bet"] = pot // 2
    board = ["2s", "7s", "Jd"]
    entries = [
        {
            "type": "hand_start",
            "hole": ["As", "Qs"],
            "players": deepcopy(preflop),
            "dealer": "ME",
        },
        {
            "type": "snapshot",
            "board": [],
            "seats": deepcopy(preflop),
            "dealer": "ME",
            "seat_order": ["TL", "ME"],
            "actor": "ME",
            "pot": pot,
            "pot_step": 1,
        },
        {"type": "input_sent", "action": "check", "street": "preflop"},
        {"type": "street", "board": board},
        {
            "type": "snapshot",
            "board": board,
            "seats": deepcopy(seats),
            "dealer": "ME",
            "seat_order": ["TL", "ME"],
            "actor": "ME",
            "pot": pot,
            "pot_step": 1,
        },
        {
            "type": "action",
            "seat": "TL",
            "action": "check",
            "certainty": "observed",
            "to": 0,
        },
        {"type": "decision", "board": board, "action": "check", "call": 0, "pot": pot},
    ]
    for index, entry in enumerate(entries, 1):
        entry.update(
            schema=1,
            session_id="s",
            hand_id="s:1",
            seq=index,
            frame=1 if index <= 3 else 2,
            time=f"t{index}",
        )
        entry.setdefault("street", "preflop" if index <= 3 else "flop")
    return entries


def deferred_prefix():
    rows = prefix()
    rows[0]["hole"] = ["Kc", "Tc"]
    for row in rows:
        if row.get("board"):
            row["board"] = ["2d", "Jh", "Qc"]
        if row["type"] == "snapshot":
            row["seat_order"] = ["TL", "TR", "ME"]
    rows.insert(
        3,
        {
            "type": "deferred_cards",
            "time": "t3",
            "frame": 1,
            "street": "preflop",
            "session_id": "s",
            "hand_id": "s:1",
            "schema": 1,
            "seats": {"TR": {"cards": True}},
        },
    )
    for seq, row in enumerate(rows, 1):
        row["seq"] = seq
    return rows


class TestBluffAudit(unittest.TestCase):
    def test_only_an_observed_fold_badge_resolves_deferred_cards_before_a_check(self):
        for source, certainty, candidate in (
            ("fold_badge", "observed", True),
            ("fold_badge", "inferred", False),
            ("other", "observed", False),
        ):
            with self.subTest(source=source, certainty=certainty):
                rows = deferred_prefix()
                rows[3]["seats"]["TR"].update(stack=0, bet=500, badge="fold")
                fold = dict(
                    rows[2],
                    type="action",
                    seat="TR",
                    action="fold",
                    source=source,
                    certainty=certainty,
                    amount=0,
                    to=None,
                )
                rows.insert(4, fold)
                for seq, row in enumerate(rows, 1):
                    row["seq"] = seq
                rows.append(
                    dict(
                        fold,
                        seq=10,
                        frame=2,
                        street="flop",
                        source="fold_badge",
                        certainty="observed",
                    )
                )
                before = deepcopy(rows)
                row = bluff_audit.audit(rows)[0]
                self.assertEqual(row["candidate"], candidate, row["reasons"])
                if candidate:
                    self.assertEqual(row["opponents"], ["TL"])
                    self.assertEqual(row["amount"], 100)
                else:
                    self.assertIn("opponents_unknown", row["reasons"])
                self.assertEqual(rows, before)

    def test_deferred_cards_cannot_turn_an_unresolved_roster_into_heads_up(self):
        for seated in (True, False):
            with self.subTest(seated=seated):
                rows = deferred_prefix()
                if seated:
                    for seats in (
                        rows[0]["players"],
                        rows[1]["seats"],
                        rows[5]["seats"],
                    ):
                        seats["TR"] = {"stack": 1000, "bet": 0, "cards": False}
                before = deepcopy(rows)
                row = bluff_audit.audit(rows)[0]
                self.assertFalse(row["candidate"])
                self.assertIn("opponents_unknown", row["reasons"])
                self.assertIsNone(row["opponents"])
                self.assertEqual(rows, before)

    def test_deferred_cards_count_for_position_even_when_the_seat_disappears(self):
        rows = deferred_prefix()
        for event in (rows[0], rows[1], rows[5]):
            event["dealer"] = "TL"
            event["seat_order"] = ["TL", "ME", "TR"]
        self.assertEqual(bluff_audit.audit(rows)[0]["position"], "SB")

    def test_deferred_cards_never_restore_money_or_affect_earlier_decisions(self):
        rows = deferred_prefix()
        rows[3]["seats"]["TR"].update(stack=0, bet=500, badge="allin")
        rows[5]["seats"]["TR"] = {
            "stack": 1000,
            "bet": 0,
            "cards": False,
            "badge": "fold",
        }
        rows.append(
            dict(rows[3], seq=9, frame=2, street="flop", seats={"BR": {"cards": True}})
        )
        row = bluff_audit.audit(rows)[0]
        self.assertTrue(row["candidate"], row["reasons"])
        self.assertEqual(row["opponents"], ["TL"])
        self.assertEqual(row["amount"], 100)

    def test_invalid_deferred_cards_cannot_authorize_a_candidate(self):
        for seats in (None, [], {}, {"TR": None}, {"TR": {"cards": 1}}):
            with self.subTest(seats=seats):
                rows = deferred_prefix()
                rows[3]["seats"] = seats
                row = bluff_audit.audit(rows)[0]
                self.assertFalse(row["candidate"])
                self.assertIn("invalid_prefix", row["reasons"])

    def test_recorded_gutshot_and_multiway_draw_are_not_new_candidates(self):
        with gzip.open(
            Path(__file__).parent / "fixtures" / "bluff-audit-prefixes.json.gz", "rt"
        ) as source:
            rows = json.load(source)["rows"]
        reports = bluff_audit.audit(rows)
        self.assertEqual(len(reports), 9)
        self.assertTrue(all(not row["candidate"] for row in reports))
        gutshot = next(
            row
            for row in reports
            if row["hand_id"].endswith(":29") and len(row["board"]) == 3
        )
        multiway = next(
            row
            for row in reports
            if row["hand_id"].endswith(":38") and len(row["board"]) == 3
        )
        self.assertEqual(gutshot["outs"], 4)
        self.assertEqual(multiway["outs"], 8)
        self.assertEqual(len(multiway["opponents"]), 3)

    def test_proven_heads_up_check_has_an_offline_candidate(self):
        rows = prefix()
        before = deepcopy(rows)
        result = bluff_audit.audit(rows)
        self.assertEqual(len(result), 1)
        row = result[0]
        self.assertTrue(row["candidate"], row["reasons"])
        self.assertEqual((row["hand_id"], row["seq"]), ("s:1", 7))
        self.assertEqual(
            (row["amount"], row["opponents"], row["position"]), (100, ["TL"], "BTN")
        )
        self.assertFalse(row["ev_known"])
        self.assertEqual(rows, before)

    def test_conflicting_pot_cannot_turn_an_over_cap_bet_into_a_candidate(self):
        rows = prefix(pot=900, stack=550)
        original = bluff_audit.audit(rows)[0]
        self.assertIn("amount_exceeds_cap", original["reasons"])
        rows.insert(5, dict(deepcopy(rows[4]), frame=3, pot=300))
        rows[-2]["frame"] = rows[-1]["frame"] = 3
        rows[-1]["pot"] = 300
        for seq, row in enumerate(rows, 1):
            row["seq"] = seq
        result = bluff_audit.audit(rows)[0]
        self.assertFalse(result["candidate"])
        self.assertIn("pot_mismatch", result["reasons"])
        self.assertIsNone(result["amount"])

    def test_explicitly_inexact_pot_cannot_supply_sizing(self):
        rows = prefix()
        rows[4]["pot_exact"] = False
        rows += [
            dict(rows[4], seq=8, frame=3, pot_exact=True),
            dict(rows[-1], seq=9, frame=3),
        ]
        inexact, exact = bluff_audit.audit(rows)
        self.assertFalse(inexact["candidate"])
        self.assertIn("pot_inexact", inexact["reasons"])
        self.assertIsNone(inexact["amount"])
        self.assertTrue(exact["candidate"], exact["reasons"])
        self.assertEqual(exact["amount"], 100)

    def test_corrected_pot_does_not_repair_an_earlier_conflicting_decision(self):
        rows = prefix(pot=900)
        rows.insert(5, dict(deepcopy(rows[4]), frame=3, pot=300))
        rows[-2]["frame"] = rows[-1]["frame"] = 3
        rows[-1]["pot"] = 300
        for seq, row in enumerate(rows, 1):
            row["seq"] = seq
        rows += [
            dict(rows[4], seq=9, frame=4),
            dict(rows[-2], seq=10, frame=4),
            dict(rows[-1], seq=11, frame=4, pot=900),
        ]
        reports = bluff_audit.audit(rows)
        self.assertFalse(reports[0]["candidate"])
        self.assertIn("pot_mismatch", reports[0]["reasons"])
        self.assertIsNone(reports[0]["amount"])
        self.assertTrue(reports[1]["candidate"], reports[1]["reasons"])
        self.assertEqual(reports[1]["amount"], 300)

    def test_recovered_pot_requires_a_new_raw_exact_reading_for_sizing(self):
        rows = prefix(pot=3000, stack=10000)
        hand = history.HandHistory("s:1", rows[0]["hole"])
        hand.observe(rows[1])
        hand.record("input_sent", "preflop", action="check")
        hand.observe(rows[4])
        rounded = dict(deepcopy(rows[4]), pot_step=10, pot_exact=False)
        hand.observe(rounded)
        saved = hand.events[-1]
        self.assertEqual(saved["pot_step"], 1)
        self.assertEqual(saved["amount_recovery"]["recoveries"][0]["field"], "pot")
        self.assertEqual(saved["amount_recovery"]["recoveries"][0]["step"], 10)
        for snapshot in (None, rows[4]):
            if snapshot is not None:
                hand.observe(snapshot)
            hand.record(
                "action", "check", seat="TL", action="check", certainty="observed", to=0
            )
            hand.record(
                "decision", "decision", board=rows[4]["board"], action="check", call=0
            )
        before = deepcopy(hand.events)
        recovered, exact = bluff_audit.audit(hand.events)
        self.assertFalse(recovered["candidate"])
        self.assertIn("pot_inexact", recovered["reasons"])
        self.assertIsNone(recovered["amount"])
        self.assertTrue(exact["candidate"], exact["reasons"])
        self.assertEqual(exact["amount"], 1000)
        self.assertEqual(hand.events, before)

    def test_malformed_pot_recovery_provenance_is_a_refusal(self):
        for recovery in (None, [], {"recoveries": None}, {"recoveries": [None]}):
            with self.subTest(recovery=recovery):
                rows = prefix()
                rows[4]["amount_recovery"] = recovery
                result = bluff_audit.audit(rows)[0]
                self.assertFalse(result["candidate"])
                self.assertIn("invalid_prefix", result["reasons"])

    def test_recovered_active_chips_cannot_prove_the_effective_stack(self):
        for seat in ("ME", "TL"):
            for field in ("stack", "bet"):
                with self.subTest(seat=seat, field=field):
                    rows = prefix(pot=3000, stack=10000)
                    hand = history.HandHistory("s:1", rows[0]["hole"])
                    hand.observe(rows[1])
                    hand.record("input_sent", "preflop", action="check")
                    hand.observe(rows[4])
                    rounded = deepcopy(rows[4])
                    rounded["seats"][seat].update(
                        {field + "_step": 100, field + "_exact": False}
                    )
                    hand.observe(rounded)
                    saved = hand.events[-1]
                    self.assertEqual(saved["seats"][seat][field + "_step"], 1)
                    self.assertIs(saved["seats"][seat][field + "_exact"], True)
                    self.assertTrue(
                        any(
                            item["seat"] == seat and item["field"] == field
                            for item in saved["amount_recovery"]["recoveries"]
                        )
                    )
                    for snapshot in (None, rows[4]):
                        if snapshot is not None:
                            hand.observe(snapshot)
                        hand.record(
                            "action",
                            "check",
                            seat="TL",
                            action="check",
                            certainty="observed",
                            to=0,
                        )
                        hand.record(
                            "decision",
                            "decision",
                            board=rows[4]["board"],
                            action="check",
                            call=0,
                        )
                    recovered, exact = bluff_audit.audit(hand.events)
                    self.assertFalse(recovered["candidate"])
                    self.assertIn("effective_stack_unknown", recovered["reasons"])
                    self.assertIsNone(recovered["effective_stack"])
                    self.assertIsNone(recovered["max_amount"])
                    self.assertTrue(exact["candidate"], exact["reasons"])
                    self.assertEqual(exact["max_amount"], 3333)

    def test_recovered_chips_of_a_folded_seat_do_not_invalidate_active_depth(self):
        rows = prefix()
        for event, field in (
            (rows[0], "players"),
            (rows[1], "seats"),
            (rows[4], "seats"),
        ):
            event[field]["BR"] = {
                "name": "Carol",
                "stack": 1000,
                "bet": 0,
                "cards": False,
                "badge": "fold",
            }
        rows[1]["seat_order"] = rows[4]["seat_order"] = ["TL", "ME", "BR"]
        rows[4]["amount_recovery"] = {
            "recoveries": [
                {
                    "seat": "BR",
                    "field": "stack",
                    "before": 1000,
                    "step": 10,
                    "value": 1000,
                }
            ],
            "conflicts": [],
        }
        result = bluff_audit.audit(rows)[0]
        self.assertTrue(result["candidate"], result["reasons"])
        self.assertEqual(result["effective_stack"], 1000)

    def test_malformed_pot_step_does_not_abort_the_next_hand(self):
        for index in (1, 4):
            for step in (None, "1", [], {}, True, 1.0, -1):
                with self.subTest(index=index, step=step):
                    rows = prefix()
                    rows[index]["pot_step"] = step
                    next_hand = prefix()
                    for row in next_hand:
                        row["hand_id"] = "s:2"
                    rows += next_hand
                    before = deepcopy(rows)
                    invalid, valid = bluff_audit.audit(rows)
                    self.assertFalse(invalid["candidate"])
                    self.assertIn("invalid_prefix", invalid["reasons"])
                    self.assertTrue(valid["candidate"], valid["reasons"])
                    self.assertEqual(rows, before)

    def test_malformed_seat_order_in_any_snapshot_does_not_abort_the_next_hand(self):
        for index in (1, 4):
            for order in (42, None, "TL,ME", {}, [["TL"], "ME"], ["TL", "TL", "ME"]):
                with self.subTest(index=index, order=order):
                    rows = prefix()
                    rows[index]["seat_order"] = order
                    next_hand = prefix()
                    for row in next_hand:
                        row["hand_id"] = "s:2"
                    rows += next_hand
                    before = deepcopy(rows)
                    invalid, valid = bluff_audit.audit(rows)
                    self.assertFalse(invalid["candidate"])
                    self.assertIn("invalid_prefix", invalid["reasons"])
                    self.assertTrue(valid["candidate"], valid["reasons"])
                    self.assertEqual(rows, before)

    def test_legacy_early_snapshot_can_omit_seat_order(self):
        rows = prefix()
        del rows[1]["seat_order"]
        result = bluff_audit.audit(rows)[0]
        self.assertTrue(result["candidate"], result["reasons"])

    def test_invalid_monetary_scalars_are_rejected_before_snapshot_replay(self):
        cases = (
            (None, "pot", "300"),
            (None, "pot", True),
            (None, "pot", 300.0),
            (None, "pot", []),
            (None, "pot", -1),
            (None, "pot_exact", "true"),
            (None, "bb", "10"),
            (None, "bb", True),
            ("TL", "stack", "1000"),
            ("ME", "stack", True),
            ("TL", "stack", -1),
            ("ME", "bet", "0"),
            ("TL", "bet", []),
            ("ME", "bet", -1),
            ("TL", "stack_step", None),
            ("ME", "stack_step", "1"),
            ("TL", "bet_step", None),
            ("ME", "bet_step", True),
            ("TL", "stack_exact", None),
            ("ME", "stack_exact", 1),
            ("TL", "bet_exact", "true"),
        )
        for index in (1, 4):
            for seat, field, value in cases:
                with self.subTest(index=index, seat=seat, field=field, value=value):
                    rows = prefix()
                    record = rows[index] if seat is None else rows[index]["seats"][seat]
                    record[field] = value
                    if index == 1 and seat is not None:
                        rows[0]["players"] = deepcopy(rows[1]["seats"])
                    result = bluff_audit.audit(rows)[0]
                    self.assertFalse(result["candidate"])
                    self.assertIn("invalid_prefix", result["reasons"])

    def test_nullable_amounts_remain_unknown_instead_of_invalid(self):
        for field in ("pot", "stack", "bet"):
            with self.subTest(field=field):
                rows = prefix()
                record = rows[4] if field == "pot" else rows[4]["seats"]["TL"]
                record[field] = None
                result = bluff_audit.audit(rows)[0]
                self.assertFalse(result["candidate"])
                self.assertNotIn("invalid_prefix", result["reasons"])

    def test_future_data_cannot_repair_a_missing_check(self):
        rows = prefix()
        rows[5].update(action="contribution", certainty="unknown")
        before = bluff_audit.audit(rows)
        future = dict(rows[5], seq=8, action="check", certainty="observed")
        later_cards = dict(rows[5], seq=9, type="shown_cards", cards=["Ah", "Ad"])
        self.assertEqual(bluff_audit.audit(rows + [future, later_cards]), before)
        self.assertFalse(before[0]["candidate"])

    def test_changed_exposed_card_invalidates_only_later_decisions_of_that_hand(self):
        rows = prefix()
        changed = ["2s", "8s", "Jd"]
        rows += [
            dict(rows[4], seq=8, frame=3, board=changed),
            dict(rows[-1], seq=9, frame=3, board=changed),
            dict(rows[4], seq=10, frame=4),
            dict(rows[-1], seq=11, frame=4),
        ]
        next_hand = prefix()
        for row in next_hand:
            row["hand_id"] = "s:2"
        rows += next_hand
        before = deepcopy(rows)
        first, changed, corrected, independent = bluff_audit.audit(rows)
        self.assertTrue(first["candidate"])
        for result in (changed, corrected):
            self.assertFalse(result["candidate"])
            self.assertIn("invalid_prefix", result["reasons"])
            self.assertIsNone(result["amount"])
        self.assertTrue(independent["candidate"], independent["reasons"])
        self.assertEqual(rows, before)

    def test_street_and_snapshot_boards_cannot_contradict_the_decision_prefix(self):
        for source in ("street", "snapshot"):
            for board in (["2s", "8s", "Jd"], ["2s", "7s", "Jd", "4c"], [], None):
                with self.subTest(source=source, board=board):
                    rows = prefix()
                    rows.insert(4, dict(rows[4], type=source, board=board))
                    for seq, row in enumerate(rows, 1):
                        row["seq"] = seq
                    result = bluff_audit.audit(rows)[0]
                    self.assertFalse(result["candidate"])
                    self.assertIn("invalid_prefix", result["reasons"])

    def test_an_unchanged_flop_continuing_to_the_turn_retains_valid_candidates(self):
        rows = prefix()
        rows[0]["hole"] = ["As", "Ks"]
        flop, turn = ["2s", "7s", "Qd"], ["2s", "7s", "Qd", "Jc"]
        for index in (3, 4, 6):
            rows[index]["board"] = list(flop)
        rows += [
            dict(rows[-1], seq=8, type="input_sent"),
            dict(rows[3], seq=9, frame=3, street="turn", board=turn),
            dict(rows[4], seq=10, frame=3, street="turn", board=turn),
            dict(rows[5], seq=11, frame=3, street="turn"),
            dict(rows[-1], seq=12, frame=3, street="turn", board=turn),
        ]
        reports = bluff_audit.audit(rows)
        self.assertEqual(len(reports), 2)
        for result in reports:
            self.assertTrue(result["candidate"], result["reasons"])

    def test_unknown_current_roster_cannot_be_repaired_by_later_fold(self):
        rows = prefix()
        rows[1]["seats"]["BR"] = {
            "stack": 1000,
            "bet": 0,
            "cards": True,
            "label": "other",
        }
        rows[0]["players"] = deepcopy(rows[1]["seats"])
        rows[1]["seat_order"] = rows[4]["seat_order"] = ["TL", "ME", "BR"]
        result = bluff_audit.audit(rows)[0]
        self.assertFalse(result["candidate"])

    def test_a_gap_after_check_does_not_prove_the_opponent_still_checked(self):
        rows = prefix()
        rows.insert(
            6, dict(rows[5], type="gap", reason="capture_error", certainty="unknown")
        )
        for seq, row in enumerate(rows, 1):
            row["seq"] = seq
        self.assertFalse(bluff_audit.audit(rows)[0]["candidate"])

    def test_duplicate_sequence_is_rejected(self):
        rows = prefix()
        rows[5]["seq"] = rows[4]["seq"]
        self.assertIn("invalid_prefix", bluff_audit.audit(rows)[0]["reasons"])

    def test_sequence_must_start_at_one(self):
        rows = prefix()
        for row in rows:
            row["seq"] += 1
        result = bluff_audit.audit(rows)[0]
        self.assertFalse(result["candidate"])
        self.assertIn("invalid_prefix", result["reasons"])

    def test_initial_zero_frame_observation_gaps_allow_a_later_proven_candidate(self):
        rows = prefix()
        hand = history.HandHistory("s:1", rows[0]["hole"])
        hand.observe(dict(deepcopy(rows[1]), board=["??"]))
        hand.record("gap", "capture", reason="capture_error", certainty="unknown")
        self.assertEqual([row["frame"] for row in hand.events], [0, 0])
        self.assertTrue(all(row["type"] == "gap" for row in hand.events))
        hand.observe(rows[1])
        hand.record("input_sent", "preflop", action="check")
        hand.observe(rows[4])
        hand.record(
            "action", "check", seat="TL", action="check", certainty="observed", to=0
        )
        hand.record(
            "decision", "decision", board=rows[4]["board"], action="check", call=0
        )
        result = bluff_audit.audit(hand.events)[0]
        self.assertTrue(result["candidate"], result["reasons"])
        self.assertEqual(result["amount"], 100)

    def test_zero_frame_requires_a_valid_initial_observation_gap(self):
        for changes in (
            {"reason": "unrecognised_reason"},
            {"certainty": "observed"},
            {"type": "action"},
            {"frame": -1},
            {"frame": False},
        ):
            with self.subTest(changes=changes):
                rows = prefix()
                gap = dict(
                    rows[0],
                    type="gap",
                    frame=0,
                    reason="unread_board",
                    certainty="unknown",
                )
                gap.update(changes)
                rows.insert(0, gap)
                for seq, row in enumerate(rows, 1):
                    row["seq"] = seq
                result = bluff_audit.audit(rows)[0]
                self.assertFalse(result["candidate"])
                self.assertIn("invalid_prefix", result["reasons"])

    def test_hand_snapshots_and_decisions_still_require_positive_frames(self):
        rows = prefix()
        for row in rows:
            row["frame"] = 0
        result = bluff_audit.audit(rows)[0]
        self.assertFalse(result["candidate"])
        self.assertIn("invalid_prefix", result["reasons"])

    def test_missing_hero_input_cannot_reuse_the_opponent_check(self):
        rows = prefix()
        rows += [
            dict(rows[-1], seq=8, type="input_sent", action="check"),
            dict(rows[4], seq=9, frame=3),
            dict(rows[-1], seq=10, frame=3),
        ]
        del rows[7]
        reports = bluff_audit.audit(rows)
        self.assertTrue(reports[0]["candidate"])
        self.assertFalse(reports[1]["candidate"])
        self.assertIn("invalid_prefix", reports[1]["reasons"])
        self.assertIsNone(reports[1]["amount"])

    def test_stale_snapshot_is_rejected(self):
        rows = prefix()
        rows[-1]["frame"] = 3
        self.assertIn("stale_snapshot", bluff_audit.audit(rows)[0]["reasons"])

    def test_an_unread_seated_player_is_not_inferred_to_have_folded(self):
        rows = prefix()
        rows[4]["seats"]["TL"]["cards"] = None
        self.assertFalse(bluff_audit.audit(rows)[0]["candidate"])

    def test_foreign_session_in_a_hand_is_rejected(self):
        rows = prefix()
        rows[3]["session_id"] = "other-session"
        self.assertIn("invalid_prefix", bluff_audit.audit(rows)[0]["reasons"])

    def test_malformed_seat_record_is_a_refusal_not_a_crash(self):
        rows = prefix()
        rows[4]["seats"]["TL"] = None
        self.assertIn("invalid_prefix", bluff_audit.audit(rows)[0]["reasons"])

    def test_start_only_participant_is_not_lost_from_the_roster(self):
        rows = prefix()
        rows[0]["players"]["BR"] = {"cards": True, "stack": 1000, "bet": 0}
        self.assertFalse(bluff_audit.audit(rows)[0]["candidate"])

    def test_missing_initial_snapshot_does_not_establish_a_new_baseline(self):
        rows = prefix()
        del rows[1]
        self.assertFalse(bluff_audit.audit(rows)[0]["candidate"])

    def test_rounded_positive_stack_is_not_reported_as_all_in(self):
        rows = prefix()
        rows[4]["seats"]["TL"].update(stack=1000, stack_step=10, stack_exact=False)
        result = bluff_audit.audit(rows)[0]
        self.assertIsNone(result["effective_stack"])
        self.assertFalse(result["possible_all_in"])
        self.assertFalse(result["candidate"])

    def test_missing_session_identity_is_not_confirmed_identity(self):
        rows = prefix()
        for row in rows:
            del row["session_id"]
        self.assertIn("invalid_prefix", bluff_audit.audit(rows)[0]["reasons"])

    def test_wrong_check_street_or_future_frame_is_not_evidence(self):
        for field, value in (("street", "turn"), ("frame", 999)):
            with self.subTest(field=field):
                rows = prefix()
                rows[5][field] = value
                self.assertFalse(bluff_audit.audit(rows)[0]["candidate"])

    def test_an_executed_hero_check_consumes_the_opponent_check(self):
        rows = prefix()
        rows += [
            dict(rows[-1], seq=8, type="input_sent", action="check"),
            dict(rows[4], seq=9, frame=3),
            dict(rows[-1], seq=10, frame=3),
        ]
        reports = bluff_audit.audit(rows)
        self.assertTrue(reports[0]["candidate"])
        self.assertFalse(reports[1]["candidate"])

    def test_bad_nested_values_are_refusals(self):
        for field in ("order", "assumptions", "profile", "board"):
            with self.subTest(field=field):
                rows = prefix()
                if field == "order":
                    rows[4]["seat_order"] = [["TL"], "ME"]
                elif field == "board":
                    rows[-1]["board"] = 42
                else:
                    rows.insert(
                        6,
                        dict(
                            rows[5],
                            type="equity_context",
                            assumptions=None
                            if field == "assumptions"
                            else {"TL": {"profile": []}},
                        ),
                    )
                    for seq, row in enumerate(rows, 1):
                        row["seq"] = seq
                self.assertFalse(bluff_audit.audit(rows)[0]["candidate"])

    def test_known_maniac_note_cannot_be_overridden_by_old_reg_profile(self):
        rows = prefix()
        for row in (rows[0]["players"], rows[1]["seats"], rows[4]["seats"]):
            row["TL"]["label"] = "jit"
        rows.insert(
            6,
            dict(
                rows[5], type="equity_context", assumptions={"TL": {"profile": "reg"}}
            ),
        )
        for seq, row in enumerate(rows, 1):
            row["seq"] = seq
        self.assertFalse(bluff_audit.audit(rows)[0]["candidate"])

    def test_empty_assumptions_preserve_the_last_confirmed_profile(self):
        for profile in ("station", "maniac", "nit", "reg"):
            for assumptions in ({}, {"TL": {}}, {"TL": {"profile": None}}):
                with self.subTest(profile=profile, assumptions=assumptions):
                    rows = prefix()
                    rows.insert(
                        5,
                        dict(
                            rows[4],
                            type="equity_context",
                            assumptions={"TL": {"profile": profile}},
                        ),
                    )
                    rows.insert(
                        -1,
                        dict(rows[4], type="equity_context", assumptions=assumptions),
                    )
                    for seq, row in enumerate(rows, 1):
                        row["seq"] = seq
                    result = bluff_audit.audit(rows)[0]
                    self.assertEqual(result["villain"], profile)
                    excluded = profile in {"station", "maniac"}
                    self.assertEqual(result["candidate"], not excluded)
                    self.assertEqual("excluded_villain" in result["reasons"], excluded)

    def test_preflop_range_request_preserves_an_excluded_profile(self):
        for profile in ("station", "maniac"):
            with self.subTest(profile=profile):
                rows = prefix()
                rows.insert(
                    3,
                    dict(
                        rows[2],
                        type="range_request",
                        through_seq=3,
                        profiles={"TL": profile},
                    ),
                )
                rows.insert(-1, dict(rows[-1], type="equity_context", assumptions={}))
                for seq, row in enumerate(rows, 1):
                    row["seq"] = seq
                before = deepcopy(rows)
                result = bluff_audit.audit(rows)[0]
                self.assertEqual(rows, before)
                self.assertFalse(result["candidate"])
                self.assertEqual(result["villain"], profile)
                self.assertIn("excluded_villain", result["reasons"])

    def test_saved_profile_sources_are_applied_in_chronological_order(self):
        cases = (
            ("range_request", "station", "equity_context", "reg", "reg"),
            ("equity_context", "reg", "range_request", "station", "station"),
            ("equity_context", "station", "range_request", "reg", "reg"),
            ("range_request", "reg", "equity_context", "maniac", "maniac"),
            ("equity_context", "station", "range_request", "unknown", "station"),
            ("range_request", "station", "equity_context", "unknown", "station"),
        )
        for first, previous, second, current, expected in cases:
            with self.subTest(first=first, previous=previous, current=current):
                rows = prefix()
                for source, profile in ((first, previous), (second, current)):
                    fields = (
                        {"profiles": {"TL": profile}}
                        if source == "range_request"
                        else {"assumptions": {"TL": {"profile": profile}}}
                    )
                    rows.insert(-1, dict(rows[-1], type=source, **fields))
                for seq, row in enumerate(rows, 1):
                    row["seq"] = seq
                result = bluff_audit.audit(rows)[0]
                self.assertEqual(result["villain"], expected)
                self.assertEqual(result["candidate"], expected == "reg")

    def test_future_range_request_cannot_change_an_earlier_decision(self):
        rows = prefix()
        before = bluff_audit.audit(rows)
        rows.append(
            dict(rows[-1], seq=8, type="range_request", profiles={"TL": "station"})
        )
        self.assertTrue(before[0]["candidate"])
        self.assertEqual(bluff_audit.audit(rows), before)

    def test_malformed_range_request_profiles_are_refusals(self):
        for profiles in (None, [], {"TL": []}, {"TL": {}}, {"TL": True}):
            with self.subTest(profiles=profiles):
                rows = prefix()
                rows.insert(-1, dict(rows[-1], type="range_request", profiles=profiles))
                for seq, row in enumerate(rows, 1):
                    row["seq"] = seq
                result = bluff_audit.audit(rows)[0]
                self.assertFalse(result["candidate"])
                self.assertIn("invalid_prefix", result["reasons"])

    def test_a_later_confirmed_profile_replaces_the_previous_profile(self):
        for previous, current in (("station", "reg"), ("reg", "maniac")):
            with self.subTest(previous=previous, current=current):
                rows = prefix()
                for profile in (previous, current):
                    rows.insert(
                        -1,
                        dict(
                            rows[4],
                            type="equity_context",
                            assumptions={"TL": {"profile": profile}},
                        ),
                    )
                for seq, row in enumerate(rows, 1):
                    row["seq"] = seq
                result = bluff_audit.audit(rows)[0]
                self.assertEqual(result["villain"], current)
                self.assertEqual(result["candidate"], current == "reg")

    def test_changed_identity_is_rejected_after_empty_assumptions(self):
        rows = prefix()
        rows.insert(
            5,
            dict(
                rows[4],
                type="equity_context",
                assumptions={"TL": {"profile": "reg"}},
            ),
        )
        changed = deepcopy(rows[4])
        changed["frame"] = 3
        changed["seats"]["TL"].update(name="Alice", label="alice")
        rows.insert(6, changed)
        rows[-2]["frame"] = rows[-1]["frame"] = 3
        rows.insert(-1, dict(changed, type="equity_context", assumptions={}))
        for seq, row in enumerate(rows, 1):
            row["seq"] = seq
        result = bluff_audit.audit(rows)[0]
        self.assertFalse(result["candidate"])
        self.assertIn("identity_unknown", result["reasons"])


if __name__ == "__main__":
    unittest.main()
