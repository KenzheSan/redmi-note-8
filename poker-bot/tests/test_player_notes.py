"""The real note workflow never replaces an existing note or replays uncertain input."""

import importlib.util
import subprocess
import unittest
from contextlib import ExitStack
from types import SimpleNamespace
from unittest import mock

from pokerbot import settings
from pokerbot.engine import actions
from pokerbot.engine.state import HandState, SessionState
from pokerbot.poker.history import HandHistory


def note_module(test):
    test.assertIsNotNone(importlib.util.find_spec("pokerbot.engine.player_notes"))
    from pokerbot.engine import player_notes

    test.assertTrue(callable(getattr(player_notes, "maybe_start", None)))
    return player_notes


class TestPlayerNotes(unittest.TestCase):
    def setUp(self):
        self.now = 100.0
        self.frame = SimpleNamespace(
            w=1080, h=2340, _history_time="now", px=lambda x, y: (50, 90, 120)
        )
        self.hole = ["Ah", "Kd"]
        self.board = ["Qs", "8c", "3h"]
        self.hand = HandHistory("notes:1", self.hole)
        self.hand.previous = {
            "time": "now",
            "board": self.board,
            "table_size": 5,
            "pot": 2000,
            "seats": {
                "ME": {"cards": False, "badge": "fold"},
                "BR": {"cards": True, "name": "zyre03", "label": None},
            },
        }
        self.hand.events = [{"type": "input_sent", "action": "fold"}]
        self.rows = []
        self.journal = SimpleNamespace(
            hand=self.hand,
            key=1,
            disabled=False,
            event=lambda kind, now, **fields: self.rows.append(
                dict(type=kind, **fields)
            ),
        )
        self.session = SessionState(
            history=self.journal, hand=HandState(hole=tuple(self.hole), history_id=1)
        )
        self.args = settings.Settings(auto_notes=True)
        self.info = {"buttons": [], "items": []}

    def start(self, notes):
        return notes.maybe_start(
            self.session, self.args, self.frame, [], self.board, self.info
        )

    def io(self, notes):
        stack = ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(
            mock.patch.object(notes.time, "monotonic", side_effect=lambda: self.now)
        )
        stack.enter_context(mock.patch.object(notes.logger, "safe_log"))
        tap = stack.enter_context(
            mock.patch.object(
                notes.android, "tap", return_value=SimpleNamespace(returncode=0)
            )
        )
        text = stack.enter_context(
            mock.patch.object(
                notes.android, "type_text", return_value=SimpleNamespace(returncode=0)
            )
        )
        reserve = stack.enter_context(
            mock.patch.object(
                notes.storage, "reserve_player_note", return_value="bot002"
            )
        )
        stack.enter_context(
            mock.patch.object(notes.android, "grab_once", return_value=self.frame)
        )
        stack.enter_context(
            mock.patch.object(notes.image, "png_from", return_value="frame.png")
        )
        stack.enter_context(mock.patch.object(notes.android, "ocr", return_value=[]))
        view = stack.enter_context(
            mock.patch.object(
                notes.note_vision,
                "read",
                return_value={"kind": "unknown", "occluded": True},
            )
        )
        stack.enter_context(
            mock.patch.object(
                notes.cards, "read_cards", return_value=([], self.board, [])
            )
        )
        stack.enter_context(
            mock.patch.object(notes.table, "screen_kind", return_value="table")
        )
        stack.enter_context(
            mock.patch.object(
                notes.table, "read_seats", return_value={"BR": {"label": "bot002"}}
            )
        )
        return tap, text, reserve, view

    def test_real_module_exists(self):
        player_notes = note_module(self)
        self.assertTrue(callable(getattr(player_notes, "step", None)))

    def test_create_only_after_explicit_loaded_empty_profile_and_verify_save(self):
        notes = note_module(self)
        tap, text, reserve, view = self.io(notes)
        self.assertTrue(self.start(notes))
        self.assertEqual(tap.call_count, 1)
        view.return_value = {
            "kind": "profile_loading",
            "occluded": True,
            "close": (184, 735),
        }
        notes.step(self.session, self.args, [])
        reserve.assert_not_called()
        self.assertEqual(tap.call_count, 1)
        view.return_value = {
            "kind": "profile",
            "occluded": True,
            "empty": True,
            "name": "zyre03",
            "add": (335, 1197),
            "close": (184, 735),
        }
        notes.step(self.session, self.args, [])
        self.assertEqual(tap.call_count, 2)
        editor = {
            "kind": "editor",
            "occluded": True,
            "text": "",
            "cancel": (270, 610),
            "confirm": (808, 610),
            "yellow": (340, 448),
            "yellow_selected": False,
        }
        view.return_value = editor
        notes.step(self.session, self.args, [])
        text.assert_called_once()
        reserve.assert_called_once()
        view.return_value = dict(editor, text="bot002")
        notes.step(self.session, self.args, [])
        self.assertEqual(tap.call_args.args[:2], (340, 448))
        view.return_value = dict(editor, text="bot002", yellow_selected=True)
        notes.step(self.session, self.args, [])
        self.assertEqual(tap.call_args.args[:2], (808, 610))
        view.return_value = {"kind": "unknown", "occluded": False}
        notes.step(self.session, self.args, [])
        self.assertFalse(notes.active(self.session))
        self.assertTrue(any(r.get("status") == "saved" for r in self.rows))
        self.assertFalse(self.start(notes))
        self.assertEqual(reserve.call_count, 1)

    def test_existing_note_of_any_color_is_only_closed(self):
        notes = note_module(self)
        tap, text, reserve, view = self.io(notes)
        self.start(notes)
        view.return_value = {
            "kind": "profile",
            "occluded": True,
            "empty": False,
            "name": "zyre03",
            "label": "my red note",
            "close": (184, 735),
        }
        notes.step(self.session, self.args, [])
        self.assertEqual(tap.call_args.args[:2], (184, 735))
        text.assert_not_called()
        reserve.assert_not_called()
        view.return_value = {"kind": "unknown", "occluded": False}
        notes.step(self.session, self.args, [])
        self.assertFalse(notes.active(self.session))

    def test_disabled_and_dry_run_never_touch_phone_or_counter(self):
        notes = note_module(self)
        tap, text, reserve, _ = self.io(notes)
        for args in (
            settings.Settings(auto_notes=False),
            settings.Settings(auto_notes=True, dry_run=True),
        ):
            self.args = args
            self.assertFalse(self.start(notes))
        tap.assert_not_called()
        text.assert_not_called()
        reserve.assert_not_called()

    def test_fold_badge_and_delivered_fold_are_both_required(self):
        notes = note_module(self)
        tap, _, _, _ = self.io(notes)
        self.hand.events = [{"type": "decision", "action": "fold"}]
        self.assertFalse(self.start(notes))
        self.hand.events = [{"type": "input_sent", "action": "fold"}]
        self.hand.previous["seats"]["ME"]["badge"] = None
        self.assertFalse(self.start(notes))
        tap.assert_not_called()

    def test_stale_snapshot_and_active_hero_turn_do_not_open_profile(self):
        notes = note_module(self)
        tap, _, _, _ = self.io(notes)
        self.hand.previous["time"] = "earlier"
        self.assertFalse(self.start(notes))
        self.hand.previous["time"] = "now"
        self.info["buttons"] = [("Fold", 100, 2150)]
        self.assertFalse(self.start(notes))
        tap.assert_not_called()

    def test_uncertain_open_is_not_replayed(self):
        notes = note_module(self)
        tap, _, _, _ = self.io(notes)
        tap.side_effect = subprocess.TimeoutExpired("adb", 0.2)
        with self.assertRaises(actions.InputUncertain):
            self.start(notes)
        with self.assertRaises(actions.InputUncertain):
            notes.step(self.session, self.args, [])
        self.assertEqual(tap.call_count, 1)

    def test_timeout_closes_only_a_verified_profile(self):
        notes = note_module(self)
        tap, text, reserve, view = self.io(notes)
        self.start(notes)
        self.now += 13
        view.return_value = {
            "kind": "profile_loading",
            "occluded": True,
            "close": (184, 735),
        }
        notes.step(self.session, self.args, [])
        self.assertEqual(tap.call_args.args[:2], (184, 735))
        text.assert_not_called()
        reserve.assert_not_called()

    def test_unknown_window_after_cleanup_deadline_stops_without_blind_tap(self):
        notes = note_module(self)
        tap, _, _, _ = self.io(notes)
        self.start(notes)
        self.now += 13
        notes.step(self.session, self.args, [])
        self.now += 5
        with self.assertRaises(actions.InputUncertain):
            notes.step(self.session, self.args, [])
        self.assertEqual(tap.call_count, 1)

    def test_visible_new_hole_cards_cancel_instead_of_creating_a_note(self):
        notes = note_module(self)
        tap, text, reserve, view = self.io(notes)
        self.start(notes)
        view.return_value = {
            "kind": "profile",
            "occluded": True,
            "empty": True,
            "add": (335, 1197),
            "close": (184, 735),
        }
        with mock.patch.object(
            notes.cards, "read_cards", return_value=(["2s", "2d"], [], [])
        ):
            notes.step(self.session, self.args, [])
        self.assertEqual(tap.call_args.args[:2], (184, 735))
        text.assert_not_called()
        reserve.assert_not_called()

    def test_save_is_not_repeated_when_confirmation_frame_is_delayed(self):
        notes = note_module(self)
        tap, _, _, view = self.io(notes)
        self.start(notes)
        self.session.player_notes["attempt"].update(stage="saving", label="bot002")
        view.return_value = {
            "kind": "editor",
            "occluded": True,
            "text": "bot002",
            "yellow_selected": True,
            "confirm": (808, 610),
        }
        for _ in range(3):
            notes.step(self.session, self.args, [])
        self.assertEqual(tap.call_count, 1)

    def test_loop_active_note_blocks_the_entire_game_path(self):
        notes = note_module(self)
        from pokerbot.engine import loop

        self.session.player_notes["attempt"] = {"stage": "opening"}
        with (
            mock.patch.object(notes, "step", return_value=True) as step,
            mock.patch.object(
                loop.android,
                "grab",
                side_effect=AssertionError("game path ran while note modal was active"),
            ) as grab,
            mock.patch.object(loop.actions, "tap") as game_tap,
        ):
            self.assertTrue(loop.turn_step(self.session, self.args, []))
        step.assert_called_once_with(self.session, self.args, [])
        grab.assert_not_called()
        game_tap.assert_not_called()

    def test_loop_starts_notes_only_after_normal_fold_observation(self):
        notes = note_module(self)
        from pokerbot.engine import loop

        tap, _, _, _ = self.io(notes)
        with ExitStack() as stack:
            for owner, name, value in (
                (loop.android, "grab", self.frame),
                (loop.cards, "read_cards", ([], self.board, [])),
                (loop.observations, "read_frame_table", self.info),
                (loop.table, "screen_kind", "table"),
                (loop.actions, "handle_open_panel", False),
                (loop.tracking, "track_hand", False),
                (loop.observations, "observe_history", None),
                (loop.observations, "observe_shown", None),
                (loop, "pre_step", None),
                (loop.events, "timestamp", "now"),
            ):
                stack.enter_context(mock.patch.object(owner, name, return_value=value))
            self.assertTrue(loop.turn_step(self.session, self.args, []))
        tap.assert_called_once()
        self.assertTrue(notes.active(self.session))

    def test_reappearing_same_cards_are_also_a_new_hand_warning(self):
        notes = note_module(self)
        tap, _, reserve, view = self.io(notes)
        self.start(notes)
        view.return_value = {
            "kind": "profile",
            "occluded": True,
            "empty": True,
            "add": (335, 1197),
            "close": (184, 735),
        }
        with mock.patch.object(
            notes.cards, "read_cards", return_value=(self.hole, [], [])
        ):
            notes.step(self.session, self.args, [])
        self.assertEqual(tap.call_args.args[:2], (184, 735))
        reserve.assert_not_called()

    def test_missing_frame_timestamps_cannot_authorize_notes(self):
        notes = note_module(self)
        tap, _, _, _ = self.io(notes)
        self.hand.previous.pop("time")
        del self.frame._history_time
        self.assertFalse(self.start(notes))
        tap.assert_not_called()

    def test_present_hero_cards_never_authorize_opening(self):
        notes = note_module(self)
        tap, _, _, _ = self.io(notes)
        self.assertFalse(
            notes.maybe_start(
                self.session, self.args, self.frame, self.hole, self.board, self.info
            )
        )
        tap.assert_not_called()

    def test_changed_hand_id_cancels_an_open_editor(self):
        notes = note_module(self)
        tap, text, reserve, view = self.io(notes)
        self.start(notes)
        self.session.player_notes["attempt"]["stage"] = "editing"
        self.session.hand.history_id += 1
        view.return_value = {
            "kind": "editor",
            "occluded": True,
            "text": "",
            "cancel": (270, 610),
        }
        notes.step(self.session, self.args, [])
        self.assertEqual(tap.call_args.args[:2], (270, 610))
        text.assert_not_called()
        reserve.assert_not_called()

    def test_each_read_receives_only_the_remaining_budget(self):
        notes = note_module(self)
        self.io(notes)
        self.start(notes)
        self.now += 9.5

        def capture(*, timeout):
            self.assertEqual(timeout, 2.5)
            self.now += 2
            return self.frame

        with (
            mock.patch.object(notes.android, "grab_once", side_effect=capture),
            mock.patch.object(notes.android, "ocr", return_value=[]) as ocr,
        ):
            notes.step(self.session, self.args, [])
        self.assertEqual(ocr.call_args.kwargs["timeout"], 0.5)

    def test_cancel_editor_and_close_profile_are_not_repeated(self):
        notes = note_module(self)
        tap, text, reserve, view = self.io(notes)
        self.start(notes)
        self.session.player_notes["attempt"]["stage"] = "editing"
        self.now += 13
        view.return_value = {"kind": "editor", "occluded": True, "cancel": (270, 610)}
        notes.step(self.session, self.args, [])
        notes.step(self.session, self.args, [])
        self.assertEqual(tap.call_count, 2)
        view.return_value = {"kind": "profile", "occluded": True, "close": (184, 735)}
        notes.step(self.session, self.args, [])
        notes.step(self.session, self.args, [])
        self.assertEqual(tap.call_count, 3)
        text.assert_not_called()
        reserve.assert_not_called()

    def test_visible_generated_labels_are_passed_to_allocator(self):
        notes = note_module(self)
        _, _, reserve, view = self.io(notes)
        self.hand.previous["seats"]["TL"] = {
            "cards": True,
            "name": "other",
            "label": "bot099",
        }
        self.start(notes)
        view.return_value = {
            "kind": "profile",
            "occluded": True,
            "empty": True,
            "add": (335, 1197),
            "close": (184, 735),
        }
        notes.step(self.session, self.args, [])
        view.return_value = {
            "kind": "editor",
            "occluded": True,
            "text": "",
            "cancel": (270, 610),
        }
        notes.step(self.session, self.args, [])
        self.assertIn("bot099", reserve.call_args.args[1])

    def test_deadline_expiring_during_reservation_never_sends_text(self):
        notes = note_module(self)
        _, text, reserve, view = self.io(notes)
        self.start(notes)
        self.session.player_notes["attempt"]["stage"] = "editing"
        view.return_value = {
            "kind": "editor",
            "occluded": True,
            "text": "",
            "cancel": (270, 610),
        }

        def slow_reserve(*args):
            self.now += 13
            return "bot002"

        reserve.side_effect = slow_reserve
        notes.step(self.session, self.args, [])
        text.assert_not_called()

    def test_cross_module_loaded_profile_editor_color_and_table_confirmation(self):
        notes = note_module(self)
        from tests.test_note_vision import (
            FELT,
            YELLOW,
            editor_items,
            editor_screen,
            item,
            profile_items,
            profile_screen,
        )

        real_view = notes.note_vision.read
        real_seats = notes.table.read_seats
        tap, text, reserve, view = self.io(notes)
        view.side_effect = real_view
        clear = SimpleNamespace(
            w=1080,
            h=2340,
            px=lambda x, y: YELLOW if 930 <= x < 1038 and 1822 <= y < 1852 else FELT,
        )
        frames = [
            (profile_screen(), profile_items(name=None, label=None)),
            (profile_screen(), profile_items()),
            (editor_screen(field="caret"), editor_items(None)),
            (editor_screen(), editor_items("bot002")),
            (editor_screen("selected"), editor_items("bot002")),
            (clear, [item("bot002", 930, 1822, 108, 30)]),
        ]
        self.assertTrue(self.start(notes))
        with mock.patch.object(notes.table, "read_seats", side_effect=real_seats):
            for frame, items in frames:
                with (
                    mock.patch.object(notes.android, "grab_once", return_value=frame),
                    mock.patch.object(notes.android, "ocr", return_value=items),
                ):
                    before = tap.call_count + text.call_count
                    notes.step(self.session, self.args, [])
                    self.assertLessEqual(tap.call_count + text.call_count - before, 1)
                self.now += 1
        self.assertFalse(notes.active(self.session))
        reserve.assert_called_once()
        self.assertEqual(text.call_count, 1)
        self.assertEqual(tap.call_count, 4)
        self.assertTrue(any(r.get("status") == "saved" for r in self.rows))


if __name__ == "__main__":
    unittest.main()
