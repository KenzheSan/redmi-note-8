"""Size effects on controlled variants of the observed QdTd action line."""

import hashlib
import json
import unittest
from copy import deepcopy

from pokerbot.poker import history, opponent_ranges, range_lines
from tests.test_history import frame, seat
from tests.test_range_budget import board_line, real_qdtd
from tests.test_range_lines import action, complete, weight

SIZED_VERSION = "sequential-actions-v3"


def opening_events(to=12000):
    """Use exact balanced variants of the real hand; these are not recorded animations."""
    hand = history.HandHistory("sizing:qdtd", ["Qd", "Td"])
    snapshot = frame({"ME": seat(99000, 1000), "TR": seat(182000, 2000)}, at_start=True)
    hand.observe(snapshot)
    snapshot["seats"]["TR"].update(stack=184000 - to, bet=to)
    snapshot["pot"] = 1000 + to
    hand.observe(snapshot)
    return hand.events


def sized_action(seat_name, to, price, *, street="preflop", prior=0, pot=30000):
    return action(
        seat_name,
        "raise" if price else "bet",
        street,
        to=to,
        amount=to - prior,
        sizing={
            "known": True,
            "pot_before": pot,
            "previous_to": price,
            "prior_bet": prior,
            "bb": 2000,
            "effective_stack": 200000,
        },
    )


class TestRangeSizingLines(unittest.TestCase):
    hole = ["Qd", "Td"]

    def build(self, events, board=(), **options):
        return range_lines.build(
            self.hole, list(board), ["TR"], events, version=SIZED_VERSION, **options
        )

    def test_legacy_weights_and_assumptions_keep_original_fingerprints(self):
        for case, expected in (
            (
                real_qdtd(),
                "9dd39e08e89be9ed751e28f71835ffd674f91a21428dee90b419f15e684e8c57",
            ),
            (
                board_line(),
                "503741c3a2050c197b774dd7d937ad3e8343bd2830fc201807819d305718f189",
            ),
        ):
            result = range_lines.build(
                *case, profiles={"A": "nit"}, positions={"A": "BTN"}
            )
            encoded = json.dumps(result, sort_keys=True, separators=(",", ":"))
            self.assertEqual(hashlib.sha256(encoded.encode()).hexdigest(), expected)

    def test_size_version_is_explicit_and_unknown_versions_are_rejected(self):
        self.assertEqual(getattr(range_lines, "SIZED_VERSION", None), SIZED_VERSION)
        self.assertEqual(range_lines.VERSION, "sequential-actions-v2")
        with self.assertRaisesRegex(ValueError, "version"):
            range_lines.build(self.hole, [], ["TR"], [], version="unknown")

    def test_balanced_open_sizes_change_soft_weights_and_keep_supported_hands(self):
        values = []
        for to, exponent in ((6000, 0.75), (10000, 1), (16000, 1.25)):
            events = opening_events(to)
            observed = next(e for e in events if e["type"] == "action")
            self.assertTrue(observed["sizing"]["known"])
            result = self.build(events, positions={"TR": "BTN"})
            values.append(weight(result, ["7h", "2d"], "TR"))
            self.assertAlmostEqual(values[-1], 0.25**exponent)
            self.assertEqual(weight(result, ["Ah", "Ad"], "TR"), 1)
            applied = result["assumptions"]["TR"]["actions"][0]
            self.assertEqual(applied["group"], "open")
            self.assertEqual(applied["size_effect"]["basis"], "open_bb")
            self.assertEqual(applied["size_effect"]["ratio"], to / 2000)
            self.assertAlmostEqual(applied["size_effect"]["penalty"], values[-1])
        self.assertGreater(values[0], values[1])
        self.assertGreater(values[1], values[2])

    def test_reraise_levels_add_distinct_pressure_for_the_same_relative_size(self):
        for level, prefix, to, price, exponent in (
            ("3bet", [action("ME", "raise")], 18000, 6000, 0.75),
            (
                "4bet",
                [action("ME", "raise"), action("B", "raise")],
                54000,
                18000,
                0.9375,
            ),
            (
                "5bet+",
                [action("ME", "raise"), action("B", "raise"), action("C", "raise")],
                162000,
                54000,
                1.125,
            ),
        ):
            with self.subTest(level=level):
                events = complete(*prefix, sized_action("TR", to, price, pot=100000))
                result = self.build(events)
                applied = result["assumptions"]["TR"]["actions"][0]
                self.assertEqual(applied["group"], level)
                self.assertEqual(applied["size_effect"]["exponent"], exponent)
                self.assertAlmostEqual(
                    weight(result, ["Jh", "Th"], "TR"), 0.25**exponent
                )

    def test_unknown_or_capped_size_keeps_the_previous_action_weight(self):
        for damage, reason in (
            ("unknown", "size_unknown"),
            ("allin", "stack_limited"),
            ("capped", "stack_limited"),
            ("order", "raise_order_unknown"),
        ):
            with self.subTest(damage=damage):
                events = opening_events(16000)
                observed = next(e for e in events if e["type"] == "action")
                if damage == "unknown":
                    observed["sizing"]["known"] = False
                elif damage == "allin":
                    observed["allin"] = True
                elif damage == "capped":
                    observed["sizing"]["effective_stack"] = observed["amount"]
                else:
                    events[0]["partial"] = True
                legacy = range_lines.build(self.hole, [], ["TR"], events)
                result = self.build(events)
                self.assertEqual(result["ranges"], legacy["ranges"])
                effect = result["assumptions"]["TR"]["actions"][0]["size_effect"]
                self.assertFalse(effect["known"])
                self.assertEqual(effect["reason"], reason)

    def test_size_penalty_uses_each_existing_profile_without_zeroing_combos(self):
        for profile, tail in opponent_ranges.TAIL.items():
            with self.subTest(profile=profile):
                result = self.build(opening_events(16000), profiles={"TR": profile})
                self.assertAlmostEqual(weight(result, ["7h", "2d"], "TR"), tail**1.25)
                self.assertGreaterEqual(
                    min(w for _, w in result["ranges"]["TR"]), tail**2
                )
                self.assertFalse(result["assumptions"]["TR"]["calibrated"])

    def test_postflop_bets_raises_and_calls_apply_the_documented_penalty(self):
        flop = ["3c", "3h", "Kd"]
        cases = [
            (sized_action("TR", 5000, 0, street="flop", pot=20000), "bet_pot", 0.75),
            (
                sized_action("TR", 10000, 6000, street="flop", prior=2000, pot=8000),
                "raise_pot_after_call",
                0.75,
            ),
            (
                action(
                    "TR",
                    "call",
                    "flop",
                    to=10000,
                    amount=10000,
                    sizing={
                        "known": True,
                        "pot_before": 20000,
                        "previous_to": 10000,
                        "prior_bet": 0,
                        "bb": 2000,
                        "effective_stack": 100000,
                    },
                ),
                "call_pot_odds",
                1,
            ),
        ]
        for event, basis, exponent in cases:
            with self.subTest(basis=basis):
                events = complete(
                    {"type": "street", "street": "flop", "board": flop}, event
                )
                result = self.build(events, flop)
                effect = result["assumptions"]["TR"]["actions"][0]["size_effect"]
                self.assertEqual(effect["basis"], basis)
                self.assertAlmostEqual(
                    weight(result, ["7h", "2d"], "TR"), 0.25**exponent
                )

    def test_historical_board_checks_duplicates_and_tail_floor_are_preserved(self):
        flop = ["3c", "3h", "Kd"]
        events = complete(
            {"type": "street", "street": "flop", "board": flop},
            action("TR", "check", "flop"),
            sized_action("TR", 15000, 0, street="flop", pot=10000),
            sized_action("TR", 60000, 20000, street="flop", prior=15000, pot=40000),
        )
        original = deepcopy(events)
        result = self.build(events, flop)
        self.assertEqual(events, original)
        actions = result["assumptions"]["TR"]["actions"]
        self.assertFalse(actions[0]["size_effect"]["known"])
        self.assertEqual(actions[0]["action"], "check")
        self.assertEqual(min(w for _, w in result["ranges"]["TR"]), 0.25**2)
        duplicate = events[:3] + [deepcopy(events[2])] + events[3:]
        self.assertEqual(self.build(duplicate, flop), result)
        future = events + [
            {
                "type": "street",
                "street": "turn",
                "board": flop + ["7s"],
                "seq": events[-1]["seq"] + 1,
                "frame": events[-1]["frame"] + 1,
            }
        ]
        self.assertEqual(self.build(future, flop), result)
        self.assertTrue(
            all(
                not set(cards) & set(self.hole + flop)
                for cards, _ in result["ranges"]["TR"]
            )
        )


if __name__ == "__main__":
    unittest.main()
