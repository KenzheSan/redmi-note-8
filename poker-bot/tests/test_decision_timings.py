"""Optional timings preserve game calls, their values and delivery failures."""

import io
import subprocess
import unittest
from contextlib import redirect_stderr, redirect_stdout
from types import SimpleNamespace
from unittest import mock

from pokerbot import settings
from pokerbot.adapters import logging as logger
from pokerbot.engine import actions, loop, observations, timings
from pokerbot.engine.state import SessionState
from tests import test_cbet_runtime as runtime
from tests import test_raise_button_guard as raise_runtime
from tests.test_cold_four_bet import cold_history


class TestTimingRecorder(unittest.TestCase):
    def setUp(self):
        self.now = 10.0
        self.trace = timings.StepTimings(clock=lambda: self.now)

    def test_disabled_measurement_has_no_clock_or_result_changes(self):
        value = object()
        with mock.patch.object(
            timings, "monotonic", side_effect=AssertionError("clock")
        ):
            self.assertIs(timings.measure(None, "ocr", lambda: value), value)

    def test_repeated_calls_accumulate_and_preserve_return_value(self):
        def work(value):
            self.now += 0.125
            return value

        self.assertEqual(timings.measure(self.trace, "ocr", work, 42), 42)
        self.assertEqual(timings.measure(self.trace, "ocr", work, 43), 43)
        result = self.trace.summary("acted")
        self.assertEqual(result["stages_ms"], {"ocr": 250.0})
        self.assertEqual(result["calls"], {"ocr": 2})
        self.assertEqual(result["total_ms"], 250.0)

    def test_input_failure_is_measured_and_same_exception_is_raised(self):
        error = subprocess.TimeoutExpired("adb", 5)

        def fail():
            self.now += 5
            raise error

        with self.assertRaises(subprocess.TimeoutExpired) as caught:
            timings.measure(self.trace, "input", fail)
        self.assertIs(caught.exception, error)
        result = self.trace.summary("error:InputUncertain")
        self.assertEqual(result["stages_ms"]["input"], 5000.0)
        self.assertEqual(result["first_input_started_ms"], 0.0)
        self.assertEqual(result["last_input_finished_ms"], 5000.0)

    def test_separate_steps_do_not_share_measurements(self):
        timings.measure(self.trace, "strategy", lambda: None)
        self.assertEqual(timings.StepTimings().summary("waiting")["calls"], {})

    def test_logging_failure_cannot_turn_delivered_input_into_retry(self):
        session = SessionState()
        with (
            mock.patch.object(logger, "log", side_effect=OSError("full disk")),
            redirect_stdout(io.StringIO()),
            redirect_stderr(io.StringIO()),
        ):
            timings.report(session, self.trace, "acted")

    def test_diagnostic_failure_does_not_escape(self):
        with mock.patch.object(logger, "safe_log", side_effect=OSError("closed sink")):
            timings.report(SessionState(), self.trace, "acted")

    def test_broken_clock_after_send_preserves_value_and_exception(self):
        for fail in (False, True):
            with self.subTest(fail=fail):
                clock = mock.Mock(side_effect=[10, 10, OSError("clock")])
                trace = timings.StepTimings(clock=clock)
                error = subprocess.TimeoutExpired("adb", 5)
                work = (
                    mock.Mock(side_effect=error) if fail else mock.Mock(return_value=42)
                )
                if fail:
                    with self.assertRaises(subprocess.TimeoutExpired) as caught:
                        timings.measure(trace, "input", work)
                    self.assertIs(caught.exception, error)
                else:
                    self.assertEqual(timings.measure(trace, "input", work), 42)
                work.assert_called_once_with()
                self.assertTrue(
                    trace.summary("error" if fail else "acted")["incomplete"]
                )

    def test_broken_clock_before_call_still_calls_once(self):
        clock = mock.Mock(side_effect=[10, OSError("clock")])
        trace = timings.StepTimings(clock=clock)
        work = mock.Mock(return_value=42)
        self.assertEqual(timings.measure(trace, "input", work), 42)
        work.assert_called_once_with()


class TestTimingSettings(unittest.TestCase):
    def test_default_is_off(self):
        with mock.patch("sys.argv", ["bot.py"]):
            self.assertIs(settings.parse_args().timings, False)
        self.assertIs(settings.Settings().timings, False)

    def test_explicit_disable_preserves_existing_options(self):
        with mock.patch("sys.argv", ["bot.py", "--no-timings", "--dry-run"]):
            args = settings.parse_args()
        self.assertFalse(args.timings)
        self.assertTrue(args.dry_run)

    def test_explicit_flag_combines_with_existing_settings(self):
        with mock.patch(
            "sys.argv", ["bot.py", "--timings", "--dry-run", "--no-auto-notes"]
        ):
            args = settings.parse_args()
        self.assertTrue(args.timings)
        self.assertTrue(args.dry_run)
        self.assertFalse(args.auto_notes)


class TestTimingIO(unittest.TestCase):
    def test_balance_crop_is_measured_once_and_reused(self):
        trace = timings.StepTimings()
        frame = SimpleNamespace(_bot_timings=trace)
        info = {"ME": dict(stack=100000, stack_step=1, stack_exact=True)}
        with (
            mock.patch.object(
                observations.image, "png_from", return_value="frame.png"
            ) as png,
            mock.patch.object(
                observations.table, "read_balance_stack", return_value=(100000, 1)
            ) as ocr,
        ):
            self.assertTrue(observations.balance_info(frame, info)["_balance_verified"])
            self.assertTrue(observations.balance_info(frame, info)["_balance_verified"])
        png.assert_called_once_with(frame)
        ocr.assert_called_once_with("frame.png", frame)
        self.assertEqual(trace.counts, {"png": 1, "balance_ocr": 1})

    def test_clock_failure_after_successful_input_keeps_delivery_event(self):
        trace = timings.StepTimings(
            clock=mock.Mock(side_effect=[10, 10, OSError("clock")])
        )
        history = SimpleNamespace(event=mock.Mock())
        session = SessionState(timings=trace, history=history)
        result = SimpleNamespace(returncode=0)
        with mock.patch.object(actions.android, "tap", return_value=result) as tap:
            self.assertIs(actions.tap(session, "mid", action="check"), result)
        tap.assert_called_once()
        self.assertEqual(history.event.call_args.args[0], "input_sent")
        self.assertTrue(trace.failed)

    def test_frame_ocr_still_runs_once_and_cached_read_is_free(self):
        trace = timings.StepTimings()
        session = SessionState(timings=trace)
        frame = SimpleNamespace()
        info = dict(items=[])
        with (
            mock.patch.object(timings.android, "grab", return_value=frame) as grab,
            mock.patch.object(
                observations.image, "png_from", return_value="frame.png"
            ) as png,
            mock.patch.object(
                observations.table, "read_table", return_value=info
            ) as ocr,
            mock.patch.object(
                observations.table, "repair_hero_stack", return_value=None
            ),
        ):
            self.assertIs(timings.capture(session), frame)
            self.assertIs(observations.read_frame_table(frame), info)
            self.assertIs(observations.read_frame_table(frame), info)
        grab.assert_called_once_with()
        png.assert_called_once_with(frame)
        ocr.assert_called_once_with("frame.png")
        self.assertEqual(trace.summary("acted")["calls"]["ocr"], 1)

    def test_uncertain_input_stops_without_retry_with_timings_on(self):
        session = SessionState(timings=timings.StepTimings())
        with mock.patch.object(
            actions.android, "tap", side_effect=subprocess.TimeoutExpired("adb", 5)
        ) as tap:
            with self.assertRaises(actions.InputUncertain):
                actions.tap(session, "mid", action="check")
        tap.assert_called_once()
        self.assertEqual(session.timings.summary("error")["calls"]["input"], 1)


class TestTimingRuntime(unittest.TestCase):
    def test_summary_error_never_replaces_input_uncertain(self):
        session = SessionState()
        with (
            mock.patch.object(
                loop, "_turn_step", side_effect=actions.InputUncertain("stop")
            ),
            mock.patch.object(
                timings.StepTimings, "summary", side_effect=OSError("clock")
            ),
        ):
            with self.assertRaisesRegex(actions.InputUncertain, "stop"):
                loop.turn_step(session, settings.Settings(timings=True), [])
        self.assertIsNone(session.timings)

    def test_failed_recorder_start_falls_back_to_same_step_once(self):
        with (
            mock.patch.object(timings, "monotonic", side_effect=OSError("clock")),
            mock.patch.object(loop, "_turn_step", return_value=True) as step,
        ):
            self.assertTrue(
                loop.turn_step(SessionState(), settings.Settings(timings=True), [])
            )
        step.assert_called_once()

    def test_whole_step_keeps_input_uncertain_and_restores_recorder(self):
        session = SessionState()
        args = settings.Settings(timings=True)

        def step(session, args, templates):
            return actions.tap(session, "mid", action="check")

        with (
            mock.patch.object(loop, "_turn_step", side_effect=step),
            mock.patch.object(
                actions.android, "tap", side_effect=subprocess.TimeoutExpired("adb", 5)
            ) as tap,
            mock.patch.object(timings, "report", wraps=timings.report) as report,
            mock.patch.object(logger, "safe_log"),
        ):
            with self.assertRaises(actions.InputUncertain):
                loop.turn_step(session, args, [])
        tap.assert_called_once()
        self.assertIsNone(session.timings)
        self.assertEqual(report.call_args.args[2], "error:InputUncertain")
        self.assertEqual(report.call_args.args[1].counts["input"], 1)

    def test_real_k6_raise_keeps_same_target_inputs_and_capture_count(self):
        # K6 on 6-A-6-T is the real panel-guard regression from 9--10 November.
        scene = raise_runtime.TestRaiseButtonGuard()
        scene.setUp()
        self.addCleanup(scene.doCleanups)
        scene.session.timings = timings.StepTimings()
        result = scene.raise_now()
        self.assertTrue(result.startswith("raised via"))
        self.assertEqual(scene.grab.call_count, 2)
        self.assertEqual(scene.tap.call_count, 2)
        self.assertEqual(scene.swipe.call_count, 0)
        counts = scene.session.timings.summary("acted")["calls"]
        self.assertEqual(counts["capture"], 2)
        self.assertEqual(counts["input"], 2)
        self.assertEqual(counts["panel_wait"], 1)

    def test_real_ak_flop_has_identical_decision_with_flag_on_and_off(self):
        def run(enabled):
            with (
                mock.patch.object(timings, "report", wraps=timings.report) as report,
                mock.patch.object(loop.events, "timestamp", return_value="fixed"),
            ):
                result = runtime.TestCbetRuntime().run_turn(
                    ["Ad", "Kh"],
                    board_cards=["7c", "Qc", "8d"],
                    effective_stack=432500,
                    pot=489500,
                    bb=5000,
                    timings_enabled=enabled,
                )
            return result, report

        (before, _, _, _), disabled = run(False)
        (after, _, _, session), enabled = run(True)
        self.assertEqual(before, after)
        disabled.assert_not_called()
        enabled.assert_called_once()
        trace = enabled.call_args.args[1]
        self.assertEqual(trace.summary("acted")["calls"]["strategy"], 1)
        self.assertIsNone(session.timings)

    def test_real_cold_four_bet_flop_keeps_allin_and_journal_unchanged(self):
        def run(enabled):
            with mock.patch.object(loop.events, "timestamp", return_value="fixed"):
                return runtime.TestCbetRuntime().run_turn(
                    ["Ad", "Kh"],
                    board_cards=["7c", "Qc", "8d"],
                    effective_stack=432500,
                    pot=489500,
                    bb=5000,
                    opponents=["TR"],
                    button="TR",
                    varied_lines=True,
                    hand_events=cold_history(True),
                    timings_enabled=enabled,
                )

        before, _, _, _ = run(False)
        after, bet, tap, _ = run(True)
        self.assertEqual(before, after)
        self.assertEqual(bet.call_args.args[1], 432500)
        self.assertTrue(bet.call_args.kwargs["allin"])
        tap.assert_not_called()
