"""A regular bet never shrinks to a tiny preset when its slider or top preset is blocked.

Six live panels 25-28.11 (history.jsonl `slider_skipped` + `input_sent`): the executor could not
slide or press a fitting preset and took the nearest one by ratio, +2BB, for targets of 1.4-53x that.
Min, thumb and top labels are the journal's; Pot and Pot 50% are rebuilt from the frame's pot and
lie above the cap or the top in every case, as they did live (none of them was chosen)."""

import unittest
from contextlib import ExitStack
from types import SimpleNamespace
from unittest import mock

from pokerbot.adapters import android
from pokerbot.adapters.vision import cards, image, table
from pokerbot.engine import actions
from pokerbot.engine.state import HandState, SessionState
from tests.raise_fixtures import raise_frame_patch
from tests.test_raise_safety import labelled

REGULAR_FLOOR = 0.75  # agreed 28.11: a regular bet sends at least 3/4 of its target


def span(amount, upper, x=712, y=1910):
    return table.PanelPreset(amount, x, y, upper)


def panel(*, low, top, top_key, bb, pot):
    return labelled(
        min=span(*low),
        slider=span(*low, x=949, y=1187),
        plus2=(2 * bb, 709, 1503),
        half=(pot // 2, 712, 1551),
        pot=(pot, 715, 1371),
        **{top_key: span(*top, y=1190)},
    )


# name: (panel kwargs, target, cap, minimum the executor received live)
LIVE = {
    "25.11 12:46 A4s turn barrel, cap = target": (
        dict(low=(500, 500), top=(7470, 7479), top_key="max", bb=500, pot=19850),
        3732,
        3732,
        500,
    ),
    "25.11 20:57 river thin value, cap = target": (
        dict(low=(500, 500), top=(5560, 5569), top_key="allin", bb=500, pot=9095),
        2777,
        2777,
        500,
    ),
    "26.11 13:10 flop top pair, 93% of the top": (
        dict(low=(1000, 1009), top=(20400, 20499), top_key="allin", bb=1000, pot=62350),
        19000,
        20000,
        1000,
    ),
    "27.11 11:47 KK turn, above the villain's Max": (
        dict(low=(500, 500), top=(5640, 5649), top_key="max", bb=500, pot=11650),
        6332,
        6666,
        500,
    ),
    "28.11 00:52 AA river, above our whole stack": (
        dict(low=(500, 500), top=(46700, 46799), top_key="allin", bb=500, pot=106500),
        53250,
        None,
        500,
    ),
    "28.11 14:08 QJs river thin value vs short station, cap = target": (
        dict(low=(500, 500), top=(2800, 2809), top_key="max", bb=500, pot=15750),
        1397,
        1397,
        500,
    ),
}


class TestRaiseShrink(unittest.TestCase):
    def setUp(self):
        self.session = SessionState(hand=HandState(hole=("As", "Ac"), history_id=206))
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)

        def patch(obj, name, **kwargs):
            return self.stack.enter_context(mock.patch.object(obj, name, **kwargs))

        patch(android, "grab", return_value=SimpleNamespace())
        patch(actions, "tap", return_value=SimpleNamespace(returncode=0))
        self.tap = patch(actions, "tap_at", return_value=SimpleNamespace(returncode=0))
        self.swipe = patch(
            actions, "swipe_at", return_value=SimpleNamespace(returncode=0)
        )
        patch(cards, "read_cards", return_value=(["As", "Ac"], [], []))
        patch(table, "our_turn", return_value=True)
        self.read_panel = patch(table, "read_panel")
        patch(image, "png_from")
        patch(actions.time, "sleep")
        patch(actions.storage, "keep_debug", return_value="debug/shrink.png")
        patch(actions.events, "emit_history")
        patch(cards, "hole_unchanged", return_value=False)
        # Stub frames have no pixels: seats read as unknown unless a test sets our stack.
        patch(table, "table_layout", return_value=[])
        patch(table, "read_seats", return_value={})
        self.stack.enter_context(raise_frame_patch())

    def raise_live(self, name):
        kwargs, target, cap, minimum = LIVE[name]
        self.read_panel.return_value = panel(**kwargs)
        extra = {} if cap is None else {"max_amount": cap}
        result = actions.do_raise(
            self.session,
            target,
            expected_cards=(("As", "Ac"), ()),
            minimum_amount=minimum,
            **extra,
        )
        return result, target, cap

    def sent(self):
        """(lower, upper) chips of the amount input, or None if only Cancel was pressed."""
        if self.swipe.called:
            kw = self.swipe.call_args.kwargs
            return kw["min_actual_to"], kw["max_actual_to"]
        amounts = [c for c in self.tap.call_args_list if c.args[3] != "cancel_raise"]
        if not amounts:
            return None
        kw = amounts[-1].kwargs
        return kw["actual_to"], kw["max_actual_to"]

    def test_no_live_bet_goes_out_below_three_quarters_of_its_target(self):
        for name in LIVE:
            with self.subTest(name):
                self.tap.reset_mock()
                self.swipe.reset_mock()
                result, target, cap = self.raise_live(name)
                sent = self.sent()
                if sent is not None:
                    lower, upper = sent
                    self.assertGreaterEqual(lower, REGULAR_FLOOR * target, result)
                    if cap is not None:
                        self.assertLessEqual(upper, cap, result)

    def test_cap_equal_to_target_slides_just_under_the_cap(self):
        for name in [name for name in LIVE if name.endswith("cap = target")]:
            with self.subTest(name):
                self.swipe.reset_mock()
                result, target, cap = self.raise_live(name)
                self.assertTrue(result.startswith("raised via slider="), result)
                lower, upper = self.sent()
                self.assertLessEqual(upper, cap)
                self.assertGreaterEqual(
                    lower, actions.VALUE_RAISE_MIN_PERCENT * target / 100
                )

    def test_target_near_the_top_slides_to_the_highest_proven_share(self):
        result, target, cap = self.raise_live(
            "26.11 13:10 flop top pair, 93% of the top"
        )
        self.assertTrue(result.startswith("raised via slider="), result)
        lower, upper = self.sent()
        self.assertLessEqual(upper, cap)
        self.assertGreaterEqual(lower, actions.VALUE_RAISE_MIN_PERCENT * target / 100)

    def test_target_above_the_villains_max_presses_max_within_the_cap(self):
        result, _, _ = self.raise_live("27.11 11:47 KK turn, above the villain's Max")
        self.assertEqual(result, "raised via max=5640")

    def test_target_above_our_stack_cancels_without_a_read_stack(self):
        # Without our own stack read on the frame, the panel's All-in is not proven to be ours.
        with mock.patch.object(actions, "_hero_total", return_value=None):
            result, _, _ = self.raise_live(
                "28.11 00:52 AA river, above our whole stack"
            )
        self.assertEqual(result, "panel no safe preset; cancelled")
        self.assertIsNone(self.sent())
        self.swipe.assert_not_called()

    def test_target_above_our_proven_stack_presses_all_in(self):
        # Agreed 28.11, the 10.11 direct All-in rule in the panel. AA 00:52, decision frame 22 of
        # cd2cea4114f7:206: ME stack 46700 (step 100), bet 0, so 46650..46799, exactly the
        # panel's All-in 46.7K upper bound; target 53250.
        seats = {"ME": {"stack": 46700, "stack_step": 100, "bet": 0, "bet_step": 1}}
        with (
            mock.patch.object(table, "read_seats", return_value=seats),
            mock.patch.object(actions.events, "emit_history") as emit,
        ):
            result, _, _ = self.raise_live(
                "28.11 00:52 AA river, above our whole stack"
            )
        self.assertEqual(result, "raised via allin=46700")
        tap = self.tap.call_args
        self.assertEqual(tap.args[3], "allin")
        self.assertEqual(tap.kwargs["requested_to"], 53250)
        # The intent and both frames are kept before the tap, for the first live All-ins.
        kinds = [call.args[1] for call in emit.call_args_list]
        self.assertIn("panel_allin", kinds)

    def test_a_protected_strong_raise_above_our_stack_still_goes_all_in(self):
        # Review 28.11: the 90% floor of a "pot floor" raise (61212 -> 55090) must not refuse
        # the All-in, the most we can send.
        name = "28.11 00:52 AA river, above our whole stack"
        kwargs, _, _, _ = LIVE[name]
        self.read_panel.return_value = panel(**kwargs)
        seats = {"ME": {"stack": 46700, "stack_step": 100, "bet": 0, "bet_step": 1}}
        with mock.patch.object(table, "read_seats", return_value=seats):
            result = actions.do_raise(
                self.session,
                61212,
                expected_cards=(("As", "Ac"), ()),
                minimum_amount=55090,
            )
        self.assertEqual(result, "raised via allin=46700")

    def test_an_unread_all_in_upper_bound_cancels(self):
        name = "28.11 00:52 AA river, above our whole stack"
        kwargs, target, _, minimum = LIVE[name]
        presets = panel(**kwargs)
        presets["allin"] = table.PanelPreset(46700, 712, 1190, None)
        self.read_panel.return_value = presets
        seats = {"ME": {"stack": 46700, "stack_step": 100, "bet": 0, "bet_step": 1}}
        with mock.patch.object(table, "read_seats", return_value=seats):
            result = actions.do_raise(
                self.session,
                target,
                expected_cards=(("As", "Ac"), ()),
                minimum_amount=minimum,
            )
        self.assertNotIn("allin", [c.args[3] for c in self.tap.call_args_list], result)

    def test_all_in_needs_the_whole_stack_below_target_matching_reads_and_the_cap(self):
        name = "28.11 00:52 AA river, above our whole stack"
        kwargs, target, _, minimum = LIVE[name]
        for label, hero, raise_to, cap in (
            ("target inside the All-in rounding", (46645, 46808), 46750, None),
            ("All-in above our read stack", (40000, 40100), target, None),
            ("All-in below our read stack", (50000, 50100), target, None),
            ("target inside the rounding under a cap", (46645, 46808), 46700, 46750),
        ):
            with self.subTest(label):
                self.tap.reset_mock()
                self.read_panel.return_value = panel(**kwargs)
                extra = {} if cap is None else {"max_amount": cap}
                with mock.patch.object(actions, "_hero_total", return_value=hero):
                    result = actions.do_raise(
                        self.session,
                        raise_to,
                        expected_cards=(("As", "Ac"), ()),
                        minimum_amount=minimum,
                        **extra,
                    )
                self.assertNotIn(
                    "allin", [c.args[3] for c in self.tap.call_args_list], result
                )

    def test_hero_total_adds_our_bet_to_our_stack(self):
        seats = {"ME": {"stack": 45700, "stack_step": 100, "bet": 1000, "bet_step": 10}}
        with mock.patch.object(table, "read_seats", return_value=seats):
            self.assertEqual(
                actions._hero_total(SimpleNamespace(), {"items": []}), (46645, 46808)
            )
        for me in (
            {"stack": None, "stack_step": 0, "bet": 0, "bet_step": 1},
            {"stack": 45700, "stack_step": 100, "bet": None, "bet_step": 0},
        ):
            with mock.patch.object(table, "read_seats", return_value={"ME": me}):
                self.assertIsNone(actions._hero_total(SimpleNamespace(), {"items": []}))

    def test_lowered_slide_keeps_the_strategy_target_in_the_journal(self):
        self.raise_live("25.11 12:46 A4s turn barrel, cap = target")
        kw = self.swipe.call_args.kwargs
        self.assertEqual(kw["requested_to"], 3732)
        self.assertLess(kw["actual_to"], 3732)

    def raise_with(self, presets, target, cap=None, minimum=500):
        self.read_panel.return_value = labelled(**presets)
        extra = {} if cap is None else {"max_amount": cap}
        return actions.do_raise(
            self.session,
            target,
            expected_cards=(("As", "Ac"), ()),
            minimum_amount=minimum,
            **extra,
        )

    def test_misread_max_under_a_cap_is_not_pressed(self):
        # Review 28.11: '40.0K' read as '40' must not pass a 1600 cap and send the real 40000.
        presets = {
            "min": span(500, 500),
            "half": (2000, 712, 1551),
            "pot": (4000, 715, 1371),
            "max": span(40, 40, y=1190),
        }
        result = self.raise_with(presets, 1500, cap=1600)
        self.assertEqual(result, "panel no safe preset; cancelled")
        self.assertNotIn(
            "max", [c.kwargs.get("preset") for c in self.tap.call_args_list]
        )

    def test_two_thirds_pot_without_a_slider_still_takes_pot_50(self):
        # Review 28.11: 2/3 pot sits exactly on the 75% floor of Pot 50%; truncation or a K label
        # must not cancel the default heads-up bet (DRY_BOARD_BET_SHARE).
        for pot, half, target in (
            ((29999, 29999), (14999, 14999), 19999),
            ((30100, 30199), (15000, 15099), 20100),
        ):
            with self.subTest(pot=pot):
                presets = {
                    "min": span(500, 599),  # a rounded Min: no slider
                    "half": span(*half, y=1551),
                    "pot": span(*pot, y=1371),
                    "allin": span(90000, 90999, y=1190),
                }
                result = self.raise_with(presets, target)
                self.assertEqual(result, f"raised via half={half[0]}")

    def test_a_lowered_slide_competes_with_presets_by_ratio(self):
        # 26.11 13:10 panel: the lowered slide (18360 for 19000) beats a farther Pot 50%, but a
        # preset nearer the target than the lowered slide wins (review 28.11).
        presets = {
            "min": span(1000, 1009),
            "slider": span(1000, 1009, x=949, y=1187),
            "half": (15000, 712, 1551),
            "allin": span(20400, 20499, y=1190),
        }
        result = self.raise_with(presets, 19000, cap=20000, minimum=1000)
        self.assertEqual(result, "raised via slider=18360")
        presets["half"] = (19500, 712, 1551)  # 2.6% above: near, no slide at all
        result = self.raise_with(presets, 19000, cap=20000, minimum=1000)
        self.assertEqual(result, "raised via half=19500")
        presets["half"] = (18600, 712, 1551)  # 2.1% below, nearer than 18360
        result = self.raise_with(presets, 19000, cap=20000, minimum=1000)
        self.assertEqual(result, "raised via half=18600")

    def test_near_our_all_in_the_lowered_slide_keeps_its_90_percent_floor(self):
        # Target 59500 next to our exact All-in 60000: a slide to 54000 (89%) is refused, as is
        # any slide toward our whole stack; Pot 50% 45000 (76%) is the size sent.
        presets = {
            "min": span(10000, 10000),
            "slider": span(10000, 10000, x=949, y=1187),
            "half": (45000, 712, 1551),
            "allin": span(60000, 60000, y=1190),
        }
        result = self.raise_with(presets, 59500, minimum=1000)
        self.assertEqual(result, "raised via half=45000")


class TestOverStackNote(unittest.TestCase):
    """A raise target of at least our read stack is marked in bot.log, so --dry-run shows where
    the panel All-in would fire (review 28.11; dry-run never opens the panel)."""

    def test_note_marks_targets_at_or_above_our_stack(self):
        from pokerbot.engine import turn_reporting

        self.assertEqual(
            turn_reporting.over_stack_note("raise", 53250, 46650),
            " [target>=stack 46650: panel All-in if proven]",
        )
        for action, target, low in (
            ("raise", 46000, 46650),
            ("raise", 53250, None),
            ("allin", 53250, 46650),
            ("call", 0, 46650),
        ):
            with self.subTest(action=action, target=target, low=low):
                self.assertEqual(
                    turn_reporting.over_stack_note(action, target, low), ""
                )


if __name__ == "__main__":
    unittest.main()
