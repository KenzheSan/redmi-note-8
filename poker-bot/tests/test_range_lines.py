"""Sequential range evidence stays diagnostic and preserves observed action order."""

import hashlib
import json
import unittest
from copy import deepcopy

from pokerbot.poker import history, opponent_ranges
from pokerbot.poker import range_lines as model
from tests.test_history import frame as real_frame
from tests.test_range_budget import board_line, real_qdtd


def action(seat, kind, street="preflop", **fields):
    return {
        "type": "action",
        "seat": seat,
        "action": kind,
        "street": street,
        "certainty": "inferred",
        **fields,
    }


def complete(*events):
    records = [{"type": "hand_start", "street": "preflop", "partial": False}]
    records.extend(deepcopy(events))
    for seq, event in enumerate(records, 1):
        event.update(seq=seq, frame=seq)
    return records


def weight(result, cards, seat="A"):
    target = frozenset(cards)
    return next(w for combo, w in result["ranges"][seat] if frozenset(combo) == target)


class TestRangeLines(unittest.TestCase):
    hole = ["As", "Kd"]

    def test_call_then_raise_keeps_both_observations_and_multiplies_tail(self):
        events = complete(action("A", "call"), action("A", "raise"))
        result = model.build(self.hole, [], ["A"], events)
        line = result["assumptions"]["A"]["actions"]
        self.assertEqual([e["action"] for e in line], ["call", "raise"])
        self.assertEqual([e["seq"] for e in line], [2, 3])
        self.assertEqual([e["frame"] for e in line], [2, 3])
        self.assertEqual(weight(result, ["7h", "2d"]), 0.25**2)

    def test_check_then_raise_records_check_without_a_weight_penalty(self):
        board = ["Qh", "8h", "2c"]
        events = complete(
            {"type": "street", "street": "flop", "board": board},
            action("A", "check", "flop"),
            action("B", "bet", "flop"),
            action("A", "raise", "flop"),
        )
        result = model.build(self.hole, board, ["A"], events)
        self.assertEqual(
            [e["action"] for e in result["assumptions"]["A"]["actions"]],
            ["check", "raise"],
        )
        self.assertEqual(weight(result, ["7s", "3d"]), 0.25)
        self.assertEqual(weight(result, ["Jh", "Th"]), 1)

    def test_uninterrupted_raise_levels_include_same_players_later_raises(self):
        events = complete(
            action("ME", "blind", certainty="observed"),
            action("B", "post_blind", certainty="observed"),
            action("A", "raise"),
            action("B", "raise"),
            action("A", "raise"),
            action("B", "raise"),
        )
        result = model.build(self.hole, [], ["A", "B"], events)
        self.assertEqual(
            [e["group"] for e in result["assumptions"]["A"]["actions"]],
            ["open", "4bet"],
        )
        self.assertEqual(
            [e["group"] for e in result["assumptions"]["B"]["actions"]],
            ["3bet", "5bet+"],
        )
        self.assertEqual(weight(result, ["Qh", "Qs"]), 1)
        self.assertEqual(weight(result, ["Jh", "Th"]), 0.25)

    def test_recorded_service_gap_preserves_known_three_bet_and_weights(self):
        results = []
        for interrupted in (False, True):
            hand = history.HandHistory("range-lines:service-gap", ["Qd", "Td"])
            snapshot = real_frame(at_start=True)
            hand.observe(snapshot)
            self.assertIs(hand.events[0]["partial"], False)
            snapshot["seats"]["ME"].update(stack=88000, bet=12000)
            hand.observe(snapshot)
            if interrupted:
                hand.record(
                    "gap",
                    snapshot["time"],
                    reason="decision_stale_after_ranges",
                    certainty="unknown",
                )
            snapshot["seats"]["TR"].update(stack=126500, bet=57500)
            hand.observe(snapshot)
            result = model.build(["Qd", "Td"], [], ["TR"], hand.events)
            applied = result["assumptions"]["TR"]["actions"][0]
            observed = next(
                e
                for e in hand.events
                if e["type"] == "action" and e.get("seat") == "TR"
            )
            with self.subTest(interrupted=interrupted):
                self.assertEqual(applied["group"], "3bet")
                for field in ("seq", "frame", "to", "amount", "sizing"):
                    self.assertEqual(applied[field], observed[field])
            results.append(result)
        self.assertEqual(results[0]["ranges"], results[1]["ranges"])
        self.assertEqual(weight(results[1], ["Jh", "Th"], "TR"), 0.25)

    def test_service_gap_without_street_preserves_known_raise_order(self):
        events = complete(
            action("A", "raise"),
            {"type": "gap", "reason": "decision_stale_after_ranges"},
            action("B", "raise"),
        )
        result = model.build(self.hole, [], ["A", "B"], events)
        self.assertEqual(result["assumptions"]["A"]["actions"][0]["group"], "open")
        self.assertEqual(result["assumptions"]["B"]["actions"][0]["group"], "3bet")

    def test_prior_gap_keeps_prior_open_and_makes_later_raise_order_unknown(self):
        for reason in (
            "ambiguous_actions",
            "unread_board",
            "decision_stale_after_ranges_extra",
            None,
        ):
            events = complete(
                action("A", "raise"),
                {"type": "gap", "street": "preflop", "reason": reason},
                action("B", "raise"),
            )
            result = model.build(self.hole, [], ["A", "B"], events)
            with self.subTest(reason=reason):
                self.assertEqual(
                    result["assumptions"]["A"]["actions"][0]["group"], "open"
                )
                self.assertEqual(
                    result["assumptions"]["B"]["actions"][0]["group"],
                    "raise_order_unknown",
                )
                self.assertEqual(weight(result, ["Jh", "Th"], "B"), 1)

    def test_service_gap_cannot_restore_unknown_raise_order(self):
        gap = {
            "type": "gap",
            "street": "preflop",
            "reason": "decision_stale_after_ranges",
        }
        partial = complete(action("A", "raise"), gap, action("B", "raise"))
        partial[0]["partial"] = True
        real_gap = complete(
            action("A", "raise"),
            {"type": "gap", "street": "preflop", "reason": "ambiguous_actions"},
            gap,
            action("B", "raise"),
        )
        missing = complete(action("A", "raise"), gap, action("B", "raise"))
        for event in missing[2:]:
            event["seq"] += 1
        for cause, events in (
            ("partial", partial),
            ("gap", real_gap),
            ("seq", missing),
        ):
            with self.subTest(cause=cause):
                result = model.build(self.hole, [], ["B"], events)
                self.assertEqual(
                    result["assumptions"]["B"]["actions"][0]["group"],
                    "raise_order_unknown",
                )
                self.assertEqual(weight(result, ["Jh", "Th"], "B"), 1)

    def test_postflop_service_gap_keeps_weights_and_action_metadata(self):
        board = ["Qh", "8h", "2c"]
        events = complete(
            {"type": "street", "street": "flop", "board": board},
            action("A", "check", "flop"),
            {"type": "range_prediction", "street": "flop"},
            action("A", "raise", "flop", to=12000, amount=12000, sizing={"bb": 2000}),
        )
        before = model.build(self.hole, board, ["A"], events)
        events[3].update(type="gap", reason="decision_stale_after_ranges")
        after = model.build(self.hole, board, ["A"], events)
        self.assertEqual(after, before)
        applied = after["assumptions"]["A"]["actions"][-1]
        self.assertEqual(applied["group"], "made_or_draw")
        for field in ("seq", "frame", "to", "amount", "sizing"):
            self.assertEqual(applied[field], events[-1][field])

    def test_partial_start_unknown_contribution_and_missing_start_are_conservative(
        self,
    ):
        partial = complete(action("B", "raise"), action("A", "raise"))
        partial[0]["partial"] = True
        unknown = complete(
            action("B", "contribution", certainty="unknown"), action("A", "raise")
        )
        missing = [action("B", "raise", seq=5), action("A", "raise", seq=6)]
        for events in (partial, unknown, missing):
            with self.subTest(events=events):
                result = model.build(self.hole, [], ["A"], events)
                self.assertEqual(
                    result["assumptions"]["A"]["actions"][0]["group"],
                    "raise_order_unknown",
                )
                self.assertEqual(weight(result, ["Jh", "Th"]), 1)

    def test_missing_sequence_records_do_not_prove_raise_level(self):
        events = complete(action("B", "raise"), action("A", "raise"))
        events[-1]["seq"] += 1
        result = model.build(self.hole, [], ["A"], events)
        self.assertEqual(
            result["assumptions"]["A"]["actions"][0]["group"], "raise_order_unknown"
        )

    def test_first_numeric_sequence_cannot_hide_missing_earlier_records(self):
        events = [
            {"type": "hand_start", "street": "preflop", "partial": False},
            action("A", "raise", seq=5, frame=2),
        ]
        result = model.build(self.hole, [], ["A"], events)
        self.assertEqual(
            result["assumptions"]["A"]["actions"][0]["group"], "raise_order_unknown"
        )

    def test_legacy_raises_without_action_order_do_not_claim_raise_level(self):
        for records in (
            [action("A", "raise")],
            [action("A", "raise", frame=2), action("B", "raise", frame=2)],
        ):
            events = [{"type": "hand_start", "street": "preflop", "partial": False}]
            events.extend(records)
            with self.subTest(records=records):
                result = model.build(self.hole, [], ["A", "B"], events)
                self.assertEqual(
                    result["assumptions"]["A"]["actions"][0]["group"],
                    "raise_order_unknown",
                )

    def test_legacy_separate_frames_can_preserve_a_complete_raise_order(self):
        events = [
            {"type": "hand_start", "street": "preflop", "partial": False},
            action("B", "raise", frame=2),
            action("A", "raise", frame=3),
        ]
        result = model.build(self.hole, [], ["A"], events)
        self.assertEqual(result["assumptions"]["A"]["actions"][0]["group"], "3bet")

    def test_missing_identity_is_recorded_and_does_not_invent_raise_order(self):
        missing = action(None, "raise")
        events = complete(missing, action("A", "raise"))
        result = model.build(self.hole, [], ["A"], events)
        self.assertIn("identity_unknown", str(result["assumptions"]["A"]["skipped"]))
        self.assertEqual(
            result["assumptions"]["A"]["actions"][0]["group"], "raise_order_unknown"
        )

    def test_untrusted_observations_do_not_narrow_a_range(self):
        events = complete(
            action("A", "raise", certainty="unknown"),
            action("A", "contribution", certainty="unknown"),
        )
        result = model.build(self.hole, [], ["A"], events)
        self.assertEqual(result["assumptions"]["A"]["actions"], [])
        self.assertTrue(all(w == 1 for _, w in result["ranges"]["A"]))

    def test_duplicate_seq_identity_is_removed_but_distinct_actions_remain(self):
        events = complete(action("A", "call"), action("A", "call"))
        duplicate = deepcopy(events[1])
        duplicate["seq"] = float(duplicate["seq"])
        events.insert(2, duplicate)
        result = model.build(self.hole, [], ["A"], events)
        self.assertEqual(len(result["assumptions"]["A"]["actions"]), 2)
        self.assertEqual(weight(result, ["7h", "2d"]), 0.25**2)

    def test_legacy_duplicate_signature_includes_frame(self):
        events = [
            action("A", "call", frame=2),
            action("A", "call", frame=2),
            action("A", "call", frame=3),
        ]
        result = model.build(self.hole, [], ["A"], events)
        self.assertEqual(len(result["assumptions"]["A"]["actions"]), 2)

    def test_real_qdtd_hand_retains_raise_without_claiming_known_raise_order(self):
        hand = history.HandHistory("range-lines:1", ["Qd", "Td"])
        hand.observe(real_frame())
        snapshot = real_frame()
        snapshot["seats"]["ME"].update(stack=88000, bet=12000)
        hand.observe(snapshot)
        snapshot["seats"]["TR"].update(stack=126500, bet=57500)
        hand.observe(snapshot)
        result = model.build(["Qd", "Td"], [], ["TR"], hand.events)
        line = result["assumptions"]["TR"]["actions"]
        observed = next(
            e for e in hand.events if e.get("seat") == "TR" and e["type"] == "action"
        )
        self.assertEqual(observed["to"], 57500)
        self.assertEqual(line[0].get("seq"), observed["seq"])
        self.assertEqual(line[0]["group"], "raise_order_unknown")

    def test_historical_flop_never_uses_future_river_cards(self):
        flop = ["Qh", "8h", "2c"]
        river = flop + ["7s", "3d"]
        events = complete(
            {"type": "street", "street": "flop", "board": flop},
            action("A", "bet", "flop"),
        )
        result = model.build(self.hole, river, ["A"], events)
        self.assertEqual(weight(result, ["7h", "7d"]), 0.25)
        self.assertFalse(
            any(
                set(cards) & set(self.hole + river)
                for cards, _ in result["ranges"]["A"]
            )
        )

    def test_future_identity_gap_does_not_erase_current_street_evidence(self):
        flop = ["Qh", "8h", "2c"]
        events = complete(
            {"type": "street", "street": "flop", "board": flop},
            action("A", "call", "flop"),
            {"type": "gap", "street": "turn", "reason": "player_changed", "seat": "A"},
        )
        before = model.build(self.hole, flop, ["A"], events[:-1])
        after = model.build(self.hole, flop, ["A"], events)
        self.assertEqual(after, before)
        self.assertEqual(weight(after, ["7s", "3d"]), 0.25)

    def test_future_actions_and_observations_add_no_current_assumptions(self):
        flop = ["Qh", "8h", "2c"]
        turn = flop + ["7s"]
        for future in (
            action("A", "call", "turn", sizing={"to": 100}),
            {"type": "street", "street": "turn", "board": turn},
            {"type": "snapshot", "street": "turn", "board": turn},
            {"type": "hand_start", "street": "turn", "partial": True},
        ):
            events = complete(
                {"type": "street", "street": "flop", "board": flop},
                action("A", "call", "flop"),
                future,
            )
            with self.subTest(future=future):
                before = model.build(self.hole, flop, ["A"], events[:-1])
                self.assertEqual(model.build(self.hole, flop, ["A"], events), before)

    def test_future_boundary_keeps_prior_diagnostics_and_excludes_later_old_streets(
        self,
    ):
        flop = ["Qh", "8h", "2c"]
        events = complete(
            {"type": "street", "street": "flop", "board": flop},
            action("A", "raise", "preflop"),
            action("A", "call", "flop"),
            {"type": "street", "street": "turn", "board": flop + ["7s"]},
            action("A", "raise", "flop"),
        )
        before = model.build(self.hole, flop, ["A"], events[:4])
        after = model.build(self.hole, flop, ["A"], events)
        self.assertEqual(after, before)
        self.assertEqual(len(after["assumptions"]["A"]["skipped"]), 1)
        self.assertEqual(
            after["assumptions"]["A"]["skipped"][0]["reason"], "unsupported_chronology"
        )

    def test_board_itself_can_mark_future_boundary_without_street_metadata(self):
        flop = ["Qh", "8h", "2c"]
        events = complete(
            {"type": "street", "street": "flop", "board": flop},
            action("A", "call", "flop"),
            {"type": "snapshot", "board": flop + ["7s"]},
            action("A", "raise", "flop"),
        )
        before = model.build(self.hole, flop, ["A"], events[:3])
        self.assertEqual(model.build(self.hole, flop, ["A"], events), before)

    def test_real_turn_identity_gap_on_previous_street_excludes_the_whole_future_frame(
        self,
    ):
        hole, flop = ["Qd", "Td"], ["3c", "3h", "Kd"]
        hand = history.HandHistory("range-lines:2", hole)
        snapshot = real_frame(board=flop)
        for record in snapshot["seats"].values():
            record["bet"] = 0
        hand.observe(snapshot)
        snapshot["seats"]["ME"].update(stack=88000, bet=12000)
        hand.observe(snapshot)
        snapshot["seats"]["TR"].update(stack=170000, bet=12000)
        hand.observe(snapshot)
        before = model.build(hole, flop, ["TR"], hand.events)

        snapshot["board"] = flop + ["5s"]
        snapshot["seats"]["TR"].update(name="Other player", stack=55555)
        for record in snapshot["seats"].values():
            record["bet"] = 0
        later = hand.observe(snapshot)
        identity_gap = next(e for e in later if e.get("reason") == "player_changed")
        turn = next(e for e in later if e["type"] == "street")
        self.assertEqual(identity_gap["street"], "flop")
        self.assertEqual(identity_gap["frame"], turn["frame"])
        self.assertEqual(model.build(hole, flop, ["TR"], hand.events), before)

    def test_real_unread_board_gap_does_not_erase_confirmed_call_in_the_same_frame(
        self,
    ):
        hole, flop = ["Qd", "Td"], ["3c", "3h", "Kd"]
        hand = history.HandHistory("range-lines:3", hole)
        snapshot = real_frame(board=flop)
        for record in snapshot["seats"].values():
            record["bet"] = 0
        hand.observe(snapshot)
        snapshot["seats"]["ME"].update(stack=88000, bet=12000)
        hand.observe(snapshot)
        snapshot["seats"]["TR"].update(stack=170000, bet=12000)
        hand.observe(snapshot)
        before = model.build(hole, flop, ["TR"], hand.events)
        self.assertEqual(before["assumptions"]["TR"]["actions"][0]["action"], "call")

        for unread in (flop + ["?s"], flop + [flop[0]]):
            with self.subTest(unread=unread):
                snapshot["board"] = unread
                later = hand.observe(snapshot)
                gap = next(e for e in later if e.get("reason") == "unread_board")
                self.assertEqual(
                    gap["frame"], before["assumptions"]["TR"]["actions"][0]["frame"]
                )
                self.assertEqual(model.build(hole, flop, ["TR"], hand.events), before)

    def test_incompatible_longer_board_cannot_mark_a_future_frame(self):
        flop = ["Qh", "8h", "2c"]
        events = complete(
            {"type": "street", "street": "flop", "board": flop},
            action("A", "call", "flop"),
        )
        before = model.build(self.hole, flop, ["A"], events)
        events.append(
            {
                "type": "snapshot",
                "seq": 4,
                "frame": events[-1]["frame"],
                "board": ["Qc", "8h", "2c", "7s"],
            }
        )
        self.assertEqual(model.build(self.hole, flop, ["A"], events), before)

    def test_missing_or_incompatible_historical_board_skips_narrowing(self):
        river = ["Qh", "8h", "2c", "7s", "3d"]
        for history_board in (None, ["Qc", "8h", "2c"]):
            events = complete(action("A", "bet", "flop"))
            if history_board:
                events.insert(
                    1, {"type": "street", "street": "flop", "board": history_board}
                )
            with self.subTest(history_board=history_board):
                result = model.build(self.hole, river, ["A"], events)
                self.assertTrue(all(w == 1 for _, w in result["ranges"]["A"]))
                self.assertIn(
                    "board_unknown", str(result["assumptions"]["A"]["skipped"])
                )

    def test_tail_floor_survives_long_lines_for_every_existing_profile(self):
        events = complete(*(action("A", "call") for _ in range(5)))
        for profile, tail in opponent_ranges.TAIL.items():
            with self.subTest(profile=profile):
                result = model.build(self.hole, [], ["A"], events, {"A": profile})
                self.assertAlmostEqual(weight(result, ["7h", "2d"]), tail**2)
                assumptions = result["assumptions"]["A"]
                self.assertAlmostEqual(assumptions["min_weight"], tail**2)
                self.assertEqual(assumptions["tail"], tail)
                self.assertFalse(assumptions["calibrated"])
                self.assertEqual(assumptions["model"], "sequential-actions-v2")

    def test_identity_replacement_prevents_combining_old_and_new_players(self):
        events = complete(
            action("A", "raise", name="Old"),
            {
                "type": "gap",
                "street": "preflop",
                "reason": "player_changed",
                "seat": "A",
            },
            action("A", "call", name="New"),
        )
        result = model.build(self.hole, [], ["A"], events)
        self.assertEqual(result["assumptions"]["A"]["actions"], [])
        self.assertTrue(all(w == 1 for _, w in result["ranges"]["A"]))
        self.assertIn("identity_unknown", str(result["assumptions"]["A"]["skipped"]))

    def test_identity_gap_alone_still_explains_why_seat_evidence_is_unknown(self):
        events = complete(
            {
                "type": "gap",
                "street": "preflop",
                "reason": "player_changed",
                "seat": "A",
            }
        )
        result = model.build(self.hole, [], ["A"], events)
        self.assertIn("identity_unknown", str(result["assumptions"]["A"]["skipped"]))

    def test_street_observation_also_prevents_earlier_street_actions(self):
        board = ["Qh", "8h", "2c"]
        events = complete(
            {"type": "street", "street": "flop", "board": board},
            action("A", "raise", "preflop"),
        )
        result = model.build(self.hole, board, ["A"], events)
        self.assertEqual(result["assumptions"]["A"]["actions"], [])
        self.assertIn(
            "unsupported_chronology", str(result["assumptions"]["A"]["skipped"])
        )

    def test_reversed_or_future_streets_are_skipped_without_reordering(self):
        board = ["Qh", "8h", "2c"]
        events = complete(
            action("A", "bet", "flop"),
            action("A", "raise", "preflop"),
            action("A", "bet", "turn"),
        )
        result = model.build(self.hole, board, ["A"], events)
        self.assertEqual(len(result["assumptions"]["A"]["actions"]), 1)
        self.assertIn(
            "unsupported_chronology", str(result["assumptions"]["A"]["skipped"])
        )

    def test_sizing_is_copied_only_as_diagnostic_and_inputs_are_not_mutated(self):
        events = complete(action("A", "raise", sizing={"to": 30, "ratio": 0.5}))
        profiles, positions = {"A": "unknown"}, {"A": "BTN"}
        inputs = deepcopy((self.hole, [], ["A"], events, profiles, positions))
        baseline = opponent_ranges.build(self.hole, [], ["A"], events)
        result = model.build(self.hole, [], ["A"], events, profiles, positions, 9)
        self.assertEqual((self.hole, [], ["A"], events, profiles, positions), inputs)
        assumptions = result["assumptions"]["A"]
        self.assertEqual(assumptions["position"], "BTN")
        self.assertEqual(assumptions["table_size"], 9)
        self.assertEqual(assumptions["combos"], 1225)
        self.assertEqual(assumptions["actions"][0].get("sizing"), events[-1]["sizing"])
        assumptions["actions"][0]["sizing"]["to"] = 999
        self.assertEqual(events[-1]["sizing"]["to"], 30)
        self.assertEqual(baseline, opponent_ranges.build(self.hole, [], ["A"], events))
        self.assertEqual(opponent_ranges.VERSION, "soft-actions-v2")

    def test_different_sizing_metadata_never_changes_weights(self):
        events = complete(action("A", "raise", sizing={"to": 30, "ratio": 0.5}))
        before = model.build(self.hole, [], ["A"], events)
        events[-1]["sizing"] = {"to": 30000, "ratio": None}
        after = model.build(self.hole, [], ["A"], events)
        self.assertEqual(before["ranges"], after["ranges"])

    def test_financial_amounts_are_preserved_with_independent_sizing_metadata(self):
        events = complete(
            action("A", "raise", to=12000, amount=11000, sizing={"pot_before": 3000})
        )
        result = model.build(self.hole, [], ["A"], events)
        applied = result["assumptions"]["A"]["actions"][0]
        self.assertEqual(applied.get("to"), 12000)
        self.assertEqual(applied.get("amount"), 11000)
        self.assertEqual(applied["sizing"], {"pot_before": 3000})
        applied["sizing"]["pot_before"] = 999
        self.assertEqual(events[-1]["sizing"], {"pot_before": 3000})

    def test_obsolete_time_budget_is_not_accepted(self):
        with self.assertRaisesRegex(TypeError, "time_budget"):
            model.build(
                self.hole, [], ["A"], complete(action("A", "call")), time_budget=None
            )

    def test_default_keeps_the_same_complete_action_line_on_repeated_builds(self):
        first = model.build(self.hole, [], ["A"], complete(action("A", "call")))
        second = model.build(self.hole, [], ["A"], complete(action("A", "call")))
        self.assertEqual(first, second)

    def test_exact_default_weights_and_metadata_match_pre_refactor_fingerprints(self):
        hole, board, seats, events = board_line()
        ordered = (hole, board, seats, complete(*events))
        for case, expected in (
            (
                real_qdtd(),
                "9dd39e08e89be9ed751e28f71835ffd674f91a21428dee90b419f15e684e8c57",
            ),
            (
                ordered,
                "dc8bfd05f10f3636028f98589dc52a40a95b7ac8d9369ab31e8ec12946a0afa5",
            ),
        ):
            with self.subTest(board=case[1]):
                result = model.build(
                    *case, profiles={"A": "nit"}, positions={"A": "BTN"}
                )
                encoded = json.dumps(result, sort_keys=True, separators=(",", ":"))
                self.assertEqual(hashlib.sha256(encoded.encode()).hexdigest(), expected)

    def test_invalid_cards_or_seats_follow_baseline_validation(self):
        for hole, board, seats in (
            (["As", "As"], [], ["A"]),
            (self.hole, ["?h", "8d", "2h"], ["A"]),
            (self.hole, ["Qh"], ["A"]),
            (self.hole, [], ["ME"]),
            (self.hole, [], ["A", "A"]),
        ):
            with self.subTest(hole=hole, board=board, seats=seats):
                with self.assertRaises(ValueError):
                    model.build(hole, board, seats, [])
