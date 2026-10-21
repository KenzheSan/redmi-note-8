"""Screen-free parts of vision.py and bot.py: amount parsing, panel reading, button mapping, templates."""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import bot  # noqa: E402
import vision  # noqa: E402

# OCR output recorded from a real raise panel (blinds 5/10, pot 35).
REAL_PANEL = [
    {"t": "Pot 100%", "x": 598, "y": 1343, "w": 231, "h": 54}, {"t": "55", "x": 683, "y": 1409, "w": 60, "h": 43},
    {"t": "Pot 50%", "x": 600, "y": 1521, "w": 215, "h": 57}, {"t": "37.50", "x": 645, "y": 1591, "w": 134, "h": 46},
    {"t": "+2 BB", "x": 630, "y": 1707, "w": 155, "h": 48}, {"t": "30", "x": 681, "y": 1767, "w": 64, "h": 46},
    {"t": "Min", "x": 671, "y": 1889, "w": 82, "h": 41}, {"t": "20", "x": 682, "y": 1949, "w": 63, "h": 44},
    {"t": "Отмена", "x": 619, "y": 2098, "w": 186, "h": 44},
]

CALL_BUTTONS = {"buttons": [("Fold", 140, 2150), ("Call", 514, 2131), ("10", 519, 2160), ("Raise", 835, 2150)]}
CHECK_BUTTONS = {"buttons": [("Fold", 140, 2150), ("Check", 509, 2132), ("Raise", 835, 2150)]}


class TestParseAmount(unittest.TestCase):
    def test_amounts(self):
        cases = {"593": 593, "1.42K": 1420, "1,420": 1420, "Pot: 1,140": 1140, "1,5K": 1500,
                 "37.50": 38, "1O0": 100, "Pot: 25": 25, "2M": 2000000}
        for text, want in cases.items():
            self.assertEqual(vision.parse_amount(text), want, text)

    def test_no_number(self):
        self.assertIsNone(vision.parse_amount("Fold"))


class TestPanel(unittest.TestCase):
    def test_real_panel(self):
        with mock.patch.object(vision, "ocr", return_value=REAL_PANEL):
            p = vision.read_panel("x")
        self.assertEqual({k: v[0] for k, v in p.items()},
                         {"pot": 55, "half": 38, "plus2": 30, "min": 20, "cancel": None})

    def test_label_below_label_is_not_an_amount(self):
        items = [{"t": "+2 BB", "x": 630, "y": 1707, "w": 155, "h": 48},
                 {"t": "Min", "x": 671, "y": 1780, "w": 82, "h": 41}, {"t": "20", "x": 682, "y": 1840, "w": 63, "h": 44}]
        with mock.patch.object(vision, "ocr", return_value=items):
            p = vision.read_panel("x")
        self.assertIsNone(p["plus2"][0])
        self.assertEqual(p["min"][0], 20)


class TestDoRaise(unittest.TestCase):
    """The panel tap: All-in presses the All-in preset; normal raises never do."""

    def run_raise(self, raise_to, allin, presets):
        taps = []
        with mock.patch.object(bot, "tap"), mock.patch.object(vision, "png_from"), \
                mock.patch.object(vision, "read_panel", return_value=presets), \
                mock.patch.object(vision, "grab"), mock.patch.object(vision, "panel_open", return_value=False), \
                mock.patch.object(bot.subprocess, "run", side_effect=lambda cmd, **kw: taps.append(tuple(cmd[-2:]))), \
                mock.patch.object(bot.time, "sleep"):
            result = bot.do_raise(raise_to, allin=allin)
        return result, taps

    PRESETS = {"allin": (1730, 712, 1190), "pot": (55, 715, 1371), "half": (38, 711, 1552),
               "plus2": (30, 709, 1729), "min": (20, 713, 1911), "cancel": (None, 712, 2121)}

    def test_allin_presses_allin(self):
        result, taps = self.run_raise(500, True, self.PRESETS)
        self.assertEqual((result, taps), ("raised via allin=1730", [("712", "1190")]))

    def test_allin_fallback_coordinates_when_label_missing(self):
        presets = {k: v for k, v in self.PRESETS.items() if k != "allin"}
        _, taps = self.run_raise(500, True, presets)
        self.assertEqual(taps, [tuple(map(str, vision.PANEL_ALLIN))])

    def test_normal_raise_never_presses_allin(self):
        result, taps = self.run_raise(5000, False, self.PRESETS)
        self.assertEqual((result, taps), ("raised via pot=55", [("715", "1371")]))


class TestButtons(unittest.TestCase):
    def test_never_check_into_call(self):
        self.assertEqual(bot.button_for("check", CALL_BUTTONS), ("left", "fold"))

    def test_never_fold_free_check(self):
        self.assertEqual(bot.button_for("fold", CHECK_BUTTONS), ("mid", "check"))

    def test_raise_fallbacks(self):
        self.assertEqual(bot.button_for("raise", CALL_BUTTONS), ("mid", "call"))
        self.assertEqual(bot.button_for("raise", CHECK_BUTTONS), ("mid", "check"))

    def test_button_state(self):
        self.assertEqual(vision.button_state(CALL_BUTTONS), "active")
        pre = {"buttons": [("Check", 132, 2132), ("Fold", 146, 2159), ("Call Any", 835, 2152)]}
        self.assertEqual(vision.button_state(pre), "pre")


class TestHandState(unittest.TestCase):
    def setUp(self):
        bot.HAND.update(hole=("Ks", "Jc"), aggressor=True)

    def test_bad_reads_keep_aggressor(self):
        bot.track_hand(["Ks", "?c"])
        bot.track_hand(["Ks"])
        bot.track_hand([])
        self.assertTrue(bot.HAND["aggressor"])

    def test_new_hand_resets(self):
        bot.track_hand(["2h", "7d"])
        self.assertFalse(bot.HAND["aggressor"])


class TestUnreadSafety(unittest.TestCase):
    def test_present_card_without_glyph_is_marked(self):
        with mock.patch.object(vision, "card_present", return_value=True), \
                mock.patch.object(vision, "glyph", return_value=None):
            hole, board, _ = vision.read_cards(None, [])
        self.assertEqual(hole, ["??", "??"])
        self.assertEqual(board, ["??"] * 5)

    def turn(self, pot, board=("Ac", "7d", "2s")):
        """Run one turn_step with a set of aces facing a 10-chip bet; returns (taps, raises)."""
        info = {"bb": 10, "pot": pot, "call": 10, "items": [], "texts": [],
                "buttons": [("Fold", 140, 2150), ("Call", 514, 2131), ("10", 519, 2160), ("Raise", 835, 2150)]}
        args = mock.Mock(dry_run=False, bb=None)
        with mock.patch.object(vision, "grab"), mock.patch.object(vision, "our_turn", return_value=True), \
                mock.patch.object(vision, "panel_open", return_value=False), \
                mock.patch.object(vision, "read_cards", return_value=(["As", "Ad"], list(board), [])), \
                mock.patch.object(vision, "position", return_value=("BTN", 5, 5)), \
                mock.patch.object(vision, "png_from"), mock.patch.object(vision, "read_table", return_value=info), \
                mock.patch.object(bot, "table_context", return_value=(vision.SEATS_5, {}, ["TL"], None)), \
                mock.patch.object(bot, "keep_debug", return_value="x.png"), mock.patch.object(bot, "log"), \
                mock.patch.object(bot, "tap") as tap, mock.patch.object(bot, "do_raise") as do_raise, \
                mock.patch.object(bot.time, "sleep"):
            bot.turn_step(args, [])
        return [c.args[0] for c in tap.call_args_list], do_raise.call_count

    def test_unread_pot_folds_instead_of_raising(self):
        self.assertEqual(self.turn(pot=None), (["left"], 0))

    def test_read_pot_plays_normally(self):
        self.assertEqual(self.turn(pot=40)[1], 1)  # set of aces raises for value

    def test_unread_board_card_folds(self):
        self.assertEqual(self.turn(pot=40, board=("Ac", "7d", "??")), (["left"], 0))


class TestPngFrom(unittest.TestCase):
    def test_raw_frame_becomes_valid_png(self):
        import struct, tempfile, zlib
        w, h = 3, 2
        pixels = bytes([10, 20, 30, 255] * (w * h))
        s = vision.Screen(b"\0" * 16 + pixels, w, h, 16)
        path = os.path.join(tempfile.mkdtemp(), "x.png")
        vision.png_from(s, path)
        with open(path, "rb") as f:
            data = f.read()
        self.assertEqual(data[:8], b"\x89PNG\r\n\x1a\n")
        self.assertEqual(struct.unpack(">II", data[16:24]), (w, h))
        idat = data[data.index(b"IDAT") + 4:data.index(b"IEND") - 8]
        rows = zlib.decompress(idat)
        self.assertEqual(rows, (b"\x00" + bytes([10, 20, 30, 255] * w)) * h)


class TestTemplates(unittest.TestCase):
    def test_real_nut_straight_frame_reads_eight_and_does_not_fold(self):
        import gzip
        import json
        from types import SimpleNamespace
        import strategy
        path = os.path.join(os.path.dirname(__file__), "fixtures", "nut-straight.json.gz")
        with gzip.open(path, "rt") as f:
            data = json.load(f)
        pixels = {(x, y): (r, g, b) for x, y, r, g, b in data["pixels"]}
        s = SimpleNamespace(px=lambda x, y: pixels[(x, y)])
        hole, board, unknown = vision.read_cards(s, vision.load_templates())
        self.assertEqual(hole, data["hole"])
        self.assertEqual(board, data["board"])
        self.assertEqual(unknown, [])
        action, _, _ = strategy.decide(hole, board, 4000, 27000, 2000, "BTN", 5, False, 2,
                                       {"eff": 168000, "villain": None})
        self.assertNotEqual(action, "fold")

    def test_all_ranks_present(self):
        self.assertEqual({t["rank"] for t in vision.load_templates()}, set(vision.RANKS))

    def test_leave_one_out_never_confuses_ranks(self):
        t = vision.load_templates()
        for i, x in enumerate(t):
            rank, _ = vision.match(x, t[:i] + t[i + 1:])
            self.assertIn(rank, (None, x["rank"]), f"template #{i} {x['rank']} matched as {rank}")


if __name__ == "__main__":
    unittest.main()
