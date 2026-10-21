"""Approved recovery policy: exact money survives uncertain all-in status."""

import unittest

from pokerbot.poker import pots
from tests.test_pots import snapshot


class TestAllInLedger(unittest.TestCase):
    def setUp(self):
        self.ledger = pots.PotLedger()

    def test_single_zero_is_not_in_confirmed_context(self):
        self.ledger.observe(snapshot({"ME": 100, "A": 100}, {"A": 0}))
        r = self.ledger.context(0)
        self.assertTrue(r["known"])
        self.assertEqual(r["all_in"], [])
        self.assertEqual(r["all_in_states"]["A"], "pending")

    def test_false_zero_recovers_without_poisoning_money(self):
        self.ledger.observe(snapshot({"ME": 100, "A": 100}, {"A": 0}))
        self.ledger.observe(snapshot({"ME": 100, "A": 100}, {"A": 2000}))
        r = self.ledger.context(0)
        self.assertTrue(r["known"])
        self.assertEqual(r["all_in"], [])
        self.assertEqual(r["all_in_states"]["A"], "active")

    def test_folded_status_does_not_block_known_dead_money(self):
        self.ledger.observe(snapshot({"ME": 100, "A": 100, "B": 100}, {"A": 0}))
        self.ledger.observe(snapshot({"ME": 100, "A": 100, "B": 100}, {"A": 2000}))
        self.ledger.observe(
            snapshot({"ME": 100, "A": 100, "B": 100}, {"A": 2000}, folded={"A"})
        )
        r = self.ledger.context(0)
        self.assertTrue(r["known"])
        self.assertEqual(r["all_in_states"]["A"], "folded")
        self.assertEqual(r["eligible_pot_after_call"], 300)
        self.assertNotIn("A", r["pots"][0]["eligible"])

    def test_fold_cannot_repair_unread_contribution(self):
        self.ledger.observe(snapshot({"ME": 100, "A": 100, "B": 100}, {"A": 0}))
        self.ledger.observe(
            snapshot(
                {"ME": 100, "A": None, "B": 100}, {"A": 2000}, folded={"A"}, pot=300
            )
        )
        self.assertFalse(self.ledger.context(0)["known"])
        self.assertIn("unread_bet", self.ledger.context(0)["reasons"])

    def test_lingering_badge_after_balanced_refund_is_not_a_new_conflict(self):
        self.ledger.observe(
            snapshot({"ME": 50, "A": 100}, {"ME": 0, "A": 0}, all_in={"ME", "A"})
        )
        s = snapshot({"ME": 50, "A": 50}, {"ME": 0, "A": 50}, all_in={"A"}, pot=100)
        for _ in range(3):
            self.ledger.observe(s)
            r = self.ledger.context(0)
            self.assertTrue(r["known"])
            self.assertNotIn("A", r["all_in"])
            self.assertEqual(r["all_in_states"]["A"], "active")
        self.assertEqual(self.ledger.returns, [{"seat": "A", "amount": 50}])

    def test_stack_first_refund_retains_the_balanced_baseline(self):
        self.ledger.observe(
            snapshot({"ME": 50, "A": 100}, {"ME": 0, "A": 0}, all_in={"ME", "A"})
        )
        early = snapshot({"ME": 50, "A": 100}, {"ME": 0, "A": 50}, all_in={"A"})
        self.ledger.observe(early)
        self.ledger.observe(early)
        self.assertTrue(self.ledger.context(0)["known"])
        self.assertNotIn("A", self.ledger.context(0)["all_in"])
        final = snapshot({"ME": 50, "A": 50}, {"ME": 0, "A": 50}, all_in={"A"}, pot=100)
        self.ledger.observe(final)
        r = self.ledger.context(0)
        self.assertTrue(r["known"])
        self.assertEqual(r["contributions"], {"ME": 50, "A": 50})
        self.assertEqual(r["returns"], [{"seat": "A", "amount": 50}])

    def test_bet_or_pot_first_refund_recovers_only_when_all_amounts_balance(self):
        for first in ("bet", "pot"):
            with self.subTest(first=first):
                ledger = pots.PotLedger()
                ledger.observe(
                    snapshot(
                        {"ME": 50, "A": 100}, {"ME": 0, "A": 0}, all_in={"ME", "A"}
                    )
                )
                early = snapshot(
                    {"ME": 50, "A": 50 if first == "bet" else 100},
                    {"ME": 0, "A": 0},
                    pot=100,
                )
                ledger.observe(early)
                self.assertFalse(ledger.context(0)["known"])
                ledger.observe(
                    snapshot(
                        {"ME": 50, "A": 50}, {"ME": 0, "A": 50}, all_in={"A"}, pot=100
                    )
                )
                self.assertTrue(ledger.context(0)["known"])
                self.assertEqual(ledger.returns, [{"seat": "A", "amount": 50}])

    def test_candidate_zero_does_not_excuse_missing_street_call(self):
        self.ledger.observe(snapshot({"ME": 100, "A": 50}, {"A": 0}))
        self.assertNotIn("A", self.ledger.context(0)["all_in"])
        self.ledger.observe(
            snapshot({"ME": 0, "A": 0}, {"A": 0}, board=["Qh", "Jh", "2c"], pot=150)
        )
        self.assertFalse(self.ledger.context(0)["known"])
        self.assertIn("missing_street_action", self.ledger.context(0)["reasons"])

    def test_unknown_card_participation_still_blocks_money(self):
        self.ledger.observe(snapshot({"ME": 100, "A": 100}, {"A": 0}))
        s = snapshot({"ME": 100, "A": 100}, {"A": None})
        s["seats"]["A"]["cards"] = False
        self.ledger.observe(s)
        self.assertFalse(self.ledger.context(0)["known"])
        self.assertIn("card_state_unknown", self.ledger.context(0)["reasons"])

    def test_accepted_stack_exhaustion_confirms_status(self):
        self.ledger.observe(snapshot({"ME": 100, "A": 50}, {"A": 50}))
        self.ledger.observe(snapshot({"ME": 100, "A": 100}, {"A": 0}))
        r = self.ledger.context(0)
        self.assertTrue(r["known"])
        self.assertIn("A", r["all_in"])
        self.assertEqual(r["all_in_reasons"]["A"], "stack_exhausted")

    def test_rejected_amounts_cannot_confirm_a_zero_or_badge(self):
        self.ledger.observe(snapshot({"ME": 100, "A": 50}, {"A": 50}))
        self.ledger.observe(
            snapshot({"ME": 100, "A": 100}, {"A": 0}, all_in={"A"}, pot=900)
        )
        self.assertNotIn("A", self.ledger.context(0)["all_in"])

    def test_positive_stack_invalidates_a_past_short_all_in_closure(self) -> None:
        self.ledger.observe(
            snapshot({"ME": 100, "A": 50, "B": 100}, {"A": 0}, all_in={"A"})
        )
        flop = snapshot(
            {"ME": 0, "A": 0, "B": 0}, {"A": 0}, board=["Qh", "Jh", "2c"], pot=250
        )
        self.ledger.observe(flop)
        self.assertTrue(self.ledger.context(0)["known"])
        self.assertIn("A", self.ledger.context(0)["all_in"])

        flop["seats"]["A"]["stack"] = 2000
        self.ledger.observe(flop)
        r = self.ledger.context(0)
        self.assertNotIn("A", r["all_in"])
        self.assertFalse(r["known"])
        self.assertIn("all_in_closure_invalidated", r["reasons"])
        self.assertEqual(r["contributions"], {"ME": 100, "A": 50, "B": 100})

    def test_rejected_counterobservation_still_invalidates_past_all_in_closure(
        self,
    ) -> None:
        for rejected in ("bet", "pot", "board"):
            with self.subTest(rejected=rejected):
                ledger = pots.PotLedger()
                ledger.observe(
                    snapshot({"ME": 100, "A": 50, "B": 100}, {"A": 0}, all_in={"A"})
                )
                ledger.observe(
                    snapshot(
                        {"ME": 0, "A": 0, "B": 0},
                        {"A": 0},
                        board=["Qh", "Jh", "2c"],
                        pot=250,
                    )
                )
                counter = snapshot(
                    {"ME": 0, "A": 0, "B": 0},
                    {"A": 2000},
                    board=["Qh", "Jh", "2c"],
                    pot=250,
                )
                if rejected == "bet":
                    counter["seats"]["A"]["bet"] = None
                elif rejected == "pot":
                    counter["pot"] = 900
                else:
                    counter["board"] = ["?h"]
                ledger.observe(counter)
                self.assertNotIn("A", ledger.context(0)["all_in"])
                self.assertIn(
                    "all_in_closure_invalidated", ledger.context(0)["reasons"]
                )

                ledger.observe(
                    snapshot(
                        {"ME": 0, "A": 0, "B": 0},
                        {"A": None},
                        board=["Qh", "Jh", "2c"],
                        pot=250,
                    )
                )
                self.assertFalse(ledger.context(0)["known"])
                self.assertNotIn("A", ledger.context(0)["all_in"])

    def test_equal_stakes_do_not_depend_on_past_all_in_status(self) -> None:
        self.ledger.observe(
            snapshot({"ME": 100, "A": 100, "B": 100}, {"A": 0}, all_in={"A"})
        )
        self.ledger.observe(
            snapshot(
                {"ME": 0, "A": 0, "B": 0}, {"A": 0}, board=["Qh", "Jh", "2c"], pot=300
            )
        )
        self.assertIn("A", self.ledger.context(0)["all_in"])
        self.ledger.observe(
            snapshot(
                {"ME": 0, "A": 0, "B": 0},
                {"A": 2000},
                board=["Qh", "Jh", "2c"],
                pot=300,
            )
        )
        r = self.ledger.context(0)
        self.assertTrue(r["known"])
        self.assertNotIn("A", r["all_in"])
        self.assertNotIn("all_in_closure_invalidated", r["reasons"])

    def test_missing_stack_and_cards_preserve_past_all_in_closure(self) -> None:
        self.ledger.observe(
            snapshot({"ME": 100, "A": 50, "B": 100}, {"A": 0}, all_in={"A"})
        )
        flop = snapshot(
            {"ME": 0, "A": 0, "B": 0}, {"A": None}, board=["Qh", "Jh", "2c"], pot=250
        )
        flop["seats"]["A"]["cards"] = False
        self.ledger.observe(flop)
        self.ledger.observe(flop)
        r = self.ledger.context(0)
        self.assertTrue(r["known"])
        self.assertIn("A", r["all_in"])

    def test_later_fold_cannot_repair_an_invalidated_short_closure(self) -> None:
        self.ledger.observe(
            snapshot({"ME": 100, "A": 50, "B": 100}, {"A": 0}, all_in={"A"})
        )
        self.ledger.observe(
            snapshot(
                {"ME": 0, "A": 0, "B": 0}, {"A": 0}, board=["Qh", "Jh", "2c"], pot=250
            )
        )
        self.ledger.observe(
            snapshot(
                {"ME": 0, "A": 0, "B": 0},
                {"A": 2000},
                board=["Qh", "Jh", "2c"],
                pot=250,
            )
        )
        self.ledger.observe(
            snapshot(
                {"ME": 0, "A": 0, "B": 0},
                {"A": 2000},
                folded={"A"},
                board=["Qh", "Jh", "2c"],
                pot=250,
            )
        )
        r = self.ledger.context(0)
        self.assertFalse(r["known"])
        self.assertEqual(r["all_in"], [])
        self.assertIn("all_in_closure_invalidated", r["reasons"])

    def test_only_the_seat_with_a_short_closure_is_a_historical_dependency(
        self,
    ) -> None:
        self.ledger.observe(
            snapshot(
                {"ME": 100, "A": 50, "B": 100}, {"A": 0, "B": 0}, all_in={"A", "B"}
            )
        )
        self.ledger.observe(
            snapshot(
                {"ME": 0, "A": 0, "B": 0},
                {"A": 0, "B": 0},
                board=["Qh", "Jh", "2c"],
                pot=250,
            )
        )
        self.ledger.observe(
            snapshot(
                {"ME": 0, "A": 0, "B": 0},
                {"A": 0, "B": 2000},
                board=["Qh", "Jh", "2c"],
                pot=250,
            )
        )
        r = self.ledger.context(0)
        self.assertTrue(r["known"])
        self.assertEqual(r["all_in"], ["A"])
        self.ledger.observe(
            snapshot(
                {"ME": 0, "A": 0, "B": 0},
                {"A": 2000, "B": 2000},
                board=["Qh", "Jh", "2c"],
                pot=250,
            )
        )
        self.assertFalse(self.ledger.context(0)["known"])
        self.assertEqual(self.ledger.context(0)["all_in"], [])

    def test_card_disappearance_before_closure_does_not_hide_its_dependency(
        self,
    ) -> None:
        self.ledger.observe(
            snapshot({"ME": 100, "A": 50, "B": 100}, {"A": 0}, all_in={"A"})
        )
        unseen = snapshot({"ME": 100, "A": 50, "B": 100}, {"A": None})
        unseen["seats"]["A"]["cards"] = False
        self.ledger.observe(unseen)
        self.assertTrue(self.ledger.context(0)["known"])
        self.assertIn("A", self.ledger.context(0)["all_in"])
        self.ledger.observe(
            snapshot(
                {"ME": 0, "A": 0, "B": 0},
                {"A": None},
                board=["Qh", "Jh", "2c"],
                pot=250,
            )
        )
        self.assertTrue(self.ledger.context(0)["known"])

        self.ledger.observe(
            snapshot(
                {"ME": 0, "A": 0, "B": 0},
                {"A": 2000},
                board=["Qh", "Jh", "2c"],
                pot=250,
            )
        )
        r = self.ledger.context(0)
        self.assertNotIn("A", r["all_in"])
        self.assertFalse(r["known"])
        self.assertIn("all_in_closure_invalidated", r["reasons"])

    def test_positive_closing_stack_after_card_disappearance_cannot_waive_call(
        self,
    ) -> None:
        self.ledger.observe(
            snapshot({"ME": 100, "A": 50, "B": 100}, {"A": 0}, all_in={"A"})
        )
        unseen = snapshot({"ME": 100, "A": 50, "B": 100}, {"A": None})
        unseen["seats"]["A"]["cards"] = False
        self.ledger.observe(unseen)
        self.ledger.observe(
            snapshot(
                {"ME": 0, "A": 0, "B": 0},
                {"A": 2000},
                board=["Qh", "Jh", "2c"],
                pot=250,
            )
        )
        r = self.ledger.context(0)
        self.assertNotIn("A", r["all_in"])
        self.assertFalse(r["known"])
        self.assertIn("missing_street_action", r["reasons"])

    def test_fold_after_closure_cannot_prove_an_earlier_fold(self) -> None:
        self.ledger.observe(
            snapshot({"ME": 100, "A": 50, "B": 100}, {"A": 0}, all_in={"A"})
        )
        self.ledger.observe(
            snapshot(
                {"ME": 0, "A": 0, "B": 0}, {"A": 0}, board=["Qh", "Jh", "2c"], pot=250
            )
        )
        self.ledger.observe(
            snapshot(
                {"ME": 0, "A": 0, "B": 0},
                {"A": None},
                folded={"A"},
                board=["Qh", "Jh", "2c"],
                pot=250,
            )
        )
        r = self.ledger.context(0)
        self.assertFalse(r["known"])
        self.assertEqual(r["all_in"], [])
        self.assertIn("all_in_closure_invalidated", r["reasons"])

    def test_rejected_counterobservation_cannot_erase_closing_participation(
        self,
    ) -> None:
        self.ledger.observe(
            snapshot({"ME": 100, "A": 50, "B": 100}, {"A": 0}, all_in={"A"})
        )
        unseen = snapshot({"ME": 100, "A": 50, "B": 100}, {"A": None})
        unseen["seats"]["A"]["cards"] = False
        self.ledger.observe(unseen)
        self.ledger.observe(
            snapshot({"ME": 100, "A": 50, "B": 100}, {"A": 2000}, board=["?h"])
        )
        self.assertNotIn("A", self.ledger.context(0)["all_in"])
        self.ledger.observe(
            snapshot(
                {"ME": 0, "A": 0, "B": 0},
                {"A": None},
                board=["Qh", "Jh", "2c"],
                pot=250,
            )
        )
        r = self.ledger.context(0)
        self.assertFalse(r["known"])
        self.assertNotIn("A", r["all_in"])
        self.assertIn("missing_street_action", r["reasons"])

    def test_hidden_cards_after_recovery_cannot_erase_closing_participation(
        self,
    ) -> None:
        self.ledger.observe(
            snapshot({"ME": 100, "A": 50, "B": 100}, {"A": 0}, all_in={"A"})
        )
        unseen = snapshot({"ME": 100, "A": 50, "B": 100}, {"A": 2000})
        unseen["seats"]["A"]["cards"] = False
        self.ledger.observe(unseen)
        self.assertNotIn("A", self.ledger.context(0)["all_in"])
        self.ledger.observe(
            snapshot(
                {"ME": 0, "A": 0, "B": 0},
                {"A": 2000},
                board=["Qh", "Jh", "2c"],
                pot=250,
            )
        )
        r = self.ledger.context(0)
        self.assertFalse(r["known"])
        self.assertNotIn("A", r["all_in"])
        self.assertIn("missing_street_action", r["reasons"])
