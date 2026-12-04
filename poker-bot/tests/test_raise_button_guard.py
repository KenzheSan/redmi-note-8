"""Fresh right-button labels authorize panel opening or a single safe redirect."""

import subprocess
import unittest
from contextlib import ExitStack
from types import SimpleNamespace
from unittest import mock

from pokerbot.adapters import android
from pokerbot.adapters.vision import cards, image, layout, table
from pokerbot.engine import actions
from pokerbot.engine.state import SessionState
from tests.test_raise_safety import labelled


def controls(right="Raise", middle="Call", call=100, step=1, known=True):
    return dict(
        buttons=[("Fold", 100, 2152), (middle, 450, 2152), (right, 750, 2152)],
        call=call,
        call_step=step,
        call_known=known,
        bb=10,
        items=[],
    )


class TestRightButtonLabel(unittest.TestCase):
    def test_recognizes_complete_labels_and_attached_amounts(self):
        for text, expected in (
            ("Raise", "raise"),
            ("Raise50K", "raise"),
            ("Bet 20", "bet"),
            ("All-in", "allin"),
            ("All in", "allin"),
            ("Allin", "allin"),
            ("Call 1.18M", "call"),
        ):
            with self.subTest(text=text):
                self.assertEqual(table.right_button_label(controls(text)), expected)

    def test_middle_labels_never_authorize_right_tap(self):
        info = controls("???")
        info["buttons"] += [("Raise", layout.MID_BUTTON_X[1], 2152)]
        self.assertIsNone(table.right_button_label(info))

    def test_unread_conflicting_or_partial_labels_are_unknown(self):
        for texts in (
            [],
            ["50K"],
            ["Raise", "Call"],
            ["Call Any"],
            ["Raised"],
            ["All"],
        ):
            with self.subTest(texts=texts):
                info = controls()
                info["buttons"] = [(text, 750, 2152) for text in texts]
                self.assertIsNone(table.right_button_label(info))

    def test_conflicting_right_amounts_are_ambiguous_even_with_same_label(self):
        info = controls("All-in100")
        info["buttons"].append(("All-in200", 750, 2152))
        self.assertIsNone(table.right_button_label(info))

    def test_the_icon_glyph_over_the_caption_is_not_part_of_it(self):
        for right, expected in (
            ((("Raise", 855, 2152),), "raise"),
            (
                (("All-in", 860, 2132), ("4.78K", 860, 2159)),
                "allin",
            ),
        ):
            with self.subTest(right=right):
                info = controls()
                info["buttons"][2:] = [("T", 866, 2044), *right]
                self.assertEqual(table.right_button_label(info), expected)

    def test_a_two_line_right_caption_keeps_its_label(self):
        info = controls()
        info["buttons"][2:] = [("All-in", 860, 2132), ("4.78K", 860, 2159)]
        self.assertEqual(table.right_button_label(info), "allin")

    def test_text_or_another_amount_over_the_caption_still_blocks_the_right_tap(self):
        for extra in (("Отмена", 760, 2097), ("10K", 760, 2097), ("1", 910, 2105)):
            with self.subTest(extra=extra):
                info = controls("Raise 50K")
                info["buttons"].append(extra)
                self.assertIsNone(table.right_button_label(info))

    def test_the_icon_glyph_does_not_hide_the_direct_allin_amount(self):
        info = controls()
        info["buttons"][2:] = [("T", 866, 2044), ("All-in 4.78K", 860, 2152)]
        self.assertTrue(actions._matching_direct_allin(info, 4775, None))


class TestRaiseButtonGuard(unittest.TestCase):
    def setUp(self):
        self.session = SessionState()
        self.before, self.opened = SimpleNamespace(), SimpleNamespace()
        self.info = controls()
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)

        def patch(obj, name, **kwargs):
            return self.stack.enter_context(mock.patch.object(obj, name, **kwargs))

        self.grab = patch(android, "grab", side_effect=[self.before, self.opened])
        patch(
            cards,
            "read_cards",
            return_value=(["Kh", "6h"], ["6c", "Ah", "6s", "Ts"], []),
        )
        patch(table, "our_turn", return_value=True)
        self.frame = patch(
            actions.observations,
            "read_frame_table",
            side_effect=lambda s, size: self.info,
        )
        self.png = patch(image, "png_from", return_value="frame.png")
        self.debug = patch(actions.storage, "keep_debug", return_value="redirect.png")
        self.log = patch(actions.logger, "log")
        patch(actions.logger, "safe_log")
        self.event = patch(actions.events, "emit_history")
        self.tap = patch(android, "tap", return_value=SimpleNamespace(returncode=0))
        self.swipe = patch(android, "swipe")
        self.panel = patch(
            table,
            "read_panel",
            return_value=labelled(half=(100, 712, 1551), min=(50, 712, 1910)),
        )
        patch(actions.time, "sleep")
        patch(table, "table_layout", return_value=layout.SEATS_5)
        self.seats = patch(
            table,
            "read_seats",
            return_value={"ME": dict(stack=1000, stack_step=1, stack_exact=True)},
        )

    def raise_now(self, target=100, **kwargs):
        return actions.do_raise(
            self.session,
            target,
            expected_cards=(("Kh", "6h"), ("6c", "Ah", "6s", "Ts")),
            **kwargs,
        )

    def assert_redirect(self, action, button):
        self.tap.assert_called_once_with(*layout.BUTTONS[button])
        self.panel.assert_not_called()
        self.swipe.assert_not_called()
        self.grab.assert_called_once_with()
        self.frame.assert_called_once_with(self.before, 5)
        self.debug.assert_called_once_with("raise-redirected")
        details = self.event.call_args.kwargs
        self.assertEqual(self.event.call_args.args[1], "raise_redirected")
        self.assertEqual(details["action"], action)
        self.assertIn("reason", details)
        self.assertIn("label", details)
        self.assertIn("requested_to", details)
        self.assertIn("allin", details)

    def test_unknown_right_label_checks_when_free(self):
        self.info = controls("???", "Check", call=0)
        self.raise_now()
        self.assert_redirect("check", "mid")

    def test_unread_or_conflicting_right_label_preserves_proven_k6_call(self):
        for right in ("???", "", "Raise Call"):
            with self.subTest(right=right):
                self.info = controls(right, "Call 126K", call=126000, step=1000)
                self.grab.reset_mock()
                self.grab.side_effect = [self.before]
                self.tap.reset_mock()
                self.debug.reset_mock()
                self.frame.reset_mock()
                self.raise_now(378000)
                self.assert_redirect("call", "mid")
                self.assertEqual(
                    self.event.call_args.kwargs["reason"], "right_button_unreadable"
                )

    def test_unread_right_label_with_unproven_k6_call_folds(self):
        self.info = controls("???", "Call 126K", call=126000, step=0)
        self.raise_now(378000)
        self.assert_redirect("fold", "left")
        self.assertEqual(
            self.event.call_args.kwargs["reason"], "right_button_unreadable"
        )

    def test_open_panel_hiding_the_right_button_never_redirects_to_fold(self):
        self.info = controls("???", "Call 10.5K", call=7505, step=0)
        with mock.patch.object(
            table, "panel_from_items", return_value=labelled(max=(48200, 712, 1240))
        ):
            result = self.raise_now(34500)
        self.assertTrue(result.startswith("raise state changed; waiting;"))
        self.tap.assert_not_called()
        self.panel.assert_not_called()

    def test_unread_right_label_never_authorizes_direct_allin(self):
        self.info = controls("???", "Call 126K", call=126000, step=1000)
        self.raise_now(378000, allin=True)
        self.assert_redirect("call", "mid")

    def test_check_label_with_conflicting_or_unknown_price_never_authorizes_check(self):
        for call in (100, None, True):
            with self.subTest(call=call):
                self.info = controls("???", "Check", call=call)
                self.grab.side_effect = [self.before]
                self.tap.reset_mock()
                self.raise_now()
                self.tap.assert_called_once_with(*layout.BUTTONS["left"])

    def test_right_call_redirects_only_to_proven_middle_call(self):
        self.info = controls("Call", call=1180000, step=10000)
        self.raise_now()
        self.assert_redirect("call", "mid")

    def test_unknown_coarse_or_missing_call_amount_folds(self):
        for call, step, known in (
            (100, 0, True),
            (100, 10, True),
            (100, 1, False),
            (None, 1, True),
            (True, 1, True),
        ):
            with self.subTest(call=call, step=step, known=known):
                self.info = controls("Call", call=call, step=step, known=known)
                self.grab.side_effect = [self.before]
                self.tap.reset_mock()
                self.raise_now()
                self.tap.assert_called_once_with(*layout.BUTTONS["left"])

    def test_direct_allin_command_taps_once_without_panel(self):
        self.info = controls("All in")
        self.raise_now(allin=True)
        self.assert_redirect("allin", "right")

    def test_regular_raise_above_half_our_stack_may_direct_allin(self):
        self.info = controls("All-in")
        self.raise_now(501)
        self.assert_redirect("allin", "right")

    def test_regular_raise_not_above_half_our_stack_uses_proven_call(self):
        self.info = controls("All-in")
        self.raise_now(500)
        self.assert_redirect("call", "mid")

    def test_unread_our_stack_cannot_authorize_direct_allin(self):
        self.info = controls("All-in", "Check", call=0)
        self.seats.return_value = {"ME": dict(stack=None, stack_step=0)}
        self.raise_now(999999)
        self.assert_redirect("check", "mid")

    def test_redirect_diagnostics_all_finish_before_input(self):
        self.info = controls("???")
        order = []
        self.png.side_effect = lambda s: order.append(("png", s))
        self.debug.side_effect = lambda tag: (
            order.append(("shot", tag)) or "redirect.png"
        )
        self.log.side_effect = lambda text: order.append(("log", text))
        self.event.side_effect = lambda *a, **kw: order.append(("event", kw))
        self.tap.side_effect = lambda *xy: (
            order.append(("tap", xy)) or SimpleNamespace(returncode=0)
        )
        self.raise_now()
        self.assertEqual(
            [kind for kind, _ in order], ["png", "shot", "log", "event", "tap"]
        )
        self.assertIs(order[0][1], self.before)

    def test_diagnostic_failure_prevents_redirect_input(self):
        self.info = controls("???")
        for failure in (self.debug, self.log, self.event):
            with self.subTest(failure=failure):
                self.grab.side_effect = [self.before]
                failure.side_effect = OSError("disk full")
                with self.assertRaises(OSError):
                    self.raise_now()
                self.tap.assert_not_called()
                failure.side_effect = None

    def test_timeout_after_redirect_is_uncertain_and_never_retried(self):
        self.info = controls("All-in")
        self.tap.side_effect = subprocess.TimeoutExpired("tap", 1)
        with self.assertRaises(actions.InputUncertain):
            self.raise_now(allin=True)
        self.tap.assert_called_once()

    def test_raise_and_bet_keep_separate_fresh_panel_frame(self):
        for label in ("Raise", "Bet"):
            with self.subTest(label=label):
                self.info = controls(label)
                self.grab.side_effect = [self.before, self.opened]
                self.tap.reset_mock()
                self.assertEqual(self.raise_now(), "raised via half=100")
                self.assertEqual(self.tap.call_count, 2)
                self.panel.assert_called_with("frame.png")
                self.assertEqual(self.grab.call_count % 2, 0)

    def test_preset_only_never_opens_new_slider_paths(self):
        self.panel.return_value = labelled(
            min=(10, 712, 1910),
            slider=(10, 949, 1187),
            pot=(300, 712, 1371),
            allin=(1000, 712, 1190),
        )
        with mock.patch.object(
            actions, "slider_plan", return_value=(1500, 210)
        ) as plan:
            self.raise_now(200, preset_only=True)
        plan.assert_not_called()
        self.swipe.assert_not_called()

    def test_ring_does_not_authorize_pre_action_controls(self):
        self.info = controls("Call Any")
        self.info["buttons"][0] = ("Check/Fold", 100, 2152)
        self.raise_now()
        self.tap.assert_not_called()

    def test_below_big_blind_does_not_open_panel(self):
        self.info = controls("Raise", "Check", call=0)
        self.info["bb"] = 5000
        self.raise_now(1511)
        self.assert_redirect("check", "mid")

    def test_preset_only_cover_target_cannot_shove_our_deeper_stack(self):
        self.info = controls("All-in", "Check", call=0)
        self.seats.return_value = {"ME": dict(stack=435000, stack_step=1000)}
        self.raise_now(4775, allin=True, preset_only=True)
        self.assert_redirect("check", "mid")

    def test_preset_only_matching_whole_stack_can_shove(self):
        self.info = controls("All-in")
        self.raise_now(1000, allin=True, preset_only=True)
        self.assert_redirect("allin", "right")

    def test_hard_cap_prevents_regular_raise_from_shoving_deeper_stack(self):
        self.info = controls("All-in", "Check", call=0)
        self.raise_now(600, max_amount=900)
        self.assert_redirect("check", "mid")

    def test_rounded_stack_upper_bound_must_be_below_twice_regular_target(self):
        self.info = controls("All-in", "Check", call=0)
        self.seats.return_value = {"ME": dict(stack=1000, stack_step=10)}
        self.raise_now(501)
        self.assert_redirect("check", "mid")

    def test_preset_only_read_right_amount_can_prove_shorter_cover(self):
        self.info = controls("All-in 4.78K")
        self.seats.return_value = {"ME": dict(stack=435000, stack_step=1000)}
        self.raise_now(4775, allin=True, preset_only=True)
        self.assert_redirect("allin", "right")

    def test_preset_only_conflicting_right_amounts_cannot_fall_back_to_hero_stack(self):
        self.info = controls("All-in 4.78K", "Check", call=0)
        self.info["buttons"].append(("10K", 750, 2152))
        self.seats.return_value = {"ME": dict(stack=4775, stack_step=1)}
        self.raise_now(4775, allin=True, preset_only=True)
        self.assert_redirect("check", "mid")

    def test_preset_only_rejects_unrelated_tiny_max(self):
        self.panel.return_value = labelled(max=(100, 712, 1190), half=(50, 712, 1551))
        result = self.raise_now(4775, allin=True, preset_only=True)
        self.assertNotIn("raised via", result)
        self.tap.assert_called_with(*self.panel.return_value["cancel"][1:3])
        self.swipe.assert_not_called()

    def test_preset_only_cover_accepts_preset_at_target_without_slider(self):
        self.panel.return_value = labelled(
            allin=(435000, 712, 1190), half=(4775, 712, 1551)
        )
        with mock.patch.object(actions, "slider_plan") as slider:
            self.assertEqual(
                self.raise_now(4775, allin=True, preset_only=True),
                "raised via half=4775",
            )
        slider.assert_not_called()

    def test_failed_redirect_delivery_cannot_report_success(self):
        self.info = controls("Call")
        self.tap.return_value = SimpleNamespace(returncode=1)
        with self.assertRaises(actions.InputUncertain):
            self.raise_now()
        self.tap.assert_called_once()

    def test_post_input_journal_failure_is_uncertain(self):
        self.info = controls("Call")
        self.session.history = mock.Mock()

        def emit(session, kind, **fields):
            if kind == "input_sent":
                raise OSError("journal full")

        self.event.side_effect = emit
        with self.assertRaises(actions.InputUncertain):
            self.raise_now()
        self.tap.assert_called_once()

    def test_panel_minimum_above_requested_target_only_cancels_confirmed_panel(self):
        self.panel.return_value = labelled(
            min=(5000, 712, 1910), half=(10000, 712, 1551)
        )
        result = self.raise_now(2000, minimum_amount=1000)
        self.assertEqual(result, "panel below minimum; cancelled")
        self.assertEqual(self.tap.call_count, 2)
        self.tap.assert_called_with(*self.panel.return_value["cancel"][1:3])
        redirect = [
            call
            for call in self.event.call_args_list
            if call.args[1] == "raise_redirected"
        ]
        self.assertEqual(redirect[0].kwargs["action"], "wait")
        self.assertEqual(redirect[0].kwargs["reason"], "below_panel_minimum")

    def test_panel_minimum_diagnostic_failure_after_open_is_uncertain(self):
        self.panel.return_value = labelled(
            min=(5000, 712, 1910), half=(10000, 712, 1551)
        )
        self.log.side_effect = OSError("log full")
        with self.assertRaises(actions.InputUncertain):
            self.raise_now(2000, minimum_amount=1000)
        self.tap.assert_called_once_with(*layout.BUTTONS["right"])

    def test_fresh_capture_failure_after_panel_open_is_uncertain(self):
        self.grab.side_effect = [self.before, OSError("capture failed")]
        with self.assertRaises(actions.InputUncertain):
            self.raise_now()
        self.tap.assert_called_once_with(*layout.BUTTONS["right"])

    def aa_frame(self, call=85950, step=1, stack=85800, stack_step=100):
        self.info = controls("Raise", f"Call {call}", call=call, step=step)
        self.seats.return_value = {
            "ME": dict(stack=stack, stack_step=stack_step, stack_exact=False)
        }

    def test_real_aa_call_covering_our_stack_calls(self):
        self.aa_frame()
        result = self.raise_now(98400, allin=True)
        self.assert_redirect("call", "mid")
        self.assertEqual(self.event.call_args.kwargs["reason"], "call_covers_stack")
        self.assertEqual(result, "raise unavailable -> call")

    def test_a_raise_target_with_the_call_covering_our_stack_also_calls(self):
        self.aa_frame()
        self.raise_now(150000)
        self.assert_redirect("call", "mid")

    def test_a_stack_that_may_exceed_the_call_still_opens_the_panel(self):
        self.aa_frame(stack=85900)
        self.raise_now(98400, allin=True)
        self.assertEqual(
            self.tap.call_args_list[0], mock.call(*layout.BUTTONS["right"])
        )

    def test_unproven_call_or_unread_stack_keeps_the_old_path(self):
        for frame in (dict(step=0), dict(stack=None, stack_step=0)):
            with self.subTest(**frame):
                self.aa_frame(**frame)
                self.grab.side_effect = [self.before, self.opened]
                self.tap.reset_mock()
                self.raise_now(98400, allin=True)
                self.assertEqual(
                    self.tap.call_args_list[0], mock.call(*layout.BUTTONS["right"])
                )
