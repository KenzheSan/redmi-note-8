"""A pre-action button left selected after our tap is reported, never pressed (29.11).

29.11 02:04 AhTh on the turn: the user checked by hand to trap, our raise tap arrived a second later
on the pre-action bar and selected Call Any (grey cell on the saved shot); the bot logged only "panel
not confirmed". A selected Call Any calls any later bet of the street by itself, so the bot now says
so in its window. It never taps the bar again to clear it: pre-action buttons are never pressed.
Pixels: debug shots 020437 (Call Any selected), 224506 (bar after our delivered all-in, nothing
selected) and 001515 (our turn, Fold/Check/Bet)."""

import gzip
import json
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from pokerbot.adapters import android
from pokerbot.adapters.vision import cards, image, layout, table
from pokerbot.engine import actions
from pokerbot.engine.state import SessionState
from pokerbot.poker import notices
from tests.raise_fixtures import raise_frame_patch

with gzip.open(
    Path(__file__).parent / "fixtures" / "pre-selected-20261129.json.gz", "rt"
) as source:
    FRAMES = json.load(source)["frames"]


def frame(name):
    w, h = layout.SCREEN_SIZE
    data = bytearray(w * h * 4)
    for x, y, r, g, b in FRAMES[name]:
        i = (y * w + x) * 4
        data[i : i + 4] = bytes((r, g, b, 255))
    return image.Screen(bytes(data), w, h, 0)


class TestPreSelectedPixels(unittest.TestCase):
    def test_real_frames(self):
        cases = {
            "call_any_selected": "right",
            "pre_row_clear": None,
            "our_turn_bet": None,
        }
        for name, expected in cases.items():
            with self.subTest(name):
                self.assertEqual(table.pre_button_selected(frame(name)), expected)

    def test_a_dark_or_lost_screen_is_not_a_selection(self):
        w, h = layout.SCREEN_SIZE
        black = image.Screen(bytes(w * h * 4), w, h, 0)
        self.assertIsNone(table.pre_button_selected(black))


class TestRaiseTapOnTheBar(unittest.TestCase):
    def run_tap(self, selected):
        session = SessionState()
        session.history = mock.Mock()
        sent = []
        session.history.event.side_effect = lambda kind, _t, **f: sent.append(
            {"type": kind, **f}
        )
        hole, board = ["Ah", "Th"], ["5d", "Jh", "9h", "8h"]
        with (
            raise_frame_patch(),
            mock.patch.object(android, "grab", return_value=SimpleNamespace()),
            mock.patch.object(cards, "read_cards", return_value=(hole, board, [])),
            mock.patch.object(table, "our_turn", return_value=True),
            mock.patch.object(image, "png_from"),
            mock.patch.object(table, "read_panel", return_value={}),
            mock.patch.object(table, "pre_button_selected", return_value=selected),
            mock.patch.object(actions.storage, "keep_debug", return_value="panel.png"),
            mock.patch.object(actions.time, "sleep"),
            mock.patch.object(actions.logger, "safe_log") as log,
            mock.patch.object(
                android, "tap", return_value=SimpleNamespace(returncode=0)
            ) as tap,
        ):
            result = actions.do_raise(
                session, 10612, expected_cards=(tuple(hole), tuple(board))
            )
        # The opening tap only: nothing is pressed to clear the bar.
        tap.assert_called_once_with(*layout.BUTTONS["right"])
        messages = [call.args[0] for call in log.call_args_list]
        ignored = [e for e in sent if e["type"] == "panel_ignored"]
        return result, messages, ignored

    def test_selected_call_any_is_reported(self):
        result, messages, ignored = self.run_tap("right")
        self.assertIn("pre-action Call Any selected", result)
        # turn_execution logs the result as "  <result>": the window shows the warning once.
        self.assertIn("Call Any", notices.russian(f"  {result}"))
        self.assertFalse(any("pre-action" in m for m in messages))
        self.assertEqual(ignored[0]["pre_selected"], "right")
        self.assertEqual(ignored[0]["reason"], "raise_panel_unconfirmed")

    def test_clear_bar_keeps_the_old_record(self):
        result, messages, ignored = self.run_tap(None)
        self.assertIn("panel not confirmed", result)
        self.assertNotIn("pre_selected", ignored[0])
        self.assertFalse(any("pre-action" in m for m in messages))

    def test_the_log_no_longer_claims_nothing_happened(self):
        # 31 of 45 such taps 13-29.11 were delivered calls of an all-in: the tap may have acted.
        result, _, _ = self.run_tap(None)
        self.assertIn("the tap may have acted", result)


class TestNotice(unittest.TestCase):
    def test_russian_warning(self):
        cases = {
            "  pre-action Call Any selected after our right tap; turn already over"
            " (manual action?); no input, clear it on the phone": (
                "⚠ Включена предварительная кнопка «Call Any»: ход уже сделан"
                " (возможно, вручную). Снимите её на телефоне — бот её не нажимает"
            ),
            "  pre-action Check selected after our right tap; turn already over"
            " (manual action?); no input, clear it on the phone": (
                "⚠ Включена предварительная кнопка «Check»: ход уже сделан"
                " (возможно, вручную). Снимите её на телефоне — бот её не нажимает"
            ),
        }
        for message, text in cases.items():
            with self.subTest(message=message):
                self.assertEqual(notices.russian(message), text)


if __name__ == "__main__":
    unittest.main()
