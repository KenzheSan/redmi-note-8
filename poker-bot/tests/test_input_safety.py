"""Invalid observations cannot reach an aggressive decision or a paid action."""

import io
import sys
import unittest
from types import SimpleNamespace
from unittest import mock

from pokerbot.adapters import android, storage
from pokerbot.adapters import logging as logger
from pokerbot.adapters.vision import cards as card_vision
from pokerbot.adapters.vision import layout
from pokerbot.adapters.vision import table as table_vision
from pokerbot.engine import actions, loop, observations, tracking
from pokerbot.engine import events as engine_events
from pokerbot.engine.state import SessionState
from pokerbot.poker import strategy
from tests.test_parsing import TABLE_HEADER, settled_hand


class TestDecisionInputSafety(unittest.TestCase):
    def test_partial_duplicate_or_invalid_cards_never_continue(self):
        cases = [
            (["As", "Ad"], ["7c"]),
            (["As", "Ad"], ["7c", "8d"]),
            (["Ah", "Ah"], []),
            (["As", "Ad"], ["As", "7c", "8d"]),
            (["As", "?d"], []),
            (["As", ""], []),
            (["As"], []),
            (["As", "Ad"], ["7x", "8d", "9c"]),
        ]
        for hole, board in cases:
            for call, expected in ((0, "check"), (10, "fold")):
                with self.subTest(hole=hole, board=board, call=call):
                    result = strategy.decide(hole, board, call, 100, 10)
                    self.assertEqual((result[0], result[2]), (expected, 0))

    def test_invalid_amounts_fold_and_unknown_pot_only_allows_preflop(self):
        for field in ("call", "bb"):
            for invalid in (None, -1, True, float("nan"), float("inf")):
                values = dict(call=10, pot=100, bb=10)
                values[field] = invalid
                with self.subTest(field=field, value=invalid):
                    self.assertEqual(
                        strategy.decide(["As", "Ad"], [], **values)[0], "fold"
                    )
        for invalid in (-1, True, float("nan"), float("inf")):
            with self.subTest(field="pot", value=invalid):
                self.assertEqual(
                    strategy.decide(["As", "Ad"], [], 10, invalid, 10)[0], "fold"
                )
        self.assertEqual(
            strategy.decide(["Ad", "Jd"], [], 500, None, 500, "SB")[0], "raise"
        )
        self.assertEqual(
            strategy.decide(["As", "Ad"], ["Ac", "7d", "2s"], 10, None, 10)[0],
            "fold",
        )
        self.assertEqual(strategy.decide(["As", "Ad"], [], 10, 100, 0)[0], "fold")

    def test_valid_observation_keeps_the_existing_value_raise(self):
        self.assertEqual(
            strategy.decide(["As", "Ad"], ["Ac", "7d", "2s"], 0, 100, 10)[0], "raise"
        )


class TestRuntimeInputSafety(unittest.TestCase):
    def setUp(self):
        self.session = SessionState()

    def test_failed_log_after_a_sent_raise_preserves_the_cooldown(self):
        info = {
            "items": TABLE_HEADER,
            "bb": 10,
            "pot": 100,
            "call": 0,
            "buttons": [
                ("Fold", 140, 2150),
                ("Check", 500, 2140),
                ("Raise", 835, 2150),
            ],
        }
        with (
            mock.patch.object(self.session, "history", SimpleNamespace(hand=None)),
            mock.patch.object(self.session, "action_ready_at", 0.0),
            mock.patch.object(observations, "observe_history"),
            mock.patch.object(android, "grab", return_value=SimpleNamespace()),
            mock.patch.object(table_vision, "our_turn", return_value=True),
            mock.patch.object(table_vision, "panel_open", return_value=False),
            mock.patch.object(
                card_vision,
                "read_cards",
                return_value=(["As", "Ad"], ["Ac", "7d", "2s"], []),
            ),
            mock.patch.object(table_vision, "position", return_value=("BTN", 5, 5)),
            mock.patch.object(observations, "read_frame_table", return_value=info),
            mock.patch.object(
                tracking,
                "table_context",
                return_value=(layout.SEATS_5, {}, ["TL"], 1000),
            ),
            mock.patch.object(tracking, "record_hand_start"),
            mock.patch.object(engine_events, "emit_history"),
            mock.patch.object(
                logger, "log", side_effect=[None, IOError("log full after sent raise")]
            ),
            mock.patch.object(strategy, "decide", return_value=("raise", "value", 50)),
            mock.patch.object(
                actions, "do_raise", return_value="raised via half=50"
            ) as raise_action,
            mock.patch.object(sys, "stderr", new_callable=io.StringIO),
            mock.patch.object(actions, "tap") as tap,
        ):
            self.assertTrue(
                loop.turn_step(
                    self.session, SimpleNamespace(dry_run=False, bb=None), []
                )
            )
            self.assertGreater(self.session.action_ready_at, 0)
        raise_action.assert_called_once()
        tap.assert_not_called()

    @mock.patch.object(observations.image, "png_from", return_value="balance.png")
    @mock.patch.object(table_vision, "read_balance_stack", return_value=(1000, 1))
    def test_unknown_preflop_pot_reaches_strategy_and_keeps_base_raise(
        self, _crop, _png
    ):
        settled_hand(self.session, ("Ad", "Jd"), dealer="BTN", bb=500)
        info = {
            "items": TABLE_HEADER,
            "bb": 500,
            "pot": None,
            "pot_read_issue": "missing",
            "call": 500,
            "buttons": [
                ("Fold", 140, 2150),
                ("Call 500", 500, 2140),
                ("Raise", 835, 2150),
            ],
        }
        with (
            mock.patch.object(self.session, "history", None),
            mock.patch.object(android, "grab", return_value=SimpleNamespace()),
            mock.patch.object(table_vision, "our_turn", return_value=True),
            mock.patch.object(
                table_vision, "table_layout", return_value=layout.SEATS_5
            ),
            mock.patch.object(table_vision, "dealer_seat", return_value="BTN"),
            mock.patch.object(table_vision, "panel_open", return_value=False),
            mock.patch.object(actions, "handle_open_panel", return_value=False),
            mock.patch.object(
                card_vision,
                "read_cards",
                return_value=(["Ad", "Jd"], [], []),
            ),
            mock.patch.object(table_vision, "position", return_value=("SB", 4, 5)),
            mock.patch.object(observations, "read_frame_table", return_value=info),
            mock.patch.object(tracking, "track_hand", return_value=False),
            mock.patch.object(
                tracking,
                "table_context",
                return_value=(
                    layout.SEATS_5,
                    {"ME": {"stack": 1000, "bet": 0}},
                    ["BL", "TR"],
                    None,
                ),
            ),
            mock.patch.object(tracking, "observe_opponents"),
            mock.patch.object(engine_events, "emit_history") as emit,
            mock.patch.object(logger, "log"),
            mock.patch.object(logger, "safe_log"),
            mock.patch.object(strategy, "decide", wraps=strategy.decide) as decide,
            mock.patch.object(
                actions, "do_raise", return_value="raised via preset=1500"
            ) as raise_action,
            mock.patch.object(actions, "tap") as tap,
            mock.patch.object(loop.time, "sleep"),
        ):
            loop.turn_step(self.session, SimpleNamespace(dry_run=False, bb=None), [])

        decide.assert_called_once()
        self.assertEqual(decide.call_args.args[:5], (["Ad", "Jd"], [], 500, None, 500))
        self.assertEqual(raise_action.call_args.args[1], 1500)
        tap.assert_not_called()
        decision = next(
            c.kwargs for c in emit.call_args_list if c.args[1] == "decision"
        )
        self.assertEqual(decision.get("pot_read_issue"), "missing")

    def test_cancelled_raise_waits_for_a_new_decision(self):
        info = {
            "items": TABLE_HEADER,
            "bb": 10,
            "pot": 100,
            "call": 0,
            "buttons": [
                ("Fold", 140, 2150),
                ("Check", 500, 2140),
                ("Raise", 835, 2150),
            ],
        }
        with (
            mock.patch.object(self.session, "history", None),
            mock.patch.object(android, "grab", return_value=SimpleNamespace()) as grab,
            mock.patch.object(table_vision, "our_turn", return_value=True),
            mock.patch.object(table_vision, "panel_open", return_value=False),
            mock.patch.object(
                card_vision,
                "read_cards",
                return_value=(["As", "Ad"], ["Ac", "7d", "2s"], []),
            ),
            mock.patch.object(table_vision, "position", return_value=("BTN", 5, 5)),
            mock.patch.object(observations, "read_frame_table", return_value=info),
            mock.patch.object(
                tracking,
                "table_context",
                return_value=(layout.SEATS_5, {}, ["TL"], 1000),
            ),
            mock.patch.object(tracking, "record_hand_start"),
            mock.patch.object(logger, "log"),
            mock.patch.object(strategy, "decide", return_value=("raise", "value", 50)),
            mock.patch.object(
                actions, "do_raise", return_value="panel command rejected; cancelled"
            ),
            mock.patch.object(actions, "tap") as tap,
            mock.patch.object(loop.time, "sleep"),
        ):
            loop.turn_step(self.session, SimpleNamespace(dry_run=False, bb=None), [])
        tap.assert_not_called()
        self.assertEqual(grab.call_count, 1)

    def test_postflop_raise_attempt_marks_the_street_until_next_street_or_hand(self):
        info = {
            "items": TABLE_HEADER,
            "bb": 10,
            "pot": 100,
            "call": 20,
            "buttons": [
                ("Fold", 140, 2150),
                ("Call", 500, 2140),
                ("Raise", 835, 2150),
            ],
        }
        river = ["7d", "Ks", "8h", "2c", "3d"]
        frames = [
            (["7c", "7s"], river),
            (["7c", "7s"], river),
            (["7c", "7s"], river[:4] + ["Qd"]),
            (["Ac", "Ad"], river),
        ]
        with (
            mock.patch.object(self.session, "history", None),
            mock.patch.object(android, "grab", return_value=SimpleNamespace()),
            mock.patch.object(table_vision, "our_turn", return_value=True),
            mock.patch.object(table_vision, "panel_open", return_value=False),
            mock.patch.object(
                card_vision, "read_cards", side_effect=[(h, b, []) for h, b in frames]
            ),
            mock.patch.object(table_vision, "position", return_value=("BTN", 5, 5)),
            mock.patch.object(observations, "read_frame_table", return_value=info),
            mock.patch.object(
                tracking,
                "table_context",
                return_value=(layout.SEATS_5, {}, ["TL"], 1000),
            ),
            mock.patch.object(tracking, "record_hand_start"),
            mock.patch.object(logger, "log"),
            mock.patch.object(logger, "safe_log"),
            mock.patch.object(
                strategy, "decide", return_value=("raise", "value", 50)
            ) as decide,
            mock.patch.object(actions, "do_raise", return_value="raised via half=50"),
            mock.patch.object(actions, "tap"),
            mock.patch.object(loop.time, "sleep"),
        ):
            marked = []
            for _ in frames:
                loop.turn_step(
                    self.session, SimpleNamespace(dry_run=False, bb=None), []
                )
                marked.append(decide.call_args.args[9]["raised_this_street"])
        self.assertEqual(marked, [False, True, False, False])

    def delivery_flags(self, action, result="raised via half=50", dry_run=False):
        """Run one raise, a repeat frame and another street; return what strategy saw."""
        info = {
            "items": TABLE_HEADER,
            "bb": 10,
            "pot": 100,
            "call": 20,
            "buttons": [
                ("Fold", 140, 2150),
                ("Call", 500, 2140),
                ("All-in" if action == "allin" else "Raise", 835, 2150),
            ],
        }
        flop = ["7d", "Ks", "8h"]
        frames = [
            (["7c", "7s"], flop),
            (["7c", "7s"], flop),
            (["7c", "7s"], flop + ["2c"]),
        ]
        with (
            mock.patch.object(self.session, "history", None),
            mock.patch.object(android, "grab", return_value=SimpleNamespace()),
            mock.patch.object(table_vision, "our_turn", return_value=True),
            mock.patch.object(table_vision, "panel_open", return_value=False),
            mock.patch.object(
                card_vision, "read_cards", side_effect=[(h, b, []) for h, b in frames]
            ),
            mock.patch.object(table_vision, "position", return_value=("BTN", 5, 5)),
            mock.patch.object(observations, "read_frame_table", return_value=info),
            mock.patch.object(
                tracking,
                "table_context",
                return_value=(layout.SEATS_5, {}, ["TL"], 1000),
            ),
            mock.patch.object(tracking, "record_hand_start"),
            mock.patch.object(logger, "log"),
            mock.patch.object(logger, "safe_log"),
            mock.patch.object(
                strategy, "decide", return_value=(action, "value", 50)
            ) as decide,
            mock.patch.object(actions, "do_raise", return_value=result) as raise_action,
            mock.patch.object(actions, "tap") as tap,
            mock.patch.object(loop.time, "sleep"),
        ):
            seen = []
            for _ in frames:
                loop.turn_step(
                    self.session, SimpleNamespace(dry_run=dry_run, bb=None), []
                )
                ctx = decide.call_args.args[9]
                seen.append(
                    (ctx["raised_this_street"], ctx["bet_delivered_this_street"])
                )
        self.raise_calls = raise_action.call_args_list
        self.direct_taps = tap.call_args_list
        return seen

    def test_delivered_raise_marks_the_street_until_the_next_one(self):
        self.assertEqual(
            self.delivery_flags("raise"),
            [(False, False), (True, True), (False, False)],
        )

    def test_cancelled_panel_is_an_attempt_without_delivery(self):
        for result in (
            "panel no preset; cancelled",
            "invalid raise target; cancelled",
            "panel not confirmed; waiting without input",
            "open panel input unconfirmed; waiting",
            "cancel input failed; waiting",
        ):
            with self.subTest(result=result):
                self.assertEqual(self.delivery_flags("raise", result)[1], (True, False))

    def test_real_refusal_before_any_input_is_not_delivered(self):
        with (
            mock.patch.object(android, "grab", return_value=SimpleNamespace()),
            mock.patch.object(
                card_vision,
                "read_cards",
                return_value=(["Ac", "Ad"], ["7d", "Ks", "8h"], []),
            ),
            mock.patch.object(table_vision, "our_turn", return_value=True),
            mock.patch.object(actions.image, "png_from"),
            mock.patch.object(actions.storage, "keep_debug", return_value="shot.png"),
            mock.patch.object(actions, "tap") as tap,
        ):
            result = actions.do_raise(
                self.session,
                50,
                expected_cards=(("7c", "7s"), ("7d", "Ks", "8h")),
            )
        tap.assert_not_called()
        self.assertEqual(self.delivery_flags("raise", result)[1], (True, False))

    def test_unconfirmed_raise_input_counts_as_delivered(self):
        self.assertEqual(
            self.delivery_flags("raise", "raise input unconfirmed; waiting")[1],
            (True, True),
        )

    def test_pushed_all_in_button_is_delivered(self):
        self.assertEqual(self.delivery_flags("allin")[1], (True, True))
        self.assertEqual(self.direct_taps, [])
        self.assertTrue(self.raise_calls)
        for call in self.raise_calls:
            self.assertEqual(call.args[:2], (self.session, 50))
            self.assertTrue(call.kwargs["allin"])
            self.assertEqual(call.kwargs["minimum_amount"], 10)

    def test_dry_run_treats_the_wanted_raise_as_delivered(self):
        self.assertEqual(self.delivery_flags("raise", dry_run=True)[1], (True, True))

    def test_partial_or_duplicate_board_does_not_reach_strategy(self):
        for board in (["7c"], ["7c", "8d"], ["As", "7c", "8d"], ["7c", "7c", "8d"]):
            for call, label, expected in ((0, "Check", "mid"), (10, "Call 10", "left")):
                info = {
                    "items": TABLE_HEADER,
                    "bb": 10,
                    "pot": 100,
                    "call": call,
                    "buttons": [
                        ("Fold", 140, 2150),
                        (label, 500, 2140),
                        ("Raise", 835, 2150),
                    ],
                }
                with (
                    self.subTest(board=board, call=call),
                    mock.patch.object(self.session, "history", None),
                    mock.patch.object(android, "grab", return_value=SimpleNamespace()),
                    mock.patch.object(table_vision, "our_turn", return_value=True),
                    mock.patch.object(table_vision, "panel_open", return_value=False),
                    mock.patch.object(
                        card_vision,
                        "read_cards",
                        return_value=(["As", "Ad"], board, []),
                    ),
                    mock.patch.object(
                        table_vision, "position", return_value=("BTN", 5, 5)
                    ),
                    mock.patch.object(
                        observations, "read_frame_table", return_value=info
                    ),
                    mock.patch.object(
                        tracking,
                        "table_context",
                        return_value=(layout.SEATS_5, {}, ["TL"], None),
                    ),
                    mock.patch.object(tracking, "observe_opponents"),
                    mock.patch.object(tracking, "record_hand_start"),
                    mock.patch.object(storage, "keep_debug", return_value="unused"),
                    mock.patch.object(logger, "log"),
                    mock.patch.object(loop.time, "sleep"),
                    mock.patch.object(
                        strategy, "decide", return_value=("raise", "unsafe", 50)
                    ) as decide,
                    mock.patch.object(actions, "tap") as tap,
                    mock.patch.object(actions, "do_raise") as raise_action,
                ):
                    loop.turn_step(
                        self.session, SimpleNamespace(dry_run=False, bb=None), []
                    )
                decide.assert_not_called()
                raise_action.assert_not_called()
                self.assertEqual(tap.call_args.args[1], expected)
