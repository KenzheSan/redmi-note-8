"""2026-12-06: a crown drawn left of the hero stack made full-frame OCR read 97.7K as 197.7K.

Of the day's 20 balance-mismatch frames, 13 read the crown as a leading 1 and one as a colon; the
balance check held input on our turn for minutes before the stops at 13:15 and 21:12."""

import gzip
import json
import unittest
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from pokerbot.adapters import android
from pokerbot.adapters.vision import image, layout, table
from pokerbot.engine import observations
from pokerbot.poker import amounts
from pokerbot.poker.allin import AllInTracker

HERO = [seat for seat in layout.SEATS_5 if seat[0] == "ME"]
NO_CROWN_LABEL_X, NO_CROWN_LABEL_W = 516, 88
LEFT_OF_CROWN_X = 461


def no_amount(rec):
    """Unknown as an amount: no step and no interval, whatever positive hint remains."""
    return rec["stack_step"] == 0 and amounts.bounds(rec["stack"], 0) is None


def load_fixture():
    with gzip.open(
        Path(__file__).parent / "fixtures" / "hero-stack-crown-20261206.json.gz", "rt"
    ) as source:
        return json.load(source)


def hero_token(items):
    cx, cy = table._hero_center()
    return next(
        it
        for it in items
        if table.numeric_token(it["t"])
        and it["h"] >= layout.STACK_TEXT_MIN_HEIGHT
        and table._in_box(it, cx, cy, layout.STACK_BOX)
    )


def seat_token(items, seat):
    _, dx, dy = next(s for s in layout.SEATS_5 if s[0] == seat)
    cx, cy = dx * layout.K, dy * layout.K
    return next(
        it
        for it in items
        if table.numeric_token(it["t"])
        and it["h"] >= layout.STACK_TEXT_MIN_HEIGHT
        and table._in_box(it, cx, cy, layout.STACK_BOX)
    )


class TestHeroStackCrown(unittest.TestCase):
    def setUp(self):
        self.fixture = load_fixture()
        self.frames = self.fixture["frames"]

    def read(self, items):
        with mock.patch.object(android, "ocr", return_value=deepcopy(items)):
            info = table.read_table("frame.png")
        return info, table.read_seats(info["items"], HERO, precision=True)["ME"]

    def balance(self, me, crop_items):
        with (
            mock.patch.object(image, "png_from", return_value="frame.png"),
            mock.patch.object(android, "ocr", return_value=deepcopy(crop_items)),
        ):
            return observations.balance_info(SimpleNamespace(), {"ME": me})

    def test_recorded_crown_frames_read_the_printed_stack(self):
        for frame in self.frames:
            with self.subTest(source=frame["source"][:19]):
                self.assertTrue(hero_token(frame["full_items"])["t"].startswith("1"))
                _, me = self.read(frame["full_items"])
                self.assertEqual(me["stack"], frame["expected_stack"])
                self.assertEqual(me["stack_step"], 100)
                self.assertFalse(me["stack_exact"])

    def test_recorded_crown_frames_pass_the_independent_crop_check(self):
        for frame in self.frames:
            with self.subTest(source=frame["source"][:19]):
                _, me = self.read(frame["full_items"])
                verified = self.balance(me, frame["crop_items"])
                self.assertTrue(verified["_balance_verified"])

    def test_texts_follow_the_repaired_token(self):
        frame = self.frames[0]
        info, _ = self.read(frame["full_items"])
        self.assertIn("97.7K", info["texts"])
        self.assertNotIn("197.7K", info["texts"])

    def test_crop_that_disagrees_still_blocks_the_frame(self):
        frame = self.frames[0]
        _, me = self.read(frame["full_items"])
        crop = deepcopy(frame["crop_items"])
        hero_token(crop)["t"] = "87.7K"
        self.assertFalse(self.balance(me, crop)["_balance_verified"])

    def test_printable_labels_starting_with_one_stay(self):
        for text, value in (
            ("177K", 177000),
            ("19.5K", 19500),
            ("100K", 100000),
            ("1.17M", 1170000),
        ):
            with self.subTest(text=text):
                items = deepcopy(self.frames[0]["full_items"])
                hero_token(items)["t"] = text
                _, me = self.read(items)
                self.assertEqual(me["stack"], value)

    def test_remainder_that_is_not_a_label_stays_unrepaired(self):
        for text in ("1.234K", "1197.7K", "2197K"):
            with self.subTest(text=text):
                items = deepcopy(self.frames[0]["full_items"])
                hero_token(items)["t"] = text
                info, _ = self.read(items)
                self.assertEqual(hero_token(info["items"])["t"], text)

    def test_one_at_the_usual_label_start_is_a_real_digit(self):
        for text in ("10.75K", "16.75K", "197.7K"):
            with self.subTest(text=text):
                items = deepcopy(self.frames[0]["full_items"])
                token = hero_token(items)
                token.update(t=text, x=NO_CROWN_LABEL_X, w=NO_CROWN_LABEL_W)
                info, me = self.read(items)
                self.assertEqual(hero_token(info["items"])["t"], text)
                self.assertTrue(no_amount(me))

    def test_crown_remainder_starting_with_zero_is_not_a_label(self):
        items = deepcopy(self.frames[0]["full_items"])
        hero_token(items)["t"] = "10.75K"
        info, me = self.read(items)
        self.assertEqual(hero_token(info["items"])["t"], "10.75K")
        self.assertTrue(no_amount(me))

    def test_token_starting_left_of_the_crown_is_not_repaired(self):
        items = deepcopy(self.frames[0]["full_items"])
        hero_token(items).update(x=LEFT_OF_CROWN_X)
        info, me = self.read(items)
        self.assertEqual(hero_token(info["items"])["t"], "197.7K")
        self.assertTrue(no_amount(me))

    def test_comma_label_behind_the_crown_is_repaired(self):
        items = deepcopy(self.frames[0]["full_items"])
        hero_token(items)["t"] = "197,7K"
        _, me = self.read(items)
        self.assertEqual((me["stack"], me["stack_step"]), (97700, 100))

    def test_opponent_stacks_are_not_touched(self):
        items = deepcopy(self.frames[0]["full_items"])
        seat_token(items, "TR")["t"] = "143.1K"
        info, _ = self.read(items)
        self.assertEqual(seat_token(info["items"], "TR")["t"], "143.1K")


class TestOverpreciseStacks(unittest.TestCase):
    """06.12: K/M labels with four significant digits were opponent stacks in 21 hands of
    05-06.12 (TR 171.5K, TL 116.8K at about 17K behind); no second read can say which digit is
    extra, so such a stack stays unknown instead of becoming a value or an inexact hint."""

    def setUp(self):
        self.items = load_fixture()["frames"][0]["full_items"]

    def seats(self, seat, text):
        items = deepcopy(self.items)
        seat_token(items, seat)["t"] = text
        with mock.patch.object(android, "ocr", return_value=items):
            info = table.read_table("frame.png")
        return table.read_seats(info["items"], layout.SEATS_5, precision=True)

    def test_recorded_overprecise_opponent_stacks_are_unknown(self):
        for text in (
            "171.5K",
            "116.8K",
            "16.75K",
            "1.931M",
            "1017.2K",
            "192.0K",
            "1.000000M",
            "171,5K",
        ):
            with self.subTest(text=text):
                rec = self.seats("TR", text)["TR"]
                self.assertTrue(no_amount(rec))
                self.assertFalse(rec["stack_exact"])

    def test_printed_opponent_stacks_keep_their_value(self):
        for text, value, step in (
            ("143K", 143000, 1000),
            ("16.1K", 16100, 100),
            ("1.93M", 1930000, 10000),
        ):
            with self.subTest(text=text):
                rec = self.seats("TR", text)["TR"]
                self.assertEqual((rec["stack"], rec["stack_step"]), (value, step))

    def test_overprecise_piece_anywhere_on_the_stack_line_leaves_no_hint(self):
        items = deepcopy(self.items)
        token = seat_token(items, "TR")
        half = token["w"] // 2
        left = dict(token, t="16.1K", w=half)
        right = dict(token, t="1.931M", x=token["x"] + half, w=token["w"] - half)
        items[items.index(token)] = left
        items.append(right)
        with mock.patch.object(android, "ocr", return_value=items):
            info = table.read_table("frame.png")
        rec = table.read_seats(info["items"], layout.SEATS_5, precision=True)["TR"]
        self.assertTrue(no_amount(rec))

    def test_unknown_stack_is_not_read_as_a_bet(self):
        printed = self.seats("TR", "143K")["TR"]["bet"]
        self.assertEqual(self.seats("TR", "171.5K")["TR"]["bet"], printed)

    def test_hero_label_left_overprecise_after_the_crown_check_is_unknown(self):
        self.assertTrue(no_amount(self.seats("ME", "1197.7K")["ME"]))

    def test_overprecise_reading_still_counters_a_lone_allin_badge(self):
        for text in ("171.5K", "1.931M"):
            with self.subTest(text=text):
                rec = dict(
                    self.seats("TR", text)["TR"],
                    badge="allin",
                    cards=True,
                    bet_exact=True,
                )
                tracker = AllInTracker()
                tracker.accept({"seats": {"TR": rec}}, {"TR": 5000})
                self.assertEqual(tracker.states["TR"], "pending")
                self.assertEqual(tracker.reasons["TR"], "badge_stack_conflict")


if __name__ == "__main__":
    unittest.main()
