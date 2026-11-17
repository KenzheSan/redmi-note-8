"""Diagnostic first answers to observed bets, independently of complete-hand rates."""

import gzip
import json
import unittest
from copy import deepcopy
from pathlib import Path

from pokerbot.poker import bet_responses, players, session_report

BOARD = ["7d", "Jd", "Ts"]


def hand(responses=(("TL", "call"),), opponents=("TL",), sized=True):
    """Derived boundary fixture: one observed hero bet followed by adjacent frames."""
    order = ["ME", *opponents]
    seats = {n: {"cards": True, "bet": 0, "stack": 10000} for n in order}
    for n in opponents:
        seats[n]["label"] = n.lower()
    result = [
        {"type": "hand_start", "seq": 1, "partial": True, "players": deepcopy(seats)},
        {
            "type": "snapshot",
            "seq": 2,
            "frame": 1,
            "street": "flop",
            "board": BOARD,
            "seats": deepcopy(seats),
            "seat_order": order,
            "actor": "ME",
        },
    ]
    for number, (actor, action) in enumerate((("ME", "bet"), *responses), 2):
        event = {
            "type": "action",
            "seq": len(result) + 1,
            "frame": number,
            "street": "flop",
            "seat": actor,
            "action": action,
            "certainty": "inferred",
            "amount": 500,
            "to": 500,
        }
        if actor == "ME" and sized:
            event["sizing"] = {
                "known": True,
                "pot_before": 1000,
                "prior_bet": 0,
                "previous_to": 0,
            }
        result.append(event)
        seats[actor]["bet"] = 500
        if action == "fold":
            seats[actor].update(cards=False, badge="fold")
        result.append(
            {
                "type": "snapshot",
                "seq": len(result) + 1,
                "frame": number,
                "street": "flop",
                "board": BOARD,
                "seats": deepcopy(seats),
                "seat_order": order,
                "actor": order[(order.index(actor) + 1) % len(order)],
            }
        )
    result.append({"type": "hand_end", "seq": 99, "finished": True, "partial": True})
    return result


def row(events, identity="label:tl", key="flop|1/3..2/3|heads_up"):
    return bet_responses.collect(events)[identity]["responses"][key]


class TestDiagnosticBetResponses(unittest.TestCase):
    def test_partial_hand_counts_proven_call_without_financial_proof_of_response(self):
        self.assertEqual(
            bet_responses.collect(hand()).get("label:tl"),
            {
                "hands": 1,
                "responses": {
                    "flop|1/3..2/3|heads_up": {
                        "opportunities": 1,
                        "fold": 0,
                        "call": 1,
                        "raise": 0,
                        "unknown": 0,
                    }
                },
            },
        )

    def test_rounded_or_missing_size_uses_unknown_size_and_keeps_response_type(self):
        for change in ("missing", "rounded", "source_rounded"):
            with self.subTest(change=change):
                events = hand(sized=change != "missing")
                if change == "rounded":
                    events[2]["rounded"] = True
                elif change == "source_rounded":
                    events[3]["seats"]["ME"]["bet_step"] = 100
                self.assertEqual(
                    row(events, key="flop|unknown_size|heads_up")["call"], 1
                )

    def test_unanswered_or_unknown_responses_remain_unknown(self):
        for responses in ((), (("TL", "contribution"),), (("TL", "check"),)):
            with self.subTest(responses=responses):
                self.assertEqual(row(hand(responses))["unknown"], 1)

    def test_gap_expires_offer_before_later_fold(self):
        events = hand((("TL", "fold"),))
        events.insert(
            4, {"type": "gap", "seq": 4.5, "reason": "cards_disappeared", "seat": "TL"}
        )
        # All journal sequence numbers are integers; keep the inserted boundary valid.
        for index, event in enumerate(events):
            event["seq"] = index + 1
        self.assertEqual((row(events)["unknown"], row(events)["fold"]), (1, 0))

    def test_response_before_same_frame_gap_remains_unknown(self):
        events = hand()
        events.insert(
            5,
            {
                "type": "gap",
                "frame": 3,
                "street": "flop",
                "reason": "cards_disappeared",
                "seat": "TL",
            },
        )
        events[6]["seats"]["TL"]["cards"] = False
        for index, event in enumerate(events):
            event["seq"] = index + 1
        self.assertEqual((row(events)["unknown"], row(events)["call"]), (1, 0))

    def test_production_call_then_disappearing_cards_gap_is_unknown(self):
        from pokerbot.poker import history
        from tests.test_history import frame, seat

        recorded = history.HandHistory("s:gap-after-call", ["Ac", "Js"])
        snapshot = frame(
            {"ME": seat(10000, 0), "TL": dict(seat(10000, 0), label="tl")},
            board=BOARD,
            pot=1000,
            actor="ME",
            seat_order=["ME", "TL"],
            dealer="TL",
        )
        recorded.observe(snapshot)
        snapshot = deepcopy(snapshot)
        snapshot.update(pot=1500, actor="TL")
        snapshot["seats"]["ME"].update(stack=9500, bet=500)
        recorded.observe(snapshot)
        snapshot = deepcopy(snapshot)
        snapshot.update(pot=2000, actor="ME")
        snapshot["seats"]["TL"].update(stack=9500, bet=500, cards=False)
        emitted = recorded.observe(snapshot)
        recorded.finish("new_hand", "later")
        call_at = next(
            i for i, event in enumerate(emitted) if event.get("action") == "call"
        )
        gap_at = next(
            i
            for i, event in enumerate(emitted)
            if event.get("reason") == "cards_disappeared"
        )
        self.assertLess(call_at, gap_at)
        result = row(recorded.events, key="flop|unknown_size|heads_up")
        self.assertEqual((result["unknown"], result["call"]), (1, 0))

    def test_ambiguous_response_gap_requires_a_recovered_sequence(self):
        for recovered in (False, True):
            with self.subTest(recovered=recovered):
                events = hand()
                events[4]["sequence"] = recovered
                events.insert(
                    5,
                    {
                        "type": "gap",
                        "frame": 3,
                        "street": "flop",
                        "reason": "ambiguous_actions",
                        "seats": ["TL"],
                    },
                )
                for index, event in enumerate(events):
                    event["seq"] = index + 1
                self.assertEqual(
                    (row(events)["unknown"], row(events)["call"]),
                    (0, 1) if recovered else (1, 0),
                )

    def test_missing_duplicate_and_changed_labels_do_not_identify_responder(self):
        for change in ("missing", "duplicate", "changed"):
            with self.subTest(change=change):
                events = hand()
                if change == "missing":
                    events[1]["seats"]["TL"].pop("label")
                elif change == "duplicate":
                    events[0]["players"]["TR"] = {"label": "tl"}
                else:
                    events[1]["seats"]["TL"]["label"] = "other"
                self.assertEqual(bet_responses.collect(events), {})

    def test_disappearance_is_unknown_and_showdown_does_not_supply_call(self):
        events = hand(())
        snapshot = deepcopy(events[3])
        snapshot.update(seq=5, frame=3)
        snapshot["seats"]["TL"]["cards"] = False
        events[-1:-1] = [
            snapshot,
            {"type": "shown_cards", "seq": 6, "seat": "TL", "cards": ["Ac", "Ad"]},
        ]
        self.assertEqual(row(events)["unknown"], 1)

    def test_untrusted_origin_or_hero_input_without_observed_bet_is_not_an_offer(self):
        for action in ("contribution", "input_only", "untrusted"):
            events = hand()
            if action == "input_only":
                events[2]["type"] = "input_sent"
            elif action == "untrusted":
                events[2]["certainty"] = "unknown"
            else:
                events[2]["action"] = action
            self.assertEqual(bet_responses.collect(events), {})

    def test_raise_replaces_unanswered_offer_and_is_its_own_response(self):
        events = hand((("TL", "raise"), ("TR", "call")), opponents=("TL", "TR"))
        result = bet_responses.collect(events)
        self.assertEqual(
            result["label:tl"]["responses"]["flop|1/3..2/3|multiway"]["raise"], 1
        )
        self.assertEqual(
            result["label:tr"]["responses"],
            {
                "flop|unknown_size|multiway": {
                    "opportunities": 1,
                    "fold": 0,
                    "call": 1,
                    "raise": 0,
                    "unknown": 0,
                }
            },
        )

    def test_finished_validation_and_duplicate_sequence_semantics(self):
        for change in ("unfinished", "missing_end", "dry_run", "seq_conflict"):
            with self.subTest(change=change):
                events = hand()
                if change == "unfinished":
                    events[-1]["finished"] = False
                elif change == "missing_end":
                    events.pop()
                elif change == "dry_run":
                    events[2]["dry_run"] = True
                else:
                    events.insert(3, dict(events[2], action="call"))
                self.assertEqual(bet_responses.collect(events), {})
        events = hand()
        events.insert(3, deepcopy(events[2]))
        self.assertEqual(row(events)["opportunities"], 1)

    def test_unknown_seating_or_actor_cannot_start_a_proven_offer(self):
        for change in ("actor", "seat_order", "origin_still_acting"):
            with self.subTest(change=change):
                events = hand()
                if change == "actor":
                    events[3]["actor"] = None
                elif change == "seat_order":
                    events[3]["seat_order"] = ["ME", "TL", "TL"]
                else:
                    events[3]["actor"] = "ME"
                self.assertEqual(bet_responses.collect(events), {})

    def test_a_missed_orbit_does_not_turn_a_later_call_into_first_response(self):
        events = hand()
        skipped = deepcopy(events[3])
        skipped.update(actor="ME", frame=3)
        events[4]["frame"] = events[5]["frame"] = 4
        events.insert(4, skipped)
        for index, event in enumerate(events):
            event["seq"] = index + 1
        self.assertEqual((row(events)["unknown"], row(events)["call"]), (1, 0))

    def test_unknown_intervening_wager_invalidates_old_price(self):
        events = hand()
        middle = deepcopy(events[3])
        middle["frame"] = 3
        middle["seats"]["ME"]["bet"] = 750
        events[4]["frame"] = events[5]["frame"] = 4
        events[4:4] = [
            {
                "type": "action",
                "seat": "ME",
                "action": "contribution",
                "certainty": "unknown",
                "frame": 3,
                "street": "flop",
            },
            middle,
        ]
        for index, event in enumerate(events):
            event["seq"] = index + 1
        self.assertEqual((row(events)["unknown"], row(events)["call"]), (1, 0))

    def test_already_all_in_player_has_no_response_opportunity(self):
        for indicator in ("list", "state", "badge", "zero"):
            with self.subTest(indicator=indicator):
                events = hand()
                before = events[1]
                if indicator == "list":
                    before["all_in"] = ["TL"]
                elif indicator == "state":
                    before["all_in_states"] = {"TL": "all_in"}
                elif indicator == "badge":
                    before["seats"]["TL"]["badge"] = "allin"
                else:
                    before["seats"]["TL"]["stack"] = 0
                self.assertEqual(bet_responses.collect(events), {})

    def test_unhashable_event_keys_are_excluded_before_evidence_collection(self):
        for index in (1, 2, 3, 4, 5):
            for field in ("seat", "street", "frame"):
                for value in ([], {}):
                    with self.subTest(index=index, field=field, value=value):
                        events = hand()
                        events[index][field] = value
                        self.assertEqual(bet_responses.collect(events), {})

    def test_invalid_consumed_scalar_types_are_excluded(self):
        for field, value in (
            ("hand_id", ["h"]),
            ("hand_id", 7),
            ("seat", 7),
            ("street", 7),
            ("frame", 1.5),
        ):
            with self.subTest(field=field, value=value):
                events = hand()
                events[2][field] = value
                self.assertEqual(bet_responses.collect(events), {})

    def test_unhashable_gap_keys_and_seat_list_items_are_excluded(self):
        for field, value in (("seats", [{}]), ("frame", [])):
            with self.subTest(field=field):
                events = hand()
                gap = {
                    "type": "gap",
                    "frame": 3,
                    "street": "flop",
                    "reason": "ambiguous_actions",
                    "seats": ["TL"],
                }
                gap[field] = value
                events.insert(5, gap)
                for index, event in enumerate(events):
                    event["seq"] = index + 1
                self.assertEqual(bet_responses.collect(events), {})

    def test_non_dictionary_events_are_excluded_safely(self):
        for value in (None, [], "event", 3):
            with self.subTest(value=value):
                events = hand()
                events.insert(4, value)
                self.assertEqual(bet_responses.collect(events), {})

    def test_malformed_seat_containers_are_excluded_before_identity_evidence(self):
        for index, field in ((0, "players"), (1, "seats"), (3, "seats"), (5, "seats")):
            for value in (None, [], ["TL"]):
                with self.subTest(index=index, field=field, value=value):
                    events = hand()
                    events[index][field] = value
                    self.assertEqual(bet_responses.collect(events), {})

    def test_malformed_seat_records_are_excluded_before_identity_evidence(self):
        for index, field in ((0, "players"), (1, "seats"), (3, "seats")):
            for value in (None, [], "TL"):
                with self.subTest(index=index, value=value):
                    events = hand()
                    events[index][field]["TL"] = value
                    self.assertEqual(bet_responses.collect(events), {})

    def test_malformed_all_in_containers_do_not_mean_nobody_is_all_in(self):
        for field, values in (
            ("all_in", (None, "TL", {})),
            ("all_in_states", (None, [], "TL")),
        ):
            for value in values:
                with self.subTest(field=field, value=value):
                    events = hand()
                    events[1][field] = value
                    self.assertEqual(bet_responses.collect(events), {})
        events = hand()
        events.insert(2, {"type": "all_in_status", "seq": 2, "confirmed": None})
        for index, event in enumerate(events):
            event["seq"] = index + 1
        self.assertEqual(bet_responses.collect(events), {})

    def test_same_frame_unordered_bet_and_fold_do_not_prove_a_response(self):
        events = hand((("TL", "fold"),))
        # Both actions were emitted before a single capture; serialization order is not play order.
        events[4]["frame"] = 2
        events[5]["frame"] = 2
        del events[3]
        self.assertEqual(bet_responses.collect(events), {})

    def test_street_transition_expires_response_without_inventing_call(self):
        events = hand(())
        events.insert(-1, {"type": "street", "seq": 10, "street": "turn"})
        self.assertEqual(row(events)["unknown"], 1)

    def test_merge_is_bounded_and_does_not_alias(self):
        sample = bet_responses.collect(hand())["label:tl"]
        sample["responses"]["arbitrary"] = {"call": 100}
        original = deepcopy(sample)
        merged = bet_responses.merge(sample, sample)
        self.assertEqual(merged["hands"], 2)
        self.assertNotIn("arbitrary", merged["responses"])
        merged["responses"]["flop|1/3..2/3|heads_up"]["call"] = 9
        self.assertEqual(sample, original)

    def test_actual_aj_straight_hand_has_observed_call_with_unknown_size(self):
        fixture = (
            Path(__file__).parent / "fixtures" / "bet-responses-aj-20261117.json.gz"
        )
        events = json.loads(gzip.decompress(fixture.read_bytes()))
        result = bet_responses.collect(events)
        self.assertEqual(
            result["label:bot510"]["responses"]["flop|unknown_size|multiway"]["call"], 1
        )
        self.assertFalse(
            any(
                "|1/3" in key or "|>2/3|" in key
                for profile in result.values()
                for key in profile["responses"]
            )
        )


class TestDiagnosticResponseSummary(unittest.TestCase):
    def test_summary_gives_denominators_unknowns_and_evidence_limits(self):
        profile = {
            "hands": 0,
            "vpip": 0,
            "pfr": 0,
            "bet_responses": bet_responses.collect(hand(()))["label:tl"],
        }
        for text in (
            players.summary({"label:tl": profile}),
            "\n".join(session_report._profile_lines({"label:tl": profile}, hand())),
        ):
            self.assertIn("Диагностика ответов", text)
            self.assertIn("известно=0/1", text)
            self.assertIn("неизвестно=1", text)
            self.assertIn("готовность платить с худшей рукой не доказана", text)

    def test_old_profile_has_no_fabricated_payment_read(self):
        self.assertIn("наблюдений пока нет", players.bet_response_summary({}))


class TestDiagnosticResponseRuntime(unittest.TestCase):
    def test_finished_partial_hand_is_counted_once_and_dry_run_is_not_saved(self):
        from types import SimpleNamespace
        from unittest import mock

        from pokerbot.engine import observations
        from pokerbot.engine.state import HandState, SessionState

        class HistoryBoundary:
            def __init__(self):
                self.key = 1
                self.hand = SimpleNamespace(
                    events=hand(), profile_ids={}, hand_id="s:1"
                )

            def observe(self, key, hole, snapshot):
                self.key, self.hand = key, None

        for dry_run in (False, True):
            with self.subTest(dry_run=dry_run):
                session = SessionState(
                    hand=HandState(hole=("Ac", "Js"), history_id=2),
                    history=HistoryBoundary(),
                )
                with (
                    mock.patch.object(
                        observations.table, "table_layout", return_value=[]
                    ),
                    mock.patch.object(
                        observations.table, "read_history_seats", return_value={}
                    ),
                    mock.patch.object(
                        observations.table, "dealer_seat", return_value=None
                    ),
                    mock.patch.object(
                        observations.table, "acting_seat", return_value=None
                    ),
                    mock.patch.object(observations.raise_watch, "check"),
                    mock.patch.object(observations.storage, "save_players") as save,
                ):
                    for _ in range(2):
                        observations.observe_history(
                            session,
                            SimpleNamespace(),
                            SimpleNamespace(bb=500, dry_run=dry_run),
                            ["Ac", "Js"],
                            [],
                            info={"items": [], "bb": 500},
                            force=True,
                        )
                if dry_run:
                    self.assertEqual(session.players, {})
                    save.assert_not_called()
                else:
                    self.assertEqual(
                        session.players.get("label:tl", {}).get("bet_responses"),
                        bet_responses.collect(hand())["label:tl"],
                    )
                    self.assertEqual(save.call_count, 1)


if __name__ == "__main__":
    unittest.main()
