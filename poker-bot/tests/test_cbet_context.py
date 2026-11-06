"""Current-frame evidence for bounded postflop bets."""

import unittest
from types import SimpleNamespace

from pokerbot.poker import cbet_context


def current_hand():
    seats = {n: {"cards": True, "stack": 10000, "bet": 0} for n in ("ME", "TR")}
    snapshot = {
        "time": "now",
        "board": ["Kd", "7h", "2c"],
        "pot": 3000,
        "actor": "ME",
        "dealer": "ME",
        "seat_order": ["ME", "TR"],
        "seats": seats,
    }
    return SimpleNamespace(
        previous=snapshot,
        hole=["Ah", "Qh"],
        folded=set(),
        events=[
            {"type": "hand_start", "players": seats},
            {
                "type": "action",
                "street": "flop",
                "seat": "TR",
                "action": "check",
                "certainty": "observed",
                "to": 0,
            },
        ],
        pot_ledger=SimpleNamespace(
            folded=set(),
            all_in=set(),
            context=lambda call: {"reasons": []},
        ),
    )


def build(hand, **kwargs):
    return cbet_context.build(
        hand,
        ["Ah", "Qh"],
        ["Kd", "7h", "2c"],
        0,
        observed_at="now",
        dealer=kwargs.pop("dealer", hand.previous.get("dealer")),
        aggressor=True,
        **kwargs,
    )


class TestCbetContext(unittest.TestCase):
    def test_position_uses_explicit_proof_instead_of_raw_chip(self):
        hand = current_hand()
        hand.previous["dealer"] = None
        self.assertTrue(build(hand, dealer="ME")["last_to_act"])
        hand.previous["dealer"] = "ME"
        self.assertFalse(build(hand, dealer=None)["last_to_act"])

    def test_unlabelled_continuous_opponent_is_allowed(self):
        result = build(current_hand())
        self.assertEqual(result["opponents"], ["TR"])
        self.assertTrue(result["participation_known"])
        self.assertTrue(result["last_to_act"])
        self.assertTrue(result["opponent_checked"])
        self.assertIs(result["possible_all_in"], False)
        self.assertEqual(result["pot_bounds"], [3000, 3000])
        self.assertEqual(result["effective_bounds"], [10000, 10000])

    def test_stale_or_rejected_snapshot_has_no_proof(self):
        for field, value in (("time", "old"), ("board", ["Kd", "8h", "2c"])):
            with self.subTest(field=field):
                hand = current_hand()
                hand.previous[field] = value
                self.assertFalse(build(hand)["participation_known"])

    def test_check_is_consumed_by_input_or_gap_or_later_action(self):
        for event in (
            {"type": "input_sent", "action": "check"},
            {"type": "gap", "reason": "unread_board"},
            {"type": "action", "street": "flop", "seat": "ME", "action": "check"},
        ):
            hand = current_hand()
            hand.events.append(event)
            self.assertFalse(build(hand)["opponent_checked"])

    def test_inferred_check_is_not_sufficient(self):
        hand = current_hand()
        hand.events[-1]["certainty"] = "inferred"
        self.assertFalse(build(hand)["opponent_checked"])

    def test_active_identity_or_card_disappearance_blocks_participation(self):
        for reason in (
            "player_changed",
            "seat_left",
            "seat_joined",
            "cards_disappeared",
        ):
            hand = current_hand()
            hand.events.insert(1, {"type": "gap", "reason": reason, "seat": "TR"})
            self.assertFalse(build(hand)["participation_known"])

    def test_rounded_sources_use_lower_bound_and_preserve_provenance(self):
        hand = current_hand()
        hand.previous.update(pot_step=10, pot_exact=False)
        hand.previous["seats"]["TR"].update(stack_step=100, stack_exact=False)
        result = build(hand)
        self.assertEqual(result["pot_bounds"], [2995, 3009])
        self.assertEqual(result["effective_bounds"], [9950, 10000])

    def test_recovered_values_do_not_become_raw_exact(self):
        hand = current_hand()
        hand.previous["amount_recovery"] = {
            "recoveries": [
                {"seat": None, "field": "pot", "before": 3000, "step": 10},
                {"seat": "TR", "field": "stack", "before": 10000, "step": 100},
            ]
        }
        result = build(hand)
        self.assertEqual(result["pot_bounds"], [2995, 3009])
        self.assertEqual(result["effective_bounds"], [9950, 10000])

    def test_invalid_or_coarse_amounts_are_unknown(self):
        for fields in (
            {"pot_step": None},
            {"pot_exact": False},
            {"pot_step": 100},
            {"amount_recovery": {"recoveries": [None]}},
        ):
            hand = current_hand()
            hand.previous.update(fields)
            self.assertIsNone(build(hand)["pot_bounds"])

    def test_money_conflict_blocks_even_with_exact_signature(self):
        hand = current_hand()
        hand.pot_ledger.context = lambda call: {"reasons": ["pot_mismatch"]}
        self.assertIn("pot_mismatch", build(hand)["money_conflicts"])

    def test_nonzero_or_unknown_bet_cannot_prove_free_check(self):
        for bet in (None, 1):
            hand = current_hand()
            hand.previous["seats"]["TR"]["bet"] = bet
            self.assertFalse(build(hand)["call_known"])

    def test_allin_hint_or_zero_stack_blocks(self):
        for fields in ({"badge": "allin"}, {"stack": 0}):
            hand = current_hand()
            hand.previous["seats"]["TR"].update(fields)
            self.assertIsNot(build(hand)["possible_all_in"], False)

    def test_bad_order_and_out_of_position_are_not_last(self):
        for order, dealer in ((42, "ME"), (["ME", "TR"], "TR")):
            hand = current_hand()
            hand.previous.update(seat_order=order, dealer=dealer)
            self.assertFalse(build(hand)["last_to_act"])
