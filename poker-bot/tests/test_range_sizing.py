"""Exact sizing evidence stays separate from the observed QdTd hand."""

import json
import unittest
from copy import deepcopy

from pokerbot.poker import range_sizing
from pokerbot.poker.history import HandHistory
from tests.test_history import actions, frame, seat
from tests.test_range_budget import real_qdtd


def sized_event(kind="raise", street="preflop", **fields):
    """Make controlled financial variants, not additional recorded observations."""
    event = {
        "type": "action",
        "action": kind,
        "street": street,
        "certainty": "inferred",
        "to": 12000,
        "amount": 11000,
        "sizing": {
            "known": True,
            "pot_before": 3000,
            "previous_to": 2000,
            "prior_bet": 1000,
            "bb": 2000,
            "effective_stack": 99000,
        },
    }
    for key, value in fields.items():
        target = event["sizing"] if key in event["sizing"] else event
        target[key] = value
    return event


class TestRangeSizing(unittest.TestCase):
    def assert_neutral(self, event, reason, label="open"):
        result = range_sizing.describe(event, label)
        self.assertEqual(
            result,
            {
                "known": False,
                "reason": reason,
                "basis": None,
                "ratio": None,
                "band": None,
                "exponent": 1.0,
            },
        )
        self.assertIs(type(result["exponent"]), float)
        json.dumps(result, allow_nan=False)

    def assert_effect(self, event, label, basis, ratio, band, exponent):
        result = range_sizing.describe(event, label)
        self.assertEqual(
            result,
            {
                "known": True,
                "reason": None,
                "basis": basis,
                "ratio": ratio,
                "band": band,
                "exponent": exponent,
            },
        )
        self.assertIs(type(result["ratio"]), float)
        self.assertIs(type(result["exponent"]), float)
        json.dumps(result, allow_nan=False)

    def test_recorded_partial_qdtd_actions_have_unknown_sizes(self):
        hole, _, _, events = real_qdtd()
        self.assertEqual(hole, ["Qd", "Td"])
        recorded = actions(events)
        self.assertEqual([event["to"] for event in recorded], [12000, 57500])
        for event, label in zip(recorded, ("open", "3bet")):
            with self.subTest(label=label):
                self.assert_neutral(event, "size_unknown", label)

    def test_balanced_controlled_qdtd_open_is_six_big_blinds(self):
        before = frame(
            {"ME": seat(99000, 1000), "TR": seat(98000, 2000)},
            pot=3000,
            at_start=True,
        )
        after = deepcopy(before)
        after["pot"] = 14000
        after["seats"]["ME"].update(stack=88000, bet=12000)
        hand = HandHistory("sizing:controlled-qtd", ["Qd", "Td"])
        hand.observe(before)
        event = actions(hand.observe(after))[0]
        self.assert_effect(event, "open", "open_bb", 6.0, "large", 1.25)

    def test_preflop_open_boundaries_are_inclusive(self):
        for total, band, exponent in (
            (2001, "small", 0.75),
            (5999, "small", 0.75),
            (6000, "small", 0.75),
            (6001, "standard", 1.0),
            (9999, "standard", 1.0),
            (10000, "standard", 1.0),
            (10001, "large", 1.25),
        ):
            with self.subTest(total=total):
                event = sized_event(to=total, amount=total - 1000)
                self.assert_effect(
                    event, "open", "open_bb", total / 2000, band, exponent
                )

    def test_preflop_reraise_boundaries_and_raise_order_factors(self):
        for label, factor in (("3bet", 1.0), ("4bet", 1.25), ("5bet+", 1.5)):
            for total, band, exponent in (
                (4001, "small", 0.75),
                (11999, "small", 0.75),
                (12000, "small", 0.75),
                (12001, "standard", 1.0),
                (15999, "standard", 1.0),
                (16000, "standard", 1.0),
                (16001, "large", 1.25),
            ):
                with self.subTest(label=label, total=total):
                    event = sized_event(
                        to=total,
                        amount=total - 2000,
                        previous_to=4000,
                        prior_bet=2000,
                        pot_before=12000,
                    )
                    self.assert_effect(
                        event,
                        label,
                        "reraise_multiple",
                        total / 4000,
                        band,
                        exponent * factor,
                    )

    def test_postflop_bet_boundaries_for_every_street(self):
        for street in ("flop", "turn", "river"):
            for amount, band, exponent in (
                (1, "small", 0.75),
                (3999, "small", 0.75),
                (4000, "small", 0.75),
                (4001, "standard", 1.0),
                (8999, "standard", 1.0),
                (9000, "standard", 1.0),
                (9001, "pot", 1.25),
                (11999, "pot", 1.25),
                (12000, "pot", 1.25),
                (12001, "overbet", 1.5),
            ):
                with self.subTest(street=street, amount=amount):
                    event = sized_event(
                        "bet",
                        street,
                        to=amount,
                        amount=amount,
                        pot_before=12000,
                        previous_to=0,
                        prior_bet=0,
                    )
                    self.assert_effect(
                        event, "made_or_draw", "bet_pot", amount / 12000, band, exponent
                    )

    def test_postflop_raise_uses_increment_and_pot_after_call(self):
        for street in ("flop", "turn", "river"):
            for increment, band, exponent in (
                (1, "small", 0.75),
                (7999, "small", 0.75),
                (8000, "small", 0.75),
                (8001, "standard", 1.0),
                (17999, "standard", 1.0),
                (18000, "standard", 1.0),
                (18001, "pot", 1.25),
                (23999, "pot", 1.25),
                (24000, "pot", 1.25),
                (24001, "overbet", 1.5),
            ):
                with self.subTest(street=street, increment=increment):
                    event = sized_event(
                        "raise",
                        street,
                        to=8000 + increment,
                        amount=6000 + increment,
                        previous_to=8000,
                        prior_bet=2000,
                        pot_before=18000,
                    )
                    self.assert_effect(
                        event,
                        "made_or_draw",
                        "raise_pot_after_call",
                        increment / 24000,
                        band,
                        exponent,
                    )

    def test_call_pot_odds_boundaries_apply_on_every_street(self):
        for street in ("preflop", "flop", "turn", "river"):
            for amount, band, exponent in (
                (1, "small", 0.75),
                (2999, "small", 0.75),
                (3000, "small", 0.75),
                (3001, "standard", 1.0),
                (5999, "standard", 1.0),
                (6000, "standard", 1.0),
                (6001, "large", 1.25),
            ):
                with self.subTest(street=street, amount=amount):
                    event = sized_event(
                        "call",
                        street,
                        to=amount + 1000,
                        amount=amount,
                        previous_to=amount + 1000,
                        pot_before=12000,
                    )
                    self.assert_effect(
                        event,
                        "raise",
                        "call_pot_odds",
                        amount / (12000 + amount),
                        band,
                        exponent,
                    )

    def test_large_exact_chip_boundaries_do_not_round_into_previous_band(self):
        scale = 10**18
        cases = (
            (
                sized_event(
                    to=3 * scale + 1,
                    amount=3 * scale,
                    bb=scale,
                    previous_to=2,
                    prior_bet=1,
                    effective_stack=10 * scale,
                ),
                "open",
            ),
            (
                sized_event(
                    to=3 * scale + 1,
                    amount=3 * scale,
                    pot_before=scale,
                    previous_to=scale,
                    prior_bet=1,
                    effective_stack=10 * scale,
                ),
                "3bet",
            ),
            (
                sized_event(
                    "bet",
                    "flop",
                    to=scale + 1,
                    amount=scale + 1,
                    pot_before=3 * scale,
                    previous_to=0,
                    prior_bet=0,
                    effective_stack=10 * scale,
                ),
                "made_or_draw",
            ),
            (
                sized_event(
                    "call",
                    to=scale + 1,
                    amount=scale + 1,
                    pot_before=4 * scale,
                    previous_to=scale + 1,
                    prior_bet=0,
                    effective_stack=10 * scale,
                ),
                "call",
            ),
        )
        for event, label in cases:
            with self.subTest(label=label):
                result = range_sizing.describe(event, label)
                self.assertTrue(result["known"])
                self.assertEqual(result["band"], "standard")
                self.assertEqual(result["exponent"], 1.0)

    def test_unrepresentable_float_ratio_is_neutral(self):
        huge = 10**400
        cases = (
            (sized_event(to=huge, amount=huge - 1000), "open"),
            (sized_event(to=huge, amount=huge - 1000), "3bet"),
            (
                sized_event(
                    "bet", "flop", to=huge, amount=huge, previous_to=0, prior_bet=0
                ),
                "made_or_draw",
            ),
            (
                sized_event("raise", "flop", to=huge, amount=huge - 1000),
                "made_or_draw",
            ),
        )
        for event, label in cases:
            with self.subTest(action=event["action"], label=label):
                event["sizing"]["effective_stack"] = huge * 10
                self.assert_neutral(event, "invalid_size", label)

    def test_representable_ratio_of_huge_exact_chips_remains_eligible(self):
        huge = 10**400
        event = sized_event(
            "call",
            to=huge,
            amount=huge,
            previous_to=huge,
            prior_bet=0,
            pot_before=4 * huge,
            effective_stack=10 * huge,
        )
        self.assert_effect(event, "call", "call_pot_odds", 0.2, "small", 0.75)

    def test_only_explicit_known_sizing_dictionary_is_eligible(self):
        for sizing in (None, False, True, [], "known", {}):
            with self.subTest(sizing=sizing):
                event = sized_event()
                event["sizing"] = sizing
                self.assert_neutral(event, "size_unknown")
        event = sized_event()
        del event["sizing"]
        self.assert_neutral(event, "size_unknown")
        for known in (False, None, 0, 1, "true"):
            with self.subTest(known=known):
                self.assert_neutral(sized_event(known=known), "size_unknown")

    def test_missing_chip_fields_are_invalid(self):
        for field in (
            "pot_before",
            "previous_to",
            "prior_bet",
            "bb",
            "effective_stack",
            "to",
            "amount",
        ):
            with self.subTest(field=field):
                event = sized_event()
                target = event if field in ("to", "amount") else event["sizing"]
                del target[field]
                self.assert_neutral(event, "invalid_size")

    def test_chip_fields_reject_bool_float_none_text_and_negative_values(self):
        for field in (
            "pot_before",
            "previous_to",
            "prior_bet",
            "bb",
            "effective_stack",
            "to",
            "amount",
        ):
            for value in (True, False, 2000.0, None, "2000", -1):
                with self.subTest(field=field, value=value):
                    self.assert_neutral(sized_event(**{field: value}), "invalid_size")

    def test_required_positive_chip_fields_reject_zero(self):
        for field in ("pot_before", "bb", "effective_stack", "to", "amount"):
            with self.subTest(field=field):
                self.assert_neutral(sized_event(**{field: 0}), "invalid_size")

    def test_inconsistent_financial_relationships_are_invalid(self):
        cases = (
            sized_event(amount=10999),
            sized_event(prior_bet=2001, amount=9999),
            sized_event(pot_before=1999),
            sized_event("bet", "flop"),
            sized_event(to=2000, amount=1000),
            sized_event(to=1999, amount=999),
            sized_event("call"),
            sized_event("call", to=1999, amount=999),
            sized_event("call", to=2000, amount=1, prior_bet=2000),
        )
        for index, event in enumerate(cases):
            with self.subTest(index=index):
                self.assert_neutral(event, "invalid_size")

    def test_preflop_reraise_with_no_previous_price_is_invalid(self):
        for label in ("3bet", "4bet", "5bet+"):
            with self.subTest(label=label):
                event = sized_event(previous_to=0, prior_bet=0, amount=12000)
                self.assert_neutral(event, "invalid_size", label)

    def test_preflop_aggression_requires_known_raise_order(self):
        for label in (None, "raise", "confirmed_reraise", "made_or_draw", "6bet", ""):
            with self.subTest(label=label):
                self.assert_neutral(sized_event(), "raise_order_unknown", label)

    def test_unknown_street_does_not_supply_a_size(self):
        for street in (None, "", "showdown", "Preflop"):
            with self.subTest(street=street):
                self.assert_neutral(sized_event(street=street), "invalid_size")

    def test_check_is_passive_even_without_financial_fields(self):
        self.assert_neutral({"action": "check", "street": "flop"}, "passive_action")

    def test_explicit_all_in_does_not_strengthen_sizing_evidence(self):
        for kind, changes in (
            ("raise", {}),
            ("call", {"to": 2000, "amount": 1000}),
        ):
            with self.subTest(kind=kind):
                self.assert_neutral(
                    sized_event(kind, allin=True, **changes), "stack_limited"
                )

    def test_payment_at_or_above_effective_remaining_stack_is_neutral(self):
        for stack in (11000, 10999):
            with self.subTest(stack=stack):
                self.assert_neutral(sized_event(effective_stack=stack), "stack_limited")
        self.assert_effect(
            sized_event(effective_stack=11001), "open", "open_bb", 6.0, "large", 1.25
        )

    def test_effect_does_not_mutate_or_share_state_with_input(self):
        for event in (
            sized_event(),
            sized_event(known=False),
            sized_event(bb=None),
            sized_event(allin=True),
        ):
            with self.subTest(event=event):
                original = deepcopy(event)
                first = range_sizing.describe(event, "open")
                second = range_sizing.describe(event, "open")
                self.assertEqual(first, second)
                self.assertIsNot(first, second)
                self.assertEqual(event, original)
                first["exponent"] = 99.0
                self.assertEqual(range_sizing.describe(event, "open"), second)
                self.assertEqual(event, original)


if __name__ == "__main__":
    unittest.main()
