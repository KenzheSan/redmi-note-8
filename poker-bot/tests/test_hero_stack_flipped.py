"""2026-12-07: the balance crop read the hero's upright stack label upside down (118K as 'Y8LL').

Full-frame OCR was right on all six frames, but the crop gave no amount, so the bot let two turns
pass at 07:54 and 07:55 and was dealt no more cards until the stop at 08:01."""

import gzip
import json
import unittest
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from pokerbot.adapters import android
from pokerbot.adapters.vision import image, layout, table
from pokerbot.engine import observations, tracking
from pokerbot.engine.state import SessionState

HERO = [seat for seat in layout.SEATS_5 if seat[0] == "ME"]
MISSED_TURN = ("2026-12-07T07:54:03", "2026-12-07T07:54:09")


def label_token(text):
    return {"t": text, "x": 525, "y": 1652, "w": 82, "h": 28, "c": 1}


class TestFlippedHeroStack(unittest.TestCase):
    def setUp(self):
        path = (
            Path(__file__).parent / "fixtures" / "hero-stack-flipped-20261207.json.gz"
        )
        with gzip.open(path, "rt") as source:
            self.fixture = json.load(source)
        self.frames = self.fixture["frames"]
        self.crop = tuple(self.fixture["crop_region"])
        self.label = tuple(self.fixture["label_region"])

    def balance(self, frame, observation=None, **changed):
        """Run the recorded OCR through the real frame, seat and balance readers."""
        recorded = dict(frame, **changed)
        regions = {
            None: recorded["full_items"],
            self.crop: recorded["crop_items"],
            self.label: recorded["label_items"],
        }
        with (
            mock.patch.object(image, "png_from", return_value="frame.png"),
            mock.patch.object(
                android,
                "ocr",
                side_effect=lambda _, region=None: deepcopy(regions[region]),
            ) as ocr,
        ):
            items = table.read_table("frame.png")["items"]
            me = table.read_seats(items, HERO, precision=True)["ME"]
            me.update(bet=0, shown_bet=0, bet_step=1, bet_exact=True)
            ocr.reset_mock()
            screen = SimpleNamespace() if observation is None else observation
            verified = observations.balance_info(screen, {"ME": me})
            observations.balance_info(screen, {"ME": me})
        return verified, [call.args[1] for call in ocr.call_args_list]

    def test_recorded_frames_are_verified_by_the_label_crop(self):
        for frame in self.frames:
            with self.subTest(time=frame["time"]):
                verified, regions = self.balance(frame)
                self.assertEqual(verified["ME"]["stack"], frame["expected_stack"])
                self.assertTrue(verified["_balance_verified"])
                self.assertEqual(regions, [self.crop, self.label])

    def test_missed_turn_is_played_on_its_first_frame(self):
        session = SessionState(balance_bb=1000)
        frame = next(f for f in self.frames if f["time"] == MISSED_TURN[0])
        screen = SimpleNamespace()
        verified, _ = self.balance(frame, screen)
        self.assertTrue(
            tracking.check_balance(
                session, verified, bb=1000, pos="MP", observation=screen
            )
        )
        self.assertFalse(session.balance_pending)

    def test_pending_balance_still_needs_two_frames(self):
        session = SessionState(balance_bb=1000, balance_pending=True)
        allowed = []
        for time in MISSED_TURN:
            frame = next(f for f in self.frames if f["time"] == time)
            screen = SimpleNamespace()
            verified, _ = self.balance(frame, screen)
            allowed.append(
                tracking.check_balance(
                    session, verified, bb=1000, pos="MP", observation=screen
                )
            )
        self.assertEqual(allowed, [False, True])

    def test_label_crop_that_disagrees_with_the_full_frame_blocks(self):
        for text in ("24K", "125K", "12.4K", "124M"):
            with self.subTest(text=text):
                verified, _ = self.balance(
                    self.frames[-1], label_items=[label_token(text)]
                )
                self.assertFalse(verified["_balance_verified"])

    def test_label_crop_without_a_unit_proves_nothing(self):
        full = deepcopy(self.frames[-1]["full_items"])
        next(it for it in full if it["t"] == "124K")["t"] = "124"
        verified, _ = self.balance(
            self.frames[-1], full_items=full, label_items=[label_token("124")]
        )
        self.assertEqual(verified["ME"]["stack"], 124)
        self.assertFalse(verified["_balance_verified"])

    def test_label_crop_is_not_read_without_a_full_frame_stack(self):
        """Review 2026-12-07: its reading could not verify the frame, only delay the next one."""
        for text in (None, "1124.5K"):
            with self.subTest(text=text):
                full = deepcopy(self.frames[-1]["full_items"])
                token = next(it for it in full if it["t"] == "124K")
                if text is None:
                    full.remove(token)
                else:
                    token["t"] = text
                verified, regions = self.balance(self.frames[-1], full_items=full)
                self.assertFalse(verified["_balance_verified"])
                self.assertEqual(regions, [self.crop])

    def test_empty_label_crop_blocks(self):
        verified, _ = self.balance(self.frames[-1], label_items=[])
        self.assertFalse(verified["_balance_verified"])

    def test_amount_in_the_balance_crop_is_never_replaced(self):
        for text, accepted in (("124K", True), ("24K", False), ("12.4.K", False)):
            with self.subTest(text=text):
                verified, regions = self.balance(
                    self.frames[-1], crop_items=[label_token(text)]
                )
                self.assertEqual(verified["_balance_verified"], accepted)
                self.assertEqual(regions, [self.crop])


if __name__ == "__main__":
    unittest.main()
