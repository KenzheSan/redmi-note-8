"""The bot's window and game.log show one Russian stream; bot.log stays English (user 28.11).

bot.log lines are parsed by the code, tests and audits, so they are not translated: they go to the
file only. The user sees the Russian story of each hand, start/stop and warnings, printed and saved
to game.log. A failing game.log never stops the game.
Real hand: A♦Q♥ CO 28.11 22:31, 70 000 -> 86 000 at BB 500 (+32 BB)."""

import contextlib
import gzip
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from pokerbot.adapters import logging, storage
from pokerbot.engine import game_log, tracking
from pokerbot.engine.state import HandState, SessionState
from pokerbot.poker import notices

FIXTURE = Path(__file__).parent / "fixtures" / "hand-story-20261128.json.gz"
ROW = {
    "time": "2026-11-28 22:32:52",
    "hole": "AdQh",
    "pos": "CO",
    "bb": 500,
    "stack_start": 70000,
    "stack_end": 86000,
    "delta": 16000,
    "delta_bb": 32.0,
}


def real_hand(number):
    with gzip.open(FIXTURE, "rt") as f:
        events = json.load(f)["events"]
    return [e for e in events if e["hand_id"] == f"5d84b1ad016a:{number}"]


def finished(number):
    return SimpleNamespace(hand_id=f"5d84b1ad016a:{number}", events=real_hand(number))


class GameLogCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.game_log = os.path.join(self.tmp, "game.log")
        self.bot_log = os.path.join(self.tmp, "bot.log")
        for target, name, path in (
            (storage, "HANDS", "hands.csv"),
            (logging, "GAME_LOG", "game.log"),
            (logging, "LOG", "bot.log"),
        ):
            patch = mock.patch.object(target, name, os.path.join(self.tmp, path))
            patch.start()
            self.addCleanup(patch.stop)
        self.out = io.StringIO()
        redirect = contextlib.redirect_stdout(self.out)
        redirect.__enter__()
        self.addCleanup(redirect.__exit__, None, None, None)

    def read(self, path):
        if not os.path.exists(path):
            return ""
        with open(path, encoding="utf-8") as f:
            return f.read()

    def written(self):
        return self.read(self.game_log)


class TestNotices(unittest.TestCase):
    def test_messages_for_the_user(self):
        cases = {
            "start PLAY varied-lines=on auto-notes=on": "▶ Бот запущен — играет",
            "start dry-run varied-lines=on auto-notes=on": (
                "▶ Бот запущен — пробный запуск, без нажатий"
            ),
            "phone not answering for 300s (screencap failed 5 times); stopping": (
                "⚠ Телефон не отвечает 300 с — бот остановлен"
            ),
            "screen=other: no verified poker table; duration=30s; waiting without input;"
            " shot /x/230655-screen-lost.png": (
                "⚠ Не вижу стол 30 с (лобби или окно поверх стола) — жду без нажатий"
            ),
            "phone settings NOT restored; will restore on next start": (
                "⚠ Настройки телефона не вернулись — вернутся при следующем запуске"
            ),
            "bot error: list index out of range": (
                "⚠ Ошибка бота — бот остановлен, подробности в bot.log"
            ),
        }
        for message, text in cases.items():
            with self.subTest(message=message):
                self.assertEqual(notices.russian(message), text)

    def test_technical_lines_stay_in_bot_log_only(self):
        for message in (
            "hole=['Kc', '8s'] board=[] pos=BTN/5of5 opp=4 -> fold (K8o BTN)",
            "raised via slider=2847",
            "history: felt sample covered, frames skipped",
            "screen=unknown: no verified poker table; waiting without input",
            "stop",
        ):
            with self.subTest(message=message):
                self.assertIsNone(notices.russian(message))


class TestLog(GameLogCase):
    def test_technical_line_goes_to_bot_log_only(self):
        logging.log("raised via slider=2847")
        self.assertIn("raised via slider=2847", self.read(self.bot_log))
        self.assertEqual(self.out.getvalue(), "")
        self.assertEqual(self.written(), "")

    def test_user_message_is_shown_in_russian_and_saved(self):
        logging.log("start PLAY varied-lines=on auto-notes=on")
        self.assertIn("start PLAY", self.read(self.bot_log))
        self.assertRegex(self.out.getvalue(), r"^\d\d:\d\d ▶ Бот запущен — играет\n$")
        self.assertEqual(self.written(), self.out.getvalue())


class TestHandFinished(GameLogCase):
    def test_story_with_result_is_shown_and_saved(self):
        game_log.hand_finished(SessionState(finished_history=finished(93)), ROW)
        text = self.written()
        self.assertTrue(text.startswith("22:31  A♦Q♥ · CO · ББ 500\n"), text)
        self.assertIn("  ривер 4♣: ставка 13 900 (27,8 ББ) в банк 27 850", text)
        self.assertTrue(text.endswith("  итог: +16 000 (+32,0 ББ)\n"), text)
        self.assertEqual(self.out.getvalue(), text)

    def test_other_hand_in_memory_writes_nothing(self):
        game_log.hand_finished(SessionState(finished_history=finished(94)), ROW)
        game_log.hand_finished(SessionState(), ROW)
        self.assertEqual(self.written(), "")
        self.assertEqual(self.out.getvalue(), "")

    def test_a_failing_file_keeps_the_window_and_the_game(self):
        os.mkdir(self.game_log)
        session = SessionState(finished_history=finished(93))
        with mock.patch.object(game_log.logger, "safe_log") as log:
            game_log.hand_finished(session, ROW)
            game_log.hand_finished(session, ROW)
        self.assertEqual(self.out.getvalue().count("22:31  A♦Q♥ · CO · ББ 500"), 2)
        self.assertEqual(log.call_count, 1)
        self.assertIn("game.log", log.call_args.args[0])
        self.assertTrue(session.game_log_off)

    def test_a_broken_event_does_not_stop_the_game(self):
        broken = finished(93)
        broken.events[0] = dict(broken.events[0], bb="500 BB")
        with mock.patch.object(game_log.logger, "safe_log") as log:
            game_log.hand_finished(SessionState(finished_history=broken), ROW)
        self.assertEqual(self.out.getvalue(), "")
        self.assertEqual(log.call_count, 1)

    def test_dry_run_hand_has_no_result(self):
        game_log.dry_run_hand(SessionState(finished_history=finished(93)))
        lines = self.written().splitlines()
        self.assertEqual(lines[0], "22:31  A♦Q♥ · ББ 500")
        self.assertEqual(lines[-1], "  итог: пробный запуск, без нажатий и результата")


class TestSessionEnd(GameLogCase):
    def test_stop_line_sums_the_session(self):
        session = SessionState(finished_history=finished(93))
        game_log.hand_finished(session, ROW)
        session.finished_history = finished(94)
        game_log.hand_finished(
            session, dict(ROW, hole="6s5s", pos="BB", delta=-450, delta_bb=-0.9)
        )
        game_log.session_end(session, exit_code=0)
        self.assertRegex(
            self.written().splitlines()[-1],
            r"^\d\d:\d\d ■ Бот остановлен · раздач 2 · итог \+15 550 фишек$",
        )

    def test_stop_line_declines_the_chip_count(self):
        for chips, text in (
            (1451, "итог +1 451 фишка"),
            (-22, "итог −22 фишки"),
            (1350, "итог +1 350 фишек"),
            (-11, "итог −11 фишек"),
            (112, "итог +112 фишек"),
            (0, "итог 0 фишек"),
        ):
            with self.subTest(chips=chips):
                game_log.session_end(
                    SessionState(game_hands=3, game_chips=chips), exit_code=0
                )
                self.assertTrue(self.written().splitlines()[-1].endswith(text))

    def test_stop_with_an_error_says_so(self):
        game_log.session_end(SessionState(), exit_code=1)
        self.assertRegex(
            self.written(),
            r"^\d\d:\d\d ■ Бот остановлен с ошибкой, подробности в bot.log · раздач 0\n$",
        )


class TestWrittenWithHandsCsv(GameLogCase):
    def test_csv_row_and_story_together(self):
        session = SessionState(hand=HandState(hole=("Ad", "Qh"), start_pending=True))
        for _ in range(2):
            tracking.record_hand_start(
                session, {"ME": {"stack": 70000, "bet": 0}}, 500, "CO"
            )
        session.finished_history = finished(93)
        session.hand.hole = ("6s", "5s")
        session.hand.start_pending = True
        for _ in range(2):
            tracking.record_hand_start(
                session, {"ME": {"stack": 85500, "bet": 500}}, 500, "BB"
            )
        self.assertEqual(
            [(r["hole"], r["delta_bb"]) for r in storage.load_hands()],
            [("AdQh", "32.0")],
        )
        self.assertIn("22:31  A♦Q♥ · CO · ББ 500\n", self.written())
        self.assertTrue(self.written().endswith("  итог: +16 000 (+32,0 ББ)\n"))


if __name__ == "__main__":
    unittest.main()
