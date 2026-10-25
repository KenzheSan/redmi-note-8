"""A raise is a bounded command tied to one hand, never an arbitrary open panel."""

import unittest
from types import SimpleNamespace
from unittest import mock

from pokerbot.adapters import android
from pokerbot.adapters import logging as logger
from pokerbot.adapters.vision import cards as card_vision
from pokerbot.adapters.vision import image as screen_image
from pokerbot.adapters.vision import layout
from pokerbot.adapters.vision import table as table_vision
from pokerbot.engine import actions, loop, observations
from pokerbot.engine.state import HandState, SessionState
from tests.test_parsing import REAL_PANEL, TABLE_HEADER

# Only a labelled panel is confirmed: Cancel plus at least two aligned presets above it.
CANCEL = (None, 712, 2120)
LABELLED_PANEL = {"items": TABLE_HEADER + REAL_PANEL, "buttons": []}
REAL_CANCEL = table_vision.panel_from_items(REAL_PANEL)["cancel"]


def labelled(**presets):
    return {**presets, "cancel": CANCEL}


class TestRaiseSafety(unittest.TestCase):
    def setUp(self):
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
        # 3/4 pot (50) rounds up to Pot (55); 30 may reach 42, so Pot 55 is out and Pot 50% wins.
        for target, want in ((50, (715, 1371)), (30, (711, 1552))):
            with self.subTest(target=target):
                self.assertEqual(self.raise_tap(presets, target), want)

    def test_live_three_quarter_pot_bet_rounds_up_to_pot(self):
        # 14:48:45 QJs on Ts Jd 8s: target 8962 into 12K chose Pot 50% (6000) by chip distance.
        presets = {
            "half": (6000, 711, 1552),
            "pot": (12000, 715, 1371),
            "allin": (200000, 712, 1190),
        }
        self.assertEqual(self.raise_tap(presets, 8962), (715, 1371))
        # A 1/3-pot c-bet (4000) takes Pot 50% rather than a smaller preset.
        presets["min"] = (2000, 700, 1700)
        self.assertEqual(self.raise_tap(presets, 4000), (711, 1552))

    def test_rounding_up_never_reaches_the_all_in_amount(self):
        presets = {
            "pot": (100, 715, 1371),
            "half": (50, 711, 1552),
            "allin": (100, 712, 1190),
        }
        self.assertEqual(self.raise_tap(presets, 80), (711, 1552))

    def test_rounded_all_in_label_matches_rounded_depth_within_one_percent(self):
        # 15:56:02 QJs: the villain had '6.13K' behind; depth is its lowest value 6125 while the All-in
        # preset reads '6.13K' (6130..6139). A two-times-larger All-in stays refused.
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
            mock.patch.object(
                table_vision, "read_panel", return_value={"min": (20, 713, 1911)}
            ),
            # The kept frame is a file copy; a clean checkout has no debug/last.png.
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
        # "1.2K" (1.20K) may be up to 1209: 800 allows 1200 (cancel), 810 allows 1215 (raise).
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

    def _raise_with_panel_frame(self, panel):
        # 09:26 AdKh BTN 3-bet: the panel shadow cut the K corner, the panel frame read ['Ad', '?h'].
        before = self._frame()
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
        return result, tap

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


if __name__ == "__main__":
    unittest.main()
