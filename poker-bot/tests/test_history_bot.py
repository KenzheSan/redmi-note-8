"""Bot integration: passive observations, one OCR per frame and separate decisions/inputs."""

import os
import sys
import tempfile
import time
import unittest
from copy import deepcopy
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pokerbot.adapters import android
from pokerbot.adapters import journal as journal_adapter
from pokerbot.adapters import logging as logger
from pokerbot.adapters.vision import cards as card_vision
from pokerbot.adapters.vision import image as screen_image
from pokerbot.adapters.vision import layout
from pokerbot.adapters.vision import table as table_vision
from pokerbot.cli import history as history_cli
from pokerbot.engine import actions, loop, observations, tracking, turn_execution
from pokerbot.engine.state import HandState, SessionState
from pokerbot.poker import opponent_ranges, range_lines, strategy
from tests.raise_fixtures import raise_frame_patch
from tests.test_amount_accounting import opening, rounded
from tests.test_history import frame, seat
from tests.test_parsing import settled_hand, table_header
from tests.test_pots import snapshot


class TestHistoryBot(unittest.TestCase):
    def test_deferred_replacement_after_missing_label_clears_depth_caches(self):
        raw = deepcopy(opening()["seats"])
        info = dict(items=[], bb=2000, pot=3000)
        with (
            mock.patch.object(
                table_vision, "table_layout", return_value=layout.SEATS_5
            ),
            mock.patch.object(table_vision, "read_history_seats", return_value=raw),
            mock.patch.object(table_vision, "acting_seat", return_value=None),
            mock.patch.object(table_vision, "dealer_seat", return_value="BR"),
            mock.patch.object(
                table_vision, "read_seats", side_effect=lambda *a, **k: deepcopy(raw)
            ),
            mock.patch.object(table_vision, "in_hand_seats", return_value=["TR"]),
        ):
            for label in ("moon", None, "zeta"):
                raw["TR"]["label"] = label
                if label == "zeta":
                    raw["TR"].update(stack=None, bet=2500)
                    info["pot"] = 14000
                screen = SimpleNamespace()
                observations.observe_history(
                    self.session,
                    screen,
                    SimpleNamespace(bb=2000, dry_run=True),
                    ["Qd", "Td"],
                    [],
                    info=info,
                    force=True,
                )
                _, seats, _, effective = tracking.table_context(
                    self.session, screen, []
                )
                if label != "zeta":
                    self.assertEqual(effective, 100000)
                    self.assertIn("TR", self.session.hand.stacks)
                    self.assertIn("TR", self.session.hand.depth_reads)
            self.assertIn("player_changed", self.journal.hand.pot_ledger.permanent)
            self.assertEqual(self.session.opponent_seats, {})
            self.assertIsNone(observations.current_amounts(self.session, screen))
            self.assertIsNone(seats["TR"]["stack"])
            self.assertIsNone(effective)
            self.assertIsNone(self.session.hand.depth_low)
            self.assertNotIn("TR", self.session.hand.stacks)
            self.assertNotIn("TR", self.session.hand.depth_reads)

    def test_dry_run_shows_each_finished_hand_in_the_window(self):
        # Dry-run writes no hands.csv, so the window shows the hand when the journal closes it.
        raw = deepcopy(opening()["seats"])
        info = dict(items=[], bb=2000, pot=3000)
        for dry_run, shown in ((True, 1), (False, 0)):
            with self.subTest(dry_run=dry_run):
                self.session.hand.history_id = 1
                self.session.history = journal_adapter.Journal(
                    os.path.join(self.tmp.name, f"h-{dry_run}.jsonl"), session_id="s"
                )
                with (
                    mock.patch.object(
                        table_vision, "table_layout", return_value=layout.SEATS_5
                    ),
                    mock.patch.object(
                        table_vision, "read_history_seats", return_value=raw
                    ),
                    mock.patch.object(table_vision, "acting_seat", return_value=None),
                    mock.patch.object(table_vision, "dealer_seat", return_value="BR"),
                    mock.patch.object(observations.game_log, "dry_run_hand") as show,
                    # Play mode saves opponent profiles for the finished hand.
                    mock.patch("pokerbot.adapters.storage.save_players"),
                ):
                    for history_id in (1, 2):
                        self.session.hand.history_id = history_id
                        observations.observe_history(
                            self.session,
                            SimpleNamespace(),
                            SimpleNamespace(bb=2000, dry_run=dry_run),
                            ["Qd", "Td"],
                            [],
                            info=info,
                            force=True,
                        )
                self.assertEqual(show.call_count, shown)

    def test_deferred_money_never_publishes_previous_frame_amounts(self):
        self.journal.observe(1, ["Qd", "Td"], opening())
        self.assertTrue(self.journal.hand.pot_ledger.context(1000)["known"])
        raw = deepcopy(opening()["seats"])
        raw["TR"].update(bet=2500, stack=None)
        info = dict(items=[], bb=2000, pot=14000, call=2500)
        screen = SimpleNamespace(_history_time="later")
        with (
            mock.patch.object(
                table_vision, "table_layout", return_value=layout.SEATS_5
            ),
            mock.patch.object(table_vision, "read_history_seats", return_value=raw),
            mock.patch.object(table_vision, "acting_seat", return_value=None),
            mock.patch.object(table_vision, "dealer_seat", return_value="BR"),
            mock.patch.object(table_vision, "read_seats", return_value=deepcopy(raw)),
            mock.patch.object(table_vision, "in_hand_seats", return_value=["TR"]),
        ):
            observations.observe_history(
                self.session,
                screen,
                SimpleNamespace(bb=2000, dry_run=True),
                ["Qd", "Td"],
                [],
                info=info,
                force=True,
            )
            self.assertIsNone(observations.current_amounts(self.session, screen))
            self.assertFalse(self.journal.hand.pot_ledger.context(1500)["known"])
            _, seats, _, _ = tracking.table_context(self.session, screen, [])
            self.assertEqual(seats["TR"]["bet"], 2500)
            self.assertIsNone(seats["TR"]["stack"])
            view = observations.decision_table(self.session, screen, info)
            self.assertEqual(view["pot"], 14000)

    def test_conflicting_board_never_sends_game_input(self):
        hole = ["8h", "7h"]
        raw = {"ME": seat(287000, 0), "TR": seat(288000, 0)}
        for call in (0, 10000):
            with self.subTest(call=call):
                self.journal.observe(
                    1, hole, frame(raw, board=["3d", "2d", "4d", "9c"], pot=17500)
                )
                info = dict(
                    items=table_header(5000),
                    bb=5000,
                    pot=27450,
                    call=call,
                    buttons=[
                        ("Fold", 140, 2150),
                        ("Check" if call == 0 else "Call 10K", 500, 2140),
                        ("Raise", 835, 2150),
                    ],
                )
                with (
                    mock.patch.object(actions, "tap") as tap,
                    mock.patch.object(actions, "do_raise") as bet,
                ):
                    rows = self.run_pot_turn(
                        hole, ["3d", "2d", "4d", "8c", "8d"], raw, info, dry_run=False
                    )
                tap.assert_not_called()
                bet.assert_not_called()
                self.assertFalse(any(r["type"] == "decision" for r in rows))
                self.assertTrue(
                    any(
                        r["type"] == "decision_wait"
                        and r.get("reason") == "cards_mismatch"
                        for r in rows
                    )
                )

    def test_compatible_board_recovers_after_conflicting_read(self):
        hole = ["8h", "7h"]
        raw = {"ME": seat(287000, 0), "TR": seat(288000, 0)}
        self.journal.observe(
            1, hole, frame(raw, board=["3d", "2d", "4d", "9c"], pot=17500)
        )
        info = dict(
            items=table_header(5000),
            bb=5000,
            pot=17500,
            call=0,
            buttons=[("Fold", 140, 2150), ("Check", 500, 2140)],
        )
        with mock.patch.object(actions, "tap") as tap:
            self.run_pot_turn(hole, ["3d", "2d", "4d", "8c"], raw, info, dry_run=False)
            tap.assert_not_called()
            self.run_pot_turn(
                hole, ["3d", "2d", "4d", "9c", "8d"], raw, info, dry_run=False
            )
            tap.assert_called_once()

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.journal = journal_adapter.Journal(
            os.path.join(self.tmp.name, "history.jsonl"), session_id="s"
        )
        self.session = SessionState(
            hand=HandState(hole=("Qd", "Td"), history_id=1, observed=True, dealer="BR"),
            history=self.journal,
        )

    def test_frame_ocr_is_shared_but_next_frame_is_fresh(self):
        s = SimpleNamespace()
        with (
            mock.patch.object(screen_image, "png_from"),
            mock.patch.object(
                table_vision, "read_table", return_value={"items": []}
            ) as read,
        ):
            self.assertIs(
                observations.read_frame_table(s), observations.read_frame_table(s)
            )
            observations.read_frame_table(SimpleNamespace())
        self.assertEqual(read.call_count, 2)

    def test_passive_observation_uses_raw_stacks_after_hero_fold(self):
        raw = {"ME": seat(None, 0, False), "TR": seat(120000, 12000, True, "Бабайка")}
        with (
            mock.patch.object(
                table_vision, "table_layout", return_value=layout.SEATS_5
            ),
            mock.patch.object(
                table_vision, "read_history_seats", return_value=raw
            ) as read,
            mock.patch.object(table_vision, "acting_seat", return_value="TR"),
            mock.patch.object(table_vision, "dealer_seat", return_value="BR"),
            mock.patch.object(tracking, "table_context") as cached,
            mock.patch.object(actions, "tap") as tap,
        ):
            observations.observe_history(
                self.session,
                SimpleNamespace(),
                SimpleNamespace(bb=None),
                [],
                [],
                info={"items": [], "bb": 2000, "pot": 21000},
                force=True,
            )
        cached.assert_not_called()
        tap.assert_not_called()
        self.assertIs(read.call_args.args[-1], False)
        self.assertIs(read.call_args.kwargs["cache"], self.session.vision)
        snapshot = [
            e
            for e in journal_adapter.load(self.journal.path)
            if e["type"] == "snapshot"
        ][0]
        self.assertIsNone(snapshot["seats"]["ME"]["stack"])
        self.assertEqual(snapshot["actor"], "TR")
        self.assertEqual(snapshot["seat_order"], [n for n, _, _ in layout.SEATS_5])

    def test_cooldown_observes_even_on_our_turn_without_any_input(self):
        with (
            mock.patch.object(self.session, "action_ready_at", float("inf")),
            mock.patch.object(android, "grab", return_value=SimpleNamespace()),
            mock.patch.object(
                card_vision, "read_cards", return_value=([], ["3c", "3h", "Kd"], [])
            ),
            mock.patch.object(table_vision, "our_turn", return_value=True),
            mock.patch.object(
                observations,
                "read_frame_table",
                return_value={"items": table_header(), "buttons": []},
            ),
            mock.patch.object(actions, "handle_open_panel") as confirm,
            mock.patch.object(loop, "pre_step") as pre,
            mock.patch.object(actions, "tap") as tap,
            mock.patch.object(observations, "observe_history") as observe,
        ):
            self.assertFalse(
                loop.turn_step(
                    self.session, SimpleNamespace(dry_run=False, bb=None), []
                )
            )
        observe.assert_called_once()
        confirm.assert_not_called()
        # The pending start is still measured passively; pre_step never sends input.
        pre.assert_called_once()
        tap.assert_not_called()

    def test_sent_input_requires_successful_adb_return_code(self):
        self.journal.observe(1, ["Qd", "Td"], frame())
        with mock.patch.object(
            android.subprocess, "run", return_value=SimpleNamespace(returncode=0)
        ):
            actions.tap(self.session, "mid", action="call")
        with mock.patch.object(
            android.subprocess, "run", return_value=SimpleNamespace(returncode=1)
        ):
            actions.tap(self.session, "left", action="fold")
        rows = journal_adapter.load(self.journal.path)
        self.assertEqual(
            [e["action"] for e in rows if e["type"] == "input_sent"], ["call"]
        )
        self.assertTrue(any(e.get("reason") == "input_failed" for e in rows))
        self.assertFalse(any(e["type"] == "action" for e in rows))

    def test_raise_records_requested_and_actual_preset(self):
        self.journal.observe(1, ["Qd", "Td"], frame())
        with (
            raise_frame_patch(),
            mock.patch.object(android, "grab"),
            mock.patch.object(screen_image, "png_from"),
            mock.patch.object(table_vision, "panel_open", return_value=True),
            mock.patch.object(table_vision, "our_turn", return_value=True),
            mock.patch.object(
                card_vision, "read_cards", return_value=(["Qd", "Td"], [], [])
            ),
            mock.patch.object(
                table_vision,
                "read_panel",
                # Settled positions of a live panel (2026-11-14 log): x is checked now.
                return_value={
                    "pot": (11000, 715, 1370),
                    "allin": (99000, 711, 1190),
                    "cancel": (None, 712, 2121),
                },
            ),
            mock.patch.object(loop.time, "sleep"),
            mock.patch.object(
                android.subprocess, "run", return_value=SimpleNamespace(returncode=0)
            ),
        ):
            actions.do_raise(self.session, 12000, expected_cards=(("Qd", "Td"), ()))
        sent = [
            e
            for e in journal_adapter.load(self.journal.path)
            if e["type"] == "input_sent"
        ]
        self.assertEqual([e["action"] for e in sent], ["open_raise_panel", "raise"])
        self.assertEqual(
            (sent[-1]["requested_to"], sent[-1]["actual_to"]), (12000, 11000)
        )

    def test_dry_run_records_decision_without_sending_input(self):
        settled_hand(self.session, ("Qd", "Td"), dealer="BR", bb=2000)
        self.journal.dry_run = True
        s = SimpleNamespace()
        info = {
            "items": table_header(2000),
            "bb": 2000,
            "pot": 5000,
            "call": 2000,
            "buttons": [
                ("Fold", 140, 2150),
                ("Call 2K", 500, 2140),
                ("Raise", 835, 2150),
            ],
        }
        raw = {"ME": seat(99000, 1000), "TR": seat(182000, 2000)}
        with (
            mock.patch.object(android, "grab", return_value=s),
            mock.patch.object(table_vision, "our_turn", return_value=True),
            mock.patch.object(
                card_vision, "read_cards", return_value=(["Qd", "Td"], [], [])
            ),
            mock.patch.object(
                table_vision, "table_layout", return_value=layout.SEATS_5
            ),
            mock.patch.object(table_vision, "dealer_seat", return_value="BR"),
            mock.patch.object(table_vision, "position", return_value=("SB", 5, 5)),
            mock.patch.object(table_vision, "acting_seat", return_value="ME"),
            mock.patch.object(table_vision, "read_history_seats", return_value=raw),
            mock.patch.object(screen_image, "png_from"),
            mock.patch.object(table_vision, "read_table", return_value=info) as read,
            mock.patch.object(
                tracking,
                "table_context",
                return_value=(layout.SEATS_5, raw, ["TR"], 100000),
            ),
            mock.patch.object(strategy, "decide", return_value=("call", "QTs SB", 0)),
            mock.patch.object(logger, "log"),
            mock.patch.object(loop.time, "sleep") as sleep,
            mock.patch.object(android.subprocess, "run") as run,
        ):
            self.assertTrue(
                loop.turn_step(self.session, SimpleNamespace(dry_run=True, bb=None), [])
            )
        rows = journal_adapter.load(self.journal.path)
        self.assertEqual(read.call_count, 1)
        self.assertEqual(len([e for e in rows if e["type"] == "decision"]), 1)
        self.assertFalse(any(e["type"] == "input_sent" for e in rows))
        self.assertTrue(all(e["dry_run"] for e in rows))
        self.assertEqual(len([e for e in rows if e["type"] == "range_request"]), 1)
        run.assert_not_called()
        sleep.assert_not_called()
        self.assertGreater(self.session.action_ready_at, 0)

    def test_same_hole_new_dealer_gets_new_history_key(self):
        # A settled hand and two agreeing frames: the moved dealer chip is a new deal.
        self.session.hand.seen_at = (
            time.monotonic() - 2 * tracking.DEALER_INITIAL_SECONDS
        )
        tracking.track_hand(self.session, ["Qd", "Td"], [], "ME")
        self.assertEqual(self.session.hand.history_id, 1)
        tracking.track_hand(self.session, ["Qd", "Td"], [], "ME")
        self.assertEqual(self.session.hand.history_id, 2)

    def test_proven_k_amounts_reach_strategy_without_an_extra_capture(self):
        self.journal.observe(1, ["Qd", "Td"], opening())
        after = opening()
        after["seats"]["TR"].update(bet=12345, stack=87655)
        raw = rounded(after, "TR", "bet", 12000, 1000)["seats"]
        info = dict(
            items=table_header(2000),
            bb=2000,
            pot=13000,
            pot_step=1000,
            # RST prints the total to call: 1000 in front + 11345 owed reads 'Call 12K'.
            call=12000,
            call_step=1000,
            call_known=True,
            buttons=[("Fold", 140, 2150), ("Call 12K", 500, 2140)],
        )
        with mock.patch.object(
            strategy, "decide", return_value=("call", "test", 0)
        ) as decide:
            rows = self.run_pot_turn(["Qd", "Td"], [], raw, info)
        self.assertEqual(decide.call_args.args[2:4], (11345, 13345))
        self.assertEqual(
            [row for row in rows if row["type"] == "decision"][-1]["action"], "call"
        )

    def test_unproved_call_folds_but_rounded_pot_uses_its_lower_bound(self):
        raw = rounded(opening(), "TR", "bet", 2000, 1000)["seats"]
        for label, call, step, expected in (
            ("Call 1K", 1000, 1000, "fold"),
            ("Check", 0, 1, "raise"),
        ):
            self.session.action_ready_at = 0
            info = dict(
                items=table_header(2000),
                bb=2000,
                pot=3000,
                pot_step=1000,
                call=call,
                call_step=step,
                call_known=True,
                buttons=[("Fold", 140, 2150), (label, 500, 2140)],
            )
            with (
                self.subTest(label=label),
                mock.patch.object(strategy, "decide", wraps=strategy.decide) as decide,
                mock.patch.object(loop.storage, "keep_debug", return_value="offline"),
            ):
                rows = self.run_pot_turn(["Qd", "Td"], [], raw, info, eff=100_000)
                if label == "Check":
                    decide.assert_called_once()
                    self.assertEqual(decide.call_args.args[3], 2500)
                else:
                    decide.assert_not_called()
                self.assertEqual(
                    [row for row in rows if row["type"] == "decision"][-1]["action"],
                    expected,
                )

    def run_pot_turn(
        self,
        hole,
        board,
        raw,
        info,
        dry_run=True,
        our_turns=None,
        eff=100,
        fresh_info=None,
    ):
        """One decision frame; fresh_info is the OCR of a later frame (e.g. an expired turn)."""
        s = SimpleNamespace()
        settled_hand(self.session, hole, dealer="BR", bb=info["bb"])
        frames = [s] if fresh_info is None else [s, SimpleNamespace()]
        infos = [info] if fresh_info is None else [info, fresh_info]
        with (
            mock.patch.multiple(self.session.hand, hole=tuple(hole)),
            mock.patch.object(
                android,
                "grab",
                side_effect=lambda: frames.pop(0) if len(frames) > 1 else frames[0],
            ),
            mock.patch.object(
                table_vision, "our_turn", return_value=True, side_effect=our_turns
            ),
            mock.patch.object(actions, "handle_open_panel", return_value=False),
            mock.patch.object(
                card_vision, "read_cards", return_value=(hole, board, [])
            ),
            mock.patch.object(card_vision, "read_shown", return_value={}),
            mock.patch.object(
                table_vision, "table_layout", return_value=layout.SEATS_5
            ),
            mock.patch.object(table_vision, "dealer_seat", return_value="BR"),
            mock.patch.object(table_vision, "position", return_value=("BB", 4, 5)),
            mock.patch.object(table_vision, "acting_seat", return_value="ME"),
            mock.patch.object(table_vision, "read_history_seats", return_value=raw),
            mock.patch.object(screen_image, "png_from"),
            mock.patch.object(
                table_vision,
                "read_table",
                side_effect=lambda png: infos.pop(0) if len(infos) > 1 else infos[0],
            ) as read,
            mock.patch.object(
                tracking,
                "table_context",
                return_value=(layout.SEATS_5, raw, ["TL", "TR", "BR"], eff),
            ),
            mock.patch.object(logger, "log"),
            mock.patch.object(loop.time, "sleep"),
            mock.patch.object(android.subprocess, "run") as run,
        ):
            loop.turn_step(self.session, SimpleNamespace(dry_run=dry_run, bb=None), [])
        self.assertEqual(read.call_count, 1 if fresh_info is None else 2)
        run.assert_not_called()
        return journal_adapter.load(self.journal.path)

    def test_recorded_tt_free_turn_is_checked_automatically(self):
        hole, board = ["Ts", "Td"], ["Qc", "Kh", "6c", "2c"]
        raw = {
            "ME": seat(246000, 0),
            "TR": seat(400000, 0),
            "TL": seat(2000000, 0, cards=False, badge="fold"),
            "BR": seat(1300000, 0, cards=False, badge="fold"),
        }
        info = {
            "items": table_header(10000),
            "bb": 10000,
            "pot": 135000,
            "call": 0,
            "buttons": [("Fold", 140, 2150), ("Check", 500, 2140), ("Bet", 835, 2150)],
        }
        with mock.patch.object(actions, "tap") as tap:
            rows = self.run_pot_turn(hole, board, raw, info, dry_run=False, eff=None)
        tap.assert_called_once_with(self.session, "mid", action="check")
        decision = [r for r in rows if r["type"] == "decision"][-1]
        self.assertEqual((decision["action"], decision["call"]), ("check", 0))
        equity = [r for r in rows if r["type"] == "equity_context"][-1]
        self.assertTrue(equity["known"], equity["reasons"])
        self.assertEqual(equity["scope"], "showdown")
        self.assertFalse(equity["required"])
        self.assertIsNone(equity["call_ev"])
        request = next(r for r in rows if r["type"] == "range_request")
        self.assertEqual(request["baseline_source"], "equity_analysis")
        self.assertTrue(request["analysis_known"])
        self.assertIn("EV неизвестен", history_cli.render(rows))

    def test_exact_side_pot_context_reaches_decision_and_journal_without_extra_ocr(
        self,
    ):
        hole = ["Ah", "Kd"]
        stacks = {"ME": 100, "TL": 0, "TR": 400, "BR": 400}
        self.journal.observe(
            1, hole, snapshot(dict.fromkeys(stacks, 100), stacks, all_in={"TL"})
        )
        self.journal.observe(
            1,
            hole,
            snapshot(
                dict.fromkeys(stacks, 0), stacks, board=["Qh", "Jh", "2c"], pot=400
            ),
        )
        self.journal.observe(
            1,
            hole,
            snapshot(
                dict.fromkeys(stacks, 0),
                stacks,
                board=["Qh", "Jh", "2c", "7s"],
                pot=400,
            ),
        )
        raw = {
            "ME": seat(100, 0),
            "TL": seat(0, 0),
            "TR": seat(0, 400),
            "BR": seat(0, 400),
        }
        info = {
            "items": table_header(10),
            "bb": 10,
            "pot": 1200,
            "call": 100,
            "buttons": [("Fold", 140, 2150), ("Call 100", 500, 2140)],
        }
        rows = self.run_pot_turn(hole, ["Qh", "Jh", "2c", "7s"], raw, info)
        ctx = [e for e in rows if e["type"] == "pot_context"][-1]
        self.assertTrue(ctx["known"])
        self.assertEqual((ctx["eligible_pot_after_call"], ctx["call_cost"]), (700, 100))
        # Closing all-ins now use full-runout range equity instead of the old one-card outs rule.
        equity = [e for e in rows if e["type"] == "equity_context"][-1]
        self.assertTrue(equity["known"] and equity["required"])
        self.assertEqual(equity["eligible_pot_after_call"], 700)
        self.assertGreater(equity["call_ev"], 2 * equity["stderr_return"])
        self.assertEqual(
            [e for e in rows if e["type"] == "decision"][-1]["action"], "call"
        )
        self.assertFalse(any(e["type"] == "input_sent" for e in rows))

    def test_late_start_with_all_in_plays_a_set_by_hand_rules(self):
        raw = {
            "ME": seat(100, 100),
            "TL": seat(0, 100),
            "TR": seat(0, 500),
            "BR": seat(0, 500),
        }
        info = {
            "items": table_header(10),
            "bb": 10,
            "pot": 1200,
            "call": 400,
            "buttons": [
                ("Fold", 140, 2150),
                ("Call 400", 500, 2140),
                ("Raise", 835, 2150),
            ],
        }
        rows = self.run_pot_turn(["As", "Ad"], ["Ac", "7d", "2s"], raw, info)
        decision = [e for e in rows if e["type"] == "decision"][-1]
        self.assertNotEqual(decision["action"], "fold")
        self.assertNotIn("side_pot_unknown", decision["why"])

    def test_river_equity_reaches_journal_and_calls_against_explicit_range(self):
        hole = ["Ah", "Kd"]
        board = ["Qh", "Jh", "2c", "7s", "3d"]
        stacks = {"ME": 1000, "A": 900}
        self.journal.observe(1, hole, snapshot({"ME": 100, "A": 100}, stacks))
        for count in (3, 4, 5):
            self.journal.observe(
                1,
                hole,
                snapshot({"ME": 0, "A": 0}, stacks, board=board[:count], pot=200),
            )
        raw = {"ME": seat(1000, 0), "A": seat(900, 100)}
        info = {
            "items": table_header(10),
            "bb": 10,
            "pot": 300,
            "call": 100,
            "buttons": [("Fold", 140, 2150), ("Call 100", 500, 2140)],
        }
        model = {
            "ranges": {"A": [(("Th", "9s"), 1)]},
            "assumptions": {"A": {"model": "explicit-test"}},
        }
        with mock.patch("pokerbot.poker.opponent_ranges.build", return_value=model):
            rows = self.run_pot_turn(hole, board, raw, info)
        e = [e for e in rows if e["type"] == "equity_context"][-1]
        self.assertTrue(e["known"])
        self.assertTrue(e["required"])
        self.assertEqual(e["call_ev"], 300)
        self.assertEqual(e["per_pot"][0]["win"], 1)
        self.assertEqual(
            [e for e in rows if e["type"] == "decision"][-1]["action"], "call"
        )
        self.assertFalse(any(e["type"] == "input_sent" for e in rows))
        self.assertIn("explicit-test", history_cli.render(rows))

    def test_new_equity_analysis_never_sends_a_stale_turn(self):
        with (
            mock.patch.object(android, "grab", return_value=SimpleNamespace()),
            mock.patch.object(table_vision, "our_turn", return_value=False),
            mock.patch.object(
                observations,
                "read_frame_table",
                return_value={
                    "items": table_header(),
                    "buttons": [("Check", 132, 2132), ("Fold", 146, 2159)],
                },
            ),
            mock.patch.object(actions, "tap") as tap,
        ):
            self.assertFalse(
                turn_execution.decision_still_current(
                    SessionState(), [], ["As", "Ad"], ["Ac", "7d", "2s"]
                )
            )
        tap.assert_not_called()

    def test_changed_cards_after_analysis_are_rejected(self):
        with (
            mock.patch.object(android, "grab", return_value=SimpleNamespace()),
            mock.patch.object(table_vision, "our_turn", return_value=True),
            mock.patch.object(
                card_vision,
                "read_cards",
                return_value=(["Ks", "Kd"], ["Ac", "7d", "2s"], []),
            ),
        ):
            self.assertFalse(
                turn_execution.decision_still_current(
                    SessionState(), [], ["As", "Ad"], ["Ac", "7d", "2s"]
                )
            )

    def test_turn_step_discards_equity_decision_after_turn_expires(self):
        hole, board = ["As", "Ad"], ["Ac", "7d", "2s"]
        self.journal.observe(
            1, hole, snapshot({"ME": 100, "A": 100}, {"ME": 1000, "A": 100})
        )
        raw = {"ME": seat(1000, 0), "A": seat(0, 100)}
        info = {
            "items": table_header(10),
            "bb": 10,
            "pot": 300,
            "call": 100,
            "buttons": [("Fold", 140, 2150), ("Call 100", 500, 2140)],
        }
        rows = self.run_pot_turn(
            hole,
            board,
            raw,
            info,
            dry_run=False,
            # turn_step decides from the button bar; the ring is checked only after the analysis.
            our_turns=[False],
            fresh_info={
                "items": table_header(10),
                "buttons": [("Check", 132, 2132), ("Fold", 146, 2159)],
            },
        )
        self.assertTrue(any(e["type"] == "equity_context" and e["known"] for e in rows))
        self.assertTrue(
            any(e.get("reason") == "decision_stale_after_equity" for e in rows)
        )
        self.assertFalse(any(e["type"] in ("decision", "input_sent") for e in rows))

    def test_preflop_input_has_no_diagnostic_calculation_or_extra_capture(self):
        hole = ["Qd", "Td"]
        raw = {"ME": seat(99000, 1000), "TR": seat(98000, 2000)}
        self.journal.observe(1, hole, frame(raw, pot=3000, at_start=True))
        info = {
            "items": table_header(2000),
            "bb": 2000,
            "pot": 3000,
            "call": 1000,
            "buttons": [("Fold", 140, 2150), ("Call 1000", 500, 2140)],
        }

        def sent(*args, **kwargs):
            self.assertFalse(
                any(
                    e["type"] == "range_request"
                    for e in journal_adapter.load(self.journal.path)
                )
            )
            self.journal.event("input_sent", "now", action="call")

        with (
            mock.patch.object(
                turn_execution,
                "decision_still_current",
                side_effect=AssertionError("extra preflop capture"),
            ),
            mock.patch.object(
                opponent_ranges,
                "build",
                side_effect=AssertionError("diagnostic baseline before input"),
            ),
            mock.patch.object(
                range_lines,
                "build",
                side_effect=AssertionError("diagnostic candidate before input"),
            ),
            mock.patch.object(strategy, "decide", return_value=("call", "test", 0)),
            mock.patch.object(actions, "tap", side_effect=sent) as tap,
        ):
            rows = self.run_pot_turn(
                hole, [], raw, info, dry_run=False, our_turns=[True]
            )
        tap.assert_called_once()
        request = next(e for e in rows if e["type"] == "range_request")
        decision = next(e for e in rows if e["type"] == "decision")
        sent_event = next(e for e in rows if e["type"] == "input_sent")
        self.assertLess(request["through_seq"], decision["seq"])
        self.assertGreater(request["seq"], sent_event["seq"])
        self.assertFalse(
            any(e.get("reason") == "decision_stale_after_ranges" for e in rows)
        )


if __name__ == "__main__":
    unittest.main()
