"""Local action evidence from partial hands; never a rate of all opportunities."""

import gzip
import json
import unittest
from copy import deepcopy
from pathlib import Path

from pokerbot.poker import history, opponent_actions, players, session_report
from tests.test_history import frame, rounded, seat


def live_hand():
    path = Path(__file__).parent / "fixtures" / "opponent-actions-20261109.json.gz"
    return json.loads(gzip.decompress(path.read_bytes()))


def fragment(action="bet", **fields):
    """The two labelled frames around Oleg's 90000 turn bet in 4beb8d2eef5a:6."""
    return [
        {
            "type": "hand_start",
            "seq": 1,
            "partial": True,
            "hand_id": "s:1",
            "players": {"BL": {"label": "oleg"}},
        },
        {
            "type": "snapshot",
            "seq": 47,
            "frame": 14,
            "street": "turn",
            "board": ["7s", "5h", "Td", "2c"],
            "seats": {"ME": {"cards": True}, "BL": {"label": "oleg", "cards": True}},
        },
        {
            "type": "action",
            "seq": 48,
            "frame": 15,
            "street": "turn",
            "seat": "BL",
            "action": action,
            "certainty": "inferred",
            "amount": 90000,
            "to": 90000,
            **fields,
        },
        {
            "type": "snapshot",
            "seq": 50,
            "frame": 15,
            "street": "turn",
            "board": ["7s", "5h", "Td", "2c"],
            "seats": {"ME": {"cards": True}, "BL": {"label": "oleg", "cards": True}},
        },
        {"type": "hand_end", "seq": 79, "finished": True, "partial": True},
    ]


def hand_with_intermediate_label(label, deferred):
    """A changed TR label can collide with TL without producing a snapshot."""
    hand = history.HandHistory("s:duplicate", ["Ac", "Js"])
    snapshot = frame(
        {
            "ME": seat(10000, 0),
            "TL": dict(seat(10000, 0), label="moon"),
            "TR": dict(seat(10000, 0), label="zeta"),
        },
        board=["7d", "Jd", "Ts"],
        pot=1000,
        actor="TR",
    )
    hand.observe(snapshot)
    snapshot = deepcopy(snapshot)
    snapshot.update(pot=3000 if deferred else 1500, actor=None)
    snapshot["seats"]["TR"].update(
        stack=None if deferred else 9500, bet=500, label=label
    )
    intermediate = hand.observe(snapshot)
    snapshot = deepcopy(snapshot)
    snapshot.update(pot=1500, actor="TL")
    snapshot["seats"]["TR"].update(stack=9500, label="zeta")
    hand.observe(snapshot)
    snapshot = deepcopy(snapshot)
    snapshot["seats"]["TL"].update(cards=False, badge="fold")
    hand.observe(snapshot)
    hand.finish("new_hand", "later")
    return hand, intermediate


def hand_with_joining_label(label, deferred, clear_label=True):
    """A new TR seat appears while TL's bet is still counting up."""
    hand = history.HandHistory("s:joined", ["Ac", "Js"])
    snapshot = frame(
        {"ME": seat(10000, 0), "TL": dict(seat(10000, 0), label="moon")},
        board=["7d", "Jd", "Ts"],
        pot=1000,
        actor="TL",
    )
    hand.observe(snapshot)
    snapshot = deepcopy(snapshot)
    snapshot.update(pot=1500, actor=None)
    snapshot["seats"]["TL"].update(stack=9000 if deferred else 9500, bet=500)
    snapshot["seats"]["TR"] = dict(seat(10000, 0), label=label)
    intermediate = hand.observe(snapshot)
    snapshot = deepcopy(snapshot)
    snapshot.update(pot=2000, actor="TL")
    snapshot["seats"]["TL"].update(stack=9000, bet=1000)
    if clear_label:
        snapshot["seats"]["TR"]["label"] = None
    hand.observe(snapshot)
    snapshot = deepcopy(snapshot)
    for name in ("TL", "TR"):
        snapshot["seats"][name].update(cards=False, badge="fold")
    hand.observe(snapshot)
    hand.finish("new_hand", "later")
    return hand, intermediate


class TestCollectObservedActions(unittest.TestCase):
    def test_duplicate_label_from_seat_joined_stays_ambiguous_without_snapshot(self):
        for deferred in (False, True):
            with self.subTest(deferred=deferred):
                hand, intermediate = hand_with_joining_label("moon", deferred)
                self.assertEqual(
                    any(e["type"] == "snapshot" for e in intermediate), not deferred
                )
                self.assertTrue(
                    any(
                        e["type"] == "gap"
                        and e.get("reason") == "seat_joined"
                        and e.get("label") == "moon"
                        for e in intermediate
                    )
                )
                self.assertIn("moon", hand.ambiguous_labels)
                self.assertNotIn("TL", hand.profile_ids)
                self.assertNotIn("label:moon", opponent_actions.collect(hand.events))

    def test_unique_joined_label_does_not_exclude_the_existing_player(self):
        hand, intermediate = hand_with_joining_label("nova", deferred=True)
        self.assertFalse(any(e["type"] == "snapshot" for e in intermediate))
        self.assertNotIn("moon", hand.ambiguous_labels)
        row = opponent_actions.collect(hand.events)["label:moon"]["streets"]["flop"]
        self.assertEqual(row["fold"], 1)

    def test_unique_joined_player_can_accumulate_its_own_later_observations(self):
        hand, _ = hand_with_joining_label("nova", deferred=True, clear_label=False)
        self.assertNotIn("TR", hand.identity_blocked)
        row = opponent_actions.collect(hand.events)["label:nova"]["streets"]["flop"]
        self.assertEqual(row["fold"], 1)

    def test_duplicate_label_on_deferred_frame_stays_ambiguous_after_it_disappears(
        self,
    ):
        for deferred in (False, True):
            for label in ("moon", "  MOON  "):
                with self.subTest(deferred=deferred, label=label):
                    hand, intermediate = hand_with_intermediate_label(label, deferred)
                    self.assertEqual(
                        any(e["type"] == "snapshot" for e in intermediate), not deferred
                    )
                    self.assertIn("moon", hand.ambiguous_labels)
                    self.assertNotIn("TL", hand.profile_ids)
                    self.assertTrue(
                        any(
                            e["type"] == "gap"
                            and e.get("reason") == "player_changed"
                            and players.label_key(e.get("label")) == "moon"
                            for e in intermediate
                        )
                    )
                    self.assertNotIn(
                        "label:moon", opponent_actions.collect(hand.events)
                    )

    def test_unique_changed_label_on_deferred_frame_keeps_other_player_identified(self):
        hand, intermediate = hand_with_intermediate_label("nova", deferred=True)
        self.assertFalse(any(e["type"] == "snapshot" for e in intermediate))
        self.assertNotIn("moon", hand.ambiguous_labels)
        row = opponent_actions.collect(hand.events)["label:moon"]["streets"]["flop"]
        self.assertEqual(row["fold"], 1)

    def test_deferred_player_change_gap_blocks_later_actions_even_if_old_label_returns(
        self,
    ):
        hand = history.HandHistory("s:1", ["Ac", "Js"])
        snapshot = frame(
            {"ME": seat(10000, 0), "TR": dict(seat(10000, 0), label="moon")},
            board=["7d", "Jd", "Ts"],
            pot=1000,
            actor="TR",
        )
        hand.observe(snapshot)
        snapshot = deepcopy(snapshot)
        snapshot.update(pot=3000, actor=None)
        snapshot["seats"]["TR"].update(stack=None, bet=500, label="zeta")
        hand.observe(snapshot)
        snapshot = deepcopy(snapshot)
        snapshot.update(pot=1500, actor="ME")
        snapshot["seats"]["TR"].update(stack=9500, bet=500, label="moon")
        hand.observe(snapshot)
        snapshot = deepcopy(snapshot)
        snapshot["seats"]["TR"].update(cards=False, badge="fold")
        hand.observe(snapshot)
        hand.finish("new_hand", "later")
        self.assertIn("TR", hand.identity_blocked)
        self.assertTrue(
            any(
                e.get("reason") == "player_changed" and e["type"] == "gap"
                for e in hand.events
            )
        )
        self.assertNotIn("label:moon", opponent_actions.collect(hand.events))

    def test_sequence_keeps_rounding_from_source_snapshots_when_event_flag_is_absent(
        self,
    ):
        order = ["TL", "TR", "BR", "ME", "BL"]
        hand = history.HandHistory("s:2", ["Qd", "Td"])
        snapshot = frame(
            {name: dict(seat(400000, 0), label=name.lower()) for name in order},
            board=["Qc", "6h", "3d"],
            pot=10000,
            bb=2000,
            seat_order=order,
            actor="TL",
        )
        hand.observe(snapshot)
        snapshot = deepcopy(snapshot)
        snapshot.update(pot=60600, actor="BR")
        for name in ("TL", "TR"):
            snapshot["seats"][name].update(rounded(25300, 100), stack=374700)
        hand.observe(snapshot)
        hand.finish("new_hand", "later")
        actions = [e for e in hand.events if e["type"] == "action"]
        self.assertEqual(
            [(e["seat"], e["action"]) for e in actions], [("TL", "bet"), ("TR", "call")]
        )
        self.assertTrue(all(e.get("sequence") for e in actions))
        profiles = opponent_actions.collect(hand.events)
        for identity, action in (("label:tl", "bet"), ("label:tr", "call")):
            with self.subTest(identity=identity):
                row = profiles[identity]["streets"]["flop"]
                self.assertEqual(row[action], 1)
                self.assertEqual(row["rounded"], 1)

    def test_real_partial_hand_keeps_oleg_turn_bet_and_river_check(self):
        result = opponent_actions.collect(live_hand())
        oleg = result[players.profile_id("oleg")]
        self.assertEqual(oleg["hands"], 1)
        self.assertEqual(oleg["streets"]["turn"]["bet"], 1)
        self.assertEqual(oleg["streets"]["turn"]["rounded"], 1)
        self.assertEqual(oleg["streets"]["river"]["check"], 1)
        self.assertNotIn("ME", result)

    def test_unknown_contribution_never_becomes_call_or_fold(self):
        result = opponent_actions.collect(fragment("contribution", certainty="unknown"))
        row = result["label:oleg"]["streets"]["turn"]
        self.assertEqual(
            (row["unknown"], row["call"], row["fold"], row["bet"]), (1, 0, 0, 0)
        )

    def test_untrusted_action_stays_unknown(self):
        row = opponent_actions.collect(fragment(certainty="unknown"))["label:oleg"][
            "streets"
        ]["turn"]
        self.assertEqual((row["unknown"], row["bet"]), (1, 0))

    def test_rounded_type_does_not_prove_exact_size(self):
        sample = opponent_actions.collect(fragment(rounded=True))["label:oleg"]
        self.assertEqual(
            (sample["streets"]["turn"]["bet"], sample["streets"]["turn"]["rounded"]),
            (1, 1),
        )
        self.assertNotIn("responses", sample)

    def test_a_missing_label_on_either_frame_does_not_use_the_nickname(self):
        for index in (1, 3):
            with self.subTest(index=index):
                events = fragment()
                events[index]["seats"]["BL"] = {"name": "Олег", "cards": True}
                self.assertEqual(opponent_actions.collect(events), {})

    def test_nickname_changes_do_not_change_a_stable_label(self):
        events = fragment()
        events[1]["seats"]["BL"]["name"] = "оnер"
        events[3]["seats"]["BL"]["name"] = "Олегд"
        self.assertEqual(
            opponent_actions.collect(events)["label:oleg"]["streets"]["turn"]["bet"], 1
        )

    def test_duplicate_or_truncated_labels_do_not_identify_an_opponent(self):
        for label in ("oleg", "oleg..."):
            with self.subTest(label=label):
                events = fragment()
                for index in (1, 3):
                    events[index]["seats"]["BL"]["label"] = label
                    events[index]["seats"]["TL"] = {"label": "oleg"}
                self.assertEqual(opponent_actions.collect(events), {})

    def test_changed_label_blocks_the_seat_for_the_rest_of_the_hand(self):
        events = fragment()
        events[1]["seats"]["BL"]["label"] = "different"
        next_action = dict(events[2], seq=51, frame=16)
        next_snapshot = dict(deepcopy(events[3]), seq=52, frame=16)
        events[-1:-1] = [next_action, next_snapshot]
        self.assertEqual(opponent_actions.collect(events), {})

    def test_a_previously_shared_label_does_not_become_unique_again_in_this_hand(self):
        events = fragment()
        events[0]["players"]["TL"] = {"label": "oleg"}
        self.assertEqual(opponent_actions.collect(events), {})

    def test_an_action_needs_its_own_current_snapshot_on_the_same_board(self):
        for change in ("missing", "frame", "board", "street"):
            with self.subTest(change=change):
                events = fragment()
                if change == "missing":
                    del events[3]
                elif change == "frame":
                    events[3]["frame"] += 1
                elif change == "board":
                    events[3]["board"] = ["7s", "5h", "Td", "3c"]
                else:
                    events[3]["street"] = "river"
                self.assertEqual(opponent_actions.collect(events), {})

    def test_multiple_unordered_wagers_are_not_proven_individual_actions(self):
        events = fragment()
        for index in (0, 1, 3):
            key = "players" if index == 0 else "seats"
            events[index][key]["TL"] = {"label": "misha", "cards": True}
        events.insert(3, dict(events[2], seq=49, seat="TL", action="call"))
        result = opponent_actions.collect(events)
        self.assertEqual(result["label:oleg"]["streets"]["turn"]["unknown"], 1)
        self.assertEqual(result["label:misha"]["streets"]["turn"]["unknown"], 1)

    def test_proven_sequence_can_supply_individual_types(self):
        events = fragment(sequence=True)
        for index in (0, 1, 3):
            key = "players" if index == 0 else "seats"
            events[index][key]["TL"] = {"label": "misha", "cards": True}
        events.insert(3, dict(events[2], seq=49, seat="TL", action="call"))
        result = opponent_actions.collect(events)
        self.assertEqual(result["label:oleg"]["streets"]["turn"]["bet"], 1)
        self.assertEqual(result["label:misha"]["streets"]["turn"]["call"], 1)

    def test_repeated_identical_records_do_not_double_count(self):
        events = fragment()
        events.insert(3, deepcopy(events[2]))
        self.assertEqual(
            opponent_actions.collect(events)["label:oleg"]["streets"]["turn"]["bet"], 1
        )

    def test_conflicting_sequence_numbers_are_rejected(self):
        events = fragment()
        events.insert(3, dict(events[2], action="call"))
        self.assertEqual(opponent_actions.collect(events), {})

    def test_unfinished_hands_and_dry_run_do_not_add_accumulated_samples(self):
        for change in ("unfinished", "absent", "dry_run"):
            with self.subTest(change=change):
                events = fragment()
                if change == "unfinished":
                    events[-1]["finished"] = False
                elif change == "absent":
                    events.pop()
                else:
                    events[0]["dry_run"] = True
                self.assertEqual(opponent_actions.collect(events), {})

    def test_showdown_cards_cannot_change_earlier_action_classification(self):
        events = fragment()
        before = opponent_actions.collect(events)
        events.insert(
            -1, {"type": "shown_cards", "seq": 70, "seat": "BL", "cards": ["Jc", "Ts"]}
        )
        self.assertEqual(opponent_actions.collect(events), before)

    def test_merge_does_not_alias_or_change_its_inputs(self):
        sample = opponent_actions.collect(fragment(rounded=True))["label:oleg"]
        original = deepcopy(sample)
        merged = opponent_actions.merge(sample, sample)
        self.assertEqual((merged["hands"], merged["streets"]["turn"]["bet"]), (2, 2))
        merged["streets"]["turn"]["bet"] = 99
        self.assertEqual(sample, original)
        self.assertEqual(opponent_actions.merge({}, sample), sample)


class TestSeparateProfileEvidence(unittest.TestCase):
    def setUp(self):
        self.record = {
            "hands": 20,
            "vpip": 18,
            "pfr": 1,
            "observed_actions": {
                "hands": 3,
                "streets": {
                    "preflop": {"raise": 99},
                    "turn": {"bet": 1, "call": 2, "unknown": 3, "rounded": 1},
                },
            },
        }

    def test_postflop_evidence_does_not_include_preflop_raises(self):
        self.assertEqual(
            players.postflop_counts(self.record),
            {
                "fold": 0,
                "check": 0,
                "call": 2,
                "bet": 1,
                "raise": 0,
                "unknown": 3,
                "rounded": 1,
            },
        )

    def test_summary_distinguishes_entry_width_and_observed_actions(self):
        text = players.summary({"label:oleg": self.record})
        self.assertIn("VPIP=", text)
        self.assertIn("ставки/рейзы=1", text)
        self.assertIn("коллы=2", text)
        self.assertIn("неразобранные=3", text)
        self.assertIn("округлённые=1", text)
        self.assertIn("частота блефа неизвестна", text)

    def test_legacy_profiles_do_not_turn_absent_actions_into_a_passive_read(self):
        text = players.action_summary({"post_calls": 10, "post_aggr": 0})
        self.assertIn("наблюдений пока нет", text)
        self.assertIn("частота блефа неизвестна", text)

    def test_session_report_explains_station_as_wide_entry_separately(self):
        lines = session_report._profile_lines({"label:oleg": self.record}, fragment())
        text = "\n".join(lines)
        self.assertIn("часто входит в банк", text)
        self.assertIn("ставки/рейзы=1", text)
        self.assertIn("коллы=2", text)
        self.assertIn("частота блефа неизвестна", text)

    def test_observed_aggression_alone_does_not_reclassify_a_wide_player_as_a_bluffer(
        self,
    ):
        self.record["observed_actions"]["streets"]["turn"]["bet"] = 50
        self.assertEqual(
            players.kind({"label:oleg": self.record}, "label:oleg"), "station"
        )


if __name__ == "__main__":
    unittest.main()
