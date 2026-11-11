"""Approved river raise protection; all decisions go through the public entry point."""

import subprocess
import tempfile
import unittest
from contextlib import ExitStack
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from pokerbot.engine import loop
from pokerbot.engine.state import HandState, SessionState
from pokerbot.poker import strategy
from pokerbot.poker.history import HandHistory
from tests.test_cbet_context import current_hand
from tests.test_history import frame, seat


class TestRiverRaiseNonNut(unittest.TestCase):
    hole = ["7d", "5d"]
    board = ["6c", "9d", "4s", "2d", "6d"]

    def decide(
        self, hole=None, board=None, call=100050, pot=200000, after_call=False, **ctx
    ):
        if after_call:
            ctx.setdefault(
                "history_events",
                [
                    dict(
                        type="action",
                        street="river",
                        seat="ME",
                        action="call",
                        to=20000,
                        certainty="inferred",
                    )
                ],
            )
            ctx.setdefault("shown_call", 20000 + call)
        return strategy.decide(
            hole or self.hole,
            board or self.board,
            call,
            pot,
            2000,
            ctx=dict(eff=1000000, raised_this_street=True, **ctx),
        )

    def test_real_hand_after_river_call(self):
        result = self.decide(after_call=True)
        self.assertEqual(result[0], "fold")
        self.assertIn("river raise non-nut fold price33%", result[1])
        self.assertIn("flush_low", result[1])
        self.assertIn("paired_board", result[1])

    def test_first_bet_and_unknown_raise_keep_call(self):
        self.assertEqual(self.decide(call=100000, pot=300000)[0], "call")
        self.assertEqual(self.decide()[0], "call")

    def test_cheap_raise_and_exact_boundary_keep_call(self):
        for call, pot in ((15000, 85000), (20000, 80000)):
            self.assertEqual(
                self.decide(call=call, pot=pot, after_call=True)[0], "call"
            )
        self.assertEqual(self.decide(call=20001, pot=80000, after_call=True)[0], "fold")

    def test_ace_and_king_flush_unpaired_keep_call(self):
        for rank in ("A", "K"):
            self.assertEqual(
                self.decide(
                    hole=[rank + "d", "5d"],
                    board=["6c", "9d", "4s", "2d", "Jd"],
                    after_call=True,
                )[0],
                "call",
            )

    def test_ace_flush_paired_folds(self):
        self.assertEqual(self.decide(hole=["Ad", "5d"], after_call=True)[0], "fold")

    def test_two_card_lower_straight_folds_top_keeps_call(self):
        board = ["6c", "9d", "8s", "2d", "Kh"]
        result = self.decide(hole=["7h", "5s"], board=board, after_call=True)
        self.assertEqual(result[0], "fold")
        self.assertIn("straight_not_top", result[1])
        self.assertEqual(
            self.decide(
                hole=["Th", "Js"],
                board=["6c", "9d", "8s", "2d", "7h"],
                after_call=True,
            )[0],
            "call",
        )

    def test_top_straight_flush_threat_folds(self):
        result = self.decide(
            hole=["Th", "Js"],
            board=["6d", "9d", "8s", "2d", "7h"],
            after_call=True,
        )
        self.assertEqual(result[0], "fold")
        self.assertIn("flush_board", result[1])

    def test_full_house_and_unbeatable_split_keep_call(self):
        self.assertEqual(self.decide(hole=["6h", "9c"], after_call=True)[0], "call")
        self.assertEqual(
            self.decide(
                hole=["2h", "3c"],
                board=["Ah", "Kd", "Qs", "Jc", "Td"],
                after_call=True,
            )[0],
            "call",
        )

    def test_maniac_keeps_call(self):
        self.assertEqual(self.decide(after_call=True, villain="maniac")[0], "call")

    def test_delivered_bet_proves_raise(self):
        self.assertEqual(self.decide(bet_delivered_this_street=True)[0], "fold")

    def test_history_proves_raise_only_in_order_on_same_street(self):
        bet = dict(
            type="action", street="river", seat="TR", action="bet", certainty="observed"
        )
        raise_ = dict(
            type="action",
            street="river",
            seat="BL",
            action="raise",
            certainty="inferred",
        )
        self.assertEqual(self.decide(history_events=[bet, raise_])[0], "fold")
        for events in (
            [raise_, bet],
            [bet],
            [bet, dict(raise_, certainty="unknown")],
            [bet, dict(raise_, street="turn")],
            [bet, dict(raise_, seat="TR")],
            [bet, dict(type="gap", street="river"), raise_],
            [bet, dict(raise_, seat="ME")],
        ):
            with self.subTest(events=events):
                self.assertEqual(self.decide(history_events=events)[0], "call")

    def test_guard_precedes_proven_positive_ev(self):
        equity = dict(
            required=True,
            known=True,
            call_ev=100000,
            stderr_return=10,
            call_cost=100050,
        )
        self.assertEqual(self.decide(equity=equity)[0], "call")
        self.assertEqual(self.decide(equity=equity, after_call=True)[0], "fold")
        self.assertEqual(
            self.decide(equity=equity, after_call=True, villain="maniac")[0],
            "call",
        )

    def test_no_change_on_turn_or_free_river(self):
        self.assertEqual(
            self.decide(board=self.board[:-1], after_call=True),
            self.decide(board=self.board[:-1]),
        )
        self.assertEqual(self.decide(call=0, after_call=True), self.decide(call=0))

    def test_nuts_value_raise_unchanged(self):
        args = (["Ad", "5d"], ["6c", "9d", "4s", "2d", "Jd"], 100000, 200000, 2000)
        baseline = strategy.decide(*args)
        self.assertEqual(baseline[0], "raise")
        self.assertEqual(
            strategy.decide(*args, ctx={"street_action": "call"}), baseline
        )

    def test_planned_or_sent_call_without_payment_is_not_a_raise(self):
        for events in (
            [],
            [dict(type="input_sent", street="river", action="call")],
            [dict(type="gap", street="river", reason="input_failed", action="call")],
        ):
            with self.subTest(events=events):
                self.assertEqual(
                    self.decide(
                        call=20000,
                        pot=60000,
                        street_action="call",
                        shown_call=20000,
                        history_events=events,
                    )[0],
                    "call",
                )

    def test_paid_call_requires_a_proven_new_price(self):
        paid = dict(
            type="action",
            street="river",
            seat="ME",
            action="call",
            to=20000,
            certainty="inferred",
        )
        for shown in (None, 20000, 19999):
            with self.subTest(shown=shown):
                self.assertEqual(
                    self.decide(
                        call=20000, pot=60000, shown_call=shown, history_events=[paid]
                    )[0],
                    "call",
                )
        self.assertEqual(
            self.decide(
                call=100050, pot=199500, shown_call=120000, history_events=[paid]
            )[0],
            "fold",
        )
        for changes in (
            {"certainty": "unknown"},
            {"street": "turn"},
            {"action": "contribution"},
            {"rounded": True},
            {"sequence": True},
        ):
            self.assertEqual(
                self.decide(shown_call=120000, history_events=[dict(paid, **changes)])[
                    0
                ],
                "call",
            )
        self.assertEqual(
            self.decide(
                shown_call=120000,
                history_events=[
                    paid,
                    dict(type="gap", street="river", reason="unread_bet"),
                ],
            )[0],
            "call",
        )

    def test_same_frame_proven_bet_then_raise_uses_game_order(self):
        order = ["TL", "TR", "BR", "ME", "BL"]
        hand = HandHistory("review:1", self.hole)
        snapshot = frame(
            seats={n: dict(seat(1000000, 0), name=n) for n in order},
            board=self.board,
            pot=40000,
            seat_order=order,
            actor="BL",
        )
        hand.observe(snapshot)
        snapshot = deepcopy(snapshot)
        snapshot.update(pot=180000, actor="ME")
        snapshot["seats"]["BL"].update(stack=980000, bet=20000)
        snapshot["seats"]["TL"].update(stack=880000, bet=120000)
        hand.observe(snapshot)
        actions = [e for e in hand.events if e["type"] == "action"]
        self.assertEqual(
            [(e["seat"], e["action"], e.get("sequence")) for e in actions],
            [("TL", "raise", True), ("BL", "bet", True)],
        )
        self.assertEqual(
            self.decide(call=120000, pot=180000, history_events=hand.events)[0], "fold"
        )
        for events in (
            [
                dict(e, sequence=False) if e["type"] == "action" else e
                for e in hand.events
            ],
            [e for e in hand.events if e["type"] != "snapshot"],
        ):
            self.assertEqual(
                self.decide(call=120000, pot=180000, history_events=events)[0], "call"
            )
        # An observation gap or input between the two serialized actions forbids reordering.
        for barrier in (
            dict(type="gap", street="river", reason="unread_bet"),
            dict(type="input_sent", street="river", action="check"),
        ):
            events = deepcopy(hand.events)
            at = next(i for i, e in enumerate(events) if e["type"] == "action")
            events.insert(at + 1, barrier)
            self.assertEqual(
                self.decide(call=120000, pot=180000, history_events=events)[0], "call"
            )

    def test_rounded_paid_call_requires_price_above_upper_bound(self):
        paid = dict(
            type="action",
            street="river",
            frame=2,
            seat="ME",
            action="call",
            to=20000,
            certainty="inferred",
            rounded=True,
        )
        snapshot = dict(
            type="snapshot",
            street="river",
            frame=2,
            seats={"ME": dict(bet=20000, bet_exact=False, bet_step=100)},
        )
        for shown, expected in ((20050, "call"), (20099, "call"), (120000, "fold")):
            self.assertEqual(
                self.decide(shown_call=shown, history_events=[paid, snapshot])[0],
                expected,
            )

    def test_failed_call_on_unchanged_runtime_frame_keeps_call(self):
        hand = current_hand()
        hand.hole = self.hole
        hand.profile_ids = {}
        hand.previous.update(board=self.board, pot=60000)
        hand.previous["seats"]["TR"]["bet"] = 20000
        hand.events = [
            dict(
                type="action",
                street="river",
                seat="TR",
                action="bet",
                to=20000,
                certainty="inferred",
            )
        ]
        hand.pot_ledger.context = lambda call: dict(
            required=False, known=False, obligations=[], reasons=[]
        )
        rows = []

        def record(kind, time, **fields):
            event = dict(type=kind, street="river", time=time, **fields)
            rows.append(event)
            hand.events.append(event)

        journal = SimpleNamespace(hand=hand, key=1, disabled=False, event=record)
        session = SessionState(
            history=journal,
            hand=HandState(hole=tuple(self.hole), history_id=1, observed=True),
        )
        screen = SimpleNamespace()
        info = dict(
            items=[],
            bb=2000,
            pot=60000,
            call=20000,
            buttons=[
                ("Fold", 140, 2150),
                ("Call 20000", 500, 2140),
                ("Raise", 835, 2150),
            ],
        )

        def observe(*args, **kwargs):
            hand.previous["time"] = screen._history_time

        with tempfile.TemporaryDirectory() as directory, ExitStack() as stack:

            def patch(obj, name, **kwargs):
                return stack.enter_context(mock.patch.object(obj, name, **kwargs))

            patch(loop.logger, "LOG", new=str(Path(directory) / "bot.log"))
            patch(loop.android, "grab", return_value=screen)
            send = patch(
                loop.android, "tap", return_value=subprocess.CompletedProcess([], 1)
            )
            patch(loop.cards, "read_cards", return_value=(self.hole, self.board, []))
            patch(loop.observations, "read_frame_table", return_value=info)
            patch(loop.observations, "decision_table", return_value=info)
            patch(loop.observations, "observe_history", side_effect=observe)
            patch(loop.observations, "observe_shown")
            patch(loop.actions, "handle_open_panel", return_value=False)
            patch(loop.table, "screen_kind", return_value="table")
            patch(loop.tracking, "track_hand")
            patch(loop, "pre_step")
            patch(loop.tracking, "hand_position", return_value=("BTN", 2, 2))
            patch(
                loop.tracking,
                "table_context",
                return_value=(
                    [("ME", 0, 0), ("TR", 0, 0)],
                    hand.previous["seats"],
                    ["TR"],
                    1000000,
                ),
            )
            patch(loop.tracking, "villain_kind", return_value=None)
            patch(loop.tracking, "villain_diagnostics", return_value={"reason": "test"})
            patch(loop.tracking, "villain_pusher", return_value=False)
            patch(loop.hand_analysis, "context", return_value=None)
            patch(loop.range_diagnostics, "prepare", return_value=None)
            patch(loop.range_diagnostics, "record")
            args = SimpleNamespace(dry_run=False, bb=2000, varied_lines=False)
            for _ in range(2):
                session.action_ready_at = 0
                self.assertTrue(loop.turn_step(session, args, []))
            self.assertEqual(send.call_count, 2)
        self.assertEqual(
            [e["action"] for e in rows if e["type"] == "decision"], ["call", "call"]
        )
        self.assertEqual(sum(e.get("reason") == "input_failed" for e in rows), 2)

    def test_second_nut_flush_on_unpaired_board_keeps_call(self):
        result = self.decide(
            hole=["Qh", "7h"],
            board=["5h", "2c", "As", "Kh", "Th"],
            after_call=True,
        )
        self.assertEqual(result[0], "call")
        self.assertNotIn("flush_low", result[1])

    def test_second_nut_flush_on_paired_board_folds_only_for_pair(self):
        result = self.decide(
            hole=["Qh", "7h"],
            board=["5h", "5c", "As", "Kh", "Th"],
            after_call=True,
        )
        self.assertEqual(result[0], "fold")
        self.assertIn("paired_board", result[1])
        self.assertNotIn("flush_low", result[1])

    def test_third_nut_or_lower_flush_on_unpaired_board_folds(self):
        result = self.decide(
            hole=["Jh", "8h"],
            board=["9h", "6h", "2h", "4c", "Ks"],
            after_call=True,
        )
        self.assertEqual(result[0], "fold")
        self.assertIn("flush_low", result[1])
        self.assertNotIn("paired_board", result[1])

    def test_third_nut_flush_with_exactly_two_higher_cards_folds(self):
        result = self.decide(
            hole=["Jh", "8h"],
            board=["9h", "6h", "Ah", "4c", "Ks"],
            after_call=True,
        )
        self.assertEqual(result[0], "fold")
        self.assertIn("flush_low", result[1])

    def test_nut_flush_with_queen_on_four_suit_board_keeps_call(self):
        result = self.decide(
            hole=["Qh", "3c"],
            board=["Ah", "Kh", "9h", "4h", "2c"],
            after_call=True,
        )
        self.assertEqual(result[0], "call")
        self.assertNotIn("flush_low", result[1])

    def test_flush_beaten_by_counts_distinct_unseen_higher_cards(self):
        for hole, board, expected in (
            ("Qh 3c", "Ah Kh 9h 4h 2c", 0),
            ("Ah 7h", "5h 2c As Kh Th", 0),
            ("Qh 7h", "5h 2c As Kh Th", 1),
            ("Qh 7h", "5h 5c As Kh Th", 1),
            ("Jh 8h", "9h 6h Ah 4c Ks", 2),
            ("Jh 8h", "9h 6h 2h 4c Ks", 3),
            ("7d 5d", "6c 9d 4s 2d 6d", 6),
        ):
            with self.subTest(hole=hole, board=board):
                self.assertEqual(
                    strategy.flush_beaten_by(hole.split(), board.split()), expected
                )
