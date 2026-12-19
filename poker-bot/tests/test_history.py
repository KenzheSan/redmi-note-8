"""Action history from real observed hands and deliberately incomplete frames; no phone needed."""

import gzip
import json
import os
import sys
import tempfile
import unittest
from copy import deepcopy

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from pokerbot.adapters import journal as journal_adapter
from pokerbot.adapters.vision import layout
from pokerbot.adapters.vision import table as table_vision
from pokerbot.cli import history as history_cli
from pokerbot.poker import analysis, history, opponent_ranges, opponent_responses


def seat(stack=100000, bet=0, cards=True, name=None, badge=None):
    return {"stack": stack, "bet": bet, "cards": cards, "name": name, "badge": badge}


def frame(
    seats=None, board=(), pot=3000, actor="ME", time="2026-10-21T09:02:30.000", **extra
):
    return {
        "time": time,
        "board": list(board),
        "pot": pot,
        "bb": 2000,
        "dealer": "BR",
        "table_size": 5,
        "actor": actor,
        "seats": deepcopy(
            seats
            or {
                "ME": seat(99000, 1000),
                "TL": seat(98000, 2000, name="Nico"),
                "TR": seat(182000, 2000, name="Бабайка"),
            }
        ),
        **extra,
    }


def actions(events):
    return [e for e in events if e["type"] == "action"]


class TestHandHistory(unittest.TestCase):
    def test_readable_wager_is_not_restored_again_after_an_unread_peer(self):
        hand = history.HandHistory("s:1", ["Ac", "Js"])
        s = frame(
            {n: seat(10000, 0) for n in ("ME", "TR", "TL")},
            board=["7d", "Jd", "Ts"],
            pot=1000,
        )
        hand.observe(s)
        s.update(pot=3000, actor=None)
        s["seats"]["TR"].update(stack=None, bet=500)
        s["seats"]["TL"].update(stack=9000, bet=1000)
        self.assertEqual(hand.observe(s), [])
        s["seats"]["TR"]["bet"] = None
        events = hand.observe(s)
        wagers = [e for e in actions(events) if e.get("seat") == "TL"]
        self.assertEqual(len(wagers), 1)
        self.assertEqual(wagers[0]["to"], 1000)
        s.update(board=["7d", "Jd", "Ts", "2c"])
        s["seats"]["TR"].update(stack=9000, bet=0)
        s["seats"]["TL"]["bet"] = 0
        hand.observe(s)
        wagers = [e for e in actions(hand.events) if e.get("seat") == "TL"]
        self.assertEqual(len(wagers), 1)
        unknown = [e for e in actions(hand.events) if e.get("seat") == "TR"]
        self.assertEqual(len(unknown), 1)
        self.assertEqual(unknown[0]["observed_to"], 500)
        self.assertEqual(unknown[0]["action"], "contribution")
        self.assertFalse(unknown[0]["sizing"]["known"])

    def test_nonzero_deferred_refund_cannot_be_a_known_call(self):
        for step in (1, 100):
            with self.subTest(step=step):
                hand = history.HandHistory("s:1", ["Qd", "Td"])
                s = frame(
                    {"TR": seat(99000, 1000), "ME": seat(98000, 2000)},
                    pot=3000,
                    at_start=True,
                )
                hand.observe(s)
                self.assertFalse(hand.partial)
                s.update(pot=8000, actor=None)
                s["seats"]["TR"].update(
                    stack=None, bet=2500, bet_step=step, bet_exact=step == 1
                )
                self.assertEqual(hand.observe(s), [])
                s.update(pot=4000, actor="TR")
                s["seats"]["TR"].update(stack=98000, bet=2000)
                s["seats"]["ME"].update(cards=False, badge="fold")
                events = hand.observe(s)
                wagers = [e for e in actions(events) if e.get("seat") == "TR"]
                self.assertEqual(len(wagers), 1)
                self.assertEqual(wagers[0]["action"], "contribution")
                self.assertFalse(wagers[0]["sizing"]["known"])
                self.assertTrue(hand.partial)
                model = opponent_ranges.build(hand.hole, [], ["TR"], hand.events)
                self.assertEqual(model["assumptions"]["TR"]["actions"], [])
                self.assertTrue(
                    any(
                        e["type"] == "observation_restored"
                        and e["snapshot"]["seats"]["TR"]["bet"] == 2500
                        for e in events
                    )
                )

    def test_deferred_identity_change_revokes_anchor_before_label_disappears(self):
        hand = history.HandHistory("s:1", ["Qd", "Td"])
        s = frame(
            {"ME": seat(99000, 1000), "TR": seat(98000, 2000)}, pot=3000, at_start=True
        )
        s["seats"]["TR"]["label"] = "moon"
        hand.observe(s)
        s.update(pot=14000, actor=None)
        s["seats"]["TR"].update(stack=None, bet=2500, label="zeta")
        hand.observe(s)
        self.assertIn("player_changed", hand.pot_ledger.permanent)
        self.assertIn("TR", hand.identity_blocked)
        self.assertNotIn("TR", hand.profile_ids)
        s.update(pot=3500, actor="ME")
        s["seats"]["TR"].update(
            stack=98000, stack_step=1000, stack_exact=False, label=None
        )
        hand.observe(s)
        self.assertFalse(hand.pot_ledger.context(1500)["known"])
        self.assertFalse(hand.previous["seats"]["TR"]["stack_exact"])
        self.assertEqual(hand.previous["seats"]["TR"]["stack"], 98000)

    def test_collection_of_readable_deferred_bet_invalidates_old_price(self):
        hand = history.HandHistory("s:1", ["Ac", "Js"])
        s = frame(
            {n: seat(10000, 0) for n in ("ME", "TR", "TL")},
            board=["7d", "Jd", "Ts"],
            pot=1000,
        )
        hand.observe(s)
        s.update(pot=3000, actor=None)
        s["seats"]["TR"].update(stack=None, bet=500)
        s["seats"]["TL"].update(stack=9000, bet=1000)
        hand.observe(s)
        s["seats"]["TR"].update(stack=9000, bet=1000)
        s["seats"]["TL"]["bet"] = 0
        events = hand.observe(s)
        self.assertTrue(hand.price_unconfirmed)
        self.assertFalse(
            any(e["action"] in ("bet", "raise", "call") for e in actions(events))
        )
        model = opponent_ranges.build(
            hand.hole, s["board"], ["TR", "TL"], analysis.decision_events(hand.events)
        )
        self.assertEqual(model["assumptions"]["TR"]["actions"], [])
        self.assertIn(
            "flop:deferred_action_unknown", model["assumptions"]["TL"]["skipped"]
        )

    def test_fold_during_deferred_raise_cannot_be_a_known_response(self):
        hand = history.HandHistory("s:1", ["Ac", "Js"])
        s = frame(
            {"ME": seat(99000, 1000), "TR": seat(98000, 2000), "TL": seat(100000, 0)},
            pot=3000,
            at_start=True,
            seat_order=["TL", "ME", "TR"],
            dealer="TL",
        )
        for name in ("TR", "TL"):
            s["seats"][name]["label"] = name.lower()
        hand.observe(s)
        s.update(pot=4000, actor="TL")
        s["seats"]["ME"].update(stack=98000, bet=2000)
        hand.observe(s)
        s.update(pot=6000, actor="TR")
        s["seats"]["TL"].update(stack=98000, bet=2000)
        hand.observe(s)
        s.update(board=["7d", "Jd", "Ts"], actor="ME")
        for rec in s["seats"].values():
            rec["bet"] = 0
        hand.observe(s)
        s.update(actor=None)
        hand.observe(s)
        s.update(pot=18000, actor="TR")
        s["seats"]["ME"].update(stack=86000, bet=12000)
        events = hand.observe(s)
        self.assertEqual(opponent_responses.size_band(actions(events)[0]), ">2/3")
        s.update(actor=None)
        hand.observe(s)
        self.assertFalse(any(e["type"] == "gap" for e in hand.events))
        self.assertFalse(hand.partial)
        s.update(pot=42000)
        s["seats"]["TR"].update(stack=74000, bet=14000)
        s["seats"]["TL"].update(cards=False, badge="fold")
        events = hand.observe(s)
        self.assertIn("TL", hand.folded)
        self.assertTrue(
            any(
                e["type"] == "gap"
                and e.get("reason") == "deferred_action_order_unknown"
                for e in events
            )
        )
        s.update(actor="ME")
        s["seats"]["TR"]["bet"] = 24000
        s["seats"]["TL"]["badge"] = None
        events = hand.observe(s)
        raise_event = next(e for e in actions(events) if e.get("seat") == "TR")
        self.assertEqual(opponent_responses.size_band(raise_event), "1/3..2/3")
        hand.finish("new_hand", s["time"])
        self.assertFalse(opponent_responses.complete(hand.events))
        self.assertEqual(opponent_responses.collect(hand.events)["profiles"], {})

    def test_first_cards_and_fold_on_successive_deferred_frames(self):
        for label, bet in (("moon", 0), (None, None), ("zeta", 0)):
            with self.subTest(label=label, bet=bet):
                hand = history.HandHistory("e141a4e48185:18", ["Ah", "Ks"])
                board = ["7c", "9d", "7h"]
                players = {"TR": seat(10000), "BR": seat(11000), "ME": seat(5000)}
                hand.observe(frame(players, board, 10000, "TR"))
                players.update(TR=seat(5000, 2000), TL=dict(seat(30000), label="moon"))
                first = hand.observe(frame(players, board, 15000, None))
                players.update(
                    TR=dict(seat(5000, 5000), label="zeta"),
                    BR=seat(6000, 2000),
                    TL=dict(seat(30000, bet, cards=False, badge="fold"), label=label),
                )
                second = hand.observe(frame(players, board, 20000, None))
                self.assertFalse(any(e["type"] == "snapshot" for e in first + second))
                self.assertNotIn("TL", hand.previous["seats"])
                self.assertNotIn("TL", hand.pot_ledger.bets)
                if label == "zeta":
                    self.assertIn("player_changed", hand.pot_ledger.permanent)
                    self.assertNotIn("TL", hand.folded | hand.pot_ledger.folded)
                    self.assertEqual(actions(second), [])
                    continue
                players.update(BR=seat(6000, 5000), TL=seat(30000, cards=False))
                hand.observe(frame(players, board, 20000, "ME"))
                result = analysis.context(hand, hand.hole, board, 5000)
                self.assertTrue(result["known"], result["reasons"])
                self.assertEqual(set(result["assumptions"]), {"BR", "TR"})
                self.assertIsNone(result["call_ev"])
                self.assertIn("TL", hand.folded & hand.pot_ledger.folded)
                folds = [e for e in actions(hand.events) if e["action"] == "fold"]
                self.assertEqual(len(folds), 1)
                self.assertEqual(folds[0]["seat"], "TL")
                self.assertEqual(folds[0]["source"], "fold_badge")
                self.assertEqual(folds[0]["certainty"], "observed")

    def test_first_accepted_bet_after_deferred_fold_is_not_another_join(self):
        board = ["7c", "9d", "7h"]
        prefix = history.HandHistory("e141a4e48185:18", ["Ah", "Ks"])
        players = {"TR": seat(10000), "BR": seat(11000), "ME": seat(5000)}
        prefix.observe(frame(players, board, 10000, "TR"))
        players.update(TR=seat(5000, 2000), TL=dict(seat(30000), label="moon"))
        prefix.observe(frame(players, board, 15000, None))
        players.update(
            TR=seat(5000, 5000),
            BR=seat(6000, 2000),
            TL=dict(seat(30000, cards=False, badge="fold"), label="moon"),
        )
        prefix.observe(frame(players, board, 20000, None))
        self.assertIn("TL", prefix.folded)
        self.assertNotIn("TL", prefix.previous["seats"])
        players["BR"] = seat(6000, 5000)
        for bet, badge in ((None, "fold"), (500, "fold"), (500, None), (0, "fold")):
            with self.subTest(bet=bet, badge=badge):
                hand = deepcopy(prefix)
                players["TL"] = dict(
                    seat(29500, bet, cards=False, badge=badge), label="moon"
                )
                events = hand.observe(frame(players, board, 20500, "ME"))
                result = analysis.context(hand, hand.hole, board, 5000)
                self.assertTrue(result["known"], result["reasons"])
                self.assertEqual(set(result["assumptions"]), {"TR", "BR"})
                self.assertIn("late_card_read", result["money_reasons"])
                self.assertNotIn("seat_changed", hand.pot_ledger.permanent)
                self.assertIsNone(result["call_ev"])
                self.assertFalse(any(e.get("reason") == "seat_joined" for e in events))
                self.assertFalse(any(e["seat"] == "TL" for e in actions(events)))
        players["TL"]["label"] = "zeta"
        prefix.observe(frame(players, board, 20000, "ME"))
        self.assertIn("player_changed", prefix.pot_ledger.permanent)
        self.assertFalse(analysis.context(prefix, prefix.hole, board, 5000)["known"])

    def test_deferred_status_does_not_fold_replaced_player(self):
        hand = history.HandHistory("s:1", ["Ac", "Js"])
        s = frame(
            {n: seat(10000, 0) for n in ("ME", "TR", "TL")},
            board=["7d", "Jd", "Ts"],
            pot=1000,
        )
        s["seats"]["TL"]["label"] = "moon"
        hand.observe(s)
        s.update(pot=3000, actor=None)
        s["seats"]["TR"].update(stack=None, bet=1000)
        s["seats"]["TL"].update(label="zeta", cards=False, badge="fold")
        hand.observe(s)
        self.assertNotIn("TL", hand.folded)
        self.assertNotIn("TL", hand.pot_ledger.folded)
        self.assertNotEqual(hand.pot_ledger.all_in_status.states["TL"], "folded")

    def test_deferred_positive_stack_revokes_confirmed_allin(self):
        hand = history.HandHistory("s:1", ["Ac", "Js"])
        s = frame(
            {
                "ME": seat(99000, 1000),
                "TR": seat(98000, 2000),
                "TL": seat(0, 2000, badge="allin"),
            },
            pot=5000,
        )
        hand.observe(s)
        self.assertIn("TL", hand.pot_ledger.all_in)
        s.update(pot=14000, actor=None)
        s["seats"]["TR"].update(bet=2500, stack=None)
        s["seats"]["TL"]["stack"] = 1000
        hand.observe(s)
        self.assertNotIn("TL", hand.pot_ledger.all_in)
        s.update(pot=5500, actor="ME")
        s["seats"]["TR"]["stack"] = 97500
        s["seats"]["TL"]["stack"] = None
        hand.observe(s)
        self.assertNotIn("TL", hand.pot_ledger.all_in)
        self.assertEqual(
            hand.pot_ledger.context(1500)["all_in_states"]["TL"], "pending"
        )

    def test_partial_collection_cannot_create_aggression_from_old_zero_price(self):
        for step in (1, 100):
            with self.subTest(step=step):
                hand = history.HandHistory("s:1", ["Ac", "Js"])
                s = frame(
                    {n: seat(10000, 0) for n in ("ME", "TR", "TL")},
                    board=["7d", "Jd", "Ts"],
                    pot=1000,
                )
                hand.observe(s)
                s.update(pot=3000, actor=None)
                s["seats"]["TR"].update(stack=None, bet=500)
                s["seats"]["TL"].update(stack=None, bet=500)
                self.assertEqual(hand.observe(s), [])
                s["seats"]["TR"].update(stack=9000, bet=0)
                s["seats"]["TL"].update(
                    stack=9000, bet=1000, bet_step=step, bet_exact=step == 1
                )
                hand.observe(s)
                model = opponent_ranges.build(
                    hand.hole, s["board"], ["TL"], analysis.decision_events(hand.events)
                )
                self.assertEqual(model["assumptions"]["TL"]["actions"], [])
                self.assertFalse(
                    any(
                        e["action"] in ("bet", "raise", "call")
                        for e in actions(hand.events)
                    )
                )
                s.update(board=["7d", "Jd", "Ts", "2c"])
                for rec in s["seats"].values():
                    rec.update(bet=0, bet_step=1, bet_exact=True)
                hand.observe(s)
                s.update(pot=4000, actor="ME")
                s["seats"]["TR"].update(stack=8000, bet=1000)
                events = hand.observe(s)
                self.assertTrue(
                    any(
                        e["action"] == "bet" and e.get("seat") == "TR"
                        for e in actions(events)
                    )
                )

    def test_deferred_fold_badge_after_cards_disappeared_is_preserved(self):
        hand = history.HandHistory("s:1", ["Ac", "Js"])
        s = frame(
            {n: seat(10000, 0) for n in ("ME", "TR", "TL")},
            board=["7d", "Jd", "Ts"],
            pot=1000,
        )
        hand.observe(s)
        s["seats"]["TL"]["cards"] = False
        hand.observe(s)
        s.update(pot=3000, actor=None)
        s["seats"]["TR"].update(stack=None, bet=1000)
        s["seats"]["TL"]["badge"] = "fold"
        hand.observe(s)
        self.assertIn("TL", hand.folded)
        self.assertIn("TL", hand.pot_ledger.folded)
        s.update(board=["7d", "Jd", "Ts", "2c"])
        s["seats"]["TR"].update(stack=9000, bet=0)
        s["seats"]["TL"]["badge"] = None
        hand.observe(s)
        self.assertEqual(analysis.showdown_opponents(hand), ["TR"])

    def test_fold_survives_deferred_money_then_missing_badge(self):
        hand = history.HandHistory("s:1", ["Ac", "Js"])
        s = frame(
            {"ME": seat(10000, 0), "TR": seat(10000, 0), "TL": seat(10000, 0)},
            board=["7d", "Jd", "Ts"],
            pot=1000,
        )
        hand.observe(s)
        s.update(pot=3000, actor=None)
        s["seats"]["TR"].update(stack=None, bet=1000)
        s["seats"]["TL"].update(cards=False, badge="fold")
        events = hand.observe(s)
        self.assertIn("TL", hand.folded)
        self.assertIn("TL", hand.pot_ledger.folded)
        self.assertEqual(
            [(e["seat"], e["action"]) for e in actions(events)], [("TL", "fold")]
        )
        s.update(board=["7d", "Jd", "Ts", "2c"])
        s["seats"]["TR"].update(stack=9000, bet=0)
        s["seats"]["TL"]["badge"] = None
        hand.observe(s)
        self.assertEqual(analysis.showdown_opponents(hand), ["TR"])
        self.assertEqual(
            len(
                [
                    e
                    for e in actions(hand.events)
                    if e.get("seat") == "TL" and e["action"] == "fold"
                ]
            ),
            1,
        )

    def test_deferred_type_does_not_use_stale_previous_price(self):
        for observed in (1500, 500):
            with self.subTest(observed=observed):
                hand = history.HandHistory("s:1", ["Ac", "Js"])
                s = frame(
                    {"ME": seat(10000, 1000), "TR": seat(10000, 0)},
                    board=["7d", "Jd", "Ts"],
                    pot=2000,
                )
                hand.observe(s)
                s.update(pot=5000, actor=None)
                s["seats"]["TR"].update(stack=None, bet=observed)
                self.assertEqual(hand.observe(s), [])
                s.update(board=["7d", "Jd", "Ts", "2c"])
                for rec in s["seats"].values():
                    rec["bet"] = 0
                events = hand.observe(s)
                event = next(e for e in actions(events) if e.get("seat") == "TR")
                self.assertEqual(event["action"], "contribution")
                self.assertEqual(event["certainty"], "unknown")
                self.assertIsNone(event["to"])
                self.assertIsNone(event["amount"])

    def test_transition_does_not_confirm_intermediate_bet_size(self):
        hand = history.HandHistory("s:1", ["Ac", "Js"])
        s = frame(
            {"ME": seat(257000, 0), "TR": seat(300000, 0)},
            board=["7d", "Jd", "Ts"],
            pot=43700,
            pot_step=100,
        )
        hand.observe(s)
        s.update(pot=76400, actor=None)
        s["seats"]["ME"].update(stack=None, stack_step=0, bet=8)
        hand.observe(s)
        s.update(board=["7d", "Jd", "Ts", "2c"], actor="ME")
        s["seats"]["ME"].update(stack=225000, bet=0)
        events = hand.observe(s)
        bets = [e for e in actions(events) if e.get("seat") == "ME"]
        self.assertEqual(len(bets), 1)
        self.assertEqual(bets[0]["action"], "contribution")
        self.assertEqual(bets[0]["observed_to"], 8)
        self.assertIsNone(bets[0]["to"])
        self.assertIsNone(bets[0]["amount"])
        self.assertFalse(bets[0]["sizing"]["known"])
        self.assertTrue(
            any(e.get("reason") == "deferred_amount_unconfirmed" for e in events)
        )

    def test_deferred_closing_bet_survives_next_street(self):
        hand = history.HandHistory("s:1", ["Ac", "Js"])
        flop = ["7d", "Jd", "Ts"]
        s = frame(
            {"ME": seat(10000, 0), "TR": seat(10000, 0)},
            board=flop,
            pot=1000,
            time="t1",
        )
        hand.observe(s)
        s.update(pot=3000, actor=None, time="t2")
        s["seats"]["TR"].update(stack=None, bet=1000)
        self.assertEqual(hand.observe(s), [])
        hand.record("pot_context", "t3")
        s.update(board=flop + ["2c"], actor="ME", time="t4")
        s["seats"]["TR"].update(stack=9000, bet=0)
        events = hand.observe(s)
        bets = [e for e in actions(events) if e.get("seat") == "TR"]
        self.assertEqual(
            [(e["street"], e["action"], e["to"], e["observed_to"]) for e in bets],
            [("flop", "contribution", None, 1000)],
        )
        self.assertIsNone(bets[0]["amount"])
        self.assertFalse(bets[0]["sizing"]["known"])
        turn = next(e for e in events if e["type"] == "street")
        self.assertLess(bets[0]["seq"], turn["seq"])
        self.assertEqual(
            [e["time"] for e in hand.events], sorted(e["time"] for e in hand.events)
        )
        ranges = opponent_ranges.build(hand.hole, s["board"], ["TR"], hand.events)
        self.assertIn(
            "flop:deferred_action_unknown",
            ranges["assumptions"]["TR"]["skipped"],
        )
        self.assertEqual(ranges["assumptions"]["TR"]["actions"], [])
        projected = opponent_ranges.build(
            hand.hole, s["board"], ["TR"], analysis.decision_events(hand.events)
        )
        self.assertEqual(projected["assumptions"], ranges["assumptions"])
        live_context = analysis.context(hand, hand.hole, s["board"], 0)
        self.assertIn(
            "flop:deferred_action_unknown", live_context["assumptions"]["TR"]["skipped"]
        )

    def test_unread_bet_does_not_flush_deferred_capture(self):
        hand = history.HandHistory("s:1", ["Ac", "Js"])
        s = frame(
            {"ME": seat(10000, 0), "TR": seat(10000, 0)},
            board=["7d", "Jd", "Ts"],
            pot=1000,
        )
        hand.observe(s)
        s.update(pot=3000, actor=None)
        s["seats"]["TR"].update(stack=None, bet=1000)
        hand.observe(s)
        s["seats"]["TR"]["bet"] = None
        events = hand.observe(s)
        self.assertFalse(any(e["type"] == "observation_restored" for e in events))
        self.assertEqual(hand.pending_pot_snapshot["seats"]["TR"]["bet"], 1000)
        s.update(board=["7d", "Jd", "Ts", "2c"])
        s["seats"]["TR"]["bet"] = 0
        events = hand.observe(s)
        self.assertTrue(any(e.get("observed_to") == 1000 for e in actions(events)))

    def test_deferred_bet_survives_collection_before_next_street(self):
        hand = history.HandHistory("s:1", ["Ac", "Js"])
        s = frame(
            {"ME": seat(10000, 0), "TR": seat(10000, 0)},
            board=["7d", "Jd", "Ts"],
            pot=1000,
        )
        hand.observe(s)
        s.update(pot=3000, actor=None)
        s["seats"]["TR"].update(stack=None, bet=1000)
        hand.observe(s)
        s["seats"]["TR"].update(stack=9000, bet=0)
        events = hand.observe(s)
        self.assertTrue(
            any(
                e.get("seat") == "TR" and e.get("observed_to") == 1000
                for e in actions(events)
            )
        )

    def test_deferred_closing_bet_is_kept_across_unread_board(self):
        hand = history.HandHistory("s:1", ["Ac", "Js"])
        s = frame(
            {"ME": seat(10000, 0), "TR": seat(10000, 0)},
            board=["7d", "Jd", "Ts"],
            pot=1000,
        )
        hand.observe(s)
        s.update(pot=3000, actor=None)
        s["seats"]["TR"].update(stack=None, bet=1000)
        hand.observe(s)
        s.update(board=["7d", "Jd", "Ts", "?c"])
        hand.observe(s)
        s.update(board=["7d", "Jd", "Ts", "2c"])
        s["seats"]["TR"].update(stack=9000, bet=0)
        events = hand.observe(s)
        self.assertTrue(
            any(
                e.get("seat") == "TR" and e.get("observed_to") == 1000
                for e in actions(events)
            )
        )

    def test_alternating_hidden_stacks_cannot_extend_pot_ahead_wait(self):
        hand = history.HandHistory("s:1", ["Ac", "Js"])
        s = frame(
            {"ME": seat(10000, 0), "TR": seat(10000, 0)},
            board=["7d", "Jd", "Ts"],
            pot=1000,
        )
        hand.observe(s)
        s.update(pot=2000, actor=None)
        s["seats"]["ME"].update(stack=None, bet=8)
        s["seats"]["TR"]["bet"] = 10
        self.assertEqual(hand.observe(s), [])
        s["seats"]["ME"]["stack"] = 10000
        s["seats"]["TR"]["stack"] = None
        self.assertTrue(hand.observe(s))
        self.assertEqual(hand.frame, 2)

    def test_hidden_stack_with_ahead_pot_skips_intermediate_own_bet(self):
        for before_pot, after_pot, partial, settled in (
            (43700, 76400, 8, 32600),
            (15000, 26300, 2820, 11300),
        ):
            with self.subTest(partial=partial):
                hand = history.HandHistory("s:1", ["Ac", "Js"])
                s = frame(
                    {"ME": seat(257000, 0), "TR": seat(300000, 0)},
                    board=["7d", "Jd", "Ts"],
                    pot=before_pot,
                    pot_step=100,
                )
                hand.observe(s)
                baseline = hand.frame
                s.update(pot=after_pot, actor=None)
                s["seats"]["ME"].update(stack=None, stack_step=0, bet=partial)
                self.assertEqual(hand.observe(s), [])
                self.assertEqual(hand.frame, baseline)
                s.update(actor="TR")
                s["seats"]["ME"].update(
                    stack=((257000 - settled + 500) // 1000) * 1000,
                    stack_step=1000,
                    stack_exact=False,
                    bet=settled,
                    bet_step=100,
                    bet_exact=False,
                )
                events = hand.observe(s)
                self.assertNotIn(partial, [e.get("to") for e in actions(events)])
                self.assertIn(settled, [e.get("to") for e in actions(events)])

    def test_ahead_pot_filter_has_no_unbounded_wait_or_unknown_amount_proof(self):
        for change in ({}, {"actor": "TR"}, {"pot": None}, {"other_bet": None}):
            hand = history.HandHistory("s:1", ["Ac", "Js"])
            s = frame(
                {"ME": seat(257000, 0), "TR": seat(300000, 0)},
                board=["7d", "Jd", "Ts"],
                pot=43700,
                pot_step=100,
            )
            hand.observe(s)
            s.update(pot=76400, actor=None)
            s["seats"]["ME"].update(stack=None, stack_step=0, bet=8)
            if "other_bet" in change:
                s["seats"]["TR"]["bet"] = change["other_bet"]
            else:
                s.update(change)
            first = hand.observe(s)
            if change:
                self.assertTrue(first)
            else:
                self.assertEqual(first, [])
                self.assertTrue(hand.observe(s))

    def setUp(self):
        self.hand = history.HandHistory("session:1", ["Qd", "Td"])

    def test_first_frame_is_baseline_not_invented_actions(self):
        events = self.hand.observe(frame())
        self.assertEqual(events[0]["type"], "hand_start")
        self.assertEqual(events[0]["hole"], ["Qd", "Td"])
        self.assertEqual(actions(events), [])
        self.assertTrue(any(e["type"] == "snapshot" for e in events))

    def test_real_qts_raise_and_response(self):
        self.hand.observe(frame())
        s = frame()
        s["seats"]["ME"].update(stack=88000, bet=12000)
        event = actions(self.hand.observe(s))[0]
        self.assertEqual(
            (event["seat"], event["action"], event["amount"], event["to"]),
            ("ME", "raise", 11000, 12000),
        )
        s["seats"]["TR"].update(stack=126500, bet=57500)
        event = actions(self.hand.observe(s))[0]
        self.assertEqual(
            (event["seat"], event["action"], event["to"]), ("TR", "raise", 57500)
        )

    def test_repeated_frame_does_not_duplicate_raise(self):
        self.hand.observe(frame())
        s = frame()
        s["seats"]["ME"]["bet"] = 12000
        self.hand.observe(s)
        s["time"] = "2026-10-21T09:02:32.000"
        self.assertEqual(self.hand.observe(s), [])

    def test_same_amount_changes_are_ambiguous_not_two_raises(self):
        self.hand.observe(frame())
        s = frame()
        for n in ("TL", "TR"):
            s["seats"][n]["bet"] = 12000
        events = self.hand.observe(s)
        self.assertEqual({e["action"] for e in actions(events)}, {"contribution"})
        self.assertTrue(
            any(
                e["type"] == "gap" and e["reason"] == "ambiguous_actions"
                for e in events
            )
        )
        self.assertEqual(len({e["frame"] for e in actions(events)}), 1)

    def test_matching_previous_raise_is_a_call(self):
        s = frame()
        s["seats"]["TL"]["bet"] = 12000
        self.hand.observe(s)
        s["seats"]["ME"]["bet"] = 12000
        event = actions(self.hand.observe(s))[0]
        self.assertEqual((event["action"], event["amount"]), ("call", 11000))

    def test_late_posted_blind_is_not_claimed_as_voluntary_bet(self):
        s = frame()
        for rec in s["seats"].values():
            rec["bet"] = 0
        self.hand.observe(s)
        s["seats"]["ME"]["bet"] = 1000
        event = actions(self.hand.observe(s))[0]
        self.assertEqual(
            (event["action"], event["certainty"]), ("contribution", "unknown")
        )

    def test_unknown_previous_bet_is_not_zero(self):
        s = frame()
        s["seats"]["ME"]["bet"] = None
        self.hand.observe(s)
        s["seats"]["ME"]["bet"] = 12000
        event = actions(self.hand.observe(s))[0]
        self.assertEqual(event["action"], "contribution")
        self.assertIsNone(event["amount"])

    def test_unknown_other_bet_prevents_claiming_raise(self):
        s = frame()
        s["seats"]["TR"]["bet"] = None
        self.hand.observe(s)
        s["seats"]["ME"]["bet"] = 12000
        self.assertEqual(actions(self.hand.observe(s))[0]["action"], "contribution")

    def test_current_unknown_or_regressed_bet_prevents_claiming_raise(self):
        for bet in (None, 0):
            hand = history.HandHistory("s:1", ["Qd", "Td"])
            hand.observe(frame())
            s = frame()
            s["seats"]["ME"]["bet"] = 12000
            s["seats"]["TR"]["bet"] = bet
            self.assertEqual(actions(hand.observe(s))[0]["action"], "contribution")

    def test_current_unknown_bet_prevents_claiming_check(self):
        s = frame(board=["3c", "3h", "Kd"], actor="TL")
        for rec in s["seats"].values():
            rec["bet"] = 0
        self.hand.observe(s)
        s["seats"]["TL"]["badge"] = "check_call"
        s["seats"]["TR"]["bet"] = None
        s["actor"] = "ME"
        self.assertEqual(actions(self.hand.observe(s)), [])

    def test_all_in_requires_observed_zero_stack_and_increased_bet(self):
        self.hand.observe(frame(pot=5000))
        s = frame(pot=187000)
        s["seats"]["TR"].update(stack=0, bet=184000)
        self.assertTrue(actions(self.hand.observe(s))[0]["allin"])
        other = history.HandHistory("session:2", ["Qd", "Td"])
        other.observe(frame(pot=5000))
        s["seats"]["TR"]["stack"] = None
        self.assertFalse(actions(other.observe(s))[0]["allin"])

    def test_short_all_in_below_price_is_call(self):
        s = frame(pot=15000)
        s["seats"]["TL"]["bet"] = 12000
        s["seats"]["TR"]["stack"] = 5000
        self.hand.observe(s)
        s["seats"]["TR"].update(stack=0, bet=7000)
        s["pot"] = 20000
        event = actions(self.hand.observe(s))[0]
        self.assertEqual((event["action"], event["allin"]), ("call", True))

    def test_raw_zero_does_not_create_an_all_in_action(self):
        s = frame(pot=15000)
        s["seats"]["TL"]["bet"] = 12000
        self.hand.observe(s)
        s["seats"]["TR"].update(stack=0, bet=7000)
        s["pot"] = 20000
        event = actions(self.hand.observe(s))[0]
        self.assertEqual(event["action"], "contribution")
        self.assertFalse(event["allin"])
        self.assertNotIn("TR", self.hand.pot_ledger.context(0)["all_in"])

    def test_unconfirmed_zero_does_not_waive_history_street_end_gap(self):
        s = frame({"ME": seat(1000, 100), "TR": seat(0, 50)}, pot=150)
        self.hand.observe(s)
        s["board"] = ["Qh", "Jh", "2c"]
        for rec in s["seats"].values():
            rec["bet"] = 0
        events = self.hand.observe(s)
        self.assertTrue(
            any(
                e.get("reason") == "street_end_unobserved" and "TR" in e["seats"]
                for e in events
            )
        )

    def test_journal_explains_status_recovery_without_poisoning_money(self):
        s = frame({"ME": seat(1000, 100), "TR": seat(0, 100)}, pot=200)
        self.hand.observe(s)
        s["seats"]["TR"]["stack"] = 2000
        events = self.hand.observe(s)
        status = [e for e in events if e["type"] == "all_in_status"][-1]
        self.assertEqual(status["states"]["TR"], "active")
        self.assertTrue(self.hand.pot_ledger.context(0)["known"])
        self.assertIn("TR", history_cli.render(events))

    def test_street_change_is_not_fold_or_negative_bet(self):
        self.hand.observe(frame())
        s = frame(board=["3c", "3h", "Kd"], pot=8000)
        for rec in s["seats"].values():
            rec["bet"] = 0
        events = self.hand.observe(s)
        self.assertTrue(
            any(e["type"] == "street" and e["street"] == "flop" for e in events)
        )
        self.assertEqual(actions(events), [])
        s["seats"]["TL"]["bet"] = 4000
        event = actions(self.hand.observe(s))[0]
        self.assertEqual((event["action"], event["amount"]), ("bet", 4000))

    def test_cards_disappearing_at_showdown_are_not_folds(self):
        s = frame(board=["3c", "3h", "Kd", "5s", "Th"])
        self.hand.observe(s)
        s["seats"]["TR"]["cards"] = False
        events = self.hand.observe(s)
        self.assertFalse(any(e["action"] == "fold" for e in actions(events)))
        self.assertTrue(
            any(
                e["type"] == "gap" and e["reason"] == "cards_disappeared"
                for e in events
            )
        )

    def test_fold_badge_is_recorded_once(self):
        self.hand.observe(frame())
        s = frame()
        s["seats"]["TR"].update(cards=False, badge="fold")
        event = actions(self.hand.observe(s))[0]
        self.assertEqual(
            (event["seat"], event["action"], event["certainty"]),
            ("TR", "fold", "observed"),
        )
        self.assertEqual(self.hand.observe(s), [])

    def test_tick_with_unchanged_bets_and_actor_change_is_check(self):
        s = frame(board=["3c", "3h", "Kd"], actor="TL")
        for rec in s["seats"].values():
            rec["bet"] = 0
        self.hand.observe(s)
        s["seats"]["TL"]["badge"] = "check_call"
        s["actor"] = "ME"
        event = actions(self.hand.observe(s))[0]
        self.assertEqual((event["seat"], event["action"]), ("TL", "check"))

    def test_tick_after_unobserved_call_is_not_claimed_as_check(self):
        s = frame(actor="TL")
        self.hand.observe(s)
        s["seats"]["TL"]["badge"] = "check_call"
        s["actor"] = "ME"
        self.assertEqual(actions(self.hand.observe(s)), [])

    def test_decrease_does_not_make_next_same_amount_a_new_raise(self):
        s = frame()
        s["seats"]["TL"]["bet"] = 12000
        self.hand.observe(s)
        s["seats"]["TL"]["bet"] = 0
        events = self.hand.observe(s)
        self.assertEqual(actions(events), [])
        self.assertTrue(any(e["type"] == "gap" for e in events))
        s["seats"]["TL"]["bet"] = 12000
        self.assertEqual(actions(self.hand.observe(s)), [])

    def test_new_player_on_same_seat_does_not_inherit_bet(self):
        self.hand.observe(frame())
        s = frame()
        s["seats"]["TR"].update(name="Other player", bet=12000, stack=55555)
        self.assertEqual(self.hand.observe(s), [])
        events = self.hand.observe(s)
        self.assertEqual(actions(events), [])
        self.assertTrue(
            any(e["type"] == "gap" and e["reason"] == "player_changed" for e in events)
        )

    def test_unread_name_does_not_erase_last_known_identity(self):
        self.hand.observe(frame())
        s = frame()
        s["seats"]["TR"]["name"] = None
        self.hand.observe(s)
        s["seats"]["TR"].update(name="Other player", bet=12000, stack=55555)
        self.assertEqual(self.hand.observe(s), [])
        events = self.hand.observe(s)
        self.assertEqual(actions(events), [])
        self.assertTrue(any(e.get("reason") == "player_changed" for e in events))

    def test_real_ocr_name_variants_do_not_replace_player(self):
        s = frame()
        s["seats"]["TR"]["name"] = "Андріна"
        self.hand.observe(s)
        for name in ("Андрів", "Андрі…", "Андрій"):
            s["seats"]["TR"]["name"] = name
            self.assertFalse(
                any(e.get("reason") == "player_changed" for e in self.hand.observe(s))
            )

    def test_seat_holding_cards_keeps_its_player_when_a_note_is_unread(self):
        s = frame()
        s["seats"]["TR"].update(name="Bсe oуa", label="moon")
        self.hand.observe(s)
        for name in ("все оу", "Lumkys"):
            s["seats"]["TR"].update(name=name, label=None)
            self.assertFalse(
                any(e.get("reason") == "player_changed" for e in self.hand.observe(s))
            )
        s["seats"]["TR"].update(name="Other player", label="zeta", stack=50000)
        self.assertTrue(
            any(e.get("reason") == "player_changed" for e in self.hand.observe(s))
        )

    def test_bet_counting_up_is_not_a_new_player(self):
        s = frame()
        s["seats"]["TR"].update(
            name="livanıy", stack=40300, stack_step=100, stack_exact=False, bet=0
        )
        self.hand.observe(s)
        s["seats"]["TR"].update(
            name="avanIv", stack=38300, bet=1200, bet_step=10, bet_exact=False
        )
        self.assertEqual(self.hand.observe(s), [])
        s["seats"]["TR"].update(name="ivaniv", bet=2000)
        events = self.hand.observe(s)
        self.assertFalse(any(e.get("reason") == "player_changed" for e in events))
        self.assertEqual([e["amount"] for e in actions(events)], [2000])

    def test_exact_raise_counting_up_is_skipped(self):
        s = frame()
        s["seats"]["TR"].update(
            name="vaniy", stack=47100, stack_step=100, stack_exact=False, bet=2000
        )
        self.hand.observe(s)
        s["seats"]["TR"].update(name="18&882", stack=42100, bet=2620)
        self.assertEqual(self.hand.observe(s), [])
        s["seats"]["TR"].update(name="Ivaniv", bet=7000)
        events = self.hand.observe(s)
        self.assertFalse(any(e.get("reason") == "player_changed" for e in events))
        self.assertNotIn(2620, [e["amount"] for e in actions(events)])

    def test_unchanged_rounded_bet_is_not_counting_up(self):
        s = frame()
        s["seats"]["TR"].update(bet=2000, bet_step=10, bet_exact=False)
        self.hand.observe(s)
        s["seats"]["TR"].update(name="Other player", stack=50000)
        events = self.hand.observe(s)
        self.assertTrue(any(e.get("reason") == "player_changed" for e in events))

    def test_new_player_on_new_street_is_marked(self):
        self.hand.observe(frame())
        s = frame(board=["3c", "3h", "Kd"])
        for rec in s["seats"].values():
            rec["bet"] = 0
        s["seats"]["TR"].update(name="Other player", stack=55555)
        self.assertTrue(
            any(e.get("reason") == "player_changed" for e in self.hand.observe(s))
        )

    def test_missing_call_before_flop_marks_history_partial(self):
        self.hand.observe(frame(at_start=True))
        s = frame(board=["3c", "3h", "Kd"], pot=6000)
        for rec in s["seats"].values():
            rec["bet"] = 0
        events = self.hand.observe(s)
        self.assertTrue(any(e.get("reason") == "street_end_unobserved" for e in events))
        self.assertTrue(self.hand.finish("new_hand", "now")["partial"])

    def test_partial_flop_is_ignored(self):
        self.hand.observe(frame())
        events = self.hand.observe(frame(board=["3c"]))
        self.assertEqual(actions(events), [])
        self.assertTrue(any(e["type"] == "gap" for e in events))

    def test_starting_on_turn_is_marked_partial(self):
        events = self.hand.observe(frame(board=["3c", "3h", "Kd", "5s"]))
        self.assertTrue(events[0]["partial"])

    def test_diagnostic_gap_preserves_complete_hand_before_and_after_start(self):
        opening = frame(
            {"ME": seat(99000, 1000), "TR": seat(98000, 2000)},
            pot=3000,
            at_start=True,
        )
        for before_start in (False, True):
            with self.subTest(before_start=before_start):
                hand = history.HandHistory("s:qtd", ["Qd", "Td"])
                if before_start:
                    hand.record("gap", "now", reason="decision_stale_after_ranges")
                hand.observe(opening)
                if not before_start:
                    hand.record("gap", "now", reason="decision_stale_after_ranges")
                self.assertFalse(hand.partial)
                self.assertFalse(hand.finish("new_hand", "now")["partial"])

    def test_diagnostic_flag_cannot_hide_a_real_observation_gap(self):
        for reason in ("capture_error", "decision_stale_after_equity", "new_gap"):
            for before_start in (False, True):
                with self.subTest(reason=reason, before_start=before_start):
                    hand = history.HandHistory("s:qtd", ["Qd", "Td"])
                    if before_start:
                        hand.record("gap", "now", reason=reason, diagnostic_only=True)
                    hand.observe(frame(at_start=True))
                    if not before_start:
                        hand.record("gap", "now", reason=reason, diagnostic_only=True)
                    self.assertTrue(hand.partial)
                    self.assertTrue(hand.finish("new_hand", "now")["partial"])

    def test_real_k6_hand_keeps_separate_streets(self):
        hand = history.HandHistory("s:k6", ["Ks", "6c"])
        s = frame(board=["3c", "3h", "Kd"], pot=8000)
        for rec in s["seats"].values():
            rec["bet"] = 0
        hand.observe(s)
        s["board"].append("5s")
        hand.observe(s)
        s["seats"]["TR"]["bet"] = 4000
        hand.observe(s)
        s["seats"]["ME"]["bet"] = 4000
        hand.observe(s)
        s["board"].append("Th")
        for rec in s["seats"].values():
            rec["bet"] = 0
        hand.observe(s)
        s["seats"]["TR"]["bet"] = 16000
        hand.observe(s)
        s["seats"]["ME"].update(cards=False, badge="fold")
        hand.observe(s)
        self.assertEqual(
            [(e["street"], e["action"], e["to"]) for e in actions(hand.events)],
            [
                ("turn", "bet", 4000),
                ("turn", "call", 4000),
                ("river", "bet", 16000),
                ("river", "fold", 0),
            ],
        )

    def test_decision_and_input_are_not_confirmed_actions(self):
        self.hand.observe(frame())
        decision = self.hand.record(
            "decision", "now", action="raise", requested_to=12000
        )
        sent = self.hand.record("input_sent", "now", action="raise", actual_to=12000)
        self.assertEqual((decision["type"], sent["type"]), ("decision", "input_sent"))
        self.assertEqual(actions([decision, sent]), [])


def rounded(bet, step=100):
    return {"bet": bet, "bet_step": step, "bet_exact": step == 1}


class TestRoundedActions(unittest.TestCase):
    """K labels ('15K' = 14950..15099) still tell a bet from a call: a raise adds at least a big blind.

    Real 2026-10-26 turn 09:52:45 Qc 4s Ah 8h (bb 5000): TL bet '15K' into checks, which stayed
    'contribution' and never reached the range model, VPIP or profiles."""

    BOARD = ["Qc", "4s", "Ah", "8h"]

    def setUp(self):
        self.hand = history.HandHistory("session:1", ["Qd", "Td"])
        s = frame(board=self.BOARD, pot=30000, bb=5000)
        for rec in s["seats"].values():
            rec["bet"] = 0
        self.hand.observe(s)
        self.s = s

    def act(self, seat, bet, step=100, **fields):
        self.s = deepcopy(self.s)
        self.s["seats"][seat].update(rounded(bet, step), **fields)
        return actions(self.hand.observe(self.s))[0]

    def test_rounded_first_bet_is_a_bet(self):
        event = self.act("TL", 15000)
        self.assertEqual(
            (event["action"], event["certainty"], event["rounded"]),
            ("bet", "inferred", True),
        )
        self.assertFalse(event["sizing"]["known"])

    def test_rounded_same_label_is_a_call_and_larger_is_a_raise(self):
        self.act("TL", 15000)
        self.assertEqual(self.act("TR", 15000)["action"], "call")
        self.assertEqual(self.act("ME", 45000)["action"], "raise")

    def test_overlap_wider_than_a_big_blind_stays_unknown(self):
        self.act("TL", 45000, step=1)
        event = self.act("TR", 50000, step=10000)
        self.assertEqual(
            (event["action"], event["certainty"]), ("contribution", "unknown")
        )

    def test_growing_our_own_leading_bet_is_not_a_raise(self):
        self.act("TL", 8750, step=10)
        event = self.act("TL", 10000)
        self.assertEqual(event["action"], "contribution")

    def test_unread_other_bet_still_blocks(self):
        self.s["seats"]["TR"]["bet"] = None
        self.hand.observe(self.s)
        self.assertEqual(self.act("TL", 15000)["action"], "contribution")

    def test_rounded_all_in_overlapping_the_price_stays_unknown(self):
        self.act("TL", 15000)
        self.assertEqual(self.act("TR", 15000, stack=0)["action"], "contribution")


class TestSequencedActions(unittest.TestCase):
    """Several bets in one frame: the seat to act now shows who acted last (2026-10-26: 69 voluntary
    frames, ~128 opponent actions, stayed 'contribution')."""

    ORDER = ["TL", "TR", "BR", "ME", "BL"]

    def opening(self):
        hand = history.HandHistory("s:1", ["Qd", "Td"])
        seats = {
            n: dict(seat(400000, 5000 if n in ("TL", "TR") else 0), name=n)
            for n in self.ORDER
        }
        s = frame(seats=seats, pot=12000, bb=2000, seat_order=self.ORDER, actor="TL")
        hand.observe(s)
        return hand, s

    def act(self, hand, s, bets, actor):
        s = deepcopy(s)
        for n, bet in bets.items():
            s["seats"][n].update(rounded(bet, 100) if bet % 1000 else {"bet": bet})
        s["actor"] = actor
        return {e["seat"]: e for e in actions(hand.observe(s))}

    def test_raise_then_call_in_one_frame(self):
        hand, s = self.opening()
        acts = self.act(hand, s, {"TL": 25300, "TR": 25300}, "BR")
        self.assertEqual(
            {n: (e["action"], e["certainty"]) for n, e in acts.items()},
            {"TL": ("raise", "inferred"), "TR": ("call", "inferred")},
        )
        self.assertTrue(all(e.get("sequence") for e in acts.values()))

    def test_unknown_actor_or_a_lower_later_bet_stays_unknown(self):
        hand, s = self.opening()
        acts = self.act(hand, s, {"TL": 25300, "TR": 25300}, None)
        self.assertEqual({e["action"] for e in acts.values()}, {"contribution"})
        hand, s = self.opening()
        acts = self.act(hand, s, {"TL": 25300, "TR": 15300}, "BR")
        self.assertEqual({e["action"] for e in acts.values()}, {"contribution"})

    def test_blinds_against_an_unproven_pot_stay_unknown(self):
        hand = history.HandHistory("s:1", ["Qd", "Td"])
        seats = {n: dict(seat(400000, 0), name=n) for n in self.ORDER}
        s = frame(seats=seats, pot=0, bb=2000, seat_order=self.ORDER, actor=None)
        hand.observe(s)
        acts = self.act(hand, s, {"TR": 1000, "BR": 2000}, "ME")
        self.assertEqual({e["action"] for e in acts.values()}, {"contribution"})


class TestJournal(unittest.TestCase):
    def test_stop_keeps_unresolved_deferred_source(self):
        journal = journal_adapter.Journal(self.path, session_id="s")
        s = frame(
            {"ME": seat(10000, 0), "TR": seat(10000, 0)},
            board=["7d", "Jd", "Ts"],
            pot=1000,
            time="t1",
        )
        journal.observe(1, ["Ac", "Js"], s)
        s.update(pot=3000, actor=None, time="t2")
        s["seats"]["TR"].update(stack=None, bet=1000)
        journal.observe(1, ["Ac", "Js"], s)
        journal.close("stop", "t3")
        end = journal_adapter.load(self.path)[-1]
        self.assertTrue(end["partial"])
        self.assertEqual(end["deferred_snapshot"]["seats"]["TR"]["bet"], 1000)
        self.assertEqual(end["deferred_snapshot"]["time"], "t2")

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = os.path.join(self.tmp.name, "history.jsonl")

    def test_append_and_new_hand_do_not_merge_identical_holes(self):
        journal = journal_adapter.Journal(self.path, session_id="s")
        journal.observe(1, ["Qd", "Td"], frame())
        journal.observe(2, ["Qd", "Td"], frame())
        journal.close("stop", "now")
        rows = journal_adapter.load(self.path)
        self.assertEqual(len([e for e in rows if e["type"] == "hand_start"]), 2)
        self.assertEqual(len({e["hand_id"] for e in rows}), 2)
        self.assertEqual(
            [e["reason"] for e in rows if e["type"] == "hand_end"], ["new_hand", "stop"]
        )

    def test_dry_run_mode_is_explicit_in_every_event(self):
        journal = journal_adapter.Journal(self.path, dry_run=True, session_id="s")
        journal.observe(1, ["Qd", "Td"], frame())
        self.assertTrue(all(e["dry_run"] for e in journal_adapter.load(self.path)))

    def test_external_gap_marks_hand_partial(self):
        journal = journal_adapter.Journal(self.path, session_id="s")
        journal.observe(1, ["Qd", "Td"], frame(at_start=True))
        journal.event("gap", "now", reason="capture_error", certainty="unknown")
        journal.close("new_hand", "later")
        self.assertTrue(journal_adapter.load(self.path)[-1]["partial"])

    def test_broken_last_line_does_not_swallow_next_session(self):
        with open(self.path, "w") as f:
            f.write('{"unfinished":')
        journal = journal_adapter.Journal(self.path, session_id="s")
        journal.observe(1, ["Qd", "Td"], frame())
        self.assertTrue(
            any(e["type"] == "hand_start" for e in journal_adapter.load(self.path))
        )

    def test_interrupted_utf8_does_not_hide_later_sessions(self):
        with open(self.path, "wb") as f:
            f.write(b'{"name":"\xd0')
        journal = journal_adapter.Journal(self.path, session_id="s")
        journal.observe(1, ["Qd", "Td"], frame())
        self.assertTrue(
            any(e["type"] == "hand_start" for e in journal_adapter.load(self.path))
        )

    def test_write_error_does_not_crash_game_or_repeat_error(self):
        errors = []
        journal = journal_adapter.Journal(
            self.tmp.name, session_id="s", on_error=errors.append
        )
        journal.observe(1, ["Qd", "Td"], frame())
        journal.observe(2, ["Qd", "Td"], frame())
        self.assertEqual(len(errors), 1)

    def test_renderer_includes_street_action_and_uncertainty(self):
        journal = journal_adapter.Journal(self.path, session_id="s")
        journal.observe(1, ["Qd", "Td"], frame())
        s = frame()
        for n in ("TL", "TR"):
            s["seats"][n]["bet"] = 12000
        journal.observe(1, ["Qd", "Td"], s)
        text = history_cli.render(journal_adapter.load(self.path))
        self.assertIn("префлоп", text)
        self.assertIn("12000", text)
        self.assertIn("неизвест", text.lower())


class TestHistoryVision(unittest.TestCase):
    def recorded(self, fixture="action-badges.json.gz"):
        from types import SimpleNamespace

        path = os.path.join(os.path.dirname(__file__), "fixtures", fixture)
        with gzip.open(path, "rt") as f:
            data = json.load(f)
        pixels = {(x, y): (r, g, b) for x, y, r, g, b in data["pixels"]}
        return SimpleNamespace(px=lambda x, y: pixels[(x, y)])

    def test_real_fold_and_check_call_badges(self):
        s = self.recorded()
        got = {
            name: table_vision.action_badge(s, x, y) for name, x, y in layout.SEATS_5
        }
        self.assertEqual(
            got,
            {"TL": "fold", "TR": "check_call", "BR": "fold", "ME": None, "BL": None},
        )

    def test_real_actor_ring_is_hero(self):
        self.assertEqual(
            table_vision.acting_seat(self.recorded(), layout.SEATS_5), "ME"
        )

    def test_real_hero_fold_is_not_confused_with_opponent_all_in_badges(self):
        s = self.recorded("live-badges.json.gz")
        got = {
            name: table_vision.action_badge(s, x, y) for name, x, y in layout.SEATS_5
        }
        self.assertEqual(
            got, {"TL": None, "TR": None, "BR": "fold", "ME": "fold", "BL": None}
        )

    def test_plain_red_patch_is_not_an_action_symbol(self):
        from types import SimpleNamespace

        self.assertIsNone(
            table_vision.action_badge(
                SimpleNamespace(px=lambda x, y: (255, 0, 0)), 78, 290
            )
        )

    def test_unknown_bet_is_distinct_from_no_chips(self):
        from types import SimpleNamespace
        from unittest import mock

        clean = {
            n: {"stack": 100000, "bet": 0, "name": n} for n, _, _ in layout.SEATS_5
        }
        with (
            mock.patch.object(
                table_vision, "read_seats", side_effect=lambda *args: deepcopy(clean)
            ),
            mock.patch.object(table_vision, "occupied", return_value=list(clean)),
            mock.patch.object(
                table_vision, "card_strip_seats", return_value=["TL", "TR"]
            ),
            mock.patch.object(table_vision, "action_badge", return_value=None),
        ):
            clear = table_vision.read_history_seats(
                [],
                layout.SEATS_5,
                SimpleNamespace(px=lambda x, y: (71, 107, 141)),
                True,
            )
            unread = table_vision.read_history_seats(
                [],
                layout.SEATS_5,
                SimpleNamespace(px=lambda x, y: (255, 255, 255)),
                True,
            )
        self.assertEqual(clear["ME"]["bet"], 0)
        self.assertIsNone(unread["ME"]["bet"])
        self.assertTrue(clear["ME"]["cards"])
        self.assertFalse(clear["BR"]["cards"])

    def test_history_keeps_raw_unknown_stack(self):
        from types import SimpleNamespace
        from unittest import mock

        with (
            mock.patch.object(
                table_vision,
                "read_seats",
                return_value={"ME": {"stack": None, "bet": 0, "name": None}},
            ),
            mock.patch.object(table_vision, "occupied", return_value=["ME"]),
            mock.patch.object(table_vision, "card_strip_seats", return_value=[]),
            mock.patch.object(table_vision, "action_badge", return_value=None),
        ):
            info = table_vision.read_history_seats(
                [],
                layout.SEATS_5,
                SimpleNamespace(px=lambda x, y: (71, 107, 141)),
                False,
            )
        self.assertIsNone(info["ME"]["stack"])

    def test_badge_prize_text_is_not_a_player_name(self):
        from types import SimpleNamespace
        from unittest import mock

        with (
            mock.patch.object(
                table_vision,
                "read_seats",
                return_value={"BL": {"stack": None, "bet": 0, "name": "25K."}},
            ),
            mock.patch.object(table_vision, "occupied", return_value=["BL"]),
            mock.patch.object(table_vision, "card_strip_seats", return_value=[]),
            mock.patch.object(table_vision, "action_badge", return_value=None),
        ):
            info = table_vision.read_history_seats(
                [],
                layout.SEATS_5,
                SimpleNamespace(px=lambda x, y: (71, 107, 141)),
                False,
            )
        self.assertIsNone(info["BL"]["name"])
