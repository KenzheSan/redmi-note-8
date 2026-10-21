"""All-in evidence is separate from contribution accuracy and raw zero readings."""

import unittest

from pokerbot.poker.allin import AllInTracker
from tests.test_pots import snapshot


class TestAllInTracker(unittest.TestCase):
    def setUp(self):
        self.status = AllInTracker()

    def observe(self, s, totals=None, accepted=True, refunded=()):
        self.status.begin(s)
        if accepted:
            totals = (
                totals
                if totals is not None
                else {n: r["bet"] for n, r in s["seats"].items()}
            )
            self.status.accept(s, totals, refunded)

    def test_single_or_repeated_zero_alone_remains_pending(self):
        s = snapshot({"ME": 100, "A": 100}, {"A": 0})
        for _ in range(3):
            self.observe(s)
            self.assertNotIn("A", self.status.confirmed)
            self.assertEqual(self.status.states["A"], "pending")

    def test_accepted_badge_without_positive_counterevidence_confirms_all_in(self):
        for stack in (0, None):
            with self.subTest(stack=stack):
                self.status = AllInTracker()
                self.observe(
                    snapshot({"ME": 100, "A": 100}, {"A": stack}, all_in={"A"})
                )
                self.assertIn("A", self.status.confirmed)

    def test_unaccepted_badge_does_not_confirm_all_in(self):
        self.observe(
            snapshot({"ME": 100, "A": 100}, {"A": 0}, all_in={"A"}), accepted=False
        )
        self.assertEqual(self.status.states["A"], "pending")
        self.assertNotIn("A", self.status.confirmed)

    def test_exact_stack_exhaustion_confirms_without_a_badge(self):
        self.observe(snapshot({"ME": 50, "A": 50}, {"A": 100}))
        self.observe(snapshot({"ME": 50, "A": 150}, {"A": 0}))
        self.assertIn("A", self.status.confirmed)
        self.assertEqual(self.status.reasons["A"], "stack_exhausted")

    def test_false_zero_after_partial_spend_does_not_confirm_even_with_badge(self):
        self.observe(snapshot({"ME": 50, "A": 50}, {"A": 100}))
        self.observe(snapshot({"ME": 50, "A": 100}, {"A": 0}, all_in={"A"}))
        self.assertNotIn("A", self.status.confirmed)
        self.assertEqual(self.status.states["A"], "pending")

    def test_rounded_stack_or_contribution_cannot_prove_exhaustion(self):
        for field in ("stack_exact", "bet_exact"):
            with self.subTest(field=field):
                self.status = AllInTracker()
                start = snapshot({"ME": 50, "A": 50}, {"A": 100})
                start["seats"]["A"][field] = False
                self.observe(start)
                self.observe(snapshot({"ME": 50, "A": 150}, {"A": 0}))
                self.assertNotIn("A", self.status.confirmed)

    def test_positive_stack_recovers_after_a_false_zero(self):
        self.observe(snapshot({"ME": 100, "A": 100}, {"A": 0}))
        self.observe(snapshot({"ME": 100, "A": 100}, {"A": 2000}))
        self.assertEqual(self.status.states["A"], "active")
        self.assertNotIn("A", self.status.confirmed)

    def test_positive_stack_downgrades_a_confirmed_all_in(self):
        self.observe(snapshot({"ME": 100, "A": 100}, {"A": 0}, all_in={"A"}))
        self.observe(snapshot({"ME": 100, "A": 100}, {"A": 2000}))
        self.assertEqual(self.status.states["A"], "active")
        self.assertNotIn("A", self.status.confirmed)
        self.observe(snapshot({"ME": 100, "A": 100}, {"A": 0}))
        self.assertNotIn("A", self.status.confirmed)

    def test_positive_stack_and_badge_are_pending_without_poisoning_other_seats(self):
        self.observe(
            snapshot(
                {"ME": 100, "A": 100, "B": 100}, {"A": 2000, "B": 0}, all_in={"A", "B"}
            )
        )
        self.assertEqual(self.status.states["A"], "pending")
        self.assertEqual(self.status.confirmed, {"B"})

    def test_positive_after_confirmation_invalidates_consumed_spending_proof(self):
        for accepted in (True, False):
            for badge in ((), ("A",)):
                with self.subTest(accepted=accepted, badge=badge):
                    self.status = AllInTracker()
                    self.observe(snapshot({"ME": 50, "A": 50}, {"A": 100}))
                    self.observe(snapshot({"ME": 50, "A": 150}, {"A": 0}))
                    self.assertIn("A", self.status.confirmed)
                    self.observe(
                        snapshot({"ME": 50, "A": 150}, {"A": 100}), accepted=accepted
                    )
                    self.observe(snapshot({"ME": 50, "A": 150}, {"A": 0}, all_in=badge))
                    self.assertNotIn("A", self.status.confirmed)
                    self.assertEqual(self.status.states["A"], "pending")

    def test_unaccepted_positive_is_counterevidence_for_a_later_badge(self):
        self.observe(snapshot({"ME": 50, "A": 50}, {"A": 100}), accepted=False)
        self.observe(snapshot({"ME": 50, "A": 50}, {"A": 0}, all_in={"A"}))
        self.assertNotIn("A", self.status.confirmed)

    def test_recovered_positive_can_prove_a_later_genuine_all_in(self):
        self.observe(snapshot({"ME": 50, "A": 50}, {"A": 100}))
        self.observe(snapshot({"ME": 50, "A": 150}, {"A": 0}))
        self.observe(snapshot({"ME": 50, "A": 150}, {"A": 100}))
        self.observe(snapshot({"ME": 50, "A": 250}, {"A": 0}))
        self.assertIn("A", self.status.confirmed)
        self.assertEqual(self.status.reasons["A"], "stack_exhausted")

    def test_rounded_positive_cannot_be_disregarded_by_a_later_badge(self):
        s = snapshot({"ME": 50, "A": 50}, {"A": 100})
        s["seats"]["A"]["stack_exact"] = False
        self.observe(s)
        self.observe(snapshot({"ME": 50, "A": 150}, {"A": 0}, all_in={"A"}))
        self.assertNotIn("A", self.status.confirmed)

    def test_confirmed_all_in_survives_hidden_stack_and_cards(self):
        self.observe(snapshot({"ME": 100, "A": 100}, {"A": 0}, all_in={"A"}))
        s = snapshot({"ME": 100, "A": 100}, {"A": None})
        s["seats"]["A"]["cards"] = False
        self.observe(s)
        self.assertIn("A", self.status.confirmed)

    def test_fold_removes_pending_and_confirmed_status(self):
        for badge in ((), ("A",)):
            with self.subTest(badge=badge):
                self.status = AllInTracker()
                self.observe(snapshot({"ME": 100, "A": 100}, {"A": 0}, all_in=badge))
                self.observe(snapshot({"ME": 100, "A": 100}, {"A": 2000}, folded={"A"}))
                self.assertEqual(self.status.states["A"], "folded")
                self.assertNotIn("A", self.status.confirmed)

    def test_refund_suppresses_the_lingering_badge_episode(self):
        self.observe(snapshot({"ME": 50, "A": 100}, {"A": 0}, all_in={"A"}))
        s = snapshot({"ME": 50, "A": 50}, {"A": 50}, all_in={"A"})
        self.observe(s, refunded={"A"})
        self.observe(s)
        s["seats"]["A"]["stack"] = None
        self.observe(s)
        self.assertEqual(self.status.states["A"], "active")
        self.assertNotIn("A", self.status.confirmed)

    def test_return_does_not_disable_a_later_genuine_all_in(self):
        self.observe(snapshot({"ME": 50, "A": 100}, {"A": 0}, all_in={"A"}))
        self.observe(
            snapshot({"ME": 50, "A": 50}, {"A": 50}, all_in={"A"}), refunded={"A"}
        )
        self.observe(snapshot({"ME": 50, "A": 100}, {"A": 0}, all_in={"A"}))
        self.assertIn("A", self.status.confirmed)
        self.assertEqual(self.status.reasons["A"], "stack_exhausted")

    def test_badge_can_start_a_new_episode_after_it_clears(self):
        self.observe(snapshot({"ME": 50, "A": 100}, {"A": 0}, all_in={"A"}))
        self.observe(
            snapshot({"ME": 50, "A": 50}, {"A": 50}, all_in={"A"}), refunded={"A"}
        )
        self.observe(snapshot({"ME": 50, "A": 50}, {"A": 50}))
        self.observe(snapshot({"ME": 50, "A": 100}, {"A": None}, all_in={"A"}))
        self.assertIn("A", self.status.confirmed)

    def test_pending_stack_animation_preserves_the_exhaustion_anchor(self):
        self.observe(snapshot({"ME": 50, "A": 50}, {"A": 100}))
        self.observe(snapshot({"ME": 50, "A": 150}, {"A": 100}, all_in={"A"}))
        self.assertNotIn("A", self.status.confirmed)
        self.observe(snapshot({"ME": 50, "A": 150}, {"A": 0}, all_in={"A"}))
        self.assertIn("A", self.status.confirmed)

    def test_cumulative_contributions_prove_spending_across_streets(self):
        self.observe(snapshot({"ME": 50, "A": 50}, {"A": 100}))
        self.observe(
            snapshot({"ME": 0, "A": 100}, {"A": 0}, board=["Qh", "Jh", "2c"]),
            totals={"ME": 50, "A": 150},
        )
        self.assertIn("A", self.status.confirmed)
