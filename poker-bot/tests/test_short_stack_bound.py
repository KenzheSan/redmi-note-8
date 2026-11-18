"""Short-stack call evidence from the saved QT turn, without future actions."""

import gzip
import json
import unittest
from copy import deepcopy
from pathlib import Path

from pokerbot.poker import call_bounds, history, players, strategy
from tests.test_history import frame, seat


def recorded_hand():
    path = Path(__file__).parent / "fixtures" / "short-stack-qt-20261109.json.gz"
    rows = json.loads(gzip.decompress(path.read_bytes()))
    decision = next(e for e in rows if e["type"] == "decision" and e["seq"] == 58)
    hand = history.HandHistory("8ebfb9ee7081:16", ["Qd", "Tc"])
    hand.events = [e for e in rows if e["seq"] <= 54]
    current = next(e for e in reversed(hand.events) if e["type"] == "snapshot")
    hand.frame, hand.street = current["frame"], current["street"]
    hand.previous = deepcopy(current)
    hand.profile_ids = players.identities(current["seats"])
    return hand, decision


def snapshots(hand):
    return [e for e in hand.events if e["type"] == "snapshot"][-2:]


def bound(hand, **changes):
    args = dict(
        hole=hand.hole,
        board=hand.previous["board"],
        opponents=["BL"],
        observed_at=hand.previous["time"],
    )
    args.update(changes)
    return call_bounds.effective_stack_upper(hand, **args)


def real_decision(pot=170500, **context):
    return strategy.decide(
        ["Qd", "Tc"],
        ["Qh", "5h", "2s", "8d"],
        9810,
        pot,
        5000,
        "BTN",
        5,
        True,
        1,
        dict(eff=None, eff_low=8746, **context),
    )


def valid_proof():
    return {
        "known": True,
        "upper": 9819,
        "hole": ["Qd", "Tc"],
        "board": ["Qh", "5h", "2s", "8d"],
        "opponents": ["BL"],
        "profiles": {"BL": "label:bot10"},
        "source_seq": 52,
        "through_seq": 54,
        "frame": 14,
    }


class TestEffectiveStackUpper(unittest.TestCase):
    def test_stack_first_animation_cannot_erase_a_larger_total_on_this_street(self):
        hand = history.HandHistory("animation:1", ["Qd", "Tc"])
        shot = frame(
            {"ME": seat(20000, 0), "BL": dict(seat(19620, 0), label="bot10")},
            board=["Qh", "5h", "2s", "8d"],
            pot=10000,
            bb=5000,
            dealer="ME",
            actor="BL",
            time="t1",
        )
        hand.observe(shot)
        shot = deepcopy(shot)
        shot["time"] = "t2"
        shot["seats"]["BL"]["stack"] = 9810
        hand.observe(shot)
        shot = deepcopy(shot)
        shot.update(time="t3", actor="ME", pot=19810)
        shot["seats"]["BL"].update(
            stack=None, stack_step=0, stack_exact=False, bet=9810
        )
        hand.observe(shot)
        self.assertFalse(any(e["type"] == "gap" for e in hand.events))
        self.assertFalse(
            any(e.get("amount_recovery", {}).get("conflicts") for e in hand.events)
        )
        self.assertIsNone(bound(hand))

    def test_amount_recovery_conflict_in_either_frame_rejects_the_bound(self):
        for index in (0, 1):
            with self.subTest(index=index):
                hand, _ = recorded_hand()
                source = snapshots(hand)[index]
                source["amount_recovery"] = {
                    "recoveries": [],
                    "conflicts": ["BL:stack:display_mismatch"],
                }
                hand.previous = deepcopy(snapshots(hand)[-1])
                self.assertIsNone(bound(hand))

    def test_production_history_conflict_cannot_replace_an_exact_20000_stack_with_9819(
        self,
    ):
        hand = history.HandHistory("conflict:1", ["Qd", "Tc"])
        shot = frame(
            {"ME": seat(20000, 80000), "BL": dict(seat(20000, 80000), label="bot10")},
            pot=160000,
            bb=5000,
            dealer="ME",
            actor="BL",
            time="t1",
        )
        hand.observe(shot)
        shot = deepcopy(shot)
        shot.update(board=["Qh", "5h", "2s"], time="t2")
        for record in shot["seats"].values():
            record["bet"] = 0
        hand.observe(shot)
        shot = deepcopy(shot)
        shot.update(board=["Qh", "5h", "2s", "8d"], time="t3")
        hand.observe(shot)
        shot = deepcopy(shot)
        shot["time"] = "t4"
        shot["seats"]["BL"].update(stack=9810, stack_step=10, stack_exact=False)
        hand.observe(shot)
        shot = deepcopy(shot)
        shot.update(time="t5", actor="ME", pot=169810)
        shot["seats"]["BL"].update(
            stack=None,
            stack_step=0,
            stack_exact=False,
            bet=9810,
            bet_step=10,
            bet_exact=False,
        )
        hand.observe(shot)
        self.assertIn(
            "BL:stack:display_mismatch",
            snapshots(hand)[0]["amount_recovery"]["conflicts"],
        )
        self.assertIsNone(bound(hand))

    def test_qt_turn_proves_upper_9819_from_the_immediately_previous_frame(self):
        hand, _ = recorded_hand()
        self.assertEqual(bound(hand), valid_proof())

    def test_partial_earlier_streets_do_not_invalidate_clean_current_frames(self):
        hand, _ = recorded_hand()
        self.assertTrue(any(e["type"] == "gap" for e in hand.events if e["seq"] < 52))
        self.assertEqual(bound(hand)["upper"], 9819)

    def test_stale_or_unaccepted_current_frame_is_rejected(self):
        for change in ("time", "frame", "actor", "raw_seats"):
            with self.subTest(change=change):
                hand, _ = recorded_hand()
                if change == "time":
                    args = {"observed_at": "later"}
                else:
                    args = {}
                    if change == "frame":
                        hand.frame += 1
                    elif change == "actor":
                        hand.previous["actor"] = "BL"
                    else:
                        hand.previous["seats"]["BL"]["bet"] += 100
                self.assertIsNone(bound(hand, **args))

    def test_changed_hole_board_or_street_is_rejected(self):
        for change in ("hole", "board", "street"):
            with self.subTest(change=change):
                hand, _ = recorded_hand()
                before, _ = snapshots(hand)
                if change == "hole":
                    self.assertIsNone(bound(hand, hole=["Qd", "Jc"]))
                elif change == "board":
                    before["board"][-1] = "9d"
                    self.assertIsNone(bound(hand))
                else:
                    before["street"] = "flop"
                    self.assertIsNone(bound(hand))

    def test_gap_or_deferred_restore_between_source_and_current_frame_is_rejected(self):
        for kind, reason in (
            ("gap", "unknown_action"),
            ("gap", "player_changed"),
            ("identity_unavailable", None),
            ("observation_restored", None),
            ("all_in_status", None),
        ):
            with self.subTest(kind=kind, reason=reason):
                hand, _ = recorded_hand()
                index = next(i for i, e in enumerate(hand.events) if e["seq"] == 53)
                hand.events[index] = {
                    "type": kind,
                    "reason": reason,
                    "seq": 53,
                    "source": "raw_deferred_frame" if kind == "all_in_status" else None,
                }
                self.assertIsNone(bound(hand))

    def test_retired_diagnostic_gap_does_not_erase_observations(self):
        hand, _ = recorded_hand()
        index = next(i for i, e in enumerate(hand.events) if e["seq"] == 53)
        hand.events[index] = {
            "type": "gap",
            "seq": 53,
            "reason": "decision_stale_after_ranges",
        }
        self.assertEqual(bound(hand)["upper"], 9819)

    def test_missing_changed_duplicate_or_blocked_identity_is_rejected(self):
        for change in ("missing", "changed", "duplicate", "blocked"):
            with self.subTest(change=change):
                hand, _ = recorded_hand()
                before, _ = snapshots(hand)
                if change == "missing":
                    before["seats"]["BL"]["label"] = None
                elif change == "changed":
                    before["seats"]["BL"]["label"] = "another"
                elif change == "duplicate":
                    before["seats"]["TR"]["label"] = "bot10"
                else:
                    hand.profile_ids.pop("BL", None)
                self.assertIsNone(bound(hand))

    def test_ambiguous_label_evidence_from_an_older_frame_is_preserved(self):
        hand, _ = recorded_hand()
        hand.ambiguous_labels.add("bot10")
        self.assertIsNone(bound(hand))

    def test_changed_participation_or_unknown_cards_is_rejected(self):
        for change in ("more", "fewer", "unknown", "contradictory_badge"):
            with self.subTest(change=change):
                hand, _ = recorded_hand()
                before, _ = snapshots(hand)
                record = before["seats"]["BL"]
                if change == "more":
                    before["seats"]["BR"]["cards"] = True
                elif change == "fewer":
                    record["cards"] = False
                elif change == "unknown":
                    record["cards"] = None
                else:
                    record["badge"] = "fold"
                self.assertIsNone(bound(hand))

    def test_all_opponents_need_a_source_upper_bound(self):
        hand, _ = recorded_hand()
        for snapshot in snapshots(hand):
            snapshot["seats"]["BR"].update(
                cards=True, badge=None, stack=None, stack_step=0, stack_exact=False
            )
        hand.previous = deepcopy(snapshots(hand)[-1])
        self.assertIsNone(bound(hand, opponents=["BL", "BR"]))

    def test_unknown_or_contradictory_amounts_do_not_prove_short_depth(self):
        for change in (
            "source_unknown",
            "bad_precision",
            "bet_too_large",
            "total_changed",
        ):
            with self.subTest(change=change):
                hand, _ = recorded_hand()
                before, current = snapshots(hand)
                if change == "source_unknown":
                    before["seats"]["BL"].update(stack=None, stack_step=0)
                elif change == "bad_precision":
                    before["seats"]["BL"]["stack_exact"] = True
                elif change == "bet_too_large":
                    current["seats"]["BL"].update(bet=20000, bet_step=1, bet_exact=True)
                else:
                    current["seats"]["BL"].update(
                        stack=9810, stack_step=10, stack_exact=False
                    )
                hand.previous = deepcopy(current)
                self.assertIsNone(bound(hand))

    def test_source_recoveries_do_not_hide_the_original_rounding(self):
        hand, _ = recorded_hand()
        before, _ = snapshots(hand)
        before["seats"]["BL"].update(stack=9810, stack_step=1, stack_exact=True)
        before["amount_recovery"] = {
            "recoveries": [{"seat": "BL", "field": "stack", "before": 9810, "step": 10}]
        }
        self.assertEqual(bound(hand)["upper"], 9819)


class TestShortStackCallPolicy(unittest.TestCase):
    def test_real_qt_turn_uses_a_proven_upper_bound_for_the_existing_short_stack_rule(
        self,
    ):
        action, why, _ = real_decision(stack_bound=valid_proof())
        self.assertEqual(action, "call")
        self.assertIn("upper", why)

    # Since 2026-11-18 a call up to 10% is not capped by a third of eff_low
    # (strategy.CHEAP_PAIR_CALL_PRICE): the real 5.4% call goes through without the proof. The proof
    # tests use a pot of 80000 (10.9%), where only the proof can lift the cap.
    DEAR = 80000

    def test_the_real_cheap_call_needs_no_proof_since_18_11(self):
        action, why, _ = real_decision()
        self.assertEqual(action, "call", why)
        self.assertNotIn("upper", why)

    def test_lower_bound_alone_does_not_prove_short_depth(self):
        self.assertEqual(real_decision(pot=self.DEAR)[0], "fold")

    def test_invalid_or_mismatched_proof_keeps_the_old_limit(self):
        for changes in (
            {"known": False},
            {"upper": True},
            {"upper": -1},
            {"upper": 8745},
            {"upper": 9500},  # a call cannot exceed the proven effective total
            {"upper": 200000},
            {"board": ["Qh", "5h", "2s"]},
            {"hole": ["Qd", "Jc"]},
            {"opponents": ["BL", "BR"]},
        ):
            with self.subTest(changes=changes):
                self.assertEqual(
                    real_decision(
                        pot=self.DEAR, stack_bound=dict(valid_proof(), **changes)
                    )[0],
                    "fold",
                )

    def test_upper_bound_does_not_authorize_an_aggressive_allin(self):
        proof = valid_proof()
        result = strategy.decide(
            proof["hole"],
            proof["board"],
            0,
            170500,
            5000,
            "BTN",
            5,
            True,
            1,
            {"eff": None, "eff_low": 8746, "stack_bound": proof},
        )
        self.assertNotEqual(result[0], "allin")

    def test_middle_pair_guard_remains_separate_from_the_affordability_exception(self):
        proof = dict(valid_proof(), hole=["Ad", "7d"], board=["7s", "5h", "Td", "2c"])
        result = strategy.decide(
            proof["hole"],
            proof["board"],
            9810,
            40000,
            5000,
            "BTN",
            5,
            True,
            1,
            {
                "eff": None,
                "eff_low": 8746,
                "stack_bound": proof,
                "villain": "station",
                "prev_street_action": "call",
            },
        )
        self.assertEqual(result[0], "fold")


if __name__ == "__main__":
    unittest.main()
