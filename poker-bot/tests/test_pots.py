"""Side pots and per-opponent obligations; chip amounts are exact test observations."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pokerbot.poker import pots


def snapshot(bets, stacks=None, board=(), folded=(), all_in=(), pot=None, **extra):
    seats = {
        n: {
            "bet": v,
            "stack": (stacks or {}).get(n, 1000),
            "cards": n not in folded,
            "badge": "fold" if n in folded else "allin" if n in all_in else None,
            "name": n,
        }
        for n, v in bets.items()
    }
    return {
        "time": "now",
        "board": list(board),
        "seats": seats,
        "pot": pot if pot is not None else sum(v or 0 for v in bets.values()),
        "bb": 10,
        "actor": None,
        **extra,
    }


class TestSplitPots(unittest.TestCase):
    def test_three_layers_with_different_all_in_totals(self):
        r = pots.split_pots({"A": 100, "ME": 200, "B": 500, "C": 500})
        self.assertEqual([p["amount"] for p in r["pots"]], [400, 300, 600])
        self.assertEqual(
            [set(p["eligible"]) for p in r["pots"]],
            [{"A", "ME", "B", "C"}, {"ME", "B", "C"}, {"B", "C"}],
        )
        self.assertEqual(
            sum(p["amount"] for p in r["pots"] if "ME" in p["eligible"]), 700
        )

    def test_folded_money_stays_but_folded_player_cannot_win(self):
        r = pots.split_pots({"A": 100, "ME": 200, "B": 500, "C": 500, "D": 50}, {"D"})
        self.assertEqual(sum(p["amount"] for p in r["pots"]), 1350)
        self.assertEqual(
            sum(p["amount"] for p in r["pots"] if "ME" in p["eligible"]), 750
        )
        self.assertFalse(any("D" in p["eligible"] for p in r["pots"]))

    def test_unmatched_excess_is_not_a_contested_pot(self):
        r = pots.split_pots({"ME": 100, "A": 300})
        self.assertEqual([p["amount"] for p in r["pots"]], [200])
        self.assertEqual(r["unmatched"], {"A": 200})
        self.assertEqual(r["total"], 400)

    def test_one_eligible_player_can_claim_folded_money(self):
        r = pots.split_pots({"ME": 100, "A": 100, "B": 100}, {"A", "B"})
        self.assertEqual(r["pots"][0]["eligible"], ["ME"])
        self.assertEqual(r["pots"][0]["amount"], 300)

    def test_equal_contributions_and_zero_seat(self):
        r = pots.split_pots({"ME": 100, "A": 100, "B": 0})
        self.assertEqual(len(r["pots"]), 1)
        self.assertEqual(r["unmatched"], {})
        self.assertEqual(set(r["pots"][0]["eligible"]), {"ME", "A"})

    def test_invalid_amounts_are_not_zero(self):
        for amount in (None, -1, 0.5, True, "100"):
            with self.subTest(amount=amount), self.assertRaises(ValueError):
                pots.split_pots({"ME": amount, "A": 100})

    def test_money_is_conserved_across_five_seat_sizes(self):
        for a in (0, 1, 3, 10):
            for b in (0, 2, 5, 10):
                amounts = {"ME": a, "A": b, "B": 3, "C": 9, "D": 2}
                r = pots.split_pots(amounts, {"D"})
                self.assertEqual(
                    sum(p["amount"] for p in r["pots"]) + sum(r["unmatched"].values()),
                    sum(amounts.values()),
                )


class TestCallContext(unittest.TestCase):
    def context(self, call=400, **kwargs):
        return pots.call_context(
            {"A": 100, "ME": 100, "B": 500, "C": 500},
            {"A": 100, "ME": 100, "B": 500, "C": 500},
            {"A": 0, "ME": 100, "B": 0, "C": 0},
            set(),
            "ME",
            call,
            all_in={"A", "B", "C"},
            **kwargs,
        )

    def test_short_call_and_per_opponent_obligations_are_not_summed(self):
        r = self.context()
        self.assertTrue(r["known"])
        self.assertEqual(r["call_cost"], 100)
        self.assertEqual(
            {n: v["call_cost"] for n, v in r["obligations"].items()},
            {"A": 0, "B": 100, "C": 100},
        )
        self.assertEqual(r["eligible_pot_after_call"], 700)
        self.assertEqual(r["eligible_pot_before_call"], 600)
        self.assertEqual(
            [set(s) for s in r["opponents_by_pot"]], [{"A", "B", "C"}, {"B", "C"}]
        )

    def test_already_capped_call_button_is_accepted(self):
        self.assertEqual(self.context(100)["call_cost"], 100)

    def test_call_button_disagreement_is_unknown(self):
        self.assertFalse(self.context(150)["known"])
        self.assertIn("call_mismatch", self.context(150)["reasons"])

    def test_unknown_hero_stack_does_not_invent_call_cost(self):
        r = pots.call_context(
            {"ME": 100, "A": 300},
            {"ME": 100, "A": 300},
            {"ME": None, "A": 0},
            set(),
            "ME",
            200,
            all_in={"A"},
        )
        self.assertFalse(r["known"])
        self.assertIn("hero_stack_unknown", r["reasons"])

    def test_free_check_does_not_need_a_stack_to_establish_zero_cost(self):
        r = pots.call_context(
            {"ME": 100, "A": 100},
            {"ME": 100, "A": 100},
            {"ME": None, "A": 0},
            set(),
            "ME",
            0,
            all_in={"A"},
        )
        self.assertTrue(r["known"])
        self.assertEqual(r["call_cost"], 0)

    def test_future_opponent_calls_are_not_included(self):
        r = pots.call_context(
            {"ME": 0, "A": 100, "B": 0},
            {"ME": 0, "A": 100, "B": 0},
            {"ME": 100, "A": 0, "B": 100},
            set(),
            "ME",
            100,
            all_in={"A"},
        )
        self.assertEqual(r["eligible_pot_after_call"], 200)

    def test_folded_players_have_no_obligation_but_contribute_money(self):
        r = pots.call_context(
            {"ME": 0, "A": 100, "B": 50},
            {"ME": 0, "A": 100, "B": 50},
            {"ME": 100, "A": 0, "B": 100},
            {"B"},
            "ME",
            100,
            all_in={"A"},
        )
        self.assertEqual(set(r["obligations"]), {"A"})
        self.assertEqual(r["eligible_pot_after_call"], 250)


class TestPotLedger(unittest.TestCase):
    def setUp(self):
        self.ledger = pots.PotLedger()

    def test_late_cards_at_one_seat_cannot_explain_another_seats_fold(self):
        self.ledger.observe(snapshot({"ME": 500, "TR": 500}))
        self.ledger.invalidate("late_card_read", "TL")
        self.ledger.record_deferred_fold("TL", {"cards": False, "badge": "fold"})
        self.ledger.observe_status(snapshot({"BR": 0}, folded=["BR"]))
        self.ledger.observe(snapshot({"ME": 500, "TR": 500, "BR": 500}, folded=["BR"]))
        self.assertIn("seat_changed", self.ledger.permanent)

    def test_full_preflop_can_bootstrap_before_our_first_decision(self):
        self.ledger.observe(
            snapshot(
                {"ME": 100, "A": 100, "B": 500, "C": 500},
                {"ME": 100, "A": 0, "B": 0, "C": 0},
            )
        )
        r = self.ledger.context(400)
        self.assertTrue(r["required"])
        self.assertTrue(r["known"])
        self.assertEqual(r["eligible_pot_after_call"], 700)

    def test_three_streets_accumulate_once(self):
        self.ledger.observe(snapshot({"ME": 50, "A": 100, "B": 100}))
        self.ledger.observe(snapshot({"ME": 100, "A": 100, "B": 100}))
        self.ledger.observe(
            snapshot({"ME": 0, "A": 0, "B": 0}, board=["3c", "3h", "Kd"], pot=300)
        )
        s = snapshot(
            {"ME": 100, "A": 100, "B": 100}, {"B": 0}, board=["3c", "3h", "Kd"], pot=600
        )
        self.ledger.observe(s)
        self.ledger.observe(s)
        self.ledger.observe(
            snapshot(
                {"ME": 0, "A": 0, "B": 0},
                {"B": 0},
                board=["3c", "3h", "Kd", "5s"],
                pot=600,
            )
        )
        self.assertEqual(
            self.ledger.context(0)["contributions"], {"ME": 200, "A": 200, "B": 200}
        )

    def test_simultaneous_actions_do_not_make_amounts_unknown(self):
        self.ledger.observe(snapshot({"ME": 0, "A": 0, "B": 0}))
        self.ledger.observe(snapshot({"ME": 0, "A": 100, "B": 100}, {"A": 0, "B": 0}))
        self.assertTrue(self.ledger.context(100)["known"])
        self.assertEqual(self.ledger.context(100)["eligible_pot_after_call"], 300)

    def test_unknown_bet_recovers_on_same_street_without_inventing_zero(self):
        self.ledger.observe(snapshot({"ME": 0, "A": 0, "B": 0}))
        self.ledger.observe(snapshot({"ME": 0, "A": 100, "B": None}, {"A": 0}, pot=100))
        self.assertFalse(self.ledger.context(100)["known"])
        self.ledger.observe(snapshot({"ME": 0, "A": 100, "B": 0}, {"A": 0}, pot=100))
        self.assertTrue(self.ledger.context(100)["known"])

    def test_mid_hand_start_cannot_invent_prior_contributions(self):
        self.ledger.observe(
            snapshot({"ME": 0, "A": 100}, {"A": 0}, board=["3c", "3h", "Kd"], pot=700)
        )
        self.assertFalse(self.ledger.context(100)["known"])
        self.assertIn("late_start", self.ledger.context(100)["reasons"])

    def test_missing_closing_call_remains_unknown_after_street_change(self):
        self.ledger.observe(snapshot({"ME": 50, "A": 100, "B": 100}))
        self.ledger.observe(
            snapshot(
                {"ME": 0, "A": 0, "B": 0}, {"B": 0}, board=["3c", "3h", "Kd"], pot=300
            )
        )
        self.assertFalse(self.ledger.context(0)["known"])
        self.assertIn("missing_street_action", self.ledger.context(0)["reasons"])

    def test_chip_collection_is_not_a_refund(self):
        self.ledger.observe(snapshot({"ME": 100, "A": 100}, {"A": 0}))
        self.ledger.observe(snapshot({"ME": 0, "A": 0}, {"A": 0}, pot=200))
        self.assertEqual(self.ledger.returns, [])
        self.ledger.observe(
            snapshot({"ME": 0, "A": 0}, {"A": 0}, board=["3c", "3h", "Kd"], pot=200)
        )
        self.assertEqual(self.ledger.context(0)["contributions"], {"ME": 100, "A": 100})

    def test_exact_confirmed_unmatched_refund(self):
        self.ledger.observe(snapshot({"ME": 50, "A": 100}, {"ME": 0, "A": 0}))
        s = snapshot({"ME": 50, "A": 50}, {"ME": 0, "A": 50}, pot=100)
        self.ledger.observe(s)
        self.ledger.observe(s)
        self.assertEqual(self.ledger.returns, [{"seat": "A", "amount": 50}])
        r = self.ledger.context(0)
        self.assertTrue(r["known"])
        self.assertEqual(r["unmatched"], {})
        self.assertEqual(r["contributions"], {"ME": 50, "A": 50})

    def test_bet_decrease_without_refund_evidence_is_not_accepted(self):
        self.ledger.observe(snapshot({"ME": 50, "A": 100}, {"ME": 0, "A": 0}))
        self.ledger.observe(
            snapshot({"ME": 50, "A": 50}, {"ME": 0, "A": None}, pot=100)
        )
        self.assertFalse(self.ledger.context(0)["known"])
        self.assertEqual(self.ledger.returns, [])

    def test_disappearing_cards_are_not_fold_and_all_in_persists(self):
        self.ledger.observe(snapshot({"ME": 100, "A": 100}, {"A": 0}, all_in={"A"}))
        s = snapshot({"ME": 100, "A": 100}, {"A": None})
        s["seats"]["A"]["cards"] = False
        self.ledger.observe(s)
        self.assertEqual(self.ledger.context(0)["all_in"], ["A"])
        self.assertEqual(self.ledger.context(0)["folded"], [])

    def test_positive_stack_recovers_after_a_zero_at_unchanged_bet(self):
        for badge in (None, "allin"):
            with self.subTest(badge=badge):
                ledger = pots.PotLedger()
                ledger.observe(snapshot({"ME": 100, "A": 100}, {"A": 0}))
                s = snapshot({"ME": 100, "A": 100}, {"A": 2000})
                s["seats"]["A"]["badge"] = badge
                ledger.observe(s)
                r = ledger.context(0)
                self.assertTrue(r["required"])
                self.assertTrue(r["known"])
                self.assertEqual(
                    r["all_in_states"]["A"], "pending" if badge else "active"
                )
                self.assertNotIn("A", r["all_in"])
                self.assertEqual(r["contributions"], {"ME": 100, "A": 100})
                self.assertEqual(r["returns"], [])

    def test_same_frame_badge_and_positive_stack_have_known_money_and_pending_status(
        self,
    ):
        self.ledger.observe(snapshot({"ME": 100, "A": 100}, {"A": 2000}, all_in={"A"}))
        r = self.ledger.context(0)
        self.assertTrue(r["required"])
        self.assertTrue(r["known"])
        self.assertEqual(r["all_in_states"]["A"], "pending")
        self.assertNotIn("A", r["all_in"])

    def test_unread_or_zero_stack_does_not_reconfirm_after_recovery(self):
        for later_stack in (None, 0):
            with self.subTest(later_stack=later_stack):
                ledger = pots.PotLedger()
                ledger.observe(snapshot({"ME": 100, "A": 100}, {"A": 0}))
                ledger.observe(snapshot({"ME": 100, "A": 100}, {"A": 2000}))
                ledger.observe(snapshot({"ME": 100, "A": 100}, {"A": later_stack}))
                ledger.observe(
                    snapshot(
                        {"ME": 0, "A": 0},
                        {"A": later_stack},
                        board=["Qh", "Jh", "2c"],
                        pot=200,
                    )
                )
                self.assertTrue(ledger.context(0)["known"])
                self.assertNotIn("A", ledger.context(0)["all_in"])

    def test_unread_board_cannot_confirm_status_and_can_recover(self):
        self.ledger.observe(snapshot({"ME": 100, "A": 100}, {"A": 0}))
        self.ledger.observe(snapshot({"ME": 100, "A": 100}, {"A": 2000}, board=["?h"]))
        self.ledger.observe(snapshot({"ME": 100, "A": 100}, {"A": None}))
        self.assertTrue(self.ledger.context(0)["known"])
        self.assertNotIn("A", self.ledger.context(0)["all_in"])

    def test_refund_of_another_player_does_not_confirm_a_false_zero(self):
        self.ledger.observe(
            snapshot({"ME": 50, "A": 100, "B": 200}, {"ME": 0, "A": 0, "B": 0})
        )
        self.ledger.observe(
            snapshot({"ME": 50, "A": 100, "B": 200}, {"ME": 0, "A": 2000, "B": 0})
        )
        self.ledger.observe(
            snapshot(
                {"ME": 50, "A": 100, "B": 100}, {"ME": 0, "A": 2000, "B": 100}, pot=250
            )
        )
        r = self.ledger.context(0)
        self.assertEqual(r["returns"], [{"seat": "B", "amount": 100}])
        self.assertTrue(r["known"])
        self.assertNotIn("A", r["all_in"])

    def test_later_refund_preserves_known_money_without_confirming_a_false_zero(self):
        self.ledger.observe(snapshot({"ME": 50, "A": 100}, {"ME": 0, "A": 0}))
        self.ledger.observe(snapshot({"ME": 50, "A": 100}, {"ME": 0, "A": 2000}))
        self.ledger.observe(
            snapshot({"ME": 50, "A": 50}, {"ME": 0, "A": 2050}, pot=100)
        )
        r = self.ledger.context(0)
        self.assertEqual(r["returns"], [{"seat": "A", "amount": 50}])
        self.assertTrue(r["known"])
        self.assertNotIn("A", r["all_in"])

    def test_refund_from_nonzero_baseline_cannot_confirm_an_unaccepted_zero(self):
        for bad_frame in ("board", "bet"):
            with self.subTest(bad_frame=bad_frame):
                ledger = pots.PotLedger()
                ledger.observe(snapshot({"ME": 50, "A": 100}, {"ME": 1000, "A": 2000}))
                s = snapshot({"ME": 50, "A": 100}, {"ME": 1000, "A": 0})
                if bad_frame == "board":
                    s["board"] = ["?h"]
                else:
                    s["seats"]["A"]["bet"] = None
                ledger.observe(s)
                ledger.observe(
                    snapshot({"ME": 50, "A": 50}, {"ME": 1000, "A": 2050}, pot=100)
                )
                r = ledger.context(0)
                self.assertEqual(r["returns"], [{"seat": "A", "amount": 50}])
                self.assertTrue(r["known"])
                self.assertNotIn("A", r["all_in"])

    def test_unexplained_card_disappearance_is_unknown(self):
        self.ledger.observe(snapshot({"ME": 100, "A": 100}))
        s = snapshot({"ME": 100, "A": 100})
        s["seats"]["A"]["cards"] = False
        self.ledger.observe(s)
        self.assertFalse(self.ledger.context(0)["known"])
        self.assertNotIn("A", self.ledger.context(0)["folded"])

    def test_fold_keeps_money_and_ignores_name_ocr_variation(self):
        self.ledger.observe(
            snapshot({"ME": 100, "A": 100, "B": 50}, {"A": 0}, folded={"B"})
        )
        s = snapshot({"ME": 100, "A": 100, "B": 50}, {"A": 0}, folded={"B"})
        s["seats"]["A"]["name"] = "unreadable OCR name"
        self.ledger.observe(s)
        self.assertEqual(self.ledger.context(0)["eligible_pot_after_call"], 250)

    def test_bad_ocr_amount_does_not_poison_high_water_mark(self):
        self.ledger.observe(snapshot({"ME": 0, "A": 0}))
        self.ledger.observe(snapshot({"ME": 8, "A": 100}, {"A": 0}, pot=100))
        self.assertFalse(self.ledger.context(100)["known"])
        self.ledger.observe(snapshot({"ME": 0, "A": 100}, {"A": 0}, pot=100))
        self.assertTrue(self.ledger.context(100)["known"])

    def test_rounded_contributions_are_not_claimed_exact(self):
        s = snapshot({"ME": 100, "A": 300}, {"A": 0})
        s["seats"]["A"]["bet_exact"] = False
        self.ledger.observe(s)
        self.assertFalse(self.ledger.context(200)["known"])
        self.assertIn("imprecise_contribution", self.ledger.context(200)["reasons"])

    def test_rounded_hero_stack_cannot_cap_positive_call(self):
        s = snapshot({"ME": 100, "A": 300}, {"ME": 100, "A": 0})
        s["seats"]["ME"]["stack_exact"] = False
        self.ledger.observe(s)
        self.assertFalse(self.ledger.context(200)["known"])

    def test_missing_seat_does_not_remove_its_contribution(self):
        self.ledger.observe(snapshot({"ME": 100, "A": 100}, {"A": 0}))
        self.ledger.observe(snapshot({"ME": 100}, pot=200))
        r = self.ledger.context(0)
        self.assertFalse(r["known"])
        self.assertEqual(r["contributions"]["A"], 100)

    def test_all_in_symbol_without_readable_stack_requires_side_pot_safety(self):
        self.ledger.observe(snapshot({"ME": 0, "A": 100}, {"A": None}, all_in={"A"}))
        self.assertTrue(self.ledger.context(100)["required"])

    def test_known_exact_sum_can_match_rounded_pot_display(self):
        self.ledger.observe(snapshot({"ME": 0, "A": 0}))
        self.ledger.observe(
            snapshot({"ME": 550, "A": 550}, {"A": 0}, pot=1000, pot_step=1000)
        )
        self.assertTrue(self.ledger.context(0)["known"])

    def test_rounded_initial_pot_cannot_hide_money_from_before_capture(self):
        self.ledger.observe(
            snapshot({"ME": 550, "A": 550}, {"A": 0}, pot=1000, pot_step=1000)
        )
        self.assertFalse(self.ledger.context(0)["known"])

    def test_new_street_fold_closes_obligation_without_a_missing_call(self):
        self.ledger.observe(
            snapshot({"ME": 100, "A": 100, "B": 50, "C": 100}, {"A": 0})
        )
        self.ledger.observe(
            snapshot(
                {"ME": 0, "A": 0, "B": 0, "C": 0},
                {"A": 0},
                board=["3c", "3h", "Kd"],
                folded={"B"},
                pot=350,
            )
        )
        self.assertTrue(self.ledger.context(0)["known"])
        self.assertEqual(self.ledger.context(0)["contributions"]["B"], 50)

    def test_bad_first_new_street_pot_can_recover_from_exact_repeat(self):
        self.ledger.observe(snapshot({"ME": 100, "A": 100, "B": 100}, {"A": 0}))
        s = snapshot(
            {"ME": 0, "A": 0, "B": 0}, {"A": 0}, board=["3c", "3h", "Kd"], pot=0
        )
        self.ledger.observe(s)
        self.assertFalse(self.ledger.context(0)["known"])
        s["pot"] = 300
        self.ledger.observe(s)
        self.assertTrue(self.ledger.context(0)["known"])

    def test_rounded_new_street_pot_does_not_hide_unseen_bb_raise_and_call(self):
        s = snapshot(
            {"ME": 300, "A": 300, "B": 300}, {"ME": 1000, "A": 0, "B": 1000}, bb=300
        )
        s["actor"] = "ME"
        self.ledger.observe(s)
        self.ledger.observe(
            snapshot(
                {"ME": 0, "A": 0, "B": 0},
                {"ME": 900, "A": 0, "B": 900},
                board=["3c", "3h", "Kd"],
                pot=1000,
                pot_step=1000,
                bb=300,
            )
        )
        self.assertFalse(self.ledger.context(0)["known"])

    def test_unconfirmed_street_cannot_be_repaired_after_another_street_is_missed(self):
        self.ledger.observe(snapshot({"ME": 100, "A": 100, "B": 100}, {"A": 0}))
        self.ledger.observe(
            snapshot(
                {"ME": 0, "A": 0, "B": 0}, {"A": 0}, board=["3c", "3h", "Kd"], pot=1000
            )
        )
        self.ledger.observe(
            snapshot(
                {"ME": 0, "A": 0, "B": 0},
                {"A": 0},
                board=["3c", "3h", "Kd", "5s"],
                pot=300,
            )
        )
        self.assertFalse(self.ledger.context(0)["known"])

    def test_rounded_pot_cannot_hide_incompatible_current_street_total(self):
        self.ledger.observe(snapshot({"ME": 0, "A": 0, "B": 0}))
        self.ledger.observe(
            snapshot(
                {"ME": 0, "A": 100, "B": 100}, {"A": 0, "B": 0}, pot=1000, pot_step=1000
            )
        )
        self.assertFalse(self.ledger.context(100)["known"])


if __name__ == "__main__":
    unittest.main()
