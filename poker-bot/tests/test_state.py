"""Session ownership must prevent data leaking between independent bot runs."""

import json
import unittest
from types import SimpleNamespace
from unittest import mock

from pokerbot.adapters.vision import cards as card_vision
from pokerbot.adapters.vision import table as table_vision
from pokerbot.adapters.vision.cache import VisionCache
from pokerbot.engine import events as engine_events
from pokerbot.engine import tracking
from pokerbot.engine.state import SessionState


class TestSessionState(unittest.TestCase):
    def test_mutable_state_is_owned_by_each_session(self):
        first, second = SessionState(), SessionState()
        first.hand.stacks["ME"] = 2000
        first.players["Alice"] = {"hands": 1}
        first.vision.templates.append({"rank": "A"})
        first.vision.action_templates = [{"kind": "fold"}]
        first.pre_sig = (("As", "Ad"), ())
        first.action_ready_at = 100
        first.history_last_at = 50
        self.assertEqual(second.hand.stacks, {})
        self.assertEqual(second.players, {})
        self.assertEqual(second.vision.templates, [])
        self.assertIsNone(second.vision.action_templates)
        self.assertIsNone(second.pre_sig)
        self.assertEqual(second.action_ready_at, 0)
        self.assertEqual(second.history_last_at, 0)

    def test_new_hand_resets_only_that_sessions_transient_state(self):
        first, second = SessionState(), SessionState()
        for session in (first, second):
            session.hand.hole = ("Ah", "Kd")
            session.hand.aggressor = True
            session.hand.stacks = {"ME": 2000}
            session.hand.raise_aggressor_before = False
            session.hand.start = 3000
            session.hand.bb = 100
            session.hand.pos = "BTN"
            session.pre_sig = (("Ah", "Kd"), ())
        first.players["Alice"] = {"hands": 1}
        self.assertTrue(tracking.track_hand(first, ["7c", "2d"], []))
        self.assertFalse(first.hand.aggressor)
        self.assertEqual(first.hand.stacks, {})
        self.assertIsNone(first.hand.raise_aggressor_before)
        self.assertIsNone(first.pre_sig)
        self.assertEqual(first.hand.history_id, 1)
        self.assertEqual(
            (first.hand.start, first.hand.bb, first.hand.pos), (3000, 100, "BTN")
        )
        self.assertEqual(first.players["Alice"], {"hands": 1})
        self.assertTrue(second.hand.aggressor)
        self.assertEqual(second.hand.stacks, {"ME": 2000})
        self.assertFalse(second.hand.raise_aggressor_before)
        self.assertEqual(second.pre_sig, (("Ah", "Kd"), ()))
        self.assertEqual(second.hand.history_id, 0)

    def test_journal_events_go_only_to_the_supplied_session(self):
        first, second = SessionState(), SessionState()
        first.history, second.history = mock.Mock(), mock.Mock()
        with mock.patch.object(engine_events, "timestamp", return_value="now"):
            engine_events.emit_history(first, "decision", action="check")
        first.history.event.assert_called_once_with("decision", "now", action="check")
        second.history.event.assert_not_called()

    def test_no_journal_does_not_open_files(self):
        session = SessionState()
        with mock.patch(
            "builtins.open", side_effect=AssertionError("Unexpected file I/O")
        ):
            engine_events.emit_history(session, "decision", action="check")


class TestVisionCache(unittest.TestCase):
    def test_card_templates_cached_within_one_session_only(self):
        first, second = VisionCache(), VisionCache()
        with (
            mock.patch.object(card_vision.os.path, "getmtime", return_value=1),
            mock.patch(
                "builtins.open", mock.mock_open(read_data=json.dumps([{"rank": "A"}]))
            ) as source,
        ):
            cards = card_vision.load_templates(first)
            self.assertIs(card_vision.load_templates(first), cards)
            self.assertEqual(source.call_count, 1)
            self.assertEqual(card_vision.load_templates(second), cards)
            self.assertEqual(source.call_count, 2)
            self.assertIsNot(first.templates, second.templates)

    def test_card_templates_reload_after_file_change(self):
        cache = VisionCache()
        with (
            mock.patch.object(card_vision.os.path, "getmtime", side_effect=[1, 2]),
            mock.patch("builtins.open", mock.mock_open(read_data='[{"rank": "A"}]')),
        ):
            card_vision.load_templates(cache)
            with mock.patch(
                "builtins.open", mock.mock_open(read_data='[{"rank": "K"}]')
            ):
                self.assertEqual(card_vision.load_templates(cache), [{"rank": "K"}])
        self.assertEqual(cache.templates_mtime, 2)

    def test_action_templates_loaded_once_per_supplied_cache(self):
        screen = SimpleNamespace(px=lambda x, y: (0, 0, 0))
        first, second = VisionCache(), VisionCache()
        with mock.patch("builtins.open", mock.mock_open(read_data="[]")) as source:
            table_vision.action_badge(screen, 78, 290, cache=first)
            table_vision.action_badge(screen, 78, 290, cache=first)
            self.assertEqual(source.call_count, 1)
            table_vision.action_badge(screen, 78, 290, cache=second)
            self.assertEqual(source.call_count, 2)

    def test_standalone_reads_do_not_retain_hidden_cache(self):
        with (
            mock.patch.object(card_vision.os.path, "getmtime", return_value=1),
            mock.patch("builtins.open", mock.mock_open(read_data="[]")) as source,
        ):
            card_vision.load_templates()
            card_vision.load_templates()
        self.assertEqual(source.call_count, 2)


if __name__ == "__main__":
    unittest.main()
