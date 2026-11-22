"""13.11 live check: an opened profile stayed on screen and the bot sat behind it."""

import gzip
import json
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
        # 'Loc Pham' starts at x=200; the old box began at 235 and left it 'profile_loading'.
        frame = recorded_note_frame(FIXTURE)
        view = note_vision.read(frame.items, frame)
        self.assertEqual(view["kind"], "profile")
        self.assertEqual(view["name"], "Loc Pham")
        self.assertTrue(view["empty"])
        self.assertEqual(view["close"], (184, 735))

    def test_trophy_number_above_the_add_control_is_ignored(self):
        # 20:22 Валерий and 20:02 бродяга: '5000' under the avatar joined the label area
        # and the empty profile was refused as profile_note_unconfirmed.
        path = Path(__file__).parent / "fixtures" / TROPHY_ITEMS
        with gzip.open(path, "rt") as source:
            items = json.load(source)["items"]
        self.assertIn("500", [it["t"] for it in items])
        frame = recorded_note_frame(FIXTURE)
        view = note_vision.read(items, frame)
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
        # A longer table name never matches a shorter profile (neighbour 'Alex').
        self.assertFalse(same("Alex", players.skeleton("Alexandr...")))
        self.assertFalse(same(None, players.skeleton("Loc P...")))
        # 13.11 20:20: the dealer chip covered the first letter of 'Комму...'.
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
        self.tap.assert_not_called()  # one frame may be the closing animation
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
        # Review 13.11: flickering recognition used to reset the counter and tap forever.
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
        # screen_kind is read before the cleanup (a covered frame is marked first, review
        # 2026-11-22); it sends nothing. Every input stays blocked.
        screen.assert_called_once()
        for later in (panel, start, game_tap):
            later.assert_not_called()


if __name__ == "__main__":
    unittest.main()
