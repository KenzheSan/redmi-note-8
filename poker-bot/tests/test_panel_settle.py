"""The raise panel slides in from the right in ~0.13 s: no tap from a frame where it still moves.

Screen recording 2026-11-14 (12:52, 8h4h on 9h-7h-2h): two video frames before it stood still, the
panel already passed the old Cancel-and-presets check while every label sat ~110 px right of
its column and the slider amount read 50 instead of 500."""

import unittest
from types import SimpleNamespace
from unittest import mock

from pokerbot.adapters import android
from pokerbot.adapters.vision import table
from pokerbot.adapters.vision.table import PanelPreset
from pokerbot.engine import actions
from pokerbot.engine.state import SessionState
from tests import test_raise_button_guard as guard


def presets(**items):
    return {name: PanelPreset(*values) for name, values in items.items()}


# OCR of the recorded frame at 41.861 s, one step before the panel stopped.
MOVING = presets(
    max=(38800, 820, 1191, 38899),
    pot=(1750, 822, 1371, 1759),
    half=(875, 822, 1550, 875),
    plus2=(1000, 814, 1729, 1000),
    min=(500, 822, 1910, 500),
    cancel=(None, 820, 2122, None),
    slider=(50, 1047, 1184, 50),
)
# Settled panels logged live the same day: six presets, five (no Pot), short stack Max/Min.
SIX = presets(
    max=(38800, 711, 1190, 38899),
    pot=(1750, 715, 1370, 1759),
    half=(875, 711, 1552, 875),
    plus2=(1000, 709, 1729, 1000),
    min=(500, 714, 1910, 500),
    cancel=(None, 712, 2121, None),
    slider=(500, 950, 1183, 500),
)
FIVE = presets(
    max=(9000, 710, 1208, 9000),
    half=(3500, 713, 1424, 3500),
    plus2=(1000, 707, 1639, 1000),
    min=(500, 712, 1857, 500),
    cancel=(None, 712, 2103, None),
    slider=(500, 950, 1183, 500),
)
SHORT = presets(
    max=(918, 710, 1280, 918),
    min=(500, 714, 1638, 500),
    cancel=(None, 703, 2032, None),
    slider=(500, 952, 1184, 500),
)
# The 12:52 short-stack panel as OCR read it, with the border glued to Cancel.
SHORT_ITEMS = [
    {"t": "500", "x": 906, "y": 1161, "w": 92, "h": 46},
    {"t": "Max", "x": 661, "y": 1259, "w": 99, "h": 42},
    {"t": "918", "x": 668, "y": 1319, "w": 92, "h": 44},
    {"t": "Min", "x": 672, "y": 1617, "w": 84, "h": 42},
    {"t": "500", "x": 668, "y": 1679, "w": 92, "h": 44},
    {"t": "| Отмена", "x": 600, "y": 2010, "w": 206, "h": 44},
]


class TestPanelSettled(unittest.TestCase):
    def test_settled_layouts_pass_and_the_moving_frame_does_not(self):
        for name, panel in (("six", SIX), ("five", FIVE), ("short", SHORT)):
            with self.subTest(layout=name):
                self.assertEqual(table.panel_ready(panel), "ready")
        # The old check alone would have tapped this frame 110 px off.
        self.assertTrue(table.confirmed_panel(MOVING))
        self.assertEqual(table.panel_ready(MOVING), "moving")

    def test_nothing_read_is_not_a_settled_panel(self):
        self.assertFalse(table.panel_settled({}))
        self.assertEqual(table.panel_ready({}), "unread")

    def test_border_read_as_any_glyph_before_cancel_keeps_the_panel(self):
        # Review 2026-11-14: the border may also read as a letter or a digit.
        for border in ("| Отмена", "¡Отмена", "IОтмена", "l Отмена", "1 Отмена"):
            items = SHORT_ITEMS[:-1] + [dict(SHORT_ITEMS[-1], t=border)]
            with self.subTest(border=border):
                panel = table.panel_from_items(items)
                self.assertEqual(panel["cancel"][1:3], (703, 2032))
                self.assertEqual(table.panel_ready(panel), "ready")
        items = SHORT_ITEMS[:-1] + [dict(SHORT_ITEMS[-1], t="Ботмена")]
        self.assertNotIn("cancel", table.panel_from_items(items))  # a word, not a glyph


class TestRaiseWaitsForTheSettledPanel(unittest.TestCase):
    def setUp(self):
        self.scene = guard.TestRaiseButtonGuard()
        self.addCleanup(self.scene.doCleanups)
        self.scene.setUp()
        self.moving_frame, self.settled_frame = object(), object()
        self.sleep = actions.time.sleep  # patched by the scene

    def run_raise(self, panels, frames):
        self.scene.grab.side_effect = [self.scene.before, *frames]
        self.scene.panel.side_effect = panels
        with (
            mock.patch.object(actions.logger, "safe_log") as log,
            mock.patch.object(table, "pre_button_selected", return_value=None),
        ):
            result = self.scene.raise_now(target=875)
        return result, [call.args[0] for call in log.call_args_list]

    def test_a_moving_frame_gets_one_more_frame_and_taps_the_settled_preset(self):
        result, logged = self.run_raise(
            [MOVING, SIX], [self.moving_frame, self.settled_frame]
        )
        self.assertEqual(result, "raised via half=875")
        self.assertEqual(self.scene.grab.call_count, 3)
        self.assertTrue(any("panel moving after attempt 1" in m for m in logged))
        taps = [call.args for call in self.scene.tap.call_args_list]
        self.assertEqual(taps[-1], (711, 1552))
        self.assertNotIn((822, 1550), taps)
        self.sleep.assert_called_once_with(actions.PANEL_SLIDE_WAIT)

    def test_a_late_panel_on_the_second_frame_is_used_after_the_card_check(self):
        # Nothing on the first frame, the settled panel on the next: the opening tap made it.
        result, logged = self.run_raise([{}, SIX], [object(), self.settled_frame])
        self.assertEqual(result, "raised via half=875")
        self.assertTrue(any("panel unread after attempt 1" in m for m in logged))

    def test_a_settled_first_frame_keeps_two_captures(self):
        result, logged = self.run_raise([SIX], [self.settled_frame])
        self.assertEqual(result, "raised via half=875")
        self.assertEqual(self.scene.grab.call_count, 2)
        self.assertFalse(any("after attempt" in m for m in logged))

    def test_a_panel_still_moving_after_the_retry_is_not_tapped(self):
        result, logged = self.run_raise(
            [MOVING, MOVING], [self.moving_frame, self.moving_frame]
        )
        self.assertIn("panel still moving", result)
        self.assertIn("waiting without input", result)
        self.assertEqual(self.scene.tap.call_count, 1)  # only the opening tap
        self.scene.swipe.assert_not_called()
        self.assertTrue(any("cancel=(820,2122)" in m for m in logged))


class TestCancelWaitsForTheSettledPanel(unittest.TestCase):
    def test_cancel_is_never_tapped_on_a_moving_panel(self):
        # Review 2026-11-14: Cancel read mid-slide lands near the confirm arrow once it stops.
        session = SessionState()
        with mock.patch.object(
            actions, "tap_at", return_value=SimpleNamespace(returncode=0)
        ) as tap:
            moving = actions.cancel_raise_panel(session, object(), presets=MOVING)
            settled = actions.cancel_raise_panel(session, object(), presets=SIX)
        self.assertEqual(moving, "panel still moving; waiting without input")
        self.assertIn("cancelled", settled)
        tap.assert_called_once_with(session, 712, 2121, "cancel_raise")

    def test_main_loop_overlay_with_a_moving_panel_waits(self):
        info = {"items": [], "buttons": []}
        with (
            mock.patch.object(table, "screen_kind", return_value="table"),
            mock.patch.object(table, "panel_from_items", return_value=MOVING),
            mock.patch.object(android, "tap") as tap,
            mock.patch.object(actions.logger, "safe_log") as log,
        ):
            self.assertTrue(actions.handle_open_panel(SessionState(), object(), info))
        tap.assert_not_called()
        self.assertIn("still moving", log.call_args.args[0])


if __name__ == "__main__":
    unittest.main()
