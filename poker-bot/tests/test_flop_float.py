"""A bounded backdoor call uses only the evidence available before the decision."""

import gzip
import json
import unittest
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace

from pokerbot.poker import flop_float, pots, strategy
from pokerbot.poker.history import HandHistory

VERSION = "bounded-flop-float-v1"


def recorded_hand():
    path = Path(__file__).parent / "fixtures/aq-flop-float-prefix.json.gz"
    rows = json.loads(gzip.decompress(path.read_bytes()))
    snapshot = next(e for e in reversed(rows) if e["type"] == "snapshot")
    money = next(e for e in reversed(rows) if e["type"] == "pot_context")
    hand = SimpleNamespace(
        hole=["Ac", "Qc"],
        previous=deepcopy(snapshot),
        events=deepcopy(rows),
        folded=set(money["folded"]),
        pot_ledger=SimpleNamespace(
            folded=set(money["folded"]),
            all_in=set(),
            required=False,
            all_in_status=SimpleNamespace(seen_hint=False),
        ),
    )
    return hand


def proposal(hand=None, **changes):
    hand = hand or recorded_hand()
    kwargs = dict(
        hand=hand,
        hole=hand.hole,
        board=hand.previous["board"],
        call=10000,
        pot=42450,
        bb=5000,
        observed_at=hand.previous["time"],
        dealer="TL",
        opponents=["BR"],
        aggressor=True,
        villain=None,
        displayed=dict(call=10000, call_step=100, pot=42500, pot_step=100),
    )
    kwargs.update(changes)
    return flop_float.evaluate(**kwargs)


def decision(hand=None, policy=None, **changes):
    hand = hand or recorded_hand()
    kwargs = dict(
        hole=hand.hole,
        board=hand.previous["board"],
        call=10000,
        pot=42450,
        bb=5000,
        aggressor=True,
        opponents=1,
        ctx={"flop_float": policy, "eff": None, "eff_low": None},
    )
    kwargs.update(changes)
    return strategy.decide(**kwargs)


def attempted():
    return dict(hole=["Ac", "Qc"], board=["3h", "6h", "Kc"], pattern="ace_backdoors")


class TestFlopFloat(unittest.TestCase):
    def test_recorded_aq_gets_one_small_call_without_money_ev_or_known_depth(self):
        hand = recorded_hand()
        self.assertEqual(decision(hand)[0], "fold")
        policy = proposal(hand)
        self.assertIsNotNone(policy)
        self.assertEqual(policy["action"], "call")
        self.assertEqual(policy["pattern"], "ace_backdoors")
        action, why, amount = decision(hand, policy)
        self.assertEqual(action, "call")
        self.assertTrue(why.startswith(VERSION))
        self.assertEqual(amount, 0)
        self.assertEqual(max(e["seq"] for e in hand.events), 43)

    def test_property_groups_are_not_an_ak_aq_whitelist(self):
        for hole, board, pattern in (
            (["Ac", "Jc"], ["3h", "6h", "Kc"], "ace_backdoors"),
            (["Ac", "Tc"], ["3h", "6h", "Kc"], "ace_backdoors"),
            (["Kc", "Qc"], ["3h", "6h", "9c"], "overcards_backdoor"),
            (["Qd", "Jc"], ["3d", "6d", "9c"], "overcards_backdoor"),
        ):
            with self.subTest(hole=hole, board=board):
                hand = recorded_hand()
                hand.hole = hole
                for e in hand.events:
                    if e.get("board"):
                        e["board"] = list(board)
                hand.previous["board"] = board
                result = proposal(hand)
                self.assertIsNotNone(result)
                self.assertEqual(result["action"], "call")
                self.assertEqual(result["pattern"], pattern)

    def test_unsuitable_suits_board_only_backdoors_and_made_hands_get_no_permission(
        self,
    ):
        for hole, board in (
            (["Ad", "Qs"], ["3h", "6h", "Kc"]),
            (["Ac", "2c"], ["7h", "9h", "Kc"]),
            (["Ac", "Qc"], ["3h", "3d", "Kc"]),
            (["Ac", "Qc"], ["Kh", "Jh", "Tc"]),
            (["Ac", "Qc"], ["Ah", "6h", "Kc"]),
        ):
            hand = recorded_hand()
            hand.hole = hole
            hand.previous["board"] = board
            result = proposal(hand)
            self.assertTrue(result is None or result["action"] is None)

    def test_budget_and_existing_opponent_refusals(self):
        for fields in (
            dict(call=10001),
            dict(pot=39999),
            dict(bb=None),
            dict(pot=None),
            dict(call=None),
            dict(villain="nit"),
            dict(villain="station"),
            dict(villain="reg"),
            dict(aggressor=False),
            dict(attempted=True),
        ):
            with self.subTest(fields=fields):
                result = proposal(**fields)
                self.assertIsNotNone(result)
                self.assertIsNone(result["action"])
        hand = recorded_hand()
        hand.previous.update(pot=40000, pot_step=1)
        for e in hand.events:
            if e.get("seq") in (36, 37):
                e.update(pot=30000, pot_step=1)
        self.assertEqual(
            proposal(hand, pot=40000, displayed=dict(call=10000, pot=40000))["action"],
            "call",
        )

    def test_unknown_position_roster_and_unaccepted_frame_refuse(self):
        for fields in (
            dict(dealer=None),
            dict(dealer="BR"),
            dict(opponents=["BR", "TR"]),
            dict(opponents=[]),
            dict(observed_at="old"),
        ):
            with self.subTest(fields=fields):
                self.assertIsNone(proposal(**fields)["action"])

    def test_current_amounts_need_accepted_precision_and_matching_call(self):
        for fields in (
            dict(call_known=False),
            dict(displayed=dict(call=10000, call_step=1000, pot=42500, pot_step=100)),
            dict(displayed=dict(call=10000, call_step=0, pot=42500, pot_step=100)),
            dict(displayed=dict(call=10000, call_step=100, pot=None)),
            dict(displayed=dict(call=10000, call_step=100, pot=42500, pot_step=1000)),
            dict(displayed=dict(call=9000, pot=42500, pot_step=100)),
        ):
            self.assertIsNone(proposal(**fields)["action"])
        for field, value in (("bet", 5000), ("bet_step", 0)):
            hand = recorded_hand()
            hand.previous["seats"]["BR"][field] = value
            self.assertIsNone(proposal(hand)["action"])

    def test_only_first_observed_flop_bet_without_gaps_or_hero_actions(self):
        additions = (
            dict(type="gap", reason="unread_board", street="flop"),
            dict(type="input_sent", action="call", street="flop"),
            dict(type="input_unconfirmed", action="call", street="flop"),
            dict(type="action", seat="ME", action="check", street="flop"),
            dict(type="gap", reason="player_changed", seat="BR", street="preflop"),
        )
        for event in additions:
            hand = recorded_hand()
            hand.events.append(event)
            self.assertIsNone(proposal(hand)["action"])
        for fields in (
            dict(action="raise"),
            dict(certainty="unknown"),
            dict(allin=True),
        ):
            hand = recorded_hand()
            next(e for e in hand.events if e.get("seq") == 38).update(fields)
            self.assertIsNone(proposal(hand)["action"])
        hand = recorded_hand()
        hand.events = [e for e in hand.events if e.get("seq") not in (36, 37)]
        self.assertIsNone(proposal(hand)["action"])

    def test_allin_hints_and_unknown_bets_never_grant_float(self):
        for field in ("required", "all_in"):
            hand = recorded_hand()
            setattr(hand.pot_ledger, field, True if field == "required" else {"BR"})
            self.assertIsNone(proposal(hand)["action"])
        for fields in ({"badge": "allin"}, {"stack": 0}, {"bet": None}):
            hand = recorded_hand()
            hand.previous["seats"]["BR"].update(fields)
            self.assertIsNone(proposal(hand)["action"])
        hand = recorded_hand()
        hand.pot_ledger.all_in_status.seen_hint = True
        self.assertIsNone(proposal(hand)["action"])

    def test_explicit_current_amount_conflict_refuses_even_if_price_and_pot_match(self):
        hand = recorded_hand()
        hand.previous["amount_recovery"] = dict(
            recoveries=[], conflicts=["BR:stack:display_mismatch"]
        )
        self.assertIsNone(proposal(hand)["action"])

    def test_real_tracker_conflict_does_not_become_a_float_permission(self):
        hand = HandHistory("conflict:1", ["Ac", "Qc"])
        snapshot = dict(
            time="t1",
            board=[],
            pot=7500,
            pot_step=1,
            bb=5000,
            at_start=True,
            actor="ME",
            dealer="ME",
            seat_order=["BR", "ME"],
            table_size=2,
            seats={
                n: dict(
                    stack=100000,
                    bet=5000 if n == "BR" else 2500,
                    cards=True,
                    badge=None,
                    name=n,
                    bet_step=1,
                    stack_step=1,
                    bet_exact=True,
                    stack_exact=True,
                )
                for n in ("BR", "ME")
            },
        )
        hand.observe(deepcopy(snapshot))
        snapshot.update(time="t2", at_start=False, pot=20000, actor="BR")
        snapshot["seats"]["ME"].update(stack=87500, bet=15000)
        hand.observe(deepcopy(snapshot))
        snapshot.update(time="t3", pot=30000, actor=None)
        snapshot["seats"]["BR"].update(stack=90000, bet=15000)
        hand.observe(deepcopy(snapshot))
        snapshot.update(time="t4", board=["3h", "6h", "Kc"], actor="BR")
        for rec in snapshot["seats"].values():
            rec["bet"] = 0
        hand.observe(deepcopy(snapshot))
        snapshot.update(time="t5", pot=40000, actor="ME")
        snapshot["seats"]["BR"].update(
            bet=10000, stack=81000, stack_step=1000, stack_exact=False
        )
        hand.observe(deepcopy(snapshot))
        self.assertIn(
            "BR:stack:display_mismatch", hand.previous["amount_recovery"]["conflicts"]
        )
        result = proposal(
            hand, dealer="ME", pot=40000, displayed=dict(call=10000, pot=40000)
        )
        self.assertIsNone(result["action"])

    def test_attempt_guard_blocks_second_payment_even_same_flop(self):
        policy = proposal(prior=attempted())
        self.assertEqual(policy["action"], "fold")
        self.assertEqual(decision(policy=policy)[0], "fold")

    def test_unimproved_turn_and_river_fold_even_to_tiny_second_barrel(self):
        for board in (["3h", "6h", "Kc", "8s"], ["3h", "6h", "Kc", "8s", "2d"]):
            for call in (0, 100):
                policy = proposal(board=board, call=call, prior=attempted())
                expected = "check" if call == 0 else "fold"
                self.assertEqual(policy["action"], expected)
                self.assertEqual(
                    decision(policy=policy, board=board, call=call)[0], expected
                )

    def test_real_pair_or_new_draw_returns_to_rules_without_automatic_call(self):
        for turn in ("Ah", "Qd", "Jc", "Js"):
            board = ["3h", "6h", "Kc", turn]
            policy = proposal(board=board, prior=attempted())
            self.assertIsNone(policy["action"])
            self.assertEqual(
                decision(policy=policy, board=board), decision(board=board)
            )
        # A pair made solely by the board is not our improvement.
        policy = proposal(board=["3h", "6h", "Kc", "6s"], prior=attempted())
        self.assertEqual(policy["action"], "fold")

    def test_proven_closing_ev_keeps_priority_in_both_directions(self):
        for prior, ev, expected in ((None, -100, "fold"), (attempted(), 100, "call")):
            policy = proposal(prior=prior)
            ctx = dict(
                flop_float=policy,
                equity=dict(
                    required=True,
                    known=True,
                    call_ev=ev,
                    stderr_return=1,
                    call_cost=10000,
                ),
            )
            action, why, _ = decision(policy=policy, ctx=ctx)
            self.assertEqual(action, expected)
            self.assertTrue(why.startswith("equity EV="))

    def test_unknown_ev_side_pot_normalization_cannot_bypass_guard(self):
        board = ["3h", "6h", "Kc", "8s"]
        policy = proposal(board=board, call=500, pot=51000, prior=attempted())
        money = pots.call_context(
            {"ME": 25000, "BR": 26000},
            {"ME": 0, "BR": 1000},
            {"ME": 500, "BR": 0},
            set(),
            "ME",
            500,
            all_in={"BR"},
        )
        self.assertTrue(money["known"] and money["required"])
        self.assertEqual(money["eligible_pot_before_call"], 50500)
        action, why, _ = decision(
            board=board,
            call=500,
            pot=51000,
            ctx=dict(
                flop_float=policy,
                pots=money,
                eff=500,
                equity=dict(required=True, known=False),
            ),
        )
        self.assertEqual(action, "fold")
        self.assertTrue(why.startswith(VERSION))

    def test_proposal_cannot_be_reused_for_different_amount_or_cards(self):
        policy = proposal()
        for fields in (dict(call=10001), dict(pot=40001), dict(hole=["Ad", "Qs"])):
            self.assertEqual(decision(policy=policy, **fields), decision(**fields))


if __name__ == "__main__":
    unittest.main()
