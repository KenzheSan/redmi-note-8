"""Baseline range construction preserves its deterministic default assumptions."""

import hashlib
import json
import unittest
from copy import deepcopy

from pokerbot.poker import history
from pokerbot.poker import opponent_ranges as model
from tests.test_history import frame as real_frame


def action(seat, kind, street="preflop", **fields):
    return {
        "type": "action",
        "seat": seat,
        "action": kind,
        "street": street,
        "certainty": "inferred",
        **fields,
    }


def real_qdtd():
    hole = ["Qd", "Td"]
    hand = history.HandHistory("range-budget:1", hole)
    hand.observe(real_frame())
    snapshot = real_frame()
    snapshot["seats"]["ME"].update(stack=88000, bet=12000)
    hand.observe(snapshot)
    snapshot["seats"]["TR"].update(stack=126500, bet=57500)
    hand.observe(snapshot)
    return hole, [], ["TR"], hand.events


def board_line():
    board = ["Qh", "8h", "2c", "7s", "3d"]
    events = [
        action("ME", "raise", to=30),
        action("A", "raise", to=90),
        {"type": "street", "street": "flop", "board": board[:3]},
        action("A", "call", "flop", to=10),
        action("A", "raise", "flop", to=30),
        {"type": "snapshot", "street": "turn", "board": board[:4]},
        action("A", "call", "turn", to=30),
        action("A", "call", "turn", to=30),
        action("A", "bet", "river", to=50),
    ]
    return ["As", "Kd"], board, ["A", "B"], events


class TestRangeBudget(unittest.TestCase):
    def test_obsolete_time_budget_is_not_accepted(self):
        with self.assertRaisesRegex(TypeError, "time_budget"):
            model.build(*real_qdtd(), time_budget=None)

    def test_real_hand_default_is_deterministic(self):
        first = model.build(*real_qdtd())
        second = model.build(*real_qdtd())
        self.assertEqual(first, second)
        self.assertEqual(first["assumptions"]["TR"]["model"], "soft-actions-v2")

    def test_exact_default_weights_and_assumptions_match_pre_refactor_fingerprints(
        self,
    ):
        for case, expected in (
            (
                real_qdtd(),
                "146c6a77062316922d3f47f78b7a7132525dc0e8acb19d71e72a77eb86b5a95b",
            ),
            (
                board_line(),
                "68883ccee962c6f75d0bed420b78bc3f837f168c0d702e2d10b5cdbd8888b726",
            ),
        ):
            with self.subTest(board=case[1]):
                result = model.build(
                    *case, profiles={"A": "nit"}, positions={"A": "BTN"}
                )
                encoded = json.dumps(result, sort_keys=True, separators=(",", ":"))
                self.assertEqual(hashlib.sha256(encoded.encode()).hexdigest(), expected)

    def test_board_line_keeps_one_strongest_action_per_street_for_every_profile(self):
        for profile, tail in model.TAIL.items():
            with self.subTest(profile=profile):
                result = model.build(*board_line(), profiles={"A": profile})
                self.assertEqual(
                    result["assumptions"]["A"]["actions"],
                    [
                        {
                            "street": "preflop",
                            "action": "raise",
                            "group": "confirmed_reraise",
                        },
                        {"street": "flop", "action": "raise", "group": "made_or_draw"},
                        {"street": "turn", "action": "call", "group": "made_or_draw"},
                        {"street": "river", "action": "bet", "group": "made_or_draw"},
                    ],
                )
                self.assertAlmostEqual(
                    min(w for _, w in result["ranges"]["A"]), tail**4
                )
                self.assertEqual(result["assumptions"]["A"]["tail"], tail)
                self.assertEqual(len(result["ranges"]["A"]), 990)
                self.assertTrue(all(w == 1 for _, w in result["ranges"]["B"]))

    def test_build_does_not_mutate_inputs_or_reuse_prior_result(self):
        case = board_line()
        profiles, positions = {"A": "nit"}, {"A": "BTN"}
        original = deepcopy((case, profiles, positions))
        first = model.build(*case, profiles=profiles, positions=positions)
        expected = deepcopy(first)
        self.assertEqual((case, profiles, positions), original)
        first["ranges"]["A"].clear()
        first["assumptions"]["A"]["actions"][0]["group"] = "changed"
        self.assertEqual(
            model.build(*case, profiles=profiles, positions=positions), expected
        )
