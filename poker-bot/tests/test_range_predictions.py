"""Frozen range forecasts can be scored without rebuilding them with revealed cards."""

import json
import math
import unittest
from copy import deepcopy
from itertools import combinations

from pokerbot.poker import hand_eval, range_predictions


class TestRangePredictions(unittest.TestCase):
    hole = ["Qd", "Td"]
    board = ["Ac", "7d", "2s"]

    def model(self, preferred=("Ah", "Ad"), hole=None, board=None):
        hole = self.hole if hole is None else hole
        board = self.board if board is None else board
        combos = combinations([c for c in hand_eval.DECK if c not in hole + board], 2)
        return {
            "ranges": {
                "TR": [
                    (cards, 1.0 if set(cards) == set(preferred) else 0.25)
                    for cards in combos
                ]
            },
            "assumptions": {"TR": {"model": "test-v1", "actions": []}},
        }

    def freeze(self):
        return range_predictions.freeze(
            "s:1", 12, self.hole, self.board, {"baseline": self.model()}
        )

    def test_json_roundtrip_keeps_exact_frozen_combo_probabilities(self):
        frozen = json.loads(json.dumps(self.freeze()))
        result = range_predictions.evaluate(frozen, "TR", ["Ad", "Ah"])
        expected = 1 / (1 + (1081 - 1) * 0.25)
        self.assertAlmostEqual(result["models"]["baseline"]["probability"], expected)
        self.assertAlmostEqual(
            result["models"]["baseline"]["log_loss"], -math.log(expected)
        )
        self.assertEqual(frozen["through_seq"], 12)
        self.assertTrue(frozen["diagnostic_only"])
        self.assertLess(len(json.dumps(frozen)), 3000)

    def test_forecast_copies_inputs_and_keeps_stable_identity(self):
        hole, board, model = self.hole[:], self.board[:], self.model()
        frozen = range_predictions.freeze("s:1", 12, hole, board, {"baseline": model})
        same = self.freeze()
        hole[0] = "3c"
        board.append("4c")
        model["assumptions"]["TR"]["actions"].append({"action": "future_raise"})
        model["ranges"]["TR"].clear()
        self.assertEqual(frozen, same)
        changed = range_predictions.freeze(
            "s:1", 13, self.hole, self.board, {"baseline": self.model()}
        )
        self.assertNotEqual(frozen["prediction_id"], changed["prediction_id"])

    def test_comparison_conditions_frozen_weights_on_same_final_board(self):
        frozen = range_predictions.freeze(
            "s:1",
            12,
            self.hole,
            self.board,
            {"baseline": self.model(), "candidate": self.model(("Kh", "Kd"))},
        )
        final_board = self.board + ["Ah", "3c"]
        result = range_predictions.evaluate(frozen, "TR", ["Kh", "Kd"], final_board)
        self.assertGreater(
            result["models"]["candidate"]["probability"],
            result["models"]["baseline"]["probability"],
        )
        self.assertEqual(result["evaluation_board"], final_board)
        self.assertEqual(result["models"]["candidate"]["combos"], 990)
        self.assertEqual(frozen["board"], self.board)

    def test_revealed_blocked_or_invalid_cards_and_wrong_seat_are_rejected(self):
        for seat, cards, board in (
            ("TR", ["Qd", "Ah"], None),
            ("TR", ["Ah", "Ah"], None),
            ("TR", ["??", "Ad"], None),
            ("ME", ["Ah", "Ad"], None),
            ("TR", ["Ah", "Ad"], ["3c", "4d", "5c", "6d", "7s"]),
            ("TR", ["Ah", "Ad"], self.board + ["Ah", "3c"]),
        ):
            with self.subTest(seat=seat, cards=cards, board=board):
                with self.assertRaises(ValueError):
                    range_predictions.evaluate(self.freeze(), seat, cards, board)

    def test_corrupt_vector_or_unknown_schema_is_rejected(self):
        for damage in ("vector", "schema", "nan", "index"):
            frozen = self.freeze()
            if damage == "schema":
                frozen["prediction_schema"] = 999
            elif damage == "nan":
                frozen["models"]["baseline"]["ranges"]["TR"]["values"][0] = float("nan")
            elif damage == "index":
                frozen["models"]["baseline"]["ranges"]["TR"]["indices"] = "/w=="
            else:
                frozen["models"]["baseline"]["ranges"]["TR"]["indices"] = "broken!"
            with self.subTest(damage=damage), self.assertRaises(ValueError):
                range_predictions.evaluate(frozen, "TR", ["Ah", "Ad"])

    def test_freeze_rejects_missing_or_duplicate_combos_and_bad_weights(self):
        for damage in ("missing", "duplicate", "negative", "infinite"):
            model = deepcopy(self.model())
            entries = model["ranges"]["TR"]
            if damage == "missing":
                entries.pop()
            elif damage == "duplicate":
                entries[-1] = entries[0]
            else:
                entries[0] = (
                    entries[0][0],
                    -1 if damage == "negative" else float("inf"),
                )
            with self.subTest(damage=damage), self.assertRaises(ValueError):
                range_predictions.freeze("s:1", 12, self.hole, self.board, {"m": model})

    def test_corrupt_identity_blockers_or_model_shape_fail_as_value_error(self):
        for damage in ("hole", "board", "identity", "models", "model"):
            frozen = self.freeze()
            if damage == "hole":
                frozen["hole"] = ["2h", "3d"]
            elif damage == "board":
                frozen["board"] = ["3c", "4s", "5d"]
            elif damage == "identity":
                del frozen["prediction_id"]
            elif damage == "models":
                frozen["models"] = []
            else:
                frozen["models"]["baseline"] = None
            with self.subTest(damage=damage), self.assertRaises(ValueError):
                range_predictions.evaluate(frozen, "TR", ["Ah", "Ad"])

    def test_large_finite_weights_are_scored_without_sum_overflow(self):
        model = self.model()
        model["ranges"]["TR"] = [
            (cards, weight * 1e308) for cards, weight in model["ranges"]["TR"]
        ]
        frozen = range_predictions.freeze(
            "s:1", 12, self.hole, self.board, {"baseline": model}
        )
        result = range_predictions.evaluate(frozen, "TR", ["Ah", "Ad"])
        self.assertAlmostEqual(result["models"]["baseline"]["probability"], 1 / 271)

    def test_restore_roundtrip_keeps_exact_weights_and_independent_assumptions(self):
        original = self.model()
        original["assumptions"]["TR"]["details"] = {"nested": [1, 2]}
        frozen = range_predictions.freeze(
            "s:1", 12, self.hole, self.board, {"baseline": original}
        )
        restored = range_predictions.restore(json.loads(json.dumps(frozen)), "baseline")
        self.assertEqual(restored, original)
        restored["ranges"]["TR"].clear()
        restored["assumptions"]["TR"]["details"]["nested"].append(3)
        self.assertEqual(range_predictions.restore(frozen, "baseline"), original)

    def test_restore_rejects_unknown_model_and_corrupt_payload_as_value_error(self):
        for name in ("missing", None, []):
            with self.subTest(name=name), self.assertRaises(ValueError):
                range_predictions.restore(self.freeze(), name)
        damaged = self.freeze()
        damaged["through_seq"] += 1
        with self.assertRaises(ValueError):
            range_predictions.restore(damaged, "baseline")

    def test_fingerprint_is_exact_existing_frozen_identity_without_returning_vectors(
        self,
    ):
        model = self.model()
        model["assumptions"]["TR"]["metadata"] = {"unknown": [1, 2]}
        original = deepcopy(model)
        frozen = range_predictions.freeze(
            "s:1", 12, self.hole, self.board, {"baseline": model}
        )
        fingerprint = range_predictions.fingerprint(
            "s:1", 12, self.hole, self.board, {"baseline": model}
        )
        self.assertEqual(fingerprint, frozen["prediction_id"])
        self.assertIsInstance(fingerprint, str)
        self.assertEqual(len(fingerprint), 24)
        self.assertEqual(model, original)
        model["ranges"]["TR"].reverse()
        self.assertEqual(
            range_predictions.fingerprint(
                "s:1", 12, self.hole, self.board, {"baseline": model}
            ),
            fingerprint,
        )

    def test_fingerprint_covers_actual_weights_assumptions_and_decision_identity(self):
        expected = self.freeze()["prediction_id"]
        for damage in (
            "weight",
            "assumption",
            "hand",
            "cutoff",
            "hole_blockers",
            "board_blockers",
            "version",
        ):
            model = self.model()
            hand_id, cutoff, hole, board, name = (
                "s:1",
                12,
                self.hole,
                self.board,
                "baseline",
            )
            if damage == "weight":
                cards, weight = model["ranges"]["TR"][0]
                model["ranges"]["TR"][0] = (cards, weight + 0.000001)
            elif damage == "assumption":
                model["assumptions"]["TR"]["unknown_metadata"] = True
            elif damage == "hand":
                hand_id = "s:2"
            elif damage == "cutoff":
                cutoff += 1
            elif damage == "hole_blockers":
                hole = ["Qh", "Td"]
                model = self.model(hole=hole)
            elif damage == "board_blockers":
                board = ["Ac", "7d", "2h"]
                model = self.model(board=board)
            else:
                name = "baseline-v2"
            with self.subTest(damage=damage):
                self.assertNotEqual(
                    range_predictions.fingerprint(
                        hand_id, cutoff, hole, board, {name: model}
                    ),
                    expected,
                )

    def test_fingerprint_validates_assumptions_as_well_as_combo_weights(self):
        model = self.model()
        model["assumptions"]["TR"]["actions"] = [{"action": "raise"}]
        with self.assertRaises(ValueError):
            range_predictions.fingerprint(
                "s:1", 12, self.hole, self.board, {"baseline": model}
            )


if __name__ == "__main__":
    unittest.main()
