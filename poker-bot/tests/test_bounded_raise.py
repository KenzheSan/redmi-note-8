"""A bounded raise never sends more than its separately approved hard cap."""

import unittest
from contextlib import ExitStack
from types import SimpleNamespace
from unittest import mock

from pokerbot.adapters import android
from pokerbot.adapters.vision import cards, image, table
from pokerbot.engine import actions, observations
from pokerbot.engine.state import HandState, SessionState
from pokerbot.poker import varied_lines
from tests.raise_fixtures import active_raise_frame, raise_frame_patch
from tests.test_raise_safety import labelled


class TestBoundedRaise(unittest.TestCase):
    def setUp(self):
        self.session = SessionState(hand=HandState(hole=("As", "Ad"), history_id=101))
        self.expected = (("As", "Ad"), ())
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)

        def patch(obj, name, **kwargs):
            return self.stack.enter_context(mock.patch.object(obj, name, **kwargs))

        self.grab = patch(android, "grab", return_value=SimpleNamespace())
        self.open = patch(actions, "tap", return_value=SimpleNamespace(returncode=0))
        self.tap = patch(actions, "tap_at", return_value=SimpleNamespace(returncode=0))
        self.swipe = patch(
            actions, "swipe_at", return_value=SimpleNamespace(returncode=0)
        )
        self.read_cards = patch(
            cards, "read_cards", return_value=(["As", "Ad"], [], [])
        )
        self.turn = patch(table, "our_turn", return_value=True)
        self.read_panel = patch(table, "read_panel")
        patch(table, "pre_button_selected", return_value=None)
        patch(image, "png_from")
        patch(actions.time, "sleep")
        patch(actions.storage, "keep_debug", return_value="debug/bounded.png")
        patch(cards, "hole_unchanged", return_value=False)
        patch(actions, "_hero_total", return_value=None)
        patch(actions, "_hero_seat", return_value={})
        self.stack.enter_context(raise_frame_patch())

    def raise_with(self, presets, target, cap, **kwargs):
        self.read_panel.return_value = labelled(**presets)
        return actions.do_raise(
            self.session, target, max_amount=cap, expected_cards=self.expected, **kwargs
        )

    def test_invalid_cap_or_conflicting_command_is_rejected_before_capture(self):
        cases = [(100, cap, False) for cap in (True, False, 0, -1, 100.0, "100")]
        cases += [(101, 100, False), (100, 100, True)]
        for target, cap, allin in cases:
            with self.subTest(target=target, cap=cap, allin=allin):
                result = self.raise_with({}, target, cap, allin=allin)
                self.assertIn("cancelled", result)
        self.grab.assert_not_called()
        self.open.assert_not_called()
        self.tap.assert_not_called()
        self.swipe.assert_not_called()

    def test_preset_overshoot_cannot_bypass_cap(self):
        presets = {"half": (80, 712, 1551), "pot": (120, 715, 1371)}
        self.assertEqual(self.raise_with(presets, 100, 100), "raised via half=80")
        self.assertEqual(self.tap.call_args.kwargs["max_actual_to"], 80)

    def test_free_only_bet_waits_if_fresh_frame_would_cost_chips(self):
        frame = active_raise_frame(label="Raise")
        frame["call"] = 46_200
        frame["buttons"][1] = ("Call 46.2K", 509, 2132)
        with mock.patch.object(observations, "read_frame_table", return_value=frame):
            result = self.raise_with(
                {}, 9487, 9987, block_bet_pot_bounds=(39950, 40099)
            )
        self.assertTrue(result.startswith("raise state changed; waiting;"))
        self.open.assert_not_called()
        self.tap.assert_not_called()

    def test_block_bet_records_the_fresh_refusal_before_checking(self):
        for pot, unread, label, reason in (
            (60_000, False, "raise", "block_bet_pot_mismatch"),
            (40_000, True, None, "right_button_unreadable"),
        ):
            with self.subTest(reason=reason):
                frame = active_raise_frame()
                frame.update(pot=pot, pot_step=100, call_known=True)
                if unread:
                    frame["buttons"].pop()
                order = mock.Mock()
                order.attach_mock(actions.storage.keep_debug, "save")
                order.attach_mock(self.open, "tap")
                with (
                    mock.patch.object(
                        observations, "read_frame_table", return_value=frame
                    ),
                    mock.patch.object(actions.events, "emit_history") as emit,
                ):
                    order.attach_mock(emit, "event")
                    result = self.raise_with(
                        {}, 9487, 9987, block_bet_pot_bounds=(39950, 40099)
                    )
                self.assertEqual(result, "raise unavailable -> check")
                self.assertEqual(
                    order.mock_calls,
                    [
                        mock.call.save("raise-redirected"),
                        mock.call.event(
                            self.session,
                            "raise_redirected",
                            label=label,
                            requested_to=9487,
                            allin=False,
                            action="check",
                            reason=reason,
                            shot="debug/bounded.png",
                        ),
                        mock.call.tap(self.session, "mid", action="check"),
                    ],
                )

    def test_block_bet_checks_if_fresh_pot_cannot_support_its_cap(self):
        frame = active_raise_frame()
        frame.update(pot=20_000, pot_step=100, call_known=True)
        with mock.patch.object(observations, "read_frame_table", return_value=frame):
            result = self.raise_with(
                {}, 9487, 9987, block_bet_pot_bounds=(39950, 40099)
            )
        self.assertEqual(result, "raise unavailable -> check")
        self.open.assert_called_once_with(self.session, "mid", action="check")
        self.tap.assert_not_called()

    def test_free_only_bet_accepts_fresh_pot_with_matching_rounding(self):
        frame = active_raise_frame()
        frame.update(pot=40_000, pot_step=100, call_known=True)
        with mock.patch.object(observations, "read_frame_table", return_value=frame):
            result = self.raise_with(
                {"small": (9487, 712, 1551)},
                9487,
                9987,
                block_bet_pot_bounds=(39950, 40099),
            )
        self.assertFalse(result.startswith("raise state changed; waiting;"))
        self.open.assert_called_once()

    def test_preset_cap_counts_rounded_label_upper_bound_inclusively(self):
        for upper, want in ((100, "pot=95"), (101, "half=80")):
            with self.subTest(upper=upper):
                presets = {
                    "half": (80, 712, 1551),
                    "pot": table.PanelPreset(95, 715, 1371, upper),
                }
                self.assertEqual(
                    self.raise_with(presets, 100, 100), f"raised via {want}"
                )

    def test_cap_never_uses_our_all_in_and_max_only_inside_the_cap(self):
        presets = {"half": (80, 712, 1551), "allin": (100, 712, 1190)}
        self.assertEqual(self.raise_with(presets, 100, 110), "raised via half=80")
        self.assertEqual(
            self.raise_with(presets, 110, 110), "panel no safe preset; cancelled"
        )
        for target in (100, 110):
            with self.subTest(target=target):
                presets = {"half": (80, 712, 1551), "max": (100, 712, 1190)}
                self.assertEqual(
                    self.raise_with(presets, target, 110), "raised via max=100"
                )
        presets = {
            "half": (80, 712, 1551),
            "max": table.PanelPreset(100, 712, 1190, 111),
        }
        self.assertEqual(self.raise_with(presets, 100, 110), "raised via half=80")

    def test_no_preset_below_cap_cancels(self):
        result = self.raise_with(
            {"half": (110, 712, 1551), "pot": (120, 715, 1371)}, 100, 100
        )
        self.assertEqual(result, "panel no safe preset; cancelled")
        self.assertEqual(self.tap.call_args.args[3], "cancel_raise")
        self.swipe.assert_not_called()

    def slider_presets(self):
        return {
            "min": table.PanelPreset(10000, 712, 1910, 10099),
            "slider": table.PanelPreset(10000, 949, 1187, 10099),
            "pot": (30000, 715, 1371),
            "allin": table.PanelPreset(204000, 712, 1190, 204999),
        }

    def test_slider_cap_includes_rounded_endpoints_pixel_error_and_drift(self):
        presets = self.slider_presets()
        upper = actions.slider_plan(20000, presets, presets["allin"]).upper
        self.assertGreater(upper, 20000)
        self.assertEqual(
            self.raise_with(presets, 20000, upper), "raised via slider=20000"
        )
        self.assertEqual(self.swipe.call_args.kwargs["max_actual_to"], upper)
        self.swipe.reset_mock()
        self.assertEqual(
            self.raise_with(presets, 20000, upper - 1), "raised via slider=19541"
        )
        self.assertLessEqual(self.swipe.call_args.kwargs["max_actual_to"], upper - 1)

    def test_slider_sends_the_aq_target_with_its_asymmetric_bounds(self):
        presets = {
            "min": (500, 712, 1910),
            "slider": (500, 949, 1187),
            "pot": (9000, 715, 1371),
            "allin": (20000, 712, 1190),
        }
        self.assertEqual(self.raise_with(presets, 5208, 5288), "raised via slider=5208")
        self.assertEqual(self.swipe.call_args.kwargs["min_actual_to"], 5108)
        self.assertEqual(self.swipe.call_args.kwargs["max_actual_to"], 5288)

    def test_slider_at_target_cap_slides_under_the_cap(self):
        self.assertEqual(
            self.raise_with(self.slider_presets(), 20000, 20000),
            "raised via slider=19047",
        )
        self.assertLessEqual(self.swipe.call_args.kwargs["max_actual_to"], 20000)
        self.assertGreaterEqual(self.swipe.call_args.kwargs["min_actual_to"], 18000)

    def test_three_bet_uses_the_previous_target_on_the_confirmed_panel(self):
        presets = {
            "min": (3000, 712, 1910),
            "slider": (3000, 949, 1187),
            "pot": (9000, 715, 1371),
            "max": (14200, 712, 1190),
        }
        self.assertEqual(
            self.raise_with(presets, 7100, 7100, minimum_amount=7000, fallback_to=7000),
            "raised via slider=6761",
        )
        self.open.assert_called_once()
        self.tap.assert_not_called()
        self.swipe.assert_called_once()
        self.assertEqual(self.swipe.call_args.kwargs["requested_to"], 7000)
        self.assertEqual(
            (
                self.swipe.call_args.kwargs["min_actual_to"],
                self.swipe.call_args.kwargs["max_actual_to"],
            ),
            (6648, 6864),
        )

    def test_three_bet_fallback_cancels_if_the_only_usable_preset_exceeds_the_cap(self):
        presets = {
            "min": (3000, 712, 1910),
            "pot": (9000, 715, 1371),
            "max": (14200, 712, 1190),
        }
        self.assertEqual(
            self.raise_with(presets, 7100, 7100, minimum_amount=7000, fallback_to=7000),
            "panel no safe preset; cancelled",
        )
        self.tap.assert_called_once()
        self.assertEqual(self.tap.call_args.args[3], "cancel_raise")
        self.swipe.assert_not_called()

    def test_fresh_short_hero_stack_reverts_before_an_allin_preset_is_considered(self):
        presets = {
            "min": (10000, 712, 1910),
            "pot": (15000, 715, 1371),
            "allin": (18000, 712, 1190),
        }
        with (
            mock.patch.object(actions, "_current_stack", return_value=(18000, 18000)),
            mock.patch.object(actions, "_hero_total", return_value=(18000, 18000)),
        ):
            self.assertEqual(
                self.raise_with(
                    presets, 20000, None, minimum_amount=15000, fallback_to=15000
                ),
                "raised via pot=15000",
            )
        self.tap.assert_called_once()
        self.assertEqual(self.tap.call_args.args[3], "raise")
        self.assertEqual(self.tap.call_args.kwargs["requested_to"], 15000)

    def test_increase_needs_a_cap_when_fresh_stack_remains_unread(self):
        presets = {
            "min": (12000, 712, 1910),
            "pot": (20000, 715, 1371),
            "allin": (24000, 712, 1190),
        }
        for cap, target, chosen in (
            (None, 15000, "raised via min=12000"),
            (21000, 20000, "raised via pot=20000"),
        ):
            with self.subTest(cap=cap):
                self.assertEqual(
                    self.raise_with(
                        presets, 20000, cap, minimum_amount=15000, fallback_to=15000
                    ),
                    chosen,
                )
                self.assertEqual(self.tap.call_args.kwargs["requested_to"], target)

    def test_rounded_preset_and_max_must_prove_the_increase_floor(self):
        for key in ("pot", "max"):
            presets = {
                "min": (12000, 712, 1910),
                "half": (12500, 712, 1551),
                key: table.PanelPreset(15000, 715, 1371, 15099),
            }
            if key == "pot":
                presets["allin"] = (32000, 712, 1190)
            for upper, target in ((15099, 14980), (15019, 15300)):
                with self.subTest(preset=key, upper=upper):
                    presets[key] = presets[key]._replace(max_amount=upper)
                    self.raise_with(
                        presets, 15300, 15500, minimum_amount=14980, fallback_to=14980
                    )
                    self.assertEqual(self.tap.call_args.kwargs["requested_to"], target)
                    if target == 15300:
                        self.assertEqual(
                            self.tap.call_args.kwargs["min_actual_to"], 14981
                        )

    def test_fresh_deeper_stack_caps_the_increased_target(self):
        presets = {
            "min": (10000, 712, 1910),
            "half": (16000, 715, 1551),
            "pot": (20000, 715, 1371),
            "allin": (33000, 712, 1190),
        }
        with mock.patch.object(actions, "_current_stack", return_value=(33000, 33100)):
            self.assertEqual(
                self.raise_with(
                    presets, 20000, None, minimum_amount=15000, fallback_to=15000
                ),
                "raised via half=16000",
            )
        self.assertEqual(self.tap.call_args.kwargs["requested_to"], 16500)

    def test_increased_three_bet_checks_other_slider_positions_before_reverting(self):
        presets = {
            "min": (3000, 712, 1910),
            "slider": (3000, 949, 1187),
            "pot": (9000, 715, 1371),
            "max": (14600, 712, 1190),
        }
        self.raise_with(presets, 7300, 7300, minimum_amount=7000, fallback_to=7000)
        self.swipe.assert_called_once()
        sent = self.swipe.call_args.kwargs
        self.assertEqual(sent["requested_to"], 7300)
        self.assertGreaterEqual(sent["min_actual_to"], 7000)
        self.assertLessEqual(sent["max_actual_to"], 7300)

    def test_three_bet_fallback_still_checks_the_panel_minimum_with_no_fresh_bb(self):
        presets = {
            "min": table.PanelPreset(7050, 712, 1910, 7130),
            "pot": (9000, 715, 1371),
            "max": (14200, 712, 1190),
        }
        self.assertEqual(
            self.raise_with(presets, 7100, 7100, minimum_amount=7000, fallback_to=7000),
            "panel below minimum; cancelled",
        )
        self.assertEqual(self.tap.call_args.args[3], "cancel_raise")
        self.swipe.assert_not_called()

    def test_none_keeps_legacy_preset_overshoot_and_max_shortcut(self):
        self.assertEqual(
            self.raise_with(
                {"half": (80, 712, 1551), "pot": (120, 715, 1371)}, 100, None
            ),
            "raised via pot=120",
        )
        self.assertEqual(
            self.raise_with(
                {"half": (80, 712, 1551), "max": (100, 712, 1190)}, 100, None
            ),
            "raised via max=100",
        )

    def test_cap_preserves_fresh_cards_and_confirmed_panel_checks(self):
        self.read_cards.return_value = (["Ks", "Kd"], [], [])
        self.assertIn(
            "state changed", self.raise_with({"half": (80, 712, 1551)}, 100, 100)
        )
        self.open.assert_not_called()
        self.read_cards.return_value = (["As", "Ad"], [], [])
        self.assertIn(
            "panel not confirmed", self.raise_with({"half": (80, 712, 1551)}, 100, 100)
        )
        self.tap.assert_not_called()
        self.swipe.assert_not_called()

    def test_varied_ak_limit_rejects_160k_max_and_105k_half_pot(self):
        hole, board = ["Ac", "Kd"], ["6h", "Ah", "2d"]
        self.expected = (tuple(hole), tuple(board))
        self.read_cards.return_value = (hole, board, [])
        policy = varied_lines.evaluate(
            dict(
                hole=hole,
                board=board,
                call=0,
                call_known=True,
                blocked=False,
                pot_low=209500,
                eff=159500,
                eff_low=159500,
                opponents=["TR", "BR"],
                attempted=False,
                villain="nit",
            ),
            dict(action="allin", amount=159500, max_amount=None),
        )
        self.assertEqual(policy["max_amount"], 53166)
        presets = {
            "half": (105000, 712, 1551),
            "pot": (210000, 715, 1371),
            "max": (160000, 712, 1190),
        }
        result = self.raise_with(presets, policy["amount"], policy["max_amount"])
        self.assertEqual(result, "panel no safe preset; cancelled")
        self.assertEqual(self.tap.call_args.args[3], "cancel_raise")
        self.swipe.assert_not_called()
        self.tap.reset_mock()
        presets["half"] = table.PanelPreset(50000, 712, 1551, 50499)
        self.assertEqual(
            self.raise_with(presets, policy["amount"], policy["max_amount"]),
            "raised via half=50000",
        )
        self.assertEqual(self.tap.call_args.kwargs["max_actual_to"], 50499)
        self.assertEqual(self.tap.call_args.kwargs["min_actual_to"], 49501)
