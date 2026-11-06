"""Controlled K/M variants of the observed QdTd hand; no recorded animation is claimed."""

import unittest
from copy import deepcopy

from pokerbot.poker import history, pots
from tests.test_history import frame, seat
from tests.test_pots import snapshot


def opening():
    return frame(
        {"ME": seat(99000, 1000), "TR": seat(98000, 2000, name="Nico")},
        pot=3000,
        at_start=True,
    )


def raised():
    value = opening()
    value.update(pot=14000, at_start=False)
    value["seats"]["ME"].update(stack=88000, bet=12000)
    return value


def rounded(value, seat_name, field, displayed, step):
    value = deepcopy(value)
    value["seats"][seat_name].update(
        {field: displayed, field + "_exact": False, field + "_step": step}
    )
    return value


class TestAmountAccounting(unittest.TestCase):
    def test_deferred_frame_revokes_money_until_a_settled_observation(self):
        hand = history.HandHistory("s:1", ["Qd", "Td"])
        s = opening()
        hand.observe(s)
        self.assertTrue(hand.pot_ledger.context(1000)["known"])
        s.update(pot=14000, actor=None)
        s["seats"]["TR"].update(stack=None, bet=2500)
        hand.observe(s)
        self.assertIsNone(hand.pot_ledger.resolved)
        self.assertIn("money_frame_deferred", hand.pot_ledger.context(1500)["reasons"])
        self.assertFalse(hand.pot_ledger.context(1500)["known"])
        s.update(pot=3500, actor="ME")
        s["seats"]["TR"].update(stack=97500, bet=2500)
        hand.observe(s)
        self.assertTrue(hand.pot_ledger.context(1500)["known"])
        self.assertEqual(hand.pot_ledger.resolved["seats"]["TR"]["stack"], 97500)

    def test_exact_accepted_stack_delta_recovers_rounded_qdtd_raise(self):
        ledger = pots.PotLedger()
        ledger.observe(opening())
        ledger.observe(rounded(raised(), "ME", "bet", 12000, 1000))
        result = ledger.context(0)
        self.assertTrue(result["known"], result["reasons"])
        self.assertEqual(result["street_bets"]["ME"], 12000)
        self.assertTrue(ledger.resolved["seats"]["ME"]["bet_exact"])
        recovery = ledger.amount_recovery["recoveries"][0]
        self.assertEqual(
            (recovery["seat"], recovery["field"], recovery["step"]), ("ME", "bet", 1000)
        )

    def test_exact_accepted_total_recovers_rounded_stack(self):
        ledger = pots.PotLedger()
        ledger.observe(opening())
        ledger.observe(rounded(raised(), "ME", "stack", 88000, 1000))
        self.assertEqual(ledger.stacks["ME"], 88000)
        self.assertTrue(ledger.context(0)["known"])

    def test_rounded_raise_can_differ_from_displayed_number(self):
        ledger = pots.PotLedger()
        ledger.observe(opening())
        after = raised()
        after["seats"]["ME"].update(bet=12345, stack=87655)
        after["pot"] = 14345
        ledger.observe(rounded(after, "ME", "bet", 12000, 1000))
        self.assertEqual(ledger.context(0)["street_bets"]["ME"], 12345)
        self.assertTrue(ledger.context(0)["known"])

    def test_pot_conflict_does_not_advance_accepted_money_or_anchor(self):
        ledger = pots.PotLedger()
        ledger.observe(opening())
        after = rounded(raised(), "ME", "bet", 12000, 1000)
        after["pot"] = 13000
        ledger.observe(after)
        self.assertFalse(ledger.context(0)["known"])
        self.assertEqual(ledger.bets["ME"], 1000)
        ledger.observe(rounded(raised(), "ME", "bet", 12000, 1000))
        self.assertTrue(ledger.context(0)["known"])
        self.assertEqual(ledger.bets["ME"], 12000)

    def test_repeated_rounding_does_not_invent_a_first_anchor(self):
        ledger = pots.PotLedger()
        value = rounded(raised(), "ME", "bet", 12000, 1000)
        value["seats"]["ME"].update(stack=88000, stack_exact=False, stack_step=1000)
        for _ in range(3):
            ledger.observe(value)
            self.assertFalse(ledger.context(0)["known"])

    def test_new_street_cannot_use_preflop_stack_anchor(self):
        ledger = pots.PotLedger()
        before = opening()
        before["seats"]["ME"].update(bet=2000, stack=98000)
        before["pot"] = 4000
        ledger.observe(before)
        after = deepcopy(before)
        after.update(board=["3c", "3h", "Kd"], at_start=False)
        for rec in after["seats"].values():
            rec["bet"] = 0
        after["seats"]["ME"].update(stack=98000, stack_exact=False, stack_step=1000)
        ledger.observe(after)
        self.assertIsNone(ledger.stacks["ME"])

    def test_derived_zero_does_not_prove_an_all_in(self):
        ledger = pots.PotLedger()
        before = opening()
        before["seats"]["TR"].update(stack=1000)
        ledger.observe(before)
        after = deepcopy(before)
        after["seats"]["TR"].update(
            bet=3000, stack=0, stack_exact=False, stack_step=1000
        )
        after["pot"] = 4000
        ledger.observe(after)
        self.assertEqual(ledger.stacks["TR"], 0)
        self.assertNotIn("TR", ledger.all_in)

    def test_history_records_exact_delta_with_raw_recovery_provenance(self):
        hand = history.HandHistory("s:qtd", ["Qd", "Td"])
        hand.observe(opening())
        after = raised()
        after["seats"]["ME"].update(bet=12345, stack=87655)
        after["pot"] = 14345
        events = hand.observe(rounded(after, "ME", "bet", 12000, 1000))
        action = next(row for row in events if row["type"] == "action")
        self.assertEqual((action["to"], action["amount"]), (12345, 11345))
        snap = next(row for row in events if row["type"] == "snapshot")
        self.assertEqual(snap["seats"]["ME"]["bet"], 12345)
        report = snap["amount_recovery"]["recoveries"]
        self.assertEqual(report[0]["before"], 12000)
        self.assertEqual(report[0]["value"], 12345)

    def test_unresolved_rounded_action_keeps_its_size_unproven(self):
        # '12K' (11500..12999) over a 2000 price can only be a raise: its type is range evidence
        # (agreed with the user 2026-10-26), but the rounded chips never become a proven size.
        hand = history.HandHistory("s:qtd", ["Qd", "Td"])
        hand.observe(opening())
        after = rounded(raised(), "ME", "bet", 12000, 1000)
        after["seats"]["ME"].update(stack=None, stack_exact=False, stack_step=0)
        after.update(pot=14000, pot_step=1000)
        events = hand.observe(after)
        action = next(row for row in events if row["type"] == "action")
        self.assertEqual(
            (action["action"], action["certainty"], action["rounded"]),
            ("raise", "inferred", True),
        )
        self.assertFalse(action["sizing"]["known"])

    def test_stack_first_refund_does_not_replace_the_last_accepted_invariant(self):
        ledger = pots.PotLedger()
        ledger.observe(snapshot({"ME": 500, "A": 1000}, {"ME": 0, "A": 0}))
        pending = snapshot({"ME": 500, "A": 1000}, {"ME": 0, "A": 500})
        ledger.observe(pending)
        value = rounded(pending, "A", "bet", 1000, 1000)
        ledger.observe(value)
        self.assertFalse(ledger.context(0)["known"])
        self.assertFalse(ledger.resolved["seats"]["A"]["bet_exact"])
        self.assertEqual(ledger.amount_recovery["recoveries"], [])

    def test_exact_animation_cannot_change_the_initial_same_street_invariant(self):
        for first in ("stack", "bet"):
            with self.subTest(first=first):
                ledger = pots.PotLedger()
                ledger.observe(opening())
                animation = opening()
                if first == "stack":
                    animation["seats"]["TR"]["stack"] = 97500
                else:
                    animation["seats"]["TR"]["bet"] = 2500
                    animation["pot"] = 3500
                ledger.observe(animation)
                after = opening()
                after["seats"]["TR"].update(bet=2500, stack=97500)
                after.update(pot=3000, pot_step=1000)
                after = (
                    rounded(after, "TR", "bet", 2000, 1000)
                    if first == "stack"
                    else rounded(after, "TR", "stack", 98000, 1000)
                )
                ledger.observe(after)
                self.assertTrue(
                    ledger.context(1500)["known"], ledger.context(1500)["reasons"]
                )
                self.assertEqual(ledger.bets["TR"], 2500)
                self.assertEqual(ledger.stacks["TR"], 97500)
                self.assertEqual(ledger.resolved["pot"], 3500)

    def refund_frames(self):
        base = opening()
        base.update(pot=4000, actor=None)
        base["seats"]["ME"].update(bet=2000, stack=98000)
        base["seats"]["TR"].update(bet=2000, stack=11000)
        before = deepcopy(base)
        before["seats"]["TR"].update(bet=2500, stack=10500)
        before["pot"] = 4500
        return base, before, deepcopy(base)

    def imprecise_refund_frame(self, value, field):
        if field == "pot":
            value = deepcopy(value)
            value.update(pot=4000, pot_step=1000)
            return value
        displayed = (
            10000
            if field == "stack" and value["seats"]["TR"][field] == 10500
            else value["seats"]["TR"][field]
        )
        if field == "bet":
            displayed = 2000
        return rounded(value, "TR", field, displayed, 1000)

    def test_refund_requires_original_precision_in_both_frames(self):
        for place in ("before", "after"):
            for field in ("stack", "bet", "pot"):
                with self.subTest(place=place, field=field):
                    base, before, after = self.refund_frames()
                    if place == "before":
                        before = self.imprecise_refund_frame(before, field)
                    else:
                        after = self.imprecise_refund_frame(after, field)
                    ledger = pots.PotLedger()
                    ledger.observe(base)
                    ledger.observe(before)
                    self.assertTrue(ledger.context(500)["known"])
                    ledger.observe(after)
                    self.assertEqual(ledger.returns, [])
                    self.assertFalse(ledger.context(0)["known"])
                    self.assertEqual(ledger.bets["TR"], 2500)

    def test_an_exact_repeat_restores_original_refund_proof(self):
        base, before, after = self.refund_frames()
        ledger = pots.PotLedger()
        ledger.observe(base)
        ledger.observe(self.imprecise_refund_frame(before, "stack"))
        ledger.observe(before)
        ledger.observe(after)
        self.assertEqual(ledger.returns, [{"seat": "TR", "amount": 500}])
        self.assertTrue(ledger.context(0)["known"])


if __name__ == "__main__":
    unittest.main()
