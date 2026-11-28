"""The bot writes the short Russian story to game.log itself (user request 28.11).

The story of a hand is written when its hands.csv row is written: the finished hand is still in
`session.finished_history` and the row gives the result. A failing game.log never stops the game.
Real hand: A♦Q♥ CO 28.11 22:31, 70 000 -> 86 000 at BB 500 (+32 BB)."""

import gzip
import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from pokerbot.adapters import storage
from pokerbot.engine import game_log, tracking
from pokerbot.engine.state import HandState, SessionState

FIXTURE = Path(__file__).parent / "fixtures" / "hand-story-20261128.json.gz"


def real_hand(number):
    with gzip.open(FIXTURE, "rt") as f:
        events = json.load(f)["events"]
    return [e for e in events if e["hand_id"] == f"5d84b1ad016a:{number}"]


class GameLogCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.game_log = os.path.join(self.tmp, "game.log")
        for name, path in (("HANDS", "hands.csv"), ("GAME_LOG", "game.log")):
            patch = mock.patch.object(storage, name, os.path.join(self.tmp, path))
            patch.start()
            self.addCleanup(patch.stop)

    def written(self):
        if not os.path.exists(self.game_log):
            return ""
        with open(self.game_log, encoding="utf-8") as f:
            return f.read()


class TestHandFinished(GameLogCase):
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

    def session(self, events):
        return SessionState(finished_history=SimpleNamespace(events=events))

    def test_story_with_result_is_appended(self):
        game_log.hand_finished(self.session(real_hand(93)), self.ROW)
        text = self.written()
        self.assertTrue(text.startswith("22:31  A♦Q♥ · CO · ББ 500\n"), text)
        self.assertIn("  ривер 4♣: ставка 13 900 (27,8 ББ) в банк 27 850", text)
        self.assertTrue(text.endswith("  итог: +32,0 ББ\n"), text)

    def test_other_hand_in_memory_writes_nothing(self):
        # The row is A♦Q♥, the finished hand in memory is 6♠5♠: no wrong story.
        game_log.hand_finished(self.session(real_hand(94)), self.ROW)
        game_log.hand_finished(SessionState(), self.ROW)
        self.assertEqual(self.written(), "")

    def test_a_failing_file_does_not_stop_the_game(self):
        session = self.session(real_hand(93))
        with (
            mock.patch.object(
                storage, "append_story", side_effect=OSError("disk full")
            ) as append,
            mock.patch.object(game_log.logger, "safe_log") as log,
        ):
            game_log.hand_finished(session, self.ROW)
            game_log.hand_finished(session, self.ROW)
        # One message, then game.log is off for the session.
        self.assertEqual(append.call_count, 1)
        self.assertEqual(log.call_count, 1)
        self.assertIn("game.log", log.call_args.args[0])

    def test_a_broken_event_does_not_stop_the_game(self):
        broken = real_hand(93)
        broken[0] = dict(broken[0], bb="500 BB")  # not a number
        with mock.patch.object(game_log.logger, "safe_log") as log:
            game_log.hand_finished(self.session(broken), self.ROW)
        self.assertEqual(self.written(), "")
        self.assertEqual(log.call_count, 1)


class TestWrittenWithHandsCsv(GameLogCase):
    def test_csv_row_and_story_together(self):
        session = SessionState(hand=HandState(hole=("Ad", "Qh"), start_pending=True))
        for _ in range(2):  # a start needs two agreeing frames
            tracking.record_hand_start(
                session, {"ME": {"stack": 70000, "bet": 0}}, 500, "CO"
            )
        # As a journal HandHistory: its id is not this session's, so nothing is attributed.
        session.finished_history = SimpleNamespace(
            hand_id="5d84b1ad016a:93", events=real_hand(93)
        )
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
        self.assertTrue(self.written().endswith("  итог: +32,0 ББ\n"))


if __name__ == "__main__":
    unittest.main()
