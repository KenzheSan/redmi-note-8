"""2026-11-05: repeated full-frame OCR dropped the leading 7 from the hero's 77.9K."""

import gzip
import json
import unittest
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from pokerbot.adapters import android
from pokerbot.adapters.vision import image, layout, table
from pokerbot.engine import actions, loop, observations, tracking
from pokerbot.engine.state import SessionState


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
        self.session.start_chips = 77900
        self.session.start_chips_bounds = (77850, 77999)
        self.session.start_chips_bb = 1000
        for _ in range(2):
            frame = SimpleNamespace()
            verified = self.verify(frame, me)
            self.assertFalse(
                tracking.check_stop_loss(
                    self.session, verified, bb=1000, pos="CO", observation=frame
                )
            )
        self.assertTrue(self.session.stop_loss_pending)
        self.assertIsNone(self.session.chips_candidate)

    def test_repeated_wrong_initial_balance_is_not_committed(self):
        for _ in range(2):
            frame = SimpleNamespace()
            verified = self.verify(frame, self.info(17900))
            tracking.record_hand_start(
                self.session, verified, 1000, "CO", persist=False, observation=frame
            )
            self.assertFalse(
                tracking.check_stop_loss(
                    self.session, verified, bb=1000, pos="CO", observation=frame
                )
            )
        self.assertIsNone(self.session.start_chips)
        self.assertIsNone(self.session.hand.start)
        self.assertTrue(self.session.hand.start_pending)

    def test_matching_real_loss_still_needs_two_different_frames(self):
        self.session.start_chips_bounds = (200000, 200000)
        self.session.start_chips_bb = 1000
        first = SimpleNamespace()
        verified = self.verify(first, self.info(77900))
        self.assertFalse(
            tracking.check_stop_loss(
                self.session, verified, bb=1000, pos="CO", observation=first
            )
        )
        self.assertFalse(
            tracking.check_stop_loss(
                self.session, verified, bb=1000, pos="CO", observation=first
            )
        )
        second = SimpleNamespace()
        verified = self.verify(second, self.info(77900))
        with self.assertRaises(tracking.StopLoss):
            tracking.check_stop_loss(
                self.session, verified, bb=1000, pos="CO", observation=second
            )

    def test_failed_crop_with_known_baseline_blocks_continuation(self):
        self.session.start_chips_bounds = (100000, 100000)
        self.session.start_chips_bb = 1000
        frame = SimpleNamespace()
        verified = self.verify(frame, self.info(77900), crop=[])
        self.assertFalse(
            tracking.check_stop_loss(
                self.session, verified, bb=1000, pos="CO", observation=frame
            )
        )
        self.assertTrue(self.session.stop_loss_pending)

    def test_one_crop_per_actual_frame_and_strategy_info_is_unchanged(self):
        frame = SimpleNamespace()
        original = self.info(77900)
        before = deepcopy(original)
        with (
            mock.patch.object(table, "table_layout", return_value=layout.SEATS_9),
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
        tracking.check_stop_loss(
            self.session, bad, bb=1000, pos="CO", observation=bad_frame
        )
        for index in range(2):
            frame = SimpleNamespace()
            verified = self.verify(frame, self.info(77900))
            tracking.record_hand_start(
                self.session, verified, 1000, "CO", persist=False, observation=frame
            )
            allowed = tracking.check_stop_loss(
                self.session, verified, bb=1000, pos="CO", observation=frame
            )
            self.assertEqual(allowed, index == 1)
        self.assertFalse(self.session.stop_loss_pending)
        self.assertEqual(self.session.start_chips, 77900)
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

    def test_turn_pre_step_and_stop_loss_share_one_crop_and_block_input(self):
        # pre_step, hand-start retry and stop-loss all inspect the same actual turn frame.
        for already_pending in (False, True):
            with self.subTest(already_pending=already_pending):
                session = SessionState()
                session.hand.hole = ("8d", "6c")
                session.hand.start_pending = True
                session.stop_loss_pending = already_pending
                session.start_chips_bounds = (77850, 77999)
                session.start_chips_bb = 1000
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
                    mock.patch.object(loop.strategy, "decide") as decide,
                    mock.patch.object(loop.logger, "safe_log"),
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
                self.assertTrue(session.stop_loss_pending)
                self.assertEqual(original, before)


if __name__ == "__main__":
    unittest.main()
