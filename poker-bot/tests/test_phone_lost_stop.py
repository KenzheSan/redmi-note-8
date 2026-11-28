"""A phone that stops answering stops the bot after five minutes (user request 28.11).

28.11 15:24 the phone disconnected and the bot logged `screencap failed` every ~6 s for 4.5 hours
until it was stopped by hand. Every process is mocked. The five minutes count from the last good
capture (`session.captured_at`, set by `timings.capture`), not from the first error: an OCR failure
after a good frame is no lost phone (review 2026-11-28)."""

import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from pokerbot import main, settings
from pokerbot.adapters import logging as logger
from pokerbot.adapters import storage
from pokerbot.engine import actions, timings
from tests import test_io_safety as scenes

LOST = IOError("screencap failed 5 times (phone disconnected?)")
OCR = IOError("OCR server exited")
HOUR = 3600.0


class Clock:
    """main's monotonic clock; each turn step takes one capture retry (~6 s)."""

    def __init__(self, session):
        self.session = session
        self.now = 1000.0

    def __call__(self):
        return self.now

    def step(self, result, captured=False):
        def turn(*args, **kwargs):
            self.now += 6.0
            if self.now > 1000.0 + HOUR:
                raise KeyboardInterrupt  # a bot still running after an hour: fail, not hang
            if captured:
                self.session.captured_at = self.now
            if isinstance(result, BaseException):
                raise result
            return result

        return turn


class TestPhoneLostStop(unittest.TestCase):
    def setUp(self):
        self.h = scenes.TestIOSafety()
        self.addCleanup(self.h.doCleanups)
        self.h.setUp()
        self.clock = Clock(self.h.session)
        # Only main's clock: other modules keep the real time module (review 2026-11-28).
        patch = mock.patch.object(
            main, "time", SimpleNamespace(monotonic=self.clock, sleep=lambda _: None)
        )
        patch.start()
        self.addCleanup(patch.stop)

    def logged(self):
        return [call.args[0] for call in self.h.log.call_args_list]

    def play(self, *steps):
        calls = iter(steps)
        self.h.turn.side_effect = lambda *a, **k: next(calls)(*a, **k)
        return main.main()

    def test_five_minutes_without_a_capture_stops_with_code_1(self):
        self.h.turn.side_effect = self.clock.step(LOST)
        self.assertEqual(main.main(), 1)
        self.assertTrue(
            any("phone not answering" in line for line in self.logged()),
            self.logged(),
        )
        # Stopped at the limit, not hours later: about 300 / 6 capture failures.
        steps = self.h.turn.call_count
        self.assertGreaterEqual(steps * 6.0, settings.PHONE_LOST_STOP)
        self.assertLess(steps * 6.0, settings.PHONE_LOST_STOP + 12)
        # The ordinary shutdown still runs: journal closed, phone settings restored.
        self.h.journal.close.assert_called_once()
        self.h.assert_originals_restored()

    def test_an_unreachable_phone_keeps_its_settings_for_the_next_run(self):
        def run(cmd, **kwargs):
            result = self.h.fake_run(cmd, **kwargs)
            if cmd[3:4] == ["put"] and self.h.turn.call_count:
                result.returncode = (
                    1  # the phone is gone when the settings are restored
                )
            return result

        self.h.run.side_effect = run
        self.h.turn.side_effect = self.clock.step(LOST)
        self.assertEqual(main.main(), 1)
        self.assertTrue(Path(storage.PHONE_SETTINGS_PATH).exists())
        self.assertIn(
            "phone settings NOT restored; will restore on next start",
            [call.args[0] for call in self.h.log.call_args_list]
            + [str(c) for c in self.h.log.mock_calls],
        )

    def test_a_good_capture_resets_the_count(self):
        failing = [self.clock.step(LOST)] * 40  # 240 s
        self.assertEqual(
            self.play(
                *failing,
                self.clock.step(True, captured=True),
                *failing,
                self.clock.step(KeyboardInterrupt()),
            ),
            0,
        )
        self.assertFalse(any("phone not answering" in line for line in self.logged()))

    def test_errors_after_a_good_capture_are_no_lost_phone(self):
        # The frame was captured, then OCR failed on it: the phone answers.
        self.h.turn.side_effect = self.clock.step(OCR, captured=True)
        self.assertEqual(main.main(), 0)  # still running after an hour
        self.assertFalse(any("phone not answering" in line for line in self.logged()))

    def said(self):
        return [line for call in self.say.call_args_list for line in call.args[0]]

    def watch_window(self):
        self.say = mock.patch.object(logger, "say", return_value=True).start()
        self.addCleanup(mock.patch.stopall)

    def test_window_warns_once_then_says_stop(self):
        self.watch_window()
        self.h.turn.side_effect = self.clock.step(LOST)
        self.assertEqual(main.main(), 1)
        warnings = [line for line in self.said() if "Телефон не отвечает" in line]
        self.assertEqual(len(warnings), 1, self.said())
        self.assertRegex(
            warnings[0],
            r"^\d\d:\d\d ⚠ Телефон не отвечает 30 с — жду, стоп через 5 минут$",
        )
        self.assertRegex(self.said()[-1], r"■ Бот остановлен с ошибкой")

    def test_window_warns_again_after_the_phone_came_back(self):
        self.watch_window()
        failing = [self.clock.step(LOST)] * 10  # 60 s
        self.play(
            *failing,
            self.clock.step(True, captured=True),
            *failing,
            self.clock.step(KeyboardInterrupt()),
        )
        warnings = [line for line in self.said() if "Телефон не отвечает" in line]
        self.assertEqual(len(warnings), 2, self.said())
        self.assertRegex(self.said()[-1], r"■ Бот остановлен · раздач 0$")

    def test_uncertain_input_is_shown_in_russian(self):
        self.watch_window()
        self.h.turn.side_effect = actions.InputUncertain("raise tap delivery unknown")
        self.assertEqual(main.main(), 1)
        self.assertTrue(
            any("Не уверен, что нажатие дошло" in line for line in self.said()),
            self.said(),
        )

    def test_capture_marks_the_session(self):
        session = SimpleNamespace(timings=None, captured_at=None)
        with (
            mock.patch.object(timings.android, "grab", return_value=SimpleNamespace()),
            mock.patch.object(timings, "monotonic", return_value=42.0),
        ):
            timings.capture(session)
        self.assertEqual(session.captured_at, 42.0)


if __name__ == "__main__":
    unittest.main()
