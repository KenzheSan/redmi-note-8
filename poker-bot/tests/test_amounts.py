"""Pure amount recovery; rounding/animation variants of the recorded QdTd flop."""

import unittest
from copy import deepcopy
from unittest.mock import patch

from pokerbot.poker.amounts import AmountTracker, bounds


def qdtd():
    """Recorded frame 9 amounts, with stable identities for controlled variants."""
    stacks = {"TL": 73000, "TR": 93700, "BR": 67400, "ME": 118000, "BL": 318000}
    return {
        "board": ["3d", "2d", "Js"],
        "pot": 10000,
        "pot_step": 1,
        "seats": {
            seat: {"bet": 0, "stack": stack, "name": seat, "cards": True}
            for seat, stack in stacks.items()
        },
    }


def rounded(record, field, value, step=1000):
    record.update({field: value, field + "_exact": False, field + "_step": step})


class TestBounds(unittest.TestCase):
    def test_union_of_nearest_and_truncated_integer_displays(self):
        self.assertEqual(bounds(1200, 100), (1150, 1299))
        self.assertEqual(bounds(1200000, 100000), (1150000, 1299999))
        self.assertEqual(bounds(12, 3), (11, 14))
        self.assertEqual(bounds(1237, 1), (1237, 1237))
        self.assertEqual(bounds(0, 1000), (0, 999))

    def test_malformed_values_are_not_intervals(self):
        for value, step in (
            (None, 1),
            (-1, 1),
            (True, 1),
            (12.0, 1),
            ("12", 1),
            (12, None),
            (12, 0),
            (12, -1),
            (12, True),
            (12, 1.0),
            (1250, 100),
        ):
            with self.subTest(value=value, step=step):
                self.assertIsNone(bounds(value, step))

    def test_large_magnitude_interval_uses_integer_arithmetic(self):
        step = 10**100
        self.assertEqual(
            bounds(12 * step, step), (12 * step - step // 2, 13 * step - 1)
        )


class TestAmountTracker(unittest.TestCase):
    def setUp(self):
        self.tracker = AmountTracker()
        self.base = qdtd()
        self.prior = {seat: 2000 for seat in self.base["seats"]}
        self.tracker.accept(self.base)

    def resolve(self, snapshot, prior=None):
        result, report = self.tracker.resolve(snapshot, prior)
        self.assertEqual(set(report), {"recoveries", "conflicts"})
        return result, report

    def test_exact_stack_and_accepted_total_recover_rounded_bet(self):
        frame = deepcopy(self.base)
        frame["pot"] = 20373
        frame["seats"]["ME"]["stack"] = 107627
        rounded(frame["seats"]["ME"], "bet", 10000)
        result, report = self.resolve(frame, self.prior)
        self.assertEqual(result["seats"]["ME"]["bet"], 10373)
        self.assertIs(result["seats"]["ME"]["bet_exact"], True)
        self.assertEqual(result["seats"]["ME"]["bet_step"], 1)
        self.assertEqual(report["conflicts"], [])
        self.assertEqual(len(report["recoveries"]), 1)
        recovery = report["recoveries"][0]
        self.assertEqual(
            {k: recovery[k] for k in ("seat", "field", "before", "value", "step")},
            {
                "seat": "ME",
                "field": "bet",
                "before": 10000,
                "value": 10373,
                "step": 1000,
            },
        )
        self.assertTrue(recovery["reason"])

    def test_exact_bet_and_accepted_total_recover_rounded_stack(self):
        frame = deepcopy(self.base)
        frame["seats"]["ME"]["bet"] = 10373
        rounded(frame["seats"]["ME"], "stack", 108000)
        result, report = self.resolve(frame)
        self.assertEqual(result["seats"]["ME"]["stack"], 107627)
        self.assertTrue(result["seats"]["ME"]["stack_exact"])
        self.assertEqual(report["conflicts"], [])

    def test_exact_pot_recovers_one_bet_then_its_paired_stack(self):
        frame = deepcopy(self.base)
        frame["pot"] = 20373
        rounded(frame["seats"]["ME"], "bet", 10000)
        rounded(frame["seats"]["ME"], "stack", 108000)
        result, report = self.resolve(frame, self.prior)
        self.assertEqual(result["seats"]["ME"]["bet"], 10373)
        self.assertEqual(result["seats"]["ME"]["stack"], 107627)
        self.assertEqual({r["field"] for r in report["recoveries"]}, {"bet", "stack"})
        self.assertEqual(report["conflicts"], [])

    def test_exact_bets_recover_rounded_pot(self):
        frame = deepcopy(self.base)
        frame["seats"]["ME"]["bet"] = 10373
        frame["seats"]["ME"]["stack"] = 107627
        rounded(frame, "pot", 20000)
        result, report = self.resolve(frame, self.prior)
        self.assertEqual(result["pot"], 20373)
        self.assertEqual(result["pot_step"], 1)
        self.assertEqual(report["recoveries"][0]["seat"], None)
        self.assertEqual(report["conflicts"], [])

    def test_pot_only_recovery_preserves_legacy_exact_seat_observations(self):
        tracker = AmountTracker()
        base = {
            "board": [],
            "pot": 0,
            "seats": {
                "ME": {"bet": 0, "stack": 1000, "name": "ME"},
                "A": {"bet": 0, "stack": 1000, "name": "A"},
            },
        }
        tracker.accept(base)
        frame = deepcopy(base)
        frame["seats"]["ME"]["bet"] = 550
        frame["seats"]["A"].update(bet=550, stack=0)
        frame.update(pot=1000, pot_step=1000)
        result, report = tracker.resolve(frame, {"ME": 0, "A": 0})
        self.assertEqual(result["pot"], 1100)
        self.assertEqual(result["pot_step"], 1)
        self.assertEqual(result["seats"], frame["seats"])
        self.assertEqual([item["field"] for item in report["recoveries"]], ["pot"])
        self.assertEqual(report["conflicts"], [])

    def test_missing_pot_exact_flag_is_supported_by_existing_pot_step_contract(self):
        frame = deepcopy(self.base)
        frame["pot"], frame["pot_step"] = 10000, 1000
        result, report = self.resolve(frame, self.prior)
        self.assertEqual(result["pot_step"], 1)
        self.assertEqual(report["recoveries"][0]["field"], "pot")

    def test_synthetic_m_display_recovers_without_enumerating_interval(self):
        base = deepcopy(self.base)
        base["seats"]["ME"]["stack"] = 3012345
        self.tracker.clear()
        self.tracker.accept(base)
        frame = deepcopy(base)
        frame["seats"]["ME"]["stack"] = 1777778
        rounded(frame["seats"]["ME"], "bet", 1200000, 100000)
        result, report = self.resolve(frame)
        self.assertEqual(result["seats"]["ME"]["bet"], 1234567)
        self.assertFalse(report["conflicts"])

    def test_repetition_and_accepting_rounded_fields_never_create_an_anchor(self):
        tracker = AmountTracker()
        frame = qdtd()
        rounded(frame["seats"]["ME"], "bet", 10000)
        rounded(frame["seats"]["ME"], "stack", 108000)
        for _ in range(100):
            result, report = tracker.resolve(frame)
            tracker.accept(frame)
            self.assertEqual(result, frame)
            self.assertEqual(report, {"recoveries": [], "conflicts": []})

    def test_multiple_unknown_bets_remain_underdetermined(self):
        frame = deepcopy(self.base)
        frame["pot"] = 30000
        for seat in ("ME", "TL"):
            rounded(frame["seats"][seat], "bet", 10000)
            rounded(frame["seats"][seat], "stack", 100000)
        result, report = self.resolve(frame, self.prior)
        self.assertEqual(result, frame)
        self.assertEqual(report["recoveries"], [])

    def test_without_prior_exact_pot_does_not_assume_no_past_contributions(self):
        frame = deepcopy(self.base)
        frame["pot"] = 20373
        frame["seats"]["ME"]["stack"] = None
        rounded(frame["seats"]["ME"], "bet", 10000)
        result, report = self.resolve(frame)
        self.assertEqual(result, frame)
        self.assertEqual(report["recoveries"], [])

    def test_incomplete_or_malformed_prior_is_not_a_financial_anchor(self):
        frame = deepcopy(self.base)
        frame["pot"] = 20373
        rounded(frame["seats"]["ME"], "bet", 10000)
        frame["seats"]["ME"]["stack"] = None
        for prior in (
            {},
            {"ME": 10000},
            {**self.prior, "ME": -1},
            {**self.prior, "ME": True},
        ):
            with self.subTest(prior=prior):
                result, report = self.resolve(frame, prior)
                self.assertEqual(result, frame)
                self.assertFalse(report["recoveries"])

    def test_no_exact_or_unread_raw_field_is_overwritten(self):
        for changes in (
            {"bet": None},
            {"bet": 10000},
            {"bet": 10000, "bet_step": 1000},
            {"bet": 10000, "bet_exact": False, "bet_step": 1},
        ):
            with self.subTest(changes=changes):
                frame = deepcopy(self.base)
                frame["seats"]["ME"].update(changes, stack=107627)
                result, report = self.resolve(frame, self.prior)
                self.assertEqual(result, frame)
                self.assertFalse(report["recoveries"])

    def test_candidate_outside_display_conflicts_without_poisoning_anchor(self):
        frame = deepcopy(self.base)
        frame["seats"]["ME"]["stack"] = 107627
        rounded(frame["seats"]["ME"], "bet", 11000)
        result, report = self.resolve(frame)
        self.assertEqual(result, frame)
        self.assertTrue(report["conflicts"])
        self.assertEqual(report["recoveries"], [])
        frame["seats"]["ME"]["bet"] = 10000
        result, report = self.resolve(frame)
        self.assertEqual(result["seats"]["ME"]["bet"], 10373)
        self.assertFalse(report["conflicts"])

    def test_exact_pot_disagreement_rejects_an_anchor_candidate(self):
        frame = deepcopy(self.base)
        frame["pot"] = 20500
        frame["seats"]["ME"]["stack"] = 107627
        rounded(frame["seats"]["ME"], "bet", 10000)
        result, report = self.resolve(frame, self.prior)
        self.assertEqual(result, frame)
        self.assertTrue(report["conflicts"])
        self.assertEqual(report["recoveries"], [])

    def test_another_seats_animated_exact_pair_rejects_the_whole_recovery_frame(self):
        frame = deepcopy(self.base)
        frame["seats"]["ME"]["stack"] = 107627
        rounded(frame["seats"]["ME"], "bet", 10000)
        frame["seats"]["TL"]["stack"] = 72000
        result, report = self.resolve(frame)
        self.assertEqual(result, frame)
        self.assertTrue(report["conflicts"])
        self.assertEqual(report["recoveries"], [])

    def test_exact_pot_candidate_disagrees_with_accepted_total(self):
        frame = deepcopy(self.base)
        frame["pot"] = 20373
        frame["seats"]["ME"]["stack"] = 108000
        rounded(frame["seats"]["ME"], "bet", 10000)
        result, report = self.resolve(frame, self.prior)
        self.assertEqual(result, frame)
        self.assertTrue(report["conflicts"])

    def test_rounded_pot_disagreement_rejects_an_anchor_candidate(self):
        frame = deepcopy(self.base)
        frame["pot"], frame["pot_step"] = 22000, 1000
        frame["seats"]["ME"]["stack"] = 107627
        rounded(frame["seats"]["ME"], "bet", 10000)
        result, report = self.resolve(frame, self.prior)
        self.assertEqual(result, frame)
        self.assertTrue(report["conflicts"])

    def test_stack_and_bet_animation_orders_do_not_replace_accepted_anchor(self):
        for first in ("stack", "bet"):
            with self.subTest(first=first):
                frame = deepcopy(self.base)
                frame["pot"] = 20373
                if first == "stack":
                    rounded(frame["seats"]["ME"], "stack", 108000)
                else:
                    rounded(frame["seats"]["ME"], "bet", 10000)
                result, report = self.resolve(frame, self.prior)
                self.assertEqual(result, frame)
                self.assertTrue(report["conflicts"])
        frame = deepcopy(self.base)
        frame["pot"] = 20373
        frame["seats"]["ME"].update(bet=10373)
        rounded(frame["seats"]["ME"], "stack", 108000)
        result, report = self.resolve(frame, self.prior)
        self.assertEqual(result["seats"]["ME"]["stack"], 107627)
        self.assertFalse(report["conflicts"])

    def test_negative_derived_bet_is_a_conflict(self):
        frame = deepcopy(self.base)
        frame["seats"]["ME"]["stack"] = 118001
        rounded(frame["seats"]["ME"], "bet", 0)
        result, report = self.resolve(frame)
        self.assertEqual(result, frame)
        self.assertTrue(report["conflicts"])

    def test_negative_unread_raw_amounts_never_become_anchors(self):
        tracker = AmountTracker()
        bad = qdtd()
        bad["seats"]["ME"]["stack"] = -1
        tracker.accept(bad)
        frame = qdtd()
        rounded(frame["seats"]["ME"], "bet", 10000)
        result, report = tracker.resolve(frame)
        self.assertEqual(result, frame)
        self.assertEqual(report["recoveries"], [])

    def test_scope_change_resets_every_anchor_and_skips_that_frame(self):
        for change in ("board", "name", "new_seat", "missing_seat"):
            with self.subTest(change=change):
                tracker = AmountTracker()
                tracker.accept(self.base)
                frame = deepcopy(self.base)
                frame["pot"] = 20373
                frame["seats"]["ME"]["stack"] = 107627
                rounded(frame["seats"]["ME"], "bet", 10000)
                if change == "board":
                    frame["board"].append("Ah")
                elif change == "name":
                    frame["seats"]["TL"]["name"] = None
                elif change == "new_seat":
                    frame["seats"]["X"] = {"bet": 0, "stack": 10, "name": "X"}
                else:
                    frame["seats"].pop("TL")
                prior = {seat: 0 for seat in frame["seats"]}
                result, report = tracker.resolve(frame, prior)
                self.assertEqual(result, frame)
                self.assertFalse(report["recoveries"])
                result, report = tracker.resolve(frame)
                self.assertEqual(result, frame)
                self.assertFalse(report["recoveries"])

    def test_invalid_board_resets_anchors_even_if_a_valid_board_returns(self):
        for board in (["?h"], ["3d", "3d", "Js"], None, "3d2dJs"):
            with self.subTest(board=board):
                tracker = AmountTracker()
                tracker.accept(self.base)
                bad = deepcopy(self.base)
                bad["board"] = board
                tracker.resolve(bad)
                frame = deepcopy(self.base)
                frame["seats"]["ME"]["stack"] = 107627
                rounded(frame["seats"]["ME"], "bet", 10000)
                result, report = tracker.resolve(frame)
                self.assertEqual(result, frame)
                self.assertFalse(report["recoveries"])

    def test_initial_scope_skips_inference_even_with_an_exact_pot(self):
        tracker = AmountTracker()
        frame = qdtd()
        frame["pot"] = 20373
        rounded(frame["seats"]["ME"], "bet", 10000)
        result, report = tracker.resolve(frame, self.prior)
        self.assertEqual(result, frame)
        self.assertEqual(report["recoveries"], [])

    def test_clear_drops_same_street_anchor(self):
        self.tracker.clear()
        frame = deepcopy(self.base)
        frame["seats"]["ME"]["stack"] = 107627
        rounded(frame["seats"]["ME"], "bet", 10000)
        result, report = self.resolve(frame)
        self.assertEqual(result, frame)
        self.assertFalse(report["recoveries"])

    def test_accepting_raw_rounded_frame_preserves_existing_exact_invariant(self):
        frame = deepcopy(self.base)
        frame["seats"]["ME"]["stack"] = 107627
        rounded(frame["seats"]["ME"], "bet", 10000)
        self.tracker.accept(frame)
        next_frame = deepcopy(frame)
        next_frame["seats"]["ME"]["stack"] = 106627
        next_frame["seats"]["ME"]["bet"] = 11000
        result, report = self.resolve(next_frame)
        self.assertEqual(result["seats"]["ME"]["bet"], 11373)
        self.assertFalse(report["conflicts"])

    def test_accepted_exact_animation_cannot_replace_same_street_invariant(self):
        for first in ("stack", "bet"):
            with self.subTest(first=first):
                tracker = AmountTracker()
                base = {
                    "board": [],
                    "pot": 3000,
                    "seats": {
                        "ME": {"bet": 1000, "stack": 99000, "name": "ME"},
                        "TR": {"bet": 2000, "stack": 98000, "name": "TR"},
                    },
                }
                tracker.accept(base)
                animation = deepcopy(base)
                if first == "stack":
                    animation["seats"]["TR"]["stack"] = 97500
                else:
                    animation["seats"]["TR"]["bet"] = 2500
                    animation["pot"] = 3500
                result, report = tracker.resolve(animation, {"ME": 0, "TR": 0})
                self.assertEqual(result, animation)
                self.assertEqual(report, {"recoveries": [], "conflicts": []})
                tracker.accept(animation)
                frame = deepcopy(base)
                frame["seats"]["TR"]["stack"] = 97500
                rounded(frame["seats"]["TR"], "bet", 2000)
                frame["pot_step"] = 1000
                result, report = tracker.resolve(frame, {"ME": 0, "TR": 0})
                self.assertEqual(result["seats"]["TR"]["bet"], 2500)
                self.assertEqual(result["pot"], 3500)
                self.assertFalse(report["conflicts"])

    def test_exact_only_legacy_observations_keep_their_behavior(self):
        frame = deepcopy(self.base)
        frame["seats"]["ME"]["bet"] = 10000
        frame["pot"] = 999
        result, report = self.resolve(frame, self.prior)
        self.assertEqual(result, frame)
        self.assertEqual(report, {"recoveries": [], "conflicts": []})

    def test_inputs_and_accepted_state_do_not_alias_output(self):
        original = deepcopy(self.base)
        frame = deepcopy(self.base)
        frame["seats"]["ME"]["stack"] = 107627
        rounded(frame["seats"]["ME"], "bet", 10000)
        raw = deepcopy(frame)
        result, report = self.resolve(frame)
        self.assertEqual(frame, raw)
        self.assertEqual(self.base, original)
        result["board"].append("Ah")
        result["seats"]["ME"]["bet"] = -1
        report["recoveries"][0]["value"] = -1
        self.base["seats"]["ME"]["stack"] = 1
        again, report = self.resolve(frame)
        self.assertEqual(again["seats"]["ME"]["bet"], 10373)
        self.assertEqual(frame, raw)

    def test_state_is_bounded_and_uses_no_wall_clock(self):
        with (
            patch("time.time", side_effect=AssertionError("wall clock")),
            patch("time.monotonic", side_effect=AssertionError("monotonic clock")),
        ):
            for index in range(2000):
                frame = qdtd()
                frame["seats"]["TL"]["name"] = str(index)
                self.tracker.resolve(frame)
                self.tracker.accept(frame)
        self.assertLess(len(repr(vars(self.tracker))), 2000)


if __name__ == "__main__":
    unittest.main()
