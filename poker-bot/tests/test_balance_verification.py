"""2026-11-05: repeated full-frame OCR dropped the leading 7 from the hero's 77.9K."""

import gzip
import json
import unittest
from contextlib import contextmanager
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from pokerbot.adapters import android
from pokerbot.adapters.vision import image, layout, table
from pokerbot.engine import actions, loop, observations, tracking
from pokerbot.engine.state import HandState, SessionState
from pokerbot.poker import strategy
from pokerbot.settings import Settings


class TestBalanceVerification(unittest.TestCase):
    def setUp(self):
        with gzip.open(
            Path(__file__).parent / "fixtures" / "hero-stack-77900.json.gz", "rt"
        ) as source:
            self.fixture = json.load(source)
        self.session = SessionState()
        self.session.hand.start_pending = True

    def info(self, stack):
        return {
            "ME": {
                "stack": stack,
                "shown_stack": stack,
                "stack_step": table.amount_step(f"{stack / 1000:g}K"),
                "stack_exact": False,
                "bet": 0,
                "shown_bet": 0,
                "bet_step": 1,
                "bet_exact": True,
            }
        }

    def verify(self, frame, info, crop=None):
        with (
            mock.patch.object(table, "table_layout", return_value=layout.SEATS_5),
            mock.patch.object(image, "png_from", return_value="same-frame.png"),
            mock.patch.object(
                android,
                "ocr",
                return_value=self.fixture["crop_items"] if crop is None else crop,
            ),
        ):
            return observations.balance_info(frame, info)

    def test_recorded_full_frame_loss_disagrees_with_crop_and_never_stops(self):
        me = table.read_seats(
            self.fixture["full_items"], [layout.SEATS_5[3]], precision=True
        )
        self.assertEqual(me["ME"]["stack"], 7900)
        self.session.balance_bb = 1000
        for _ in range(2):
            frame = SimpleNamespace()
            verified = self.verify(frame, me)
            self.assertFalse(
                tracking.check_balance(
                    self.session, verified, bb=1000, pos="CO", observation=frame
                )
            )
        self.assertTrue(self.session.balance_pending)
        self.assertIsNone(self.session.chips_candidate)

    def test_repeated_wrong_initial_balance_is_not_committed(self):
        for _ in range(2):
            frame = SimpleNamespace()
            verified = self.verify(frame, self.info(17900))
            tracking.record_hand_start(
                self.session, verified, 1000, "CO", persist=False, observation=frame
            )
            self.assertFalse(
                tracking.check_balance(
                    self.session, verified, bb=1000, pos="CO", observation=frame
                )
            )
        self.assertIsNone(self.session.balance_bb)
        self.assertIsNone(self.session.hand.start)
        self.assertTrue(self.session.hand.start_pending)

    def test_matching_real_loss_allows_play_without_a_loss_threshold(self):
        self.session.balance_bb = 1000
        first = SimpleNamespace()
        verified = self.verify(first, self.info(77900))
        self.assertTrue(
            tracking.check_balance(
                self.session, verified, bb=1000, pos="CO", observation=first
            )
        )
        self.assertTrue(
            tracking.check_balance(
                self.session, verified, bb=1000, pos="CO", observation=first
            )
        )
        second = SimpleNamespace()
        verified = self.verify(second, self.info(77900))
        self.assertTrue(
            tracking.check_balance(
                self.session, verified, bb=1000, pos="CO", observation=second
            )
        )

    def test_failed_crop_with_known_baseline_blocks_continuation(self):
        self.session.balance_bb = 1000
        frame = SimpleNamespace()
        verified = self.verify(frame, self.info(77900), crop=[])
        self.assertFalse(
            tracking.check_balance(
                self.session, verified, bb=1000, pos="CO", observation=frame
            )
        )
        self.assertTrue(self.session.balance_pending)

    def test_one_crop_per_actual_frame_and_strategy_info_is_unchanged(self):
        frame = SimpleNamespace()
        original = self.info(77900)
        before = deepcopy(original)
        with (
            mock.patch.object(table, "table_layout", return_value=layout.SEATS_5),
            mock.patch.object(image, "png_from", return_value="same-frame.png"),
            mock.patch.object(
                android, "ocr", return_value=self.fixture["crop_items"]
            ) as ocr,
            mock.patch.object(android, "grab") as grab,
        ):
            first = observations.balance_info(frame, original)
            second = observations.balance_info(frame, original)
        self.assertTrue(first["_balance_verified"])
        self.assertTrue(second["_balance_verified"])
        ocr.assert_called_once_with(
            "same-frame.png", tuple(self.fixture["crop_region"])
        )
        grab.assert_not_called()
        self.assertEqual(original, before)
        self.assertIsNot(first, original)

    def test_agreeing_frames_clear_pending_and_establish_the_initial_balance(self):
        bad_frame = SimpleNamespace()
        bad = self.verify(bad_frame, self.info(17900))
        tracking.check_balance(
            self.session, bad, bb=1000, pos="CO", observation=bad_frame
        )
        for index in range(2):
            frame = SimpleNamespace()
            verified = self.verify(frame, self.info(77900))
            tracking.record_hand_start(
                self.session, verified, 1000, "CO", persist=False, observation=frame
            )
            allowed = tracking.check_balance(
                self.session, verified, bb=1000, pos="CO", observation=frame
            )
            self.assertEqual(allowed, index == 1)
        self.assertFalse(self.session.balance_pending)
        self.assertEqual(self.session.balance_bb, 1000)
        self.assertEqual(self.session.hand.start, 77900)

    def test_crop_io_failure_is_cached_as_unknown_on_this_frame(self):
        frame = SimpleNamespace()
        with (
            mock.patch.object(image, "png_from", return_value="same-frame.png"),
            mock.patch.object(
                table, "read_balance_stack", side_effect=IOError("OCR failed")
            ) as read,
        ):
            for _ in range(2):
                verified = observations.balance_info(frame, self.info(77900))
                self.assertFalse(verified["_balance_verified"])
        read.assert_called_once()

    def test_live_million_turn_uses_the_label_crop_without_the_timer(self):
        full = {"t": "1.18M", "x": 509, "y": 1652, "w": 98, "h": 30, "c": 1}
        good = dict(full, x=513, w=96, h=31)
        bad = dict(full, t=":18M", x=525, w=81, h=31)

        def crop_ocr(_, region):
            if region == (450, 1620, 200, 90):
                return [bad]
            self.assertEqual(region, (495, 1643, 130, 42))
            return [good]

        for index in range(2):
            frame = SimpleNamespace()
            with (
                mock.patch.object(table, "table_layout", return_value=layout.SEATS_5),
                mock.patch.object(image, "png_from", return_value="turn.png"),
                mock.patch.object(
                    table, "read_table", return_value={"items": [dict(full)]}
                ),
                mock.patch.object(android, "ocr", side_effect=crop_ocr) as ocr,
            ):
                info = observations.read_frame_table(frame, 5)
                seats = table.read_seats(
                    info["items"], [layout.SEATS_5[3]], precision=True
                )
                seats["ME"].update(bet=0, bet_step=1, bet_exact=True)
                verified = observations.balance_info(frame, seats)
                self.assertTrue(verified["_balance_verified"])
                allowed = tracking.check_balance(
                    self.session, verified, bb=5000, pos="MP", observation=frame
                )
                self.assertEqual(allowed, index == 1)
                ocr.assert_called_once_with("turn.png", (495, 1643, 130, 42))
        self.assertFalse(self.session.balance_pending)

    def test_turn_pre_step_and_balance_guard_share_one_crop_and_block_input(self):
        for already_pending in (False, True):
            with self.subTest(already_pending=already_pending):
                session = SessionState()
                session.hand.hole = ("8d", "6c")
                session.hand.start_pending = True
                session.balance_pending = already_pending
                session.balance_bb = 1000
                frame = SimpleNamespace()
                original = self.info(7900)
                before = deepcopy(original)
                with (
                    mock.patch.object(android, "grab", return_value=frame) as grab,
                    mock.patch.object(
                        android, "ocr", return_value=self.fixture["crop_items"]
                    ) as ocr,
                    mock.patch.object(image, "png_from", return_value="same-frame.png"),
                    mock.patch.multiple(
                        table,
                        table_layout=mock.Mock(return_value=layout.SEATS_5),
                        screen_kind=mock.Mock(return_value="table"),
                        button_state=mock.Mock(return_value="active"),
                        position=mock.Mock(return_value=("CO", 4, 5)),
                        read_table_bb=mock.Mock(return_value=1000),
                        dealer_seat=mock.Mock(return_value="BL"),
                    ),
                    mock.patch.object(
                        loop.cards, "read_cards", return_value=(["8d", "6c"], [], [])
                    ),
                    mock.patch.multiple(
                        observations,
                        read_frame_table=mock.Mock(
                            return_value={
                                "items": self.fixture["full_items"],
                                "bb": 1000,
                            }
                        ),
                        observe_history=mock.Mock(),
                        observe_shown=mock.Mock(),
                        decision_table=mock.Mock(side_effect=lambda _, __, info: info),
                    ),
                    mock.patch.multiple(
                        tracking,
                        track_hand=mock.Mock(return_value=False),
                        hand_position=mock.Mock(return_value=("CO", 4, 5)),
                        table_context=mock.Mock(
                            return_value=(layout.SEATS_5, original, ["TL", "TR"], None)
                        ),
                    ),
                    mock.patch.object(
                        actions, "handle_open_panel", return_value=False
                    ) as panel,
                    mock.patch.object(actions, "tap_at") as tap,
                    mock.patch.object(actions, "swipe_at") as swipe,
                    mock.patch.object(strategy, "decide") as decide,
                    mock.patch.object(loop.logger, "safe_log") as log,
                ):
                    self.assertFalse(
                        loop.turn_step(
                            session, SimpleNamespace(bb=1000, dry_run=False), []
                        )
                    )
                grab.assert_called_once()
                ocr.assert_called_once_with(
                    "same-frame.png", tuple(self.fixture["crop_region"])
                )
                if already_pending:
                    panel.assert_not_called()
                decide.assert_not_called()
                tap.assert_not_called()
                swipe.assert_not_called()
                self.assertTrue(session.balance_pending)
                log.assert_any_call("waiting: balance_confirmation; no game input")
                self.assertEqual(original, before)


class TestPostflopBalanceRecovery(unittest.TestCase):
    """Kc Jd at 13:28: a preflop OCR conflict must not freeze every later street."""

    def setUp(self):
        self.hole = ["Kc", "Jd"]
        self.flop = ["Ks", "6s", "Qd"]
        self.session = SessionState(
            balance_bb=5000,
            balance_pending=True,
            hand=HandState(
                hole=tuple(self.hole),
                history_id=14,
                observed=True,
                aggressor=True,
                dealer="BR",
                dealer_confirmed=True,
                position=("SB", 2, 5),
                street_actions={0: "raise"},
            ),
        )
        self.args = Settings(auto_notes=False, varied_lines=False)
        self.seats = {
            "ME": {
                "stack": None,
                "shown_stack": 974000,
                "stack_step": 1000,
                "stack_exact": False,
                "bet": 0,
                "shown_bet": 0,
                "bet_step": 1,
                "bet_exact": True,
            },
            "BL": {"stack": 39600, "bet": 10000, "label": "roman"},
        }
        self.info = {
            "items": [],
            "bb": 5000,
            "pot": 40000,
            "call": 0,
            "buttons": [("Fold", 140, 2150), ("Check", 500, 2150), ("Bet", 835, 2150)],
        }

    @contextmanager
    def io(self, frames, boards=None, crops=None):
        boards = boards or [self.flop] * len(frames)
        with (
            mock.patch.object(android, "grab", side_effect=frames) as grab,
            mock.patch.object(
                loop.cards,
                "read_cards",
                side_effect=[(self.hole, board, []) for board in boards],
            ),
            mock.patch.object(observations, "read_frame_table", return_value=self.info),
            mock.patch.object(observations, "observe_history"),
            mock.patch.object(observations, "observe_shown"),
            mock.patch.object(
                observations, "decision_table", side_effect=lambda _, __, info: info
            ),
            mock.patch.object(loop, "pre_step"),
            mock.patch.object(tracking, "track_hand", return_value=False),
            mock.patch.object(tracking, "hand_position", return_value=("SB", 2, 5)),
            mock.patch.object(
                tracking,
                "table_context",
                return_value=(layout.SEATS_5, self.seats, ["BL"], 64545),
            ),
            mock.patch.object(table, "screen_kind", return_value="table"),
            mock.patch.object(table, "button_state", return_value="active"),
            mock.patch.object(
                table,
                "read_balance_stack",
                return_value=(974000, 1000),
                side_effect=crops,
            ) as crop,
            mock.patch.object(image, "png_from", return_value="same-frame.png") as png,
            mock.patch.object(actions, "handle_open_panel", return_value=False),
            mock.patch.object(
                strategy, "decide", return_value=("check", "recovered", 0)
            ) as decide,
            mock.patch.object(actions, "tap") as tap,
            mock.patch.object(loop.logger, "safe_log") as log,
            mock.patch.object(loop.logger, "log"),
            mock.patch.object(loop.time, "sleep"),
        ):
            yield SimpleNamespace(
                grab=grab, crop=crop, png=png, decide=decide, tap=tap, log=log
            )

    def step(self):
        return loop.turn_step(self.session, self.args, [])

    def test_pending_flop_balance_recovers_and_reaches_a_game_decision(self):
        with self.io([SimpleNamespace(), SimpleNamespace()]) as calls:
            self.assertFalse(self.step())
            calls.decide.assert_not_called()
            calls.tap.assert_not_called()
            calls.log.assert_any_call("waiting: balance_confirmation; no game input")
            self.assertTrue(self.step())
            self.assertFalse(self.session.balance_pending)
            calls.decide.assert_called_once()
            calls.tap.assert_called_once_with(self.session, "mid", action="check")
            self.assertEqual(calls.grab.call_count, 2)
            self.assertEqual(calls.crop.call_count, 2)

    def test_reusing_one_frame_does_not_clear_pending_or_repeat_its_crop(self):
        frame = SimpleNamespace()
        with self.io([frame, frame, SimpleNamespace()]) as calls:
            self.assertFalse(self.step())
            self.assertFalse(self.step())
            self.assertTrue(self.session.balance_pending)
            self.assertEqual(calls.crop.call_count, 1)
            calls.decide.assert_not_called()
            self.assertTrue(self.step())
            self.assertEqual(calls.crop.call_count, 2)

    def test_different_streets_cannot_confirm_each_others_balance(self):
        turn = self.flop + ["7s"]
        with self.io(
            [SimpleNamespace() for _ in range(3)], boards=[self.flop, turn, turn]
        ) as calls:
            self.assertFalse(self.step())
            self.assertFalse(self.step())
            calls.decide.assert_not_called()
            self.assertTrue(self.step())
            calls.decide.assert_called_once()

    def test_failed_crop_still_blocks_until_two_later_good_frames(self):
        with self.io(
            [SimpleNamespace() for _ in range(3)],
            crops=[(973000, 1000), (974000, 1000), (974000, 1000)],
        ) as calls:
            self.assertFalse(self.step())
            self.assertFalse(self.step())
            calls.decide.assert_not_called()
            calls.tap.assert_not_called()
            self.assertTrue(self.step())
            self.assertFalse(self.session.balance_pending)

    def test_ordinary_postflop_without_pending_adds_no_balance_ocr(self):
        self.session.balance_pending = False
        with self.io([SimpleNamespace()]) as calls:
            self.assertTrue(self.step())
            calls.crop.assert_not_called()
            calls.png.assert_not_called()
            calls.decide.assert_called_once()

    def keep(self):
        return mock.patch.object(
            loop.storage, "keep_debug", return_value="debug/003344-balance-mismatch.png"
        )

    def test_unverified_frame_on_our_turn_is_kept_once_per_wait(self):
        with (
            self.io(
                [SimpleNamespace() for _ in range(2)],
                crops=[(71200, 100), (71200, 100)],
            ) as calls,
            self.keep() as keep,
        ):
            self.assertFalse(self.step())
            self.assertFalse(self.step())
        keep.assert_called_once_with("balance-mismatch")
        calls.log.assert_any_call(
            "balance unverified: stack=974000 step=1000; "
            "shot debug/003344-balance-mismatch.png"
        )
        calls.decide.assert_not_called()
        calls.tap.assert_not_called()

    def test_wait_on_an_agreeing_frame_keeps_no_shot(self):
        with self.io([SimpleNamespace()]) as calls, self.keep() as keep:
            self.assertFalse(self.step())
        calls.log.assert_any_call("waiting: balance_confirmation; no game input")
        keep.assert_not_called()

    def test_next_wait_keeps_its_own_shot(self):
        crops = [(71200, 100), (974000, 1000), (974000, 1000), (71200, 100)]
        with (
            self.io([SimpleNamespace() for _ in crops], crops=crops) as calls,
            self.keep() as keep,
        ):
            self.assertFalse(self.step())
            self.assertFalse(self.step())
            self.assertTrue(self.step())
            self.session.balance_pending = True
            self.assertFalse(self.step())
        self.assertEqual(keep.call_count, 2)
        calls.decide.assert_called_once()


if __name__ == "__main__":
    unittest.main()
