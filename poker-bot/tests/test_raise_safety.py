"""A raise is a bounded command tied to one hand, never an arbitrary open panel."""

import unittest
from dataclasses import replace
from types import SimpleNamespace
from unittest import mock

from pokerbot.adapters import android
from pokerbot.adapters import logging as logger
from pokerbot.adapters.vision import cards as card_vision
from pokerbot.adapters.vision import image as screen_image
from pokerbot.adapters.vision import layout
from pokerbot.adapters.vision import table as table_vision
from pokerbot.engine import actions, loop, observations, turn_execution
from pokerbot.engine.state import HandState, SessionState
from pokerbot.engine.turn_policies import TurnDecision
from pokerbot.poker import strategy
from tests.raise_fixtures import patch_raise_frame
from tests.test_parsing import REAL_PANEL, TABLE_HEADER

CANCEL = (None, 712, 2120)
LABELLED_PANEL = {"items": TABLE_HEADER + REAL_PANEL, "buttons": []}
REAL_CANCEL = table_vision.panel_from_items(REAL_PANEL)["cancel"]


def labelled(**presets):
    return {**presets, "cancel": CANCEL}


class TestRaiseSafety(unittest.TestCase):
    def setUp(self):
        patch_raise_frame(self)
        self.session = SessionState(hand=HandState(hole=("As", "Ad"), history_id=101))

    def test_unowned_panel_is_cancelled_without_confirmation(self):
        with (
            mock.patch.object(table_vision, "panel_open", return_value=True),
            mock.patch.object(table_vision, "our_turn", return_value=True),
            mock.patch.object(
                actions, "tap_at", return_value=SimpleNamespace(returncode=0)
            ) as tap,
            mock.patch.object(logger, "log"),
        ):
            self.assertTrue(
                actions.handle_open_panel(
                    self.session, SimpleNamespace(), LABELLED_PANEL
                )
            )
        self.assertEqual(
            tap.call_args.args,
            (self.session, REAL_CANCEL.x, REAL_CANCEL.y, "cancel_raise"),
        )

    def test_cancel_does_not_leave_an_unsubmitted_preflop_raise_as_aggressor(self):
        for previous in (False, True):
            with (
                self.subTest(previous=previous),
                mock.patch.multiple(
                    self.session.hand, aggressor=True, raise_aggressor_before=previous
                ),
                mock.patch.object(table_vision, "panel_open", return_value=True),
                mock.patch.object(
                    actions, "tap_at", return_value=SimpleNamespace(returncode=0)
                ),
                mock.patch.object(logger, "log"),
            ):
                actions.handle_open_panel(
                    self.session, SimpleNamespace(), LABELLED_PANEL
                )
                self.assertEqual(self.session.hand.aggressor, previous)
                self.assertIsNone(self.session.hand.raise_aggressor_before)

    def cancelled(self, why, board, call):
        """The hand after a raise reported as sent whose panel was then cancelled."""
        session = SessionState()
        with (
            mock.patch.object(
                turn_execution.actions, "do_raise", return_value="raised via pot=42000"
            ),
            mock.patch.object(table_vision, "panel_open", return_value=True),
            mock.patch.object(
                actions, "tap_at", return_value=SimpleNamespace(returncode=0)
            ),
            mock.patch.object(turn_execution.time, "sleep"),
            mock.patch.object(logger, "log"),
            mock.patch.object(logger, "safe_log"),
        ):
            turn_execution.execute(
                session,
                SimpleNamespace(dry_run=False),
                (),
                ["Js", "Th"],
                board,
                {"pot": 60000, "call": call},
                TurnDecision("raise", why, 42000),
                button="right",
                final="raise",
                call=call,
                bb=5000,
                eff=None,
                raise_checks_freshness=False,
                float_applied=False,
            )
            sent = replace(session.hand)
            actions.handle_open_panel(session, SimpleNamespace(), LABELLED_PANEL)
        return sent, session.hand

    def test_cancel_forgets_a_three_bet_that_was_not_made(self):
        sent, hand = self.cancelled("JTs CO 3bet", [], 15000)
        self.assertTrue(sent.reraised_preflop)
        self.assertFalse(hand.reraised_preflop)
        self.assertFalse(hand.aggressor)

    def test_cancel_forgets_a_flop_bet_that_was_not_made(self):
        board = ["Td", "Kh", "4s"]
        why = "pair_mid flop dry vs2" + strategy.SECOND_PAIR_BET
        sent, hand = self.cancelled(why, board, 0)
        self.assertEqual(sent.second_pair_board, tuple(board))
        self.assertEqual(sent.bet_delivered_board, tuple(board))
        self.assertIsNone(hand.second_pair_board)
        self.assertIsNone(hand.bet_delivered_board)
        self.assertEqual(hand.raised_board, tuple(board))

    def test_cancel_after_a_reported_raise_restores_the_preflop_call(self):
        for result in ("raised via pot=42000", "raise input unconfirmed; waiting"):
            session = SessionState()
            session.hand.called_preflop_to = (11000, 1)
            with (
                self.subTest(result=result),
                mock.patch.object(
                    turn_execution.actions, "do_raise", return_value=result
                ),
                mock.patch.object(table_vision, "panel_open", return_value=True),
                mock.patch.object(
                    actions, "tap_at", return_value=SimpleNamespace(returncode=0)
                ),
                mock.patch.object(logger, "log"),
                mock.patch.object(logger, "safe_log"),
            ):
                turn_execution.execute(
                    session,
                    SimpleNamespace(dry_run=False),
                    {},
                    ["Qh", "Qd"],
                    [],
                    {"call": 14000, "call_step": 1},
                    TurnDecision("raise", "QQ BTN 3bet", 42000),
                    button=None,
                    final="raise",
                    call=3000,
                    bb=1000,
                    eff=None,
                    raise_checks_freshness=False,
                    float_applied=False,
                )
                self.assertIsNone(session.hand.called_preflop_to)
                actions.handle_open_panel(session, SimpleNamespace(), LABELLED_PANEL)
                self.assertFalse(session.hand.aggressor)
                self.assertEqual(session.hand.called_preflop_to, (11000, 1))

    def test_oversized_preset_and_unknown_all_in_are_not_selected(self):
        cases = [
            (
                100,
                False,
                labelled(pot=(5000, 715, 1371), allin=(9000, 712, 1190)),
            ),
            (100, True, labelled(pot=(100, 715, 1371), half=(50, 711, 1552))),
            (100, True, labelled(allin=(None, 712, 1190), pot=(5000, 715, 1371))),
            (100, True, labelled(allin=(5000, 712, 1190), pot=(5000, 715, 1371))),
        ]
        for target, allin, presets in cases:
            with (
                self.subTest(target=target, allin=allin, presets=presets),
                mock.patch.object(
                    actions, "tap", return_value=SimpleNamespace(returncode=0)
                ),
                mock.patch.object(android, "grab", return_value=SimpleNamespace()),
                mock.patch.object(
                    card_vision, "read_cards", return_value=(["As", "Ad"], [], [])
                ),
                mock.patch.object(table_vision, "our_turn", return_value=True),
                mock.patch.object(screen_image, "png_from"),
                mock.patch.object(table_vision, "read_panel", return_value=presets),
                mock.patch.object(table_vision, "panel_open", return_value=True),
                mock.patch.object(
                    actions, "tap_at", return_value=SimpleNamespace(returncode=0)
                ) as tap,
                mock.patch.object(loop.time, "sleep"),
            ):
                result = actions.do_raise(
                    self.session, target, allin=allin, expected_cards=(("As", "Ad"), ())
                )
            self.assertEqual(result, "panel no safe preset; cancelled")
            self.assertTrue(
                all(c.args[3] == "cancel_raise" for c in tap.call_args_list)
            )

    def test_normal_raise_selects_nearest_preset_up_to_overshoot_limit(self):
        presets = {
            "pot": (55, 715, 1371),
            "half": (38, 711, 1552),
            "allin": (100, 712, 1190),
        }
        for target, want in ((50, (715, 1371)), (30, (711, 1552))):
            with self.subTest(target=target):
                self.assertEqual(self.raise_tap(presets, target), want)

    def test_live_three_quarter_pot_bet_rounds_up_to_pot(self):
        presets = {
            "half": (6000, 711, 1552),
            "pot": (12000, 715, 1371),
            "allin": (200000, 712, 1190),
        }
        self.assertEqual(self.raise_tap(presets, 8962), (715, 1371))
        presets["min"] = table_vision.PanelPreset(2000, 700, 1700, 2099)
        self.assertEqual(self.raise_tap(presets, 4000), (711, 1552))

    def test_rounding_up_never_reaches_the_all_in_amount(self):
        presets = {
            "pot": (100, 715, 1371),
            "half": (60, 711, 1552),
            "allin": (100, 712, 1190),
        }
        self.assertEqual(self.raise_tap(presets, 80), (711, 1552))

    def test_rounded_all_in_label_matches_rounded_depth_within_one_percent(self):
        for preset, want in (
            (table_vision.PanelPreset(6130, 712, 1190, 6139), "allin"),
            (table_vision.PanelPreset(12300, 712, 1190, 12349), "cancel_raise"),
        ):
            with (
                self.subTest(preset=preset),
                mock.patch.object(
                    actions, "tap", return_value=SimpleNamespace(returncode=0)
                ),
                mock.patch.object(android, "grab", return_value=SimpleNamespace()),
                mock.patch.object(
                    card_vision, "read_cards", return_value=(["As", "Ad"], [], [])
                ),
                mock.patch.object(table_vision, "our_turn", return_value=True),
                mock.patch.object(table_vision, "panel_open", return_value=True),
                mock.patch.object(screen_image, "png_from"),
                mock.patch.object(
                    table_vision,
                    "read_panel",
                    return_value=labelled(allin=preset, half=(3000, 711, 1552)),
                ),
                mock.patch.object(
                    actions, "tap_at", return_value=SimpleNamespace(returncode=0)
                ) as tap,
                mock.patch.object(loop.time, "sleep"),
            ):
                actions.do_raise(
                    self.session, 6125, allin=True, expected_cards=(("As", "Ad"), ())
                )
            self.assertEqual(tap.call_args.args[3], want)

    def raise_tap(self, presets, target):
        with (
            mock.patch.object(
                actions, "tap", return_value=SimpleNamespace(returncode=0)
            ),
            mock.patch.object(android, "grab", return_value=SimpleNamespace()),
            mock.patch.object(
                card_vision, "read_cards", return_value=(["As", "Ad"], [], [])
            ),
            mock.patch.object(table_vision, "our_turn", return_value=True),
            mock.patch.object(table_vision, "panel_open", return_value=True),
            mock.patch.object(screen_image, "png_from"),
            mock.patch.object(
                table_vision, "read_panel", return_value=labelled(**presets)
            ),
            mock.patch.object(
                actions, "tap_at", return_value=SimpleNamespace(returncode=0)
            ) as tap,
            mock.patch.object(loop.time, "sleep"),
        ):
            actions.do_raise(self.session, target, expected_cards=(("As", "Ad"), ()))
        self.assertEqual(tap.call_args.args[3], "raise")
        return tap.call_args.args[1:3]

    def test_available_presets_do_not_prove_the_current_selected_amount(self):
        with (
            mock.patch.object(table_vision, "panel_open", return_value=True),
            mock.patch.object(table_vision, "our_turn", return_value=True),
            mock.patch.object(
                actions, "tap_at", return_value=SimpleNamespace(returncode=0)
            ) as tap,
            mock.patch.object(logger, "log"),
        ):
            actions.handle_open_panel(self.session, SimpleNamespace(), LABELLED_PANEL)
        self.assertEqual(tap.call_args.args[3], "cancel_raise")

    def test_unknown_cards_or_failed_open_never_submit_a_preset(self):
        for cards, returncode in ((None, 0), ((("As", "Ad"), ()), 1)):
            with (
                self.subTest(cards=cards, returncode=returncode),
                mock.patch.object(
                    actions, "tap", return_value=SimpleNamespace(returncode=returncode)
                ),
                mock.patch.object(
                    android, "grab", return_value=SimpleNamespace()
                ) as grab,
                mock.patch.object(
                    card_vision, "read_cards", return_value=(["As", "Ad"], [], [])
                ),
                mock.patch.object(table_vision, "our_turn", return_value=True),
                mock.patch.object(actions, "tap_at") as tap,
                mock.patch.object(loop.time, "sleep"),
            ):
                self.assertNotIn(
                    "raised via",
                    actions.do_raise(self.session, 100, expected_cards=cards),
                )
            if cards is None:
                grab.assert_not_called()
            else:
                grab.assert_called_once()
            tap.assert_not_called()

    def test_panel_must_be_observed_before_any_size_is_selected(self):
        with (
            mock.patch.object(
                actions, "tap", return_value=SimpleNamespace(returncode=0)
            ),
            mock.patch.object(android, "grab", return_value=SimpleNamespace()),
            mock.patch.object(
                card_vision, "read_cards", return_value=(["As", "Ad"], [], [])
            ),
            mock.patch.object(table_vision, "our_turn", return_value=True),
            mock.patch.object(table_vision, "panel_open", return_value=False),
            mock.patch.object(screen_image, "png_from"),
            mock.patch.object(table_vision, "pre_button_selected", return_value=None),
            mock.patch.object(
                table_vision, "read_panel", return_value={"min": (20, 713, 1911)}
            ),
            mock.patch.object(
                actions.storage, "keep_debug", return_value="debug/x.png"
            ),
            mock.patch.object(actions, "tap_at") as tap,
            mock.patch.object(loop.time, "sleep"),
        ):
            self.assertNotIn(
                "raised via",
                actions.do_raise(self.session, 100, expected_cards=(("As", "Ad"), ())),
            )
        tap.assert_not_called()

    def test_turn_is_checked_before_opening_panel_not_under_its_overlay(self):
        before = SimpleNamespace(name="before")
        panel = SimpleNamespace(name="panel")
        state = {"opened": False}

        def open_panel(*args, **kwargs):
            state["opened"] = True
            return SimpleNamespace(returncode=0)

        def current_frame():
            return panel if state["opened"] else before

        with (
            mock.patch.object(actions, "tap", side_effect=open_panel),
            mock.patch.object(android, "grab", side_effect=current_frame),
            mock.patch.object(
                card_vision,
                "read_cards",
                return_value=(["As", "Ad"], [], []),
            ),
            mock.patch.object(
                table_vision, "our_turn", side_effect=lambda frame: frame is before
            ) as our_turn,
            mock.patch.object(
                table_vision, "panel_open", side_effect=lambda frame: frame is panel
            ),
            mock.patch.object(screen_image, "png_from"),
            mock.patch.object(
                table_vision,
                "read_panel",
                return_value=labelled(min=(100, 713, 1911), pot=(200, 715, 1371)),
            ),
            mock.patch.object(
                actions, "tap_at", return_value=SimpleNamespace(returncode=0)
            ) as tap,
            mock.patch.object(loop.time, "sleep"),
        ):
            result = actions.do_raise(
                self.session, 100, expected_cards=(("As", "Ad"), ())
            )

        self.assertEqual(result, "raised via min=100")
        self.assertEqual(our_turn.call_args_list, [mock.call(before)])
        self.assertEqual(tap.call_args.args[3], "raise")

    def test_stale_turn_does_not_open_raise_panel(self):
        with (
            mock.patch.object(android, "grab", return_value=SimpleNamespace()),
            mock.patch.object(
                card_vision, "read_cards", return_value=(["As", "Ad"], [], [])
            ),
            mock.patch.object(table_vision, "our_turn", return_value=False),
            mock.patch.object(
                observations,
                "read_frame_table",
                return_value={
                    "items": TABLE_HEADER,
                    "buttons": [("Check", 132, 2132), ("Fold", 146, 2159)],
                },
            ),
            mock.patch.object(actions, "tap") as tap,
            mock.patch.object(screen_image, "png_from") as png,
            mock.patch.object(
                actions.storage, "keep_debug", return_value="debug/x.png"
            ),
        ):
            result = actions.do_raise(
                self.session, 100, expected_cards=(("As", "Ad"), ())
            )

        self.assertEqual(result, "raise state changed; waiting; shot debug/x.png")
        png.assert_called_once()
        tap.assert_not_called()

    def test_rounded_preset_uses_its_upper_bound(self):
        items = [
            {"t": "Pot 100%", "x": 598, "y": 1343, "w": 231, "h": 54},
            {"t": "5K", "x": 683, "y": 1409, "w": 60, "h": 43},
            {"t": "Min", "x": 671, "y": 1889, "w": 82, "h": 41},
            {"t": "1.2K", "x": 682, "y": 1949, "w": 63, "h": 44},
            {"t": "Отмена", "x": 619, "y": 2098, "w": 186, "h": 44},
        ]
        for target in (800, 810):
            with (
                self.subTest(target=target),
                mock.patch.object(
                    actions, "tap", return_value=SimpleNamespace(returncode=0)
                ),
                mock.patch.object(android, "grab", return_value=SimpleNamespace()),
                mock.patch.object(table_vision, "panel_open", return_value=True),
                mock.patch.object(table_vision, "our_turn", return_value=True),
                mock.patch.object(
                    card_vision, "read_cards", return_value=(["As", "Ad"], [], [])
                ),
                mock.patch.object(screen_image, "png_from"),
                mock.patch.object(android, "ocr", return_value=items),
                mock.patch.object(
                    actions, "tap_at", return_value=SimpleNamespace(returncode=0)
                ) as tap,
                mock.patch.object(loop.time, "sleep"),
            ):
                actions.do_raise(
                    self.session, target, expected_cards=(("As", "Ad"), ())
                )
            self.assertEqual(
                tap.call_args.args[3], "cancel_raise" if target == 800 else "raise"
            )

    def test_fractional_preset_upper_bound_rounds_up(self):
        items = [
            {"t": "Min", "x": 671, "y": 1889, "w": 82, "h": 41},
            {"t": "37.49", "x": 682, "y": 1949, "w": 63, "h": 44},
        ]
        with mock.patch.object(android, "ocr", return_value=items):
            self.assertEqual(table_vision.read_panel("unused")["min"].max_amount, 38)

    def test_felt_between_hole_cards_may_change_under_the_panel(self):
        y = layout.HOLE_Y[0] + 10
        felt = layout.HOLE_LEFT[0] + layout.HOLE_W + 20
        result, _ = self._raise_with_panel_frame(
            self._frame(shade_from=579, mark=(felt, y))
        )
        self.assertEqual(result, "raised via pot=48700")

    def _frame(self, shade_from=None, mark=None):
        w, h = layout.SCREEN_SIZE
        data = bytearray(b"\xff" * (w * h * 4))
        x0, y0, x1, y1 = layout.TABLE_SAMPLE
        for y in range(y0, y1 + 1):
            for x in range(x0, x1 + 1):
                i = (y * w + x) * 4
                data[i : i + 3] = bytes((0, 136, 95))
        y0, y1 = layout.HOLE_Y
        if shade_from is not None:
            for y in range(y0, y1):
                for x in range(shade_from, w):
                    i = (y * w + x) * 4
                    data[i : i + 3] = b"\xb0\xb0\xb0"
        if mark is not None:
            i = (mark[1] * w + mark[0]) * 4
            data[i : i + 3] = b"\x00\x00\x00"
        return screen_image.Screen(bytes(data), w, h, 0)

    def _raise_with_panel_frame(self, panel, before=None):
        before = self._frame() if before is None else before
        state = {"opened": False}

        def open_panel(*args, **kwargs):
            state["opened"] = True
            return SimpleNamespace(returncode=0)

        def read(frame, templates):
            if frame is before:
                return ["Ad", "Kh"], [], []
            return ["Ad", "?h"], [], [{"crop": None}]

        with (
            mock.patch.object(actions, "tap", side_effect=open_panel),
            mock.patch.object(
                android,
                "grab",
                side_effect=lambda: panel if state["opened"] else before,
            ),
            mock.patch.object(card_vision, "read_cards", side_effect=read),
            mock.patch.object(table_vision, "our_turn", return_value=True),
            mock.patch.object(table_vision, "panel_open", return_value=True),
            mock.patch.object(screen_image, "png_from"),
            mock.patch.object(
                actions.storage, "keep_debug", return_value="debug/x.png"
            ),
            mock.patch.object(
                table_vision,
                "read_panel",
                return_value=labelled(
                    pot=(48700, 713, 1371), allin=(500000, 712, 1190)
                ),
            ),
            mock.patch.object(
                actions, "tap_at", return_value=SimpleNamespace(returncode=0)
            ) as tap,
            mock.patch.object(loop.time, "sleep"),
        ):
            result = actions.do_raise(
                self.session, 56100, expected_cards=(("Ad", "Kh"), ())
            )
        self.opened = state["opened"]
        return result, tap

    def test_covered_input_frame_opens_no_panel(self):
        w, h = layout.SCREEN_SIZE
        covered = screen_image.Screen(b"\xff" * (w * h * 4), w, h, 0)
        result, tap = self._raise_with_panel_frame(self._frame(), before=covered)
        self.assertEqual(result, actions.FELT_COVERED)
        self.assertFalse(self.opened)
        tap.assert_not_called()

    def test_panel_shadow_over_right_hole_card_does_not_cancel_the_raise(self):
        result, tap = self._raise_with_panel_frame(self._frame(shade_from=579))

        self.assertEqual(result, "raised via pot=48700")
        self.assertEqual(tap.call_args.args[3], "raise")

    def test_changed_uncovered_hole_pixels_still_cancel_the_raise(self):
        y = layout.HOLE_Y[0] + 10
        for x in (layout.HOLE_LEFT[0] + 5, layout.PANEL_SHADOW_LEFT - 1):
            with self.subTest(x=x):
                result, tap = self._raise_with_panel_frame(
                    self._frame(shade_from=579, mark=(x, y))
                )
                self.assertTrue(result.startswith("panel cards changed; cancelled"))
                self.assertEqual(tap.call_args.args[3], "cancel_raise")


def exact(amount, x=712, y=1910):
    return table_vision.PanelPreset(amount, x, y, amount)


class TestSlider(unittest.TestCase):
    """Live 2026-10-26: releasing the slider thumb sends the bet at once, so the size is proven
    before the swipe from the panel's own Min and top labels."""

    def setUp(self):
        patch_raise_frame(self)
        self.session = SessionState(hand=HandState(hole=("As", "Ad"), history_id=101))

    def test_finger_position_matches_live_bets(self):
        self.assertEqual(table_vision.slider_finger_y(10000, 400, 40100), 1624)
        self.assertEqual(table_vision.slider_finger_y(3000, 200, 37500), 1775)
        self.assertAlmostEqual(table_vision.slider_amount(1775, 200, 37500), 3000, -1)

    def test_plan_logs_a_proven_upper_bound(self):
        top = table_vision.PanelPreset(37500, 712, 1190, 37599)
        plan = actions.slider_plan(3000, self.panel(allin=top), top)
        self.assertEqual(plan.finger_y, 1775)
        self.assertGreaterEqual(plan.upper, 3000)
        self.assertLessEqual(plan.upper, 3000 * (1 + actions.SLIDER_MAX_ERROR))

    def test_unproven_scale_or_unsafe_move_has_no_slider(self):
        top = exact(37500, y=1190)
        cases = {
            "rounded Min": (
                3000,
                {"min": table_vision.PanelPreset(200, 712, 1910, 299)},
            ),
            "no Min": (3000, {"min": None}),
            "thumb not proven at Min": (3000, {"slider": exact(450, x=949, y=1187)}),
            "unread thumb amount": (3000, {"slider": None}),
            "not above Min": (200, {}),
            "near the whole stack": (34000, {}),
            "too short a move": (230, {}),
        }
        for name, (target, changes) in cases.items():
            with self.subTest(name):
                panel = self.panel()
                for key, value in changes.items():
                    if value is None:
                        panel.pop(key)
                    else:
                        panel[key] = value
                self.assertIsNone(actions.slider_plan(target, panel, top))
        self.assertIsNone(actions.slider_plan(3000, self.panel(), None))

    def test_rounded_k_table_min_counts_its_error_instead_of_blocking(self):
        rounded = table_vision.PanelPreset(10000, 712, 1910, 10099)
        panel = self.panel(
            min=rounded, slider=table_vision.PanelPreset(10000, 949, 1187, 10099)
        )
        top = table_vision.PanelPreset(204000, 712, 1190, 204999)
        plan = actions.slider_plan(20000, panel, top)
        self.assertEqual(
            plan.finger_y, table_vision.slider_finger_y(20000, 10000, 204000)
        )
        self.assertGreaterEqual(plan.upper, 20000)
        self.assertLessEqual(plan.upper, 20000 * (1 + actions.SLIDER_MAX_ERROR))

    def test_a_coarse_min_or_a_different_thumb_label_blocks_the_slider(self):
        top = table_vision.PanelPreset(204000, 712, 1190, 204999)
        coarse = table_vision.PanelPreset(10000, 712, 1910, 14999)
        panel = self.panel(
            min=coarse, slider=table_vision.PanelPreset(10000, 949, 1187, 14999)
        )
        self.assertIsNone(actions.slider_plan(20000, panel, top))
        moved = self.panel(
            min=table_vision.PanelPreset(10000, 712, 1910, 10099),
            slider=table_vision.PanelPreset(12000, 949, 1187, 12099),
        )
        self.assertIsNone(actions.slider_plan(20000, moved, top))

    def test_rounded_top_label_may_not_overshoot_past_the_tolerance(self):
        rounded_top = table_vision.PanelPreset(1200, 712, 1190, 1299)
        panel = self.panel(min=exact(40), slider=exact(40, x=949, y=1187))
        self.assertIsNone(actions.slider_plan(600, panel, rounded_top))
        self.assertIsNotNone(actions.slider_plan(600, panel, exact(1200, y=1190)))

    def test_unread_top_amount_cancels_instead_of_crashing(self):
        for key in ("allin", "max"):
            with self.subTest(key=key):
                panel = self.panel()
                panel.pop("allin")
                panel[key] = table_vision.PanelPreset(None, 712, 1190, None)
                result, tap, swipe = self.raise_with(panel, 500)
                swipe.assert_not_called()
                self.assertEqual(result, "panel no safe preset; cancelled")
                self.assertEqual(tap.call_args.args[3], "cancel_raise")

    def raise_with(self, presets, target, swipe_result=None, **raise_options):
        with (
            mock.patch.object(
                actions, "tap", return_value=SimpleNamespace(returncode=0)
            ),
            mock.patch.object(android, "grab", return_value=SimpleNamespace()),
            mock.patch.object(
                card_vision, "read_cards", return_value=(["As", "Ad"], [], [])
            ),
            mock.patch.object(table_vision, "our_turn", return_value=True),
            mock.patch.object(screen_image, "png_from"),
            mock.patch.object(table_vision, "read_panel", return_value=presets),
            mock.patch.object(
                actions, "tap_at", return_value=SimpleNamespace(returncode=0)
            ) as tap,
            mock.patch.object(
                android,
                "swipe",
                return_value=SimpleNamespace(returncode=0),
                side_effect=swipe_result,
            ) as swipe,
            mock.patch.object(loop.time, "sleep"),
        ):
            result = actions.do_raise(
                self.session, target, expected_cards=(("As", "Ad"), ()), **raise_options
            )
        return result, tap, swipe

    def panel(self, **extra):
        presets = dict(
            min=exact(200),
            slider=exact(200, x=949, y=1187),
            plus2=(600, 709, 1729),
            half=(450, 712, 1551),
            pot=(900, 715, 1371),
            allin=exact(37500, y=1190),
        )
        presets.update(extra)
        return labelled(**presets)

    def test_size_between_presets_uses_the_slider(self):
        result, tap, swipe = self.raise_with(self.panel(), 3000)
        x, y = layout.PANEL_CONFIRM
        swipe.assert_called_once_with(x, y, x, 1775, layout.SLIDER_SWIPE_MS)
        tap.assert_not_called()
        self.assertEqual(result, "raised via slider=3000")
        self.assertFalse(self.session.hand.raise_panel_pending)

    def test_value_floor_rejects_the_tiny_preset_when_the_slider_is_unproven(self):
        panel = labelled(
            min=exact(10000),
            plus2=exact(15000, y=1729),
            pot=exact(79950, y=1371),
            allin=exact(251500, y=1190),
        )
        result, tap, swipe = self.raise_with(panel, 61212, minimum_amount=55090)
        self.assertEqual(result, "raised via pot=79950")
        self.assertEqual(tap.call_args.kwargs["actual_to"], 79950)
        swipe.assert_not_called()

    def test_value_floor_cancels_when_only_tiny_presets_are_available(self):
        panel = labelled(
            min=exact(10000),
            plus2=exact(15000, y=1729),
            allin=exact(251500, y=1190),
        )
        result, tap, swipe = self.raise_with(panel, 61212, minimum_amount=55090)
        self.assertEqual(result, "panel no safe preset; cancelled")
        self.assertEqual(tap.call_args.args[3], "cancel_raise")
        swipe.assert_not_called()

    def test_slider_lower_error_bound_must_cover_the_minimum_too(self):
        result, tap, swipe = self.raise_with(self.panel(), 3000, minimum_amount=2999)
        self.assertEqual(result, "panel no safe preset; cancelled")
        swipe.assert_not_called()
        self.assertEqual(tap.call_args.args[3], "cancel_raise")

    def test_a_skipped_slider_records_the_labels_it_read(self):
        panel = self.panel(
            min=table_vision.PanelPreset(10000, 712, 1910, 10999),
            slider=table_vision.PanelPreset(10000, 949, 1187, 10999),
            half=(47500, 712, 1551),
            pot=(95000, 715, 1371),
            allin=table_vision.PanelPreset(978000, 712, 1190, 978999),
        )
        with mock.patch.object(actions.events, "emit_history") as emit:
            result, _, swipe = self.raise_with(panel, 52500)
        swipe.assert_not_called()
        self.assertEqual(result, "raised via half=47500")
        emit.assert_called_once_with(
            self.session,
            "slider_skipped",
            min=[10000, 10999],
            thumb=[10000, 10999],
            top=[978000, 978999],
        )

    def test_a_preset_within_five_percent_wins_over_the_slider(self):
        result, tap, swipe = self.raise_with(self.panel(), 930)
        swipe.assert_not_called()
        self.assertEqual(tap.call_args.args[1:4], (715, 1371, "raise"))
        self.assertEqual(result, "raised via pot=900")

    def test_near_shove_size_never_slides_toward_all_in(self):
        result, tap, swipe = self.raise_with(self.panel(), 34000)
        self.assertEqual(result, "raised via slider=33750")
        plan = actions.slider_plan(33750, self.panel(), self.panel()["allin"])
        self.assertLess(plan.upper, 37500)
        result, tap, swipe = self.raise_with(self.panel(), 37000)
        swipe.assert_not_called()
        self.assertEqual(result, "panel no safe preset; cancelled")

    def test_swipe_timeout_is_an_uncertain_input(self):
        import subprocess

        with self.assertRaises(actions.InputUncertain):
            self.raise_with(
                self.panel(), 3000, swipe_result=subprocess.TimeoutExpired("swipe", 5)
            )

    def test_push_against_a_shorter_opponent_presses_max(self):
        panel = self.panel()
        panel.pop("allin")
        panel["max"] = table_vision.PanelPreset(6130, 712, 1190, 6139)
        with (
            mock.patch.object(
                actions, "tap", return_value=SimpleNamespace(returncode=0)
            ),
            mock.patch.object(android, "grab", return_value=SimpleNamespace()),
            mock.patch.object(
                card_vision, "read_cards", return_value=(["As", "Ad"], [], [])
            ),
            mock.patch.object(table_vision, "our_turn", return_value=True),
            mock.patch.object(screen_image, "png_from"),
            mock.patch.object(table_vision, "read_panel", return_value=panel),
            mock.patch.object(
                actions, "tap_at", return_value=SimpleNamespace(returncode=0)
            ) as tap,
            mock.patch.object(android, "swipe") as swipe,
            mock.patch.object(loop.time, "sleep"),
        ):
            result = actions.do_raise(
                self.session, 6125, allin=True, expected_cards=(("As", "Ad"), ())
            )
        swipe.assert_not_called()
        self.assertEqual(tap.call_args.args[1:4], (712, 1190, "allin"))
        self.assertEqual(result, "raised via max=6130")

    def cover(self, panel, target=67050, lower_bound_push=False):
        with (
            mock.patch.object(
                actions, "tap", return_value=SimpleNamespace(returncode=0)
            ),
            mock.patch.object(android, "grab", return_value=SimpleNamespace()),
            mock.patch.object(
                card_vision, "read_cards", return_value=(["As", "Ad"], [], [])
            ),
            mock.patch.object(table_vision, "our_turn", return_value=True),
            mock.patch.object(screen_image, "png_from"),
            mock.patch.object(table_vision, "read_panel", return_value=panel),
            mock.patch.object(
                actions, "tap_at", return_value=SimpleNamespace(returncode=0)
            ) as tap,
            mock.patch.object(
                android, "swipe", return_value=SimpleNamespace(returncode=0)
            ) as swipe,
            mock.patch.object(loop.time, "sleep"),
        ):
            result = actions.do_raise(
                self.session,
                target,
                allin=True,
                expected_cards=(("As", "Ad"), ()),
                lower_bound_push=lower_bound_push,
            )
        return result, tap, swipe

    def deep_panel(self, **extra):
        presets = dict(
            min=exact(10000),
            slider=exact(10000, x=949, y=1187),
            half=(40000, 712, 1551),
            pot=(80000, 715, 1371),
            allin=table_vision.PanelPreset(891000, 712, 1190, 891999),
        )
        presets.update(extra)
        return labelled(**presets)

    def test_a_push_while_deeper_covers_the_villain_with_the_slider(self):
        result, tap, swipe = self.cover(self.deep_panel())
        self.assertEqual(result, "raised via slider=69062")
        swipe.assert_called_once()
        tap.assert_not_called()

    def test_a_push_while_deeper_falls_back_to_the_smallest_covering_preset(self):
        panel = self.deep_panel()
        panel.pop("slider")
        result, tap, swipe = self.cover(panel)
        swipe.assert_not_called()
        self.assertEqual(result, "raised via pot=80000")
        self.assertEqual(tap.call_args.args[1:4], (715, 1371, "raise"))

    def test_a_push_while_deeper_without_a_covering_size_cancels(self):
        panel = self.deep_panel(pot=(60000, 715, 1371))
        panel.pop("slider")
        result, tap, _ = self.cover(panel)
        self.assertEqual(result, "panel no safe preset; cancelled")
        self.assertEqual(tap.call_args.args[3], "cancel_raise")

    def test_a_push_while_shorter_still_presses_all_in(self):
        panel = self.deep_panel(allin=table_vision.PanelPreset(67100, 712, 1190, 67199))
        result, tap, swipe = self.cover(panel)
        swipe.assert_not_called()
        self.assertEqual(result, "raised via allin=67100")

    def test_live_113k_push_matches_rounded_effective_stack(self):
        for key in ("max", "allin"):
            with self.subTest(key=key):
                panel = self.deep_panel()
                panel.pop("allin")
                panel[key] = table_vision.PanelPreset(113000, 712, 1190, 113999)
                result, tap, swipe = self.cover(panel, target=112500)
                self.assertEqual(result, f"raised via {key}=113000")
                self.assertEqual(tap.call_args.args[1:4], (712, 1190, "allin"))
                self.assertEqual(tap.call_args.kwargs["max_actual_to"], 113999)
                swipe.assert_not_called()

    def test_push_does_not_accept_a_coarse_top_label(self):
        for key in ("max", "allin"):
            with self.subTest(key=key):
                panel = self.deep_panel()
                panel.pop("allin")
                panel[key] = table_vision.PanelPreset(113000, 712, 1190, 114999)
                result, tap, swipe = self.cover(panel, target=112500)
                self.assertEqual(result, "panel no safe preset; cancelled")
                self.assertEqual(tap.call_args.args[3], "cancel_raise")
                swipe.assert_not_called()

    def test_push_does_not_press_our_own_all_in_above_the_target(self):
        panel = self.deep_panel()
        panel.pop("allin")
        panel["allin"] = table_vision.PanelPreset(114000, 712, 1190, 114999)
        panel.pop("slider")
        result, tap, _ = self.cover(panel, target=112500)
        self.assertNotIn("allin", result)
        self.assertNotEqual(tap.call_args.args[1:3], (712, 1190))

    def test_live_aa_push_presses_max_above_a_lower_bound_target(self):
        panel = labelled(
            max=table_vision.PanelPreset(48200, 712, 1240, 48299),
            pot=table_vision.PanelPreset(33000, 712, 1480, 33099),
            half=table_vision.PanelPreset(25500, 712, 1700, 25599),
            min=table_vision.PanelPreset(18000, 712, 1910, 18099),
            slider=table_vision.PanelPreset(18000, 949, 1187, 18099),
        )
        result, tap, swipe = self.cover(panel, target=46646, lower_bound_push=True)
        swipe.assert_not_called()
        self.assertEqual(result, "raised via max=48200")
        self.assertEqual(tap.call_args.args[1:4], (712, 1240, "allin"))

    def test_review_read_short_target_does_not_press_a_far_bigger_max(self):
        panel = self.deep_panel()
        panel.pop("allin")
        panel["max"] = table_vision.PanelPreset(114000, 712, 1190, 114999)
        result, _, _ = self.cover(panel, target=11400)
        self.assertNotEqual(result, "raised via max=114000")

    def test_a_bet_at_least_max_presses_max(self):
        panel = self.panel(
            plus2=(10000, 709, 1729),
            max=table_vision.PanelPreset(12500, 712, 1190, 12599),
        )
        panel.pop("allin")
        result, tap, swipe = self.raise_with(panel, 82125)
        swipe.assert_not_called()
        self.assertEqual(tap.call_args.args[1:4], (712, 1190, "raise"))
        self.assertEqual(result, "raised via max=12500")
        result, _, _ = self.raise_with(panel, 9000)
        self.assertEqual(result, "raised via slider=9000")

    def test_thumb_amount_is_read_only_on_a_labelled_panel(self):
        stray = {"t": "J", "x": 930, "y": 1160, "w": 40, "h": 50}
        self.assertEqual(table_vision.panel_from_items([stray]), {})
        presets = table_vision.panel_from_items(REAL_PANEL + [stray])
        self.assertNotIn("slider", presets)

    def test_max_label_with_a_stray_glyph_still_reads(self):
        items = [
            {"x": 661, "w": 100, "y": 1169, "h": 42, "t": "Maxр"},
            {"x": 649, "w": 126, "y": 1229, "h": 44, "t": "951K"},
            {"x": 600, "w": 229, "y": 1342, "h": 59, "t": "Pot 100%"},
            {"x": 663, "w": 98, "y": 1410, "h": 43, "t": "55K"},
            {"x": 609, "w": 209, "y": 1522, "h": 57, "t": "Pot 50%"},
            {"x": 642, "w": 142, "y": 1590, "h": 48, "t": "38.7K"},
            {"x": 631, "w": 152, "y": 1708, "h": 42, "t": "+2 BB"},
            {"x": 641, "w": 144, "y": 1765, "h": 52, "t": "23.7K"},
            {"x": 672, "w": 82, "y": 1892, "h": 40, "t": "Min"},
            {"x": 641, "w": 142, "y": 1949, "h": 48, "t": "22.5K"},
            {"x": 879, "w": 142, "y": 1163, "h": 48, "t": "22.5K"},
            {"x": 619, "w": 186, "y": 2101, "h": 41, "t": "Отмена"},
        ]
        presets = table_vision.panel_from_items(items)
        self.assertEqual(presets["max"].amount, 951000)
        self.assertIsNotNone(actions.slider_plan(74800, presets, presets["max"]))
        for text in ("Maxрр", "Maxx", "Mа"):
            stray = dict(items[0], t=text)
            self.assertNotIn("max", table_vision.panel_from_items([stray] + items[1:]))

    def test_max_label_caps_the_slider_and_is_never_a_regular_raise(self):
        items = [
            {"t": "Max", "x": 658, "y": 1166, "w": 100, "h": 47},
            {"t": "40.0K", "x": 638, "y": 1227, "w": 140, "h": 44},
            {"t": "400", "x": 903, "y": 1163, "w": 95, "h": 48},
        ] + REAL_PANEL
        presets = table_vision.panel_from_items(items)
        self.assertEqual(presets["max"].amount, 40000)
        self.assertEqual(presets["slider"].amount, 400)
        self.assertTrue(table_vision.confirmed_panel(presets))
        panel = self.panel()
        del panel["allin"]
        panel["max"] = exact(37500, y=1190)
        result, _, swipe = self.raise_with(panel, 3000)
        self.assertEqual(swipe.call_args.args[3], 1775)
        result, tap, swipe = self.raise_with(panel, 36000)
        self.assertEqual(result, "raised via slider=33750")
        result, tap, swipe = self.raise_with(panel, 38000)
        swipe.assert_not_called()
        self.assertEqual(result, "raised via max=37500")


if __name__ == "__main__":
    unittest.main()
