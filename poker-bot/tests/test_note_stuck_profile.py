"""13.11 live check: an opened profile stayed on screen and the bot sat behind it."""

import gzip
import json
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from pokerbot import settings
from pokerbot.adapters.vision import player_notes as note_vision
from pokerbot.engine import actions, player_notes
from pokerbot.engine.state import SessionState
from pokerbot.poker import players
from tests.test_note_vision import recorded_clear_table, recorded_note_frame

FIXTURE = "notes-profile-long-name-20261113.json.gz"
TROPHY_ITEMS = "notes-profile-trophy-items-20261113.json.gz"


class TestLongProfileName(unittest.TestCase):
    def test_recorded_long_name_is_read_instead_of_loading(self):
        frame = recorded_note_frame(FIXTURE)
        view = note_vision.read(frame.items, frame, 5)
        self.assertEqual(view["kind"], "profile")
        self.assertEqual(view["name"], "Loc Pham")
        self.assertTrue(view["empty"])
        self.assertEqual(view["close"], (184, 735))

    def test_latin_twins_in_the_add_control_and_markers_keep_the_empty_profile(self):
        frame = recorded_note_frame(FIXTURE)
        swaps = {"+ добавить метку": "+ дoбавить метку", "Всего": "Bсего"}
        items = [dict(it, t=swaps.get(it["t"], it["t"])) for it in frame.items]
        view = note_vision.read(items, frame, 5)
        self.assertEqual(view["kind"], "profile")
        self.assertTrue(view["empty"])
        self.assertNotIn("label", view)
        self.assertEqual(view["add"], (330, 1203))

    def test_trophy_number_above_the_add_control_is_ignored(self):
        path = Path(__file__).parent / "fixtures" / TROPHY_ITEMS
        with gzip.open(path, "rt") as source:
            items = json.load(source)["items"]
        self.assertIn("500", [it["t"] for it in items])
        frame = recorded_note_frame(FIXTURE)
        view = note_vision.read(items, frame, 5)
        self.assertEqual(view["kind"], "profile")
        self.assertTrue(view["empty"])
        self.assertEqual(view["add"], (331, 1200))

    def test_cut_table_name_matches_the_longer_profile_name(self):
        same = player_notes._same_player
        self.assertTrue(same("Loc Pham", players.skeleton("Loc P...")))
        self.assertTrue(same("Khaled Alawa...", players.skeleton("Khaled...")))
        self.assertTrue(same("Салимхан", players.skeleton("Сали...")))
        self.assertTrue(same("Inde", players.skeleton("Inde")))
        self.assertFalse(same("Loc Pham", players.skeleton("Hrach ...")))
        self.assertFalse(same("Loc Pham", players.skeleton("Loc")))
        self.assertFalse(same("Alex", players.skeleton("Alexandr...")))
        self.assertFalse(same(None, players.skeleton("Loc P...")))
        self.assertTrue(same("коммунярик", players.skeleton("DOMMY.*")))
        self.assertFalse(same("коммунярик", players.skeleton("DOMKY.*")))
        self.assertFalse(same("Loca", players.skeleton("Lic")))


class TestStrayWindow(unittest.TestCase):
    def setUp(self):
        self.session = SessionState()
        self.args = settings.Settings(auto_notes=False)
        self.profile = recorded_note_frame(FIXTURE)
        self.clear = recorded_clear_table()
        self.now = 100.0
        patches = (
            mock.patch.object(
                actions.android, "tap", return_value=SimpleNamespace(returncode=0)
            ),
            mock.patch.object(player_notes.time, "sleep"),
            mock.patch.object(player_notes.logger, "safe_log"),
            mock.patch.object(
                player_notes.time, "monotonic", side_effect=lambda: self.now
            ),
            mock.patch.object(
                player_notes.storage, "keep_debug", return_value="debug/stuck.png"
            ),
        )
        self.tap, _, self.log, _, self.keep = (p.start() for p in patches)
        for p in patches:
            self.addCleanup(p.stop)

    def close(self, frame=None, args=None):
        frame = frame or self.profile
        return player_notes.close_stray(
            self.session, args or self.args, frame, frame.items
        )

    def unrecognised_cover(self):
        """The profile pixels with its text unread: occluded, but no window kind."""
        return SimpleNamespace(
            w=self.profile.w, h=self.profile.h, px=self.profile.px, items=[]
        )

    def test_profile_seen_on_two_frames_is_closed_even_with_notes_off(self):
        self.assertTrue(self.close())
        self.tap.assert_not_called()
        self.assertTrue(self.close())
        self.tap.assert_called_once()
        self.assertEqual(self.tap.call_args.args[:2], (184, 735))

    def test_window_still_open_after_the_limit_waits_and_keeps_a_shot(self):
        for _ in range(player_notes.STRAY_CLOSE_LIMIT * 2 + 3):
            self.assertTrue(self.close())
        self.assertEqual(self.tap.call_count, player_notes.STRAY_CLOSE_LIMIT)
        message = self.log.call_args.args[0]
        self.assertIn("still open after 3 closes", message)
        self.assertIn("debug/stuck.png", message)
        self.keep.assert_called_once()

    def test_unrecognised_frames_do_not_reset_the_limit(self):
        for _ in range(player_notes.STRAY_CLOSE_LIMIT * 4):
            self.close()
            self.close()
            self.close(self.unrecognised_cover())
        self.assertEqual(self.tap.call_count, player_notes.STRAY_CLOSE_LIMIT)

    def test_after_a_close_an_unrecognised_cover_blocks_until_a_clear_table(self):
        self.close()
        self.close()
        self.assertTrue(self.close(self.unrecognised_cover()))
        self.assertFalse(self.close(self.clear))
        self.assertFalse(self.close(self.unrecognised_cover()))

    def test_suspect_window_stops_blocking_after_its_limit(self):
        self.session.player_notes["window_suspect"] = self.now
        self.assertTrue(self.close(self.unrecognised_cover()))
        self.now += player_notes.SUSPECT_SECONDS
        self.assertFalse(self.close(self.unrecognised_cover()))

    def test_clear_table_resets_the_close_limit(self):
        for _ in range(player_notes.STRAY_CLOSE_LIMIT * 2):
            self.close()
        self.assertFalse(self.close(self.clear))
        self.close()
        self.close()
        self.assertEqual(self.tap.call_count, player_notes.STRAY_CLOSE_LIMIT + 1)

    def test_editor_with_a_latin_letter_in_its_header_is_cancelled(self):
        editor = recorded_note_frame("notes-editor-latin-header-20261203.json.gz")
        self.assertTrue(self.close(editor))
        self.tap.assert_not_called()
        self.assertTrue(self.close(editor))
        self.tap.assert_called_once()
        self.assertEqual(self.tap.call_args.args[:2], (271, 608))

    def test_dry_run_never_taps(self):
        for _ in range(3):
            self.assertTrue(self.close(args=settings.Settings(dry_run=True)))
        self.tap.assert_not_called()

    def test_editor_is_cancelled_not_saved(self):
        with mock.patch.object(
            note_vision, "read", return_value={"kind": "editor", "cancel": (271, 610)}
        ):
            self.close()
            self.assertTrue(self.close())
        self.assertEqual(self.tap.call_args.args[:2], (271, 610))

    def test_failed_tap_stops_without_retry(self):
        self.tap.return_value = SimpleNamespace(returncode=1)
        self.close()
        with self.assertRaises(actions.InputUncertain):
            self.close()


class TestScreenLossNotice(unittest.TestCase):
    """02.12 12:22 and 03.12 16:32: behind an unrecognised note window the bot waited
    4–6 minutes; the window said only "Не вижу стол", and no Monitor filter matched bot.log."""

    def setUp(self):
        from pokerbot.adapters import logging as log_module
        from pokerbot.engine import loop

        self.loop = loop
        self.session = SessionState()
        self.args = settings.Settings(auto_notes=False)
        profile = recorded_note_frame(FIXTURE)
        self.cover = SimpleNamespace(w=profile.w, h=profile.h, px=profile.px, items=[])
        self.clear = recorded_clear_table()
        self.now = 100.0
        self.window = []
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.bot_log = Path(folder.name) / "bot.log"
        patches = (
            mock.patch.object(loop.time, "monotonic", side_effect=lambda: self.now),
            mock.patch.object(log_module, "LOG", str(self.bot_log)),
            mock.patch.object(log_module, "say", side_effect=self.show),
            mock.patch.object(
                loop.storage, "keep_debug", return_value="debug/lost.png"
            ),
        )
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def show(self, lines, to_file=True):
        self.window.extend(lines)
        return True

    def bot_lines(self):
        if not self.bot_log.exists():
            return []
        return self.bot_log.read_text(encoding="utf-8").splitlines()

    def close(self, frame, screen):
        return player_notes.close_stray(
            self.session, self.args, frame, frame.items, screen=screen
        )

    def lose_table(self, seconds):
        self.loop.report_screen_loss(self.session, "unknown")
        self.now += seconds
        self.loop.report_screen_loss(self.session, "unknown")

    def leave_note_window_unverified(self):
        player_notes.recover_timeout(self.session)
        self.assertTrue(self.close(self.cover, "unknown"))
        self.now += player_notes.SUSPECT_SECONDS
        self.assertFalse(self.close(self.cover, "unknown"))

    def test_each_loss_report_reaches_the_window_once(self):
        self.lose_table(settings.SCREEN_LOST_AFTER)
        self.assertEqual(len(self.window), 1)
        self.assertIn("Не вижу стол 30 с", self.window[0])
        self.assertFalse(any("still open" in line for line in self.bot_lines()))
        self.now += settings.SCREEN_LOST_REPEAT
        self.loop.report_screen_loss(self.session, "unknown")
        self.assertEqual(len(self.window), 2)
        self.assertIn("Не вижу стол 630 с", self.window[1])

    def test_short_screen_loss_stays_silent(self):
        self.lose_table(settings.SCREEN_LOST_AFTER - 1)
        self.assertEqual(self.window, [])
        self.assertEqual(self.bot_lines(), [])

    def test_unverified_note_window_left_on_screen_is_reported_as_still_open(self):
        self.leave_note_window_unverified()
        self.window.clear()
        self.lose_table(settings.SCREEN_LOST_AFTER)
        lost = [line for line in self.bot_lines() if "duration=" in line]
        self.assertEqual(len(lost), 1)
        self.assertIn("still open", lost[0])
        self.assertIn("debug/lost.png", lost[0])
        self.assertEqual(len(self.window), 1)
        self.assertIn("Окно метки", self.window[0])

    def test_confirmed_table_forgets_the_unverified_window(self):
        self.leave_note_window_unverified()
        self.assertFalse(self.close(self.clear, "table"))
        self.window.clear()
        self.lose_table(settings.SCREEN_LOST_AFTER)
        self.assertFalse(any("still open" in line for line in self.bot_lines()))
        self.assertEqual(len(self.window), 1)
        self.assertIn("Не вижу стол", self.window[0])

    def test_clear_felt_without_a_recognised_table_keeps_the_window_mark(self):
        self.leave_note_window_unverified()
        self.assertFalse(self.close(self.clear, "unknown"))
        self.window.clear()
        self.lose_table(settings.SCREEN_LOST_AFTER)
        lost = [line for line in self.bot_lines() if "duration=" in line]
        self.assertIn("still open", lost[-1])
        self.assertIn("Окно метки", self.window[-1])


class TestLoopWiring(unittest.TestCase):
    def test_open_window_blocks_every_game_input(self):
        from pokerbot.engine import loop

        session = SessionState()
        frame = SimpleNamespace(w=1080, h=2340)
        with ExitStack() as stack:
            stack.enter_context(
                mock.patch.object(loop.android, "grab", return_value=frame)
            )
            stack.enter_context(
                mock.patch.object(loop.cards, "read_cards", return_value=([], [], []))
            )
            stack.enter_context(
                mock.patch.object(
                    loop.observations,
                    "read_frame_table",
                    return_value={"items": [], "buttons": []},
                )
            )
            stray = stack.enter_context(
                mock.patch.object(loop.player_notes, "close_stray", return_value=True)
            )
            panel = stack.enter_context(
                mock.patch.object(loop.actions, "handle_open_panel")
            )
            start = stack.enter_context(
                mock.patch.object(loop.player_notes, "maybe_start")
            )
            game_tap = stack.enter_context(mock.patch.object(loop.actions, "tap"))
            screen = stack.enter_context(mock.patch.object(loop.table, "screen_kind"))
            self.assertTrue(loop.turn_step(session, settings.Settings(), []))
        stray.assert_called_once()
        screen.assert_called_once()
        for later in (panel, start, game_tap):
            later.assert_not_called()


if __name__ == "__main__":
    unittest.main()
