"""Complete accepted prefixes use one sequential model and one equity calculation."""

import unittest
from copy import deepcopy
from unittest.mock import patch

from pokerbot.poker import analysis, opponent_ranges, range_lines
from tests import test_cbet_runtime as scenes
from tests.test_range_policy import complete_hand


def analyze(hand, **options):
    return analysis.context(
        hand,
        hand.hole,
        hand.previous["board"],
        20,
        seat_order=["ME", "TR"],
        observed_at=options.pop("observed_at", hand.previous["time"]),
        **options,
    )


class TestSequentialAnalysis(unittest.TestCase):
    def test_accepted_complete_hand_passes_v2_to_one_equity_calculation(self):
        hand = complete_hand()
        with (
            patch.object(
                analysis.equity, "estimate", return_value={"known": False}
            ) as estimate,
            patch.object(opponent_ranges, "build", wraps=opponent_ranges.build) as soft,
            patch.object(range_lines, "build", wraps=range_lines.build) as sequential,
        ):
            result = analyze(hand)
        estimate.assert_called_once()
        soft.assert_not_called()
        sequential.assert_called_once()
        self.assertEqual(result["range_version"], range_lines.VERSION)
        self.assertEqual(hand.decision_ranges["version"], range_lines.VERSION)
        self.assertEqual(
            estimate.call_args.args[2], hand.decision_ranges["model"]["ranges"]
        )
        self.assertEqual(result["assumptions"]["TR"]["model"], range_lines.VERSION)
        self.assertEqual(
            result["range_selection"]["reasons"], ["complete_current_history"]
        )

    def test_unknown_frame_or_partial_start_uses_exact_old_model_and_budget(self):
        for current in (False, True):
            hand = complete_hand()
            if current:
                hand.partial = True
            with (
                patch.object(
                    analysis.equity, "estimate", return_value={"known": False}
                ) as estimate,
                patch.object(range_lines, "build") as sequential,
            ):
                result = analyze(
                    hand, observed_at=hand.previous["time"] if current else None
                )
            sequential.assert_not_called()
            self.assertEqual(result["range_version"], opponent_ranges.VERSION)
            self.assertLessEqual(estimate.call_args.kwargs["time_budget"], 0.35)

    def test_semantically_identical_state_reuses_selected_model_and_equity(self):
        hand = complete_hand()
        with (
            patch.object(
                analysis.equity, "estimate", return_value={"known": False}
            ) as estimate,
            patch.object(range_lines, "build", wraps=range_lines.build) as sequential,
        ):
            first = analyze(hand)
            hand.record("range_request", "now", diagnostic_only=True)
            hand.record("gap", "now", reason="decision_stale_after_ranges")
            again = analyze(hand)
        self.assertEqual(first, again)
        estimate.assert_called_once()
        sequential.assert_called_once()

    def test_loss_of_current_frame_proof_switches_back_and_invalidates_cache(self):
        hand = complete_hand()
        with patch.object(
            analysis.equity, "estimate", return_value={"known": False}
        ) as estimate:
            first = analyze(hand)
            old_seed = estimate.call_args.kwargs["seed"]
            second = analyze(hand, observed_at="later")
        self.assertEqual(first["range_version"], range_lines.VERSION)
        self.assertEqual(second["range_version"], opponent_ranges.VERSION)
        self.assertIn("current_frame_unproven", second["range_selection"]["reasons"])
        self.assertEqual(estimate.call_count, 2)
        self.assertNotEqual(old_seed, estimate.call_args.kwargs["seed"])

    def test_service_events_do_not_change_selected_numeric_ranges_or_seed(self):
        first = complete_hand()
        second = deepcopy(first)
        second.record("range_request", "now", diagnostic_only=True)
        with patch.object(
            analysis.equity, "estimate", return_value={"known": False}
        ) as estimate:
            analyze(first)
            seed = estimate.call_args.kwargs["seed"]
            weights = estimate.call_args.args[2]
            analyze(second)
        self.assertEqual(seed, estimate.call_args.kwargs["seed"])
        self.assertEqual(weights, estimate.call_args.args[2])


class TestSequentialRuntime(unittest.TestCase):
    run_turn = scenes.TestCbetRuntime.run_turn

    def test_loop_binds_current_frame_and_journals_actual_model(self):
        result = dict(
            known=False,
            reasons=["test"],
            range_version=range_lines.VERSION,
            range_selection=dict(reasons=["complete_current_history"]),
        )
        rows, bet, tap, _ = self.run_turn(dry_run=True, analysis_result=result)
        decision = next(e for e in rows if e["type"] == "decision")
        self.assertEqual(decision.get("range_model"), range_lines.VERSION)
        self.assertEqual(
            decision.get("range_model_reasons"), ["complete_current_history"]
        )
        bet.assert_not_called()
        tap.assert_not_called()
