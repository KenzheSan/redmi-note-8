"""A timed-out game tap is never retried; the bot waits for the turn to pass (13.11 21:16 fold)."""

import subprocess
import unittest
from unittest import mock

from pokerbot import main
from pokerbot.engine import actions, events, input_recovery, loop, turn_execution
from pokerbot.engine.state import SessionState
from tests import test_io_safety as scenes


def timed_out(action="fold"):
    return actions.InputTimedOut(f"{action} input timed out; delivery unknown", action)


class TestTimedOutTapIsUncertain(unittest.TestCase):
    def test_adb_timeout_raises_a_timed_out_uncertain_input(self):
        # 13.11 21:16:20: adb `input tap 179 2106` (Fold) did not return within 5 s.
        session = SessionState()
        with (
            mock.patch.object(
                actions.android,
                "tap",
                side_effect=subprocess.TimeoutExpired("adb", 5),
            ),
            mock.patch.object(events, "emit_history") as emit,
        ):
            with self.assertRaises(actions.InputTimedOut) as caught:
                actions.tap(session, "left", action="fold")
        self.assertIsInstance(caught.exception, actions.InputUncertain)
        self.assertEqual(caught.exception.action, "fold")
        self.assertEqual(emit.call_args.kwargs["reason"], "input_unconfirmed")


class TestRecovery(unittest.TestCase):
    def setUp(self):
        self.session = SessionState()
        for name, target in (
            ("emit", mock.patch.object(events, "emit_history")),
            ("log", mock.patch.object(loop.logger, "safe_log")),
            ("clock", mock.patch.object(loop.time, "monotonic", return_value=1000.0)),
        ):
            setattr(self, name, target.start())
            self.addCleanup(target.stop)

    def test_first_timeout_blocks_input_without_retry(self):
        input_recovery.recover_input_timeout(self.session, timed_out("fold"))
        self.assertEqual(self.session.input_block["action"], "fold")
        self.assertEqual(self.emit.call_args.kwargs["reason"], "input_timeout")
        self.assertFalse(self.session.hand.raise_panel_pending)

    def test_timed_out_panel_opening_marks_the_panel_as_ours(self):
        # 13.11 17:11:36: open_raise_panel timed out; a late panel must be cancelled as ours.
        input_recovery.recover_input_timeout(
            self.session, timed_out("open_raise_panel")
        )
        self.assertTrue(self.session.hand.raise_panel_pending)

    def test_second_timeout_within_ten_minutes_stops(self):
        input_recovery.recover_input_timeout(
            self.session, timed_out("open_raise_panel")
        )
        self.clock.return_value = 1000.0 + 9 * 60
        with self.assertRaises(actions.InputUncertain) as caught:
            input_recovery.recover_input_timeout(self.session, timed_out("fold"))
        self.assertNotIsInstance(caught.exception, actions.InputTimedOut)

    def test_timeouts_further_apart_keep_running(self):
        # 17:11 and 21:16 on 13.11 were four hours apart.
        input_recovery.recover_input_timeout(
            self.session, timed_out("open_raise_panel")
        )
        self.session.input_block = None
        self.clock.return_value = 1000.0 + 4 * 3600
        input_recovery.recover_input_timeout(self.session, timed_out("fold"))
        self.assertEqual(len(self.session.input_timeouts), 1)

    def test_note_input_timeout_ends_the_note_attempt_and_keeps_playing(self):
        # 18.11 14:45-15:05: four note taps timed out and each stopped the bot.
        self.session.player_notes["attempt"] = {
            "seat": "TL",
            "name": "alex",
            "started": 990.0,
            "stage": "uncertain",
        }
        with mock.patch.object(loop.player_notes.logger, "safe_log"):
            input_recovery.recover_input_timeout(self.session, timed_out("note_save"))
        notes = self.session.player_notes
        self.assertNotIn("attempt", notes)
        self.assertTrue(notes["disabled"])
        self.assertEqual(notes["window_suspect"], 1000.0)
        self.assertTrue(self.session.input_block["note"])
        statuses = [c.kwargs.get("status") for c in self.emit.call_args_list]
        self.assertIn("window_unverified", statuses)

    def test_note_timeout_counts_toward_the_stop_limit(self):
        input_recovery.recover_input_timeout(self.session, timed_out("note_close"))
        self.clock.return_value = 1000.0 + 60
        with self.assertRaises(actions.InputUncertain):
            input_recovery.recover_input_timeout(self.session, timed_out("fold"))

    def test_action_less_timeout_still_stops(self):
        with self.assertRaises(actions.InputTimedOut):
            input_recovery.recover_input_timeout(
                self.session, actions.InputTimedOut("input timed out")
            )


class TestBlockedTurn(unittest.TestCase):
    def setUp(self):
        self.session = SessionState()
        self.session.hand.history_id = 47
        self.session.input_block = {
            "since": 1000.0,
            "action": "fold",
            "hand": 47,
            "board": 0,
        }
        for name, target in (
            ("log", mock.patch.object(loop.logger, "safe_log")),
            ("emit", mock.patch.object(events, "emit_history")),
            ("clock", mock.patch.object(loop.time, "monotonic")),
            ("state", mock.patch.object(loop.table, "button_state")),
        ):
            setattr(self, name, target.start())
            self.addCleanup(target.stop)

    def blocked(self, board=()):
        return input_recovery.input_blocked(self.session, {}, list(board))

    def test_waits_while_a_late_delivery_may_still_land(self):
        self.clock.return_value = 1001.0
        self.state.return_value = "pre"
        self.assertTrue(self.blocked())
        self.assertTrue(input_recovery.input_settling(self.session))

    def test_still_active_turn_keeps_waiting(self):
        self.clock.return_value = 1010.0
        self.state.return_value = "active"
        self.assertTrue(self.blocked())

    def test_unread_buttons_are_no_proof_the_turn_passed(self):
        self.clock.return_value = 1010.0
        self.state.return_value = None
        self.assertTrue(self.blocked())
        self.assertIsNotNone(self.session.input_block)

    def test_pre_action_bar_clears_and_journals_the_block(self):
        self.clock.return_value = 1010.0
        self.state.return_value = "pre"
        self.assertFalse(self.blocked())
        self.assertIsNone(self.session.input_block)
        self.assertEqual(self.emit.call_args.kwargs["reason"], "input_timeout_cleared")

    def test_new_street_or_hand_clears_the_block(self):
        self.clock.return_value = 1010.0
        self.state.return_value = "active"
        self.assertFalse(self.blocked(["9c", "8h", "3c"]))
        self.session.input_block = {
            "since": 1000.0,
            "action": "fold",
            "hand": 47,
            "board": None,
        }
        self.session.hand.history_id = 48
        self.assertFalse(self.blocked())

    def test_note_block_settles_then_clears_without_a_passed_turn(self):
        self.session.input_block["note"] = True
        self.state.return_value = "active"
        self.clock.return_value = 1001.0
        self.assertTrue(self.blocked())
        self.clock.return_value = 1000.0 + input_recovery.INPUT_TIMEOUT_SETTLE
        self.assertFalse(self.blocked())
        self.assertIsNone(self.session.input_block)

    def test_same_turn_active_for_a_minute_stops(self):
        self.clock.return_value = 1061.0
        self.state.return_value = "active"
        with self.assertRaises(actions.InputUncertain):
            self.blocked()

    def test_new_hand_after_a_minute_away_does_not_stop(self):
        # The table can be away for over a minute; our new turn in a new hand is not the old one.
        self.clock.return_value = 1100.0
        self.state.return_value = "active"
        self.session.hand.history_id = 49
        self.assertFalse(self.blocked())


class TestTimedOutRaise(unittest.TestCase):
    def test_amount_input_counts_like_an_unconfirmed_raise(self):
        for action in ("raise", "allin"):
            self.assertTrue(
                turn_execution._timed_out_raise_result(action).startswith(
                    "raise input unconfirmed"
                )
            )

    def test_redirected_button_marks_its_street_action(self):
        self.assertEqual(
            turn_execution._timed_out_raise_result("call"), "raise unavailable -> call"
        )

    def test_panel_opening_sent_no_amount(self):
        result = turn_execution._timed_out_raise_result("open_raise_panel")
        self.assertFalse(result.startswith(("raised", "raise input unconfirmed")))

    def test_exception_survives_copy(self):
        import copy

        clone = copy.copy(timed_out("fold"))
        self.assertEqual(str(clone), "fold input timed out; delivery unknown")


class StopStep(Exception):
    pass


class TestNoInputWhileSettling(unittest.TestCase):
    def test_settling_skips_stray_window_close_and_panel_cancel(self):
        # Review 13.11: a timed-out cancel_raise must not be pressed again within 3 s.
        session = SessionState()
        session.history = mock.Mock()
        session.input_block = {
            "since": 1000.0,
            "action": "cancel_raise",
            "hand": 0,
            "board": None,
        }
        args = mock.Mock(dry_run=False, auto_notes=True)
        with (
            mock.patch.multiple(
                loop.timings,
                capture=mock.DEFAULT,
                call=mock.Mock(return_value=([], [], [])),
            ),
            mock.patch.object(
                loop.observations, "read_frame_table", return_value={"items": []}
            ),
            mock.patch.object(loop.table, "screen_kind", return_value="table"),
            mock.patch.object(loop.time, "monotonic", return_value=1001.0),
            mock.patch.object(loop.player_notes, "close_stray") as close,
            mock.patch.object(loop.actions, "handle_open_panel") as cancel,
            mock.patch.object(loop.tracking, "track_hand", side_effect=StopStep),
            mock.patch.object(loop.events, "timestamp", return_value="t"),
        ):
            with self.assertRaises(StopStep):
                loop._turn_step(session, args, [])
        close.assert_not_called()
        cancel.assert_not_called()


class TestMainKeepsRunning(unittest.TestCase):
    def setUp(self):
        self.h = scenes.TestIOSafety()
        self.h.setUp()
        self.addCleanup(self.h.doCleanups)

    def test_one_timed_out_tap_does_not_end_the_session(self):
        self.h.turn.side_effect = [timed_out("fold"), False, KeyboardInterrupt]
        with mock.patch.object(events, "emit_history"):
            self.assertEqual(main.main(), 0)
        self.assertEqual(self.h.turn.call_count, 3)
        self.assertEqual(self.h.session.input_block["action"], "fold")

    def test_note_timeout_does_not_end_the_session(self):
        self.h.turn.side_effect = [timed_out("note_save"), False, KeyboardInterrupt]
        with mock.patch.object(events, "emit_history"):
            self.assertEqual(main.main(), 0)
        self.assertEqual(self.h.turn.call_count, 3)
        self.assertTrue(self.h.session.player_notes["disabled"])


if __name__ == "__main__":
    unittest.main()
