"""Screen-free parts of vision.py and bot.py: amount parsing, panel reading, button mapping, templates."""

import os
import sys
import time
import unittest
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from pokerbot.adapters import android, storage
from pokerbot.adapters import logging as logger
from pokerbot.adapters.vision import cards as card_vision
from pokerbot.adapters.vision import image as screen_image
from pokerbot.adapters.vision import layout
from pokerbot.adapters.vision import table as table_vision
from pokerbot.engine import actions, loop, tracking
from pokerbot.engine.state import HandState, SessionState
from pokerbot.poker import strategy
from tests.raise_fixtures import patch_raise_frame


def table_header(bb=10):
    """The blinds header proves a poker table: game input waits on any other screen."""
    return [{"t": f"{bb // 2}/{bb}", "x": 460, "y": 100, "w": 120, "h": 30}]


TABLE_HEADER = table_header()


def settled_hand(session, hole, dealer="BL", bb=10):
    """A deal already tracked over earlier frames: confirmed dealer chip and balance scope.
    Live play gets both from two distinct frames before the first preflop input."""
    session.hand.hole = tuple(hole)
    session.hand.dealer = dealer
    session.hand.dealer_confirmed = True
    session.hand.seen_at = time.monotonic() - 2 * tracking.DEALER_SETTLE_SECONDS
    session.balance_bb = bb


REAL_PANEL = [
    {"t": "Pot 100%", "x": 598, "y": 1343, "w": 231, "h": 54},
    {"t": "55", "x": 683, "y": 1409, "w": 60, "h": 43},
    {"t": "Pot 50%", "x": 600, "y": 1521, "w": 215, "h": 57},
    {"t": "37.50", "x": 645, "y": 1591, "w": 134, "h": 46},
    {"t": "+2 BB", "x": 630, "y": 1707, "w": 155, "h": 48},
    {"t": "30", "x": 681, "y": 1767, "w": 64, "h": 46},
    {"t": "Min", "x": 671, "y": 1889, "w": 82, "h": 41},
    {"t": "20", "x": 682, "y": 1949, "w": 63, "h": 44},
    {"t": "Отмена", "x": 619, "y": 2098, "w": 186, "h": 44},
]

CALL_BUTTONS = {
    "buttons": [
        ("Fold", 140, 2150),
        ("Call", 514, 2131),
        ("10", 519, 2160),
        ("Raise", 835, 2150),
    ]
}
CHECK_BUTTONS = {
    "buttons": [("Fold", 140, 2150), ("Check", 509, 2132), ("Raise", 835, 2150)]
}


class TestParseAmount(unittest.TestCase):
    def test_amounts(self):
        cases = {
            "593": 593,
            "1.42K": 1420,
            "1,420": 1420,
            "Pot: 1,140": 1140,
            "1,5K": 1500,
            "37.50": 38,
            "1O0": 100,
            "13.OK": 13000,
            "Pot: 25": 25,
            "2M": 2000000,
        }
        for text, want in cases.items():
            self.assertEqual(table_vision.parse_amount(text), want, text)

    def test_no_number(self):
        self.assertIsNone(table_vision.parse_amount("Fold"))

    def test_malformed_amount_is_never_salvaged_from_a_numeric_fragment(self):
        for text in (
            "Call .87K",
            "Pot: .87K",
            "Call 2..5K",
            "2..5K",
            "1,2,3K",
            "-10",
            "100 chips?",
            "Call",
            "Call -10",
            "Call 10K extra",
        ):
            with self.subTest(text=text):
                self.assertIsNone(table_vision.parse_amount(text))

    def test_complete_call_and_thousands_tokens_remain_readable(self):
        for text, expected in (
            ("Call 1.25K", 1250),
            ("Call 1,5K", 1500),
            ("1,234,567", 1234567),
            ("Pot: 1,250.50", 1250),
        ):
            self.assertEqual(table_vision.parse_amount(text), expected)

    def test_malformed_or_contradictory_call_is_unknown_in_table_info(self):
        for labels in (
            ("Call .87K",),
            ("Call 2..5K",),
            ("Call 10", "20"),
            ("Call .87K", "10"),
            ("Call 10", "-20"),
            ("Call", "10", "-20"),
            ("Call 10", "20 chips?"),
        ):
            items = [{"t": label, "x": 510, "y": 2140} for label in labels]
            with (
                self.subTest(labels=labels),
                mock.patch.object(android, "ocr", return_value=items),
            ):
                self.assertEqual(table_vision.read_table("unused")["call"], 0)

    def test_recorded_two_line_call_and_matching_repeated_price_are_readable(self):
        for labels in (("Call", "10"), ("Call 10", "10")):
            items = [
                {"t": label, "x": 510, "y": 2131 + i * 29}
                for i, label in enumerate(labels)
            ]
            with (
                self.subTest(labels=labels),
                mock.patch.object(android, "ocr", return_value=items),
            ):
                info = table_vision.read_table("unused")
                self.assertEqual(info["call"], 10)
                self.assertTrue(info["call_known"])

    def test_fractional_chips_cannot_become_a_known_integer_call(self):
        for labels in (("Call 37.49",), ("Call", "37.50")):
            with (
                self.subTest(labels=labels),
                mock.patch.object(
                    android,
                    "ocr",
                    return_value=[
                        {"t": label, "x": 510, "y": 2140} for label in labels
                    ],
                ),
            ):
                info = table_vision.read_table("unused")
                self.assertEqual(info["call"], 0)
                self.assertFalse(info["call_known"])

    def test_call_display_retains_resolution_without_changing_numeric_knownness(self):
        for labels, value, step in (
            (("Call 1200",), 1200, 1),
            (("Call", "1.2K"), 1200, 10),
            (("Call 1.2M",), 1200000, 10000),
            (("Call 1.000K",), 1000, 1),
            (("Call 0",), 0, 1),
            (("Check",), 0, 1),
        ):
            with (
                self.subTest(labels=labels),
                mock.patch.object(
                    android,
                    "ocr",
                    return_value=[
                        {"t": label, "x": 510, "y": 2140} for label in labels
                    ],
                ) as ocr,
            ):
                info = table_vision.read_table("unused")
                self.assertEqual((info["call"], info.get("call_step")), (value, step))
                self.assertTrue(info["call_known"])
                ocr.assert_called_once_with("unused")

    def test_same_valued_call_tokens_keep_the_coarsest_step(self):
        for labels in (("Call 1000", "1K"), ("Call 1K", "1000")):
            with (
                self.subTest(labels=labels),
                mock.patch.object(
                    android,
                    "ocr",
                    return_value=[
                        {"t": label, "x": 510, "y": 2140} for label in labels
                    ],
                ),
            ):
                info = table_vision.read_table("unused")
                self.assertEqual((info["call"], info.get("call_step")), (1000, 10))
                self.assertTrue(info["call_known"])

    def test_unknown_or_conflicting_call_has_no_step(self):
        for labels in (
            (),
            ("Call",),
            ("Call 1000", "2000"),
            ("Call .87K",),
            ("Call 1000", "2..5K"),
            ("Call 37.50",),
        ):
            with (
                self.subTest(labels=labels),
                mock.patch.object(
                    android,
                    "ocr",
                    return_value=[
                        {"t": label, "x": 510, "y": 2140} for label in labels
                    ],
                ),
            ):
                info = table_vision.read_table("unused")
                self.assertEqual(info.get("call_step"), 0)
                self.assertFalse(info["call_known"])

    def test_conflicting_check_label_does_not_change_legacy_numeric_knownness(self):
        with mock.patch.object(
            android,
            "ocr",
            return_value=[
                {"t": label, "x": 510, "y": 2140} for label in ("Check", "1000")
            ],
        ):
            info = table_vision.read_table("unused")
        self.assertEqual(info["call"], 1000)
        self.assertTrue(info["call_known"])
        self.assertEqual(info.get("call_step"), 0)

    def test_fractional_big_blind_is_not_rounded_into_a_known_blind(self):
        with mock.patch.object(
            android, "ocr", return_value=[{"t": "5 / 10.49", "x": 400, "y": 100}]
        ):
            self.assertIsNone(table_vision.read_table("unused")["bb"])

    def test_kt_suited_preflop_missing_pot_preserves_call_and_reports_reason(self):
        items = table_header(500) + [
            {"t": "Call 500", "x": 514, "y": 2131},
            {"t": "Raise", "x": 835, "y": 2150},
        ]
        with mock.patch.object(android, "ocr", return_value=items) as ocr:
            info = table_vision.read_table("unused")
        ocr.assert_called_once()
        self.assertEqual((info["pot"], info["pot_step"]), (None, 0))
        self.assertEqual((info["call"], info["call_step"], info["bb"]), (500, 1, 500))
        self.assertEqual(info.get("pot_read_issue"), "missing")

    def test_conflicting_or_malformed_pot_cannot_be_salvaged(self):
        for labels in (
            ("Pot: 100", "Pot: 1000"),
            ("Pot: .87K: 10",),
            ("Pot: 100", "Pot: .87K"),
        ):
            with (
                self.subTest(labels=labels),
                mock.patch.object(
                    android,
                    "ocr",
                    return_value=[{"t": label, "x": 450, "y": 800} for label in labels],
                ),
            ):
                self.assertIsNone(table_vision.read_table("unused")["pot"])

    def test_pot_read_issue_distinguishes_conflict_and_damaged_label(self):
        for labels, issue in (
            (("Pot: 100", "Pot: 1000"), "conflict"),
            (("Pot: 100", "Pot: .87K"), "malformed"),
            (("  Pot: .87K",), "malformed"),
            (("Pot: 750", "  Pot: 1000"), "conflict"),
            (("  Pot: 750",), None),
            (("Pot:",), "malformed"),
            (("Pot: 750", "Pot: 750"), None),
        ):
            items = [{"t": label, "x": 450, "y": 800} for label in labels]
            with (
                self.subTest(labels=labels),
                mock.patch.object(android, "ocr", return_value=items),
            ):
                info = table_vision.read_table("unused")
                self.assertEqual(info.get("pot_read_issue"), issue)
                self.assertEqual(info["pot"], None if issue else 750)


class TestPanel(unittest.TestCase):
    def test_conflicting_or_unreadable_preset_amounts_are_unknown(self):
        for texts in (("20", "2000"), ("20", "2..5K")):
            items = [{"t": "Min", "x": 671, "y": 1889, "w": 82, "h": 41}] + [
                {"t": text, "x": 682, "y": 1949 + i, "w": 63, "h": 44}
                for i, text in enumerate(texts)
            ]
            with (
                self.subTest(texts=texts),
                mock.patch.object(android, "ocr", return_value=items),
            ):
                self.assertIsNone(table_vision.read_panel("unused")["min"][0])

    def test_real_panel(self):
        with mock.patch.object(android, "ocr", return_value=REAL_PANEL):
            p = table_vision.read_panel("x")
        self.assertEqual(
            {k: v[0] for k, v in p.items()},
            {"pot": 55, "half": 38, "plus2": 30, "min": 20, "cancel": None},
        )

    def test_short_stack_panel_with_border_glued_to_cancel_is_confirmed(self):
        items = [
            {"t": "500", "x": 906, "y": 1161, "w": 92, "h": 46},
            {"t": "Max", "x": 661, "y": 1259, "w": 99, "h": 42},
            {"t": "918", "x": 668, "y": 1319, "w": 92, "h": 44},
            {"t": "Min", "x": 672, "y": 1617, "w": 84, "h": 42},
            {"t": "500", "x": 668, "y": 1679, "w": 92, "h": 44},
            {"t": "| Отмена", "x": 600, "y": 2010, "w": 206, "h": 44},
        ]
        for border in ("| Отмена", "¡Отмена"):
            items[-1] = dict(items[-1], t=border)
            with (
                self.subTest(border=border),
                mock.patch.object(android, "ocr", return_value=items),
            ):
                p = table_vision.read_panel("x")
                self.assertEqual(p["max"][0], 918)
                self.assertEqual(p["min"][0], 500)
                self.assertEqual(p["cancel"][1:3], (703, 2032))
                self.assertTrue(table_vision.confirmed_panel(p))

    def test_label_below_label_is_not_an_amount(self):
        items = [
            {"t": "+2 BB", "x": 630, "y": 1707, "w": 155, "h": 48},
            {"t": "Min", "x": 671, "y": 1780, "w": 82, "h": 41},
            {"t": "20", "x": 682, "y": 1840, "w": 63, "h": 44},
        ]
        with mock.patch.object(android, "ocr", return_value=items):
            p = table_vision.read_panel("x")
        self.assertIsNone(p["plus2"][0])
        self.assertEqual(p["min"][0], 20)


class TestDoRaise(unittest.TestCase):
    """The panel tap: All-in presses the All-in preset; normal raises never do."""

    def setUp(self):
        patch_raise_frame(self)
        self.session = SessionState()

    def run_raise(self, raise_to, allin, presets):
        taps = []
        with (
            mock.patch.object(
                actions, "tap", return_value=SimpleNamespace(returncode=0)
            ),
            mock.patch.object(screen_image, "png_from"),
            mock.patch.object(table_vision, "read_panel", return_value=presets),
            mock.patch.object(
                card_vision, "read_cards", return_value=(["As", "Ad"], [], [])
            ),
            mock.patch.object(table_vision, "our_turn", return_value=True),
            mock.patch.object(android, "grab"),
            mock.patch.object(table_vision, "panel_open", return_value=True),
            mock.patch.object(
                android.subprocess,
                "run",
                side_effect=lambda cmd, **kw: (
                    taps.append(tuple(cmd[-2:])),
                    SimpleNamespace(returncode=0),
                )[1],
            ),
            mock.patch.object(loop.time, "sleep"),
            mock.patch.object(actions, "_hero_total", return_value=None),
        ):
            result = actions.do_raise(
                self.session, raise_to, allin=allin, expected_cards=(("As", "Ad"), ())
            )
        return result, taps

    PRESETS = {
        "allin": (1730, 712, 1190),
        "pot": (55, 715, 1371),
        "half": (38, 711, 1552),
        "plus2": (30, 709, 1729),
        "min": (20, 713, 1911),
        "cancel": (None, 712, 2121),
    }

    def test_allin_presses_allin(self):
        result, taps = self.run_raise(1730, True, self.PRESETS)
        self.assertEqual((result, taps), ("raised via allin=1730", [("712", "1190")]))

    def test_missing_allin_amount_cancels_instead_of_using_fallback_coordinates(self):
        presets = {k: v for k, v in self.PRESETS.items() if k != "allin"}
        _, taps = self.run_raise(500, True, presets)
        self.assertEqual(taps, [tuple(map(str, layout.PANEL_CANCEL))])

    def test_normal_raise_never_presses_allin(self):
        result, taps = self.run_raise(5000, False, self.PRESETS)
        self.assertEqual(
            (result, taps), ("panel no safe preset; cancelled", [("712", "2121")])
        )
        result, taps = self.run_raise(50, False, self.PRESETS)
        self.assertEqual((result, taps), ("raised via pot=55", [("715", "1371")]))
        result, taps = self.run_raise(1500, False, self.PRESETS)
        self.assertEqual(
            (result, taps), ("panel no safe preset; cancelled", [("712", "2121")])
        )


class TestButtons(unittest.TestCase):
    def test_never_check_into_call(self):
        self.assertEqual(actions.button_for("check", CALL_BUTTONS), ("left", "fold"))

    def test_never_fold_free_check(self):
        self.assertEqual(actions.button_for("fold", CHECK_BUTTONS), ("mid", "check"))

    def test_raise_fallbacks(self):
        self.assertEqual(actions.button_for("raise", CALL_BUTTONS), ("mid", "call"))
        self.assertEqual(actions.button_for("raise", CHECK_BUTTONS), ("mid", "check"))

    def test_button_state(self):
        self.assertEqual(table_vision.button_state(CALL_BUTTONS), "active")
        pre = {
            "buttons": [
                ("Check", 132, 2132),
                ("Fold", 146, 2159),
                ("Call Any", 835, 2152),
            ]
        }
        self.assertEqual(table_vision.button_state(pre), "pre")


class TestHandState(unittest.TestCase):
    def setUp(self):
        self.session = SessionState(hand=HandState(hole=("Ks", "Jc"), aggressor=True))

    def test_bad_reads_keep_aggressor(self):
        tracking.track_hand(self.session, ["Ks", "?c"])
        tracking.track_hand(self.session, ["Ks"])
        tracking.track_hand(self.session, [])
        self.assertTrue(self.session.hand.aggressor)

    def test_new_hand_resets(self):
        tracking.track_hand(self.session, ["2h", "7d"])
        self.assertFalse(self.session.hand.aggressor)


class TestUnreadSafety(unittest.TestCase):
    def setUp(self):
        self.session = SessionState()

    def test_present_card_without_glyph_is_marked(self):
        with (
            mock.patch.object(card_vision, "card_present", return_value=True),
            mock.patch.object(card_vision, "glyph", return_value=None),
        ):
            hole, board, _ = card_vision.read_cards(None, [])
        self.assertEqual(hole, ["??", "??"])
        self.assertEqual(board, ["??"] * 5)

    def turn(
        self,
        pot,
        board=("Ac", "7d", "2s"),
        right=("Raise", 835, 2150),
        decision=None,
        seat_info=None,
        call=10,
    ):
        """Run one turn_step with a set of aces facing a 10-chip bet; returns (taps, raises)."""
        info = {
            "bb": 10,
            "pot": pot,
            "call": call,
            "items": TABLE_HEADER,
            "texts": [],
            "buttons": [
                ("Fold", 140, 2150),
                ("Call", 514, 2131),
                ("10", 519, 2160),
                right,
            ],
        }
        args = mock.Mock(dry_run=False, bb=None)
        with (
            mock.patch.object(android, "grab"),
            mock.patch.object(table_vision, "our_turn", return_value=True),
            mock.patch.object(table_vision, "panel_open", return_value=False),
            mock.patch.object(
                card_vision, "read_cards", return_value=(["As", "Ad"], list(board), [])
            ),
            mock.patch.object(table_vision, "position", return_value=("BTN", 5, 5)),
            mock.patch.object(screen_image, "png_from"),
            mock.patch.object(table_vision, "read_table", return_value=info),
            mock.patch.object(
                tracking,
                "table_context",
                return_value=(layout.SEATS_5, seat_info or {}, ["TL"], None),
            ),
            mock.patch.object(storage, "keep_debug", return_value="x.png"),
            mock.patch.object(logger, "log"),
            mock.patch.object(actions, "tap") as tap,
            mock.patch.object(actions, "do_raise") as do_raise,
            mock.patch.object(loop.time, "sleep"),
            mock.patch.object(
                strategy,
                "decide",
                side_effect=None if decision is None else lambda *a, **k: decision,
                wraps=None if decision is not None else strategy.decide,
            ) as decide,
        ):
            loop.turn_step(self.session, args, [])
        self.decide_args = decide.call_args.args if decide.called else None
        self.raise_call = do_raise.call_args
        return [c.args[1] for c in tap.call_args_list], do_raise.call_count

    def test_unread_pot_folds_instead_of_raising(self):
        self.assertEqual(self.turn(pot=None), (["left"], 0))

    def test_read_pot_plays_normally(self):
        self.assertEqual(self.turn(pot=40)[1], 1)

    def test_all_in_button_is_not_a_raise_panel(self):
        self.assertEqual(self.turn(pot=40, right=("All-in", 835, 2150)), ([], 1))
        self.assertFalse(self.raise_call.kwargs["allin"])
        self.assertEqual(self.raise_call.kwargs["minimum_amount"], 42)
        self.assertEqual(
            self.raise_call.kwargs["expected_cards"],
            (("As", "Ad"), ("Ac", "7d", "2s")),
        )

    def test_lone_all_in_passes_push_and_raise_intent_to_executor(self):
        for action, target, allin in (("allin", 500, True), ("raise", 40, False)):
            with self.subTest(action=action):
                self.assertEqual(
                    self.turn(
                        pot=40,
                        right=("All-in", 835, 2150),
                        decision=(action, "test intent", target),
                    ),
                    ([], 1),
                )
                self.assertEqual(self.raise_call.args[:2], (self.session, target))
                self.assertEqual(self.raise_call.kwargs["allin"], allin)
                self.assertEqual(self.raise_call.kwargs["minimum_amount"], 10)

    def test_call_button_amount_becomes_the_increment(self):
        me = {"bet": None, "shown_bet": 57300, "bet_step": 100, "bet_exact": False}
        fold = ("fold", "t", 0)
        self.turn(pot=295500, seat_info={"ME": me}, call=120000, decision=fold)
        self.assertEqual(self.decide_args[2], 120000 - 57250)
        exact = {"bet": 2000, "shown_bet": 2000, "bet_step": 1, "bet_exact": True}
        self.turn(pot=22150, seat_info={"ME": exact}, call=7000, decision=fold)
        self.assertEqual(self.decide_args[2], 5000)
        self.turn(pot=22150, seat_info={"ME": {"bet": None}}, call=7000, decision=fold)
        self.assertEqual(self.decide_args[2], 7000)

    def test_unread_board_card_folds(self):
        self.assertEqual(self.turn(pot=40, board=("Ac", "7d", "??")), (["left"], 0))


class TestPngFrom(unittest.TestCase):
    def test_raw_frame_becomes_valid_png(self):
        import struct
        import tempfile
        import zlib

        w, h = 3, 2
        pixels = bytes([10, 20, 30, 255] * (w * h))
        s = screen_image.Screen(b"\0" * 16 + pixels, w, h, 16)
        path = os.path.join(tempfile.mkdtemp(), "x.png")
        screen_image.png_from(s, path)
        with open(path, "rb") as f:
            data = f.read()
        self.assertEqual(data[:8], b"\x89PNG\r\n\x1a\n")
        self.assertEqual(struct.unpack(">II", data[16:24]), (w, h))
        idat = data[data.index(b"IDAT") + 4 : data.index(b"IEND") - 8]
        rows = zlib.decompress(idat)
        self.assertEqual(rows, (b"\x00" + bytes([10, 20, 30, 255] * w)) * h)


class TestTemplates(unittest.TestCase):
    def test_real_nut_straight_frame_reads_eight_and_does_not_fold(self):
        import gzip
        import json
        from types import SimpleNamespace

        path = os.path.join(
            os.path.dirname(__file__), "fixtures", "nut-straight.json.gz"
        )
        with gzip.open(path, "rt") as f:
            data = json.load(f)
        pixels = {(x, y): (r, g, b) for x, y, r, g, b in data["pixels"]}
        s = SimpleNamespace(px=lambda x, y: pixels[(x, y)])
        hole, board, unknown = card_vision.read_cards(s, card_vision.load_templates())
        self.assertEqual(hole, data["hole"])
        self.assertEqual(board, data["board"])
        self.assertEqual(unknown, [])
        action, _, _ = strategy.decide(
            hole,
            board,
            4000,
            27000,
            2000,
            "BTN",
            5,
            False,
            2,
            {"eff": 168000, "villain": None},
        )
        self.assertNotEqual(action, "fold")

    def test_all_ranks_present(self):
        self.assertEqual(
            {t["rank"] for t in card_vision.load_templates()}, set(layout.RANKS)
        )

    def test_leave_one_out_never_confuses_ranks(self):
        t = card_vision.load_templates()
        for i, x in enumerate(t):
            rank, _ = card_vision.match(x, t[:i] + t[i + 1 :])
            self.assertIn(
                rank, (None, x["rank"]), f"template #{i} {x['rank']} matched as {rank}"
            )


if __name__ == "__main__":
    unittest.main()
