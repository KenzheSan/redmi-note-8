"""Night-session panel failures distinguish sent input from its unknown effect."""

import unittest
from types import SimpleNamespace
from unittest import mock

from pokerbot.adapters import android
from pokerbot.adapters.vision import cards, image, layout, table
from pokerbot.engine import actions
from pokerbot.engine.state import SessionState
from tests.raise_fixtures import raise_frame_patch


class TestRaisePanelDiagnostics(unittest.TestCase):
    def run_unconfirmed(self, hole, board, target, *, history_error=False):
        session = SessionState()
        session.history = mock.Mock()
        sent = []

        def event(kind, _timestamp, **fields):
            if kind == "panel_ignored" and history_error:
                raise OSError("journal full after input")
            sent.append({"type": kind, **fields})

        session.history.event.side_effect = event
        with (
            raise_frame_patch(),
            mock.patch.object(android, "grab", return_value=SimpleNamespace()) as grab,
            mock.patch.object(cards, "read_cards", return_value=(hole, board, [])),
            mock.patch.object(table, "our_turn", return_value=True),
            mock.patch.object(image, "png_from"),
            mock.patch.object(table, "read_panel", return_value={}),
            mock.patch.object(table, "pre_button_selected", return_value=None),
            mock.patch.object(actions.storage, "keep_debug", return_value="panel.png"),
            mock.patch.object(actions.time, "sleep"),
            mock.patch.object(actions.logger, "safe_log") as log,
            mock.patch.object(
                android, "tap", return_value=SimpleNamespace(returncode=0)
            ) as tap,
            mock.patch.object(android, "swipe") as swipe,
        ):
            if history_error:
                with self.assertRaises(actions.InputUncertain):
                    actions.do_raise(
                        session,
                        target,
                        expected_cards=(tuple(hole), tuple(board)),
                    )
                result = None
            else:
                result = actions.do_raise(
                    session,
                    target,
                    expected_cards=(tuple(hole), tuple(board)),
                )
        tap.assert_called_once_with(*layout.BUTTONS["right"])
        swipe.assert_not_called()
        # Fresh frame, then the panel frame and one more for a panel that is not read yet.
        self.assertEqual(grab.call_count, 1 + 1 + actions.PANEL_SETTLE_RETRIES)
        self.assertEqual(
            [e["action"] for e in sent if e["type"] == "input_sent"],
            ["open_raise_panel"],
        )
        return result, sent, log

    def test_real_k6_and_ak_attempts_report_sent_opening_without_claiming_a_bet(self):
        cases = (
            (["Kh", "6h"], ["6c", "Ah", "6s", "Ts"], 378000),
            (["As", "Kc"], ["Ad", "5h", "3d", "6h"], 1511),
        )
        for hole, board, target in cases:
            with self.subTest(hole=hole, target=target):
                result, sent, log = self.run_unconfirmed(hole, board, target)
                self.assertIn("panel not confirmed", result)
                messages = [call.args[0] for call in log.call_args_list]
                retries = messages[1:]
                self.assertEqual(len(retries), 1 + actions.PANEL_SETTLE_RETRIES)
                self.assertTrue(all("panel unread after attempt" in m for m in retries))
                message = messages[0]
                self.assertIn("open_raise_panel input sent", message)
                self.assertIn(f"requested_to={target}", message)
                self.assertIn("outcome unconfirmed", message)
                diagnostic = [e for e in sent if e["type"] == "panel_ignored"]
                self.assertEqual(
                    diagnostic,
                    [
                        {
                            "type": "panel_ignored",
                            "reason": "raise_panel_unconfirmed",
                            "requested_to": target,
                            "allin": False,
                            "max_amount": None,
                            "shot": "panel.png",
                            "opening_input_sent": True,
                            "outcome": "unknown",
                        }
                    ],
                )

    def test_failed_diagnostic_after_open_input_cannot_be_retried_as_capture_error(
        self,
    ):
        self.run_unconfirmed(
            ["Kh", "6h"], ["6c", "Ah", "6s", "Ts"], 378000, history_error=True
        )
