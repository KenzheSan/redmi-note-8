"""Sequential ranges require a full, current accepted hand prefix."""

import gzip
import json
import unittest
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace

from pokerbot.poker import history, opponent_ranges, range_lines, range_policy
from tests.test_history import frame, seat


def complete_hand():
    hand = history.HandHistory("sequential:1", ["Ad", "Qc"])
    snapshots = [
        frame(
            {"ME": seat(995, 5), "TR": seat(990, 10)}, pot=15, actor="ME", at_start=True
        ),
        frame({"ME": seat(970, 30), "TR": seat(990, 10)}, pot=40, actor="TR"),
        frame({"ME": seat(970, 30), "TR": seat(970, 30)}, pot=60, actor=None),
        frame(
            {"ME": seat(970, 0), "TR": seat(970, 0)},
            pot=60,
            actor="TR",
            board=["Ah", "7d", "2c"],
        ),
        frame(
            {"ME": seat(970, 0), "TR": seat(950, 20)},
            pot=80,
            actor="ME",
            board=["Ah", "7d", "2c"],
        ),
    ]
    for index, snapshot in enumerate(snapshots):
        snapshot.update(
            bb=10, dealer="ME", seat_order=["ME", "TR"], time=f"frame-{index}"
        )
        hand.observe(snapshot)
    return hand


def choose(hand, **changes):
    options = dict(
        hole=hand.hole,
        board=hand.previous["board"],
        opponents=["TR"],
        positions={"TR": "BB"},
        observed_at=hand.previous["time"],
    )
    options.update(changes)
    return range_policy.evaluate(hand, **options)


class TestRangePolicy(unittest.TestCase):
    def test_complete_real_history_prefix_selects_v2(self):
        hand = complete_hand()
        self.assertFalse(hand.partial)
        self.assertFalse([e for e in hand.events if e["type"] == "gap"])
        result = choose(hand)
        self.assertEqual(result["selected_version"], range_lines.VERSION)
        self.assertEqual(result["reasons"], ["complete_current_history"])

    def test_partial_or_any_real_gap_falls_back(self):
        for reason in (
            None,
            "unknown_action",
            "unread_board",
            "player_changed",
            "decision_stale_after_equity",
        ):
            with self.subTest(reason=reason):
                hand = complete_hand()
                if reason is None:
                    hand.partial = True
                else:
                    hand.record("gap", "now", reason=reason, diagnostic_only=True)
                self.assertEqual(
                    choose(hand)["selected_version"], opponent_ranges.VERSION
                )

    def test_only_neutral_legacy_gap_does_not_disable_v2(self):
        hand = complete_hand()
        hand.record("gap", "now", reason="decision_stale_after_ranges")
        self.assertEqual(choose(hand)["selected_version"], range_lines.VERSION)

    def test_current_frame_actor_positions_and_roster_are_required(self):
        for changes in (
            dict(observed_at=None),
            dict(observed_at="old"),
            dict(hole=["Ac", "Qd"]),
            dict(board=["Ah", "8d", "2c"]),
            dict(positions={}),
            dict(opponents=["TR", "TL"]),
        ):
            with self.subTest(changes=changes):
                self.assertEqual(
                    choose(complete_hand(), **changes)["selected_version"],
                    opponent_ranges.VERSION,
                )
        hand = complete_hand()
        hand.previous["actor"] = "TR"
        self.assertEqual(choose(hand)["selected_version"], opponent_ranges.VERSION)

    def test_missing_or_corrupted_sequence_and_future_evidence_are_refused(self):
        for change in ("seq", "street", "board", "action", "reveal", "start"):
            with self.subTest(change=change):
                hand = complete_hand()
                if change == "seq":
                    del hand.events[2]
                elif change == "street":
                    hand.events[-1]["street"] = "river"
                elif change == "board":
                    hand.events[-1]["board"].append("8h")
                elif change == "action":
                    next(e for e in hand.events if e["type"] == "action")[
                        "certainty"
                    ] = "unknown"
                elif change == "start":
                    hand.events[0]["partial"] = True
                else:
                    hand.record("shown_cards", "now", seat="TR", cards=["As", "Kd"])
                self.assertEqual(
                    choose(hand)["selected_version"], opponent_ranges.VERSION
                )

    def test_kto_live_partial_prefix_keeps_the_working_model(self):
        with gzip.open(
            Path(__file__).parent / "fixtures" / "kto-money-prefix.json.gz", "rt"
        ) as source:
            events = json.load(source)["events"]
        snapshot = next(e for e in reversed(events) if e["type"] == "snapshot")
        start = next(e for e in events if e["type"] == "hand_start")
        hand = SimpleNamespace(
            events=events,
            previous=snapshot,
            hole=start["hole"],
            partial=start["partial"],
        )
        result = choose(hand)
        self.assertEqual(result["selected_version"], opponent_ranges.VERSION)
        self.assertIn("partial_history", result["reasons"])

    def test_selection_does_not_mutate_the_hand(self):
        hand = complete_hand()
        before = deepcopy(hand.events)
        choose(hand)
        self.assertEqual(before, hand.events)

    def test_regressing_frame_or_second_hand_start_does_not_select_v2(self):
        for change in ("frame", "start"):
            hand = complete_hand()
            if change == "frame":
                hand.events[-1]["frame"] = 1
            else:
                hand.record("hand_start", "now", hole=hand.hole, partial=False)
            self.assertEqual(choose(hand)["selected_version"], opponent_ranges.VERSION)
