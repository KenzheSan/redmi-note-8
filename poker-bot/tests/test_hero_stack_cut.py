"""2026-12-07: full-frame OCR read only the tail of the hero's stack label (71.5K as '5K').

Both stack crops saw 71.5K, the amounts disagreed and three turns of 09:35-09:36 passed without
input. At 09:47 and 09:48 the tail was '7K' of 71.7K and the balance crop read the crown left of the
label as a digit ('471.7K'), so the restored stack was still refused and AKo was not raised."""

import gzip
import json
import random
import unittest
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from pokerbot import settings
from pokerbot.adapters import android
from pokerbot.adapters.vision import cards, image, layout, table
from pokerbot.engine import actions, observations, tracking, turn_execution
from pokerbot.engine.state import SessionState
from pokerbot.poker import amounts

FIXTURES = Path(__file__).parent / "fixtures"
HERO = [seat for seat in layout.SEATS_5 if seat[0] == "ME"]
CROWN_EDGE = int(HERO[0][1] * layout.K + layout.HERO_CROWN_RIGHT)
TAIL = "5K"
WHOLE = "71.5K"


def load(name):
    with gzip.open(FIXTURES / name, "rt") as source:
        return json.load(source)


def green_frame():
    return SimpleNamespace(w=1080, h=2340, px=lambda x, y: (0, 120, 80))


class CutLabelCase(unittest.TestCase):
    def setUp(self):
        fixture = load("hero-stack-cut-20261207.json.gz")
        self.frames = fixture["frames"]
        self.frame = next(f for f in self.frames if f["time"] == "2026-12-07T09:36:50")
        self.crop = tuple(fixture["crop_region"])
        self.label = tuple(fixture["label_region"])

    def read(self, frame, screen=None, pngs=None, turn=True, **changed):
        """Run the recorded OCR through the real frame, seat and balance readers.

        Returns the balance copy and the crops read; an exception as recorded items is raised.
        `pngs` limits how many times the frame may be encoded."""
        recorded = dict(frame, **changed)
        regions = {
            None: recorded["full_items"],
            self.crop: recorded["crop_items"],
            self.label: recorded["label_items"],
        }

        def ocr(_, region=None, **__):
            if isinstance(regions[region], Exception):
                raise regions[region]
            return deepcopy(regions[region])

        screen = SimpleNamespace() if screen is None else screen
        with (
            mock.patch.object(observations, "hero_turn", return_value=turn),
            mock.patch.object(
                image, "png_from", return_value="frame.png", side_effect=pngs
            ),
            mock.patch.object(android, "ocr", side_effect=ocr) as calls,
        ):
            items = observations.read_frame_table(screen, 5)["items"]
            me = table.read_seats(items, HERO, precision=True)["ME"]
            me.update(bet=0, shown_bet=0, bet_step=1, bet_exact=True)
            info = observations.balance_info(screen, {"ME": me})
        return info, [call.args[1] for call in calls.call_args_list[1:]]

    def full_items(self, text, **geometry):
        """The 09:36:50 full OCR with the hero's stack token changed."""
        items = deepcopy(self.frame["full_items"])
        next(it for it in items if it["t"] == TAIL).update(t=text, **geometry)
        return items

    def label_items(self, text, **geometry):
        return [dict(self.frame["label_items"][0], t=text, **geometry)]

    def crown_items(self, text, **geometry):
        """The 09:36:50 balance crop token, which starts inside the crown."""
        return [dict(self.frame["crop_items"][0], t=text, **geometry)]

    def assert_balance(self, stack, verified, **changed):
        info, regions = self.read(self.frame, **changed)
        self.assertEqual(info["ME"]["stack"], stack)
        self.assertEqual(info["_balance_verified"], verified)
        return regions


class TestCutHeroStack(CutLabelCase):
    def test_recorded_frames_take_the_whole_label_and_are_verified(self):
        for frame in self.frames:
            with self.subTest(time=frame["time"]):
                info, regions = self.read(frame)
                self.assertEqual(info["ME"]["stack"], frame["expected_stack"])
                self.assertEqual(info["ME"]["stack_step"], 100)
                self.assertTrue(info["_balance_verified"])
                self.assertEqual(regions, [self.label, self.crop])

    def test_missed_turns_are_played_on_their_first_frame(self):
        for frame in self.frames:
            with self.subTest(time=frame["time"]):
                session = SessionState(balance_bb=500)
                screen = SimpleNamespace()
                info, _ = self.read(frame, screen)
                self.assertTrue(
                    tracking.check_balance(
                        session, info, bb=500, pos="CO", observation=screen
                    )
                )
                self.assertFalse(session.balance_pending)

    def test_other_tails_of_a_label_are_restored(self):
        for tail, whole, stack in (
            ("0K", "71.0K", 71000),
            ("1.5K", "71.5K", 71500),
            ("1,5K", "71.5K", 71500),
            ("76K", "176K", 176000),
        ):
            with self.subTest(tail=tail):
                self.assert_balance(
                    stack,
                    True,
                    full_items=self.full_items(tail),
                    label_items=self.label_items(whole),
                    crop_items=self.label_items(whole),
                )

    def test_one_lost_digit_is_restored(self):
        """05.11: 77.9K read as '7.9K' starts only 12 px right of the whole label, and the label
        crop draws its tokens about 3 px further right than the balance crop."""
        recorded = load("hero-stack-77900.json.gz")
        tail = next(it for it in recorded["full_items"] if it["t"] == "7.9K")
        whole = next(it for it in recorded["crop_items"] if it["t"] == "77.9K")
        self.assert_balance(
            77900,
            True,
            full_items=self.full_items("7.9K", x=tail["x"], w=tail["w"]),
            label_items=[dict(whole, x=whole["x"] + 3, w=whole["w"] - 3)],
            crop_items=[whole],
        )

    def test_label_that_does_not_end_with_the_tail_changes_nothing(self):
        for text in ("71.6K", "715", "71.5", "71.5M", "171.5K", "Y1.5K"):
            with self.subTest(text=text):
                self.assert_balance(5000, False, label_items=self.label_items(text))

    def test_label_drawn_elsewhere_changes_nothing(self):
        whole = self.frame["label_items"][0]
        tail = next(it for it in self.frame["full_items"] if it["t"] == TAIL)
        edge = whole["x"] + whole["w"]
        for name, geometry in (
            ("right edge apart", {"w": whole["w"] - 20}),
            ("starts in the crown", {"x": CROWN_EDGE - 1, "w": edge - CROWN_EDGE + 1}),
            ("no room for a digit", {"x": tail["x"] - 2, "w": edge - tail["x"] + 2}),
        ):
            with self.subTest(name=name):
                self.assert_balance(
                    5000, False, label_items=self.label_items(WHOLE, **geometry)
                )

    def test_label_crop_without_one_token_changes_nothing(self):
        for tokens in ([], self.label_items(WHOLE) + self.label_items(WHOLE)):
            with self.subTest(tokens=len(tokens)):
                self.assert_balance(5000, False, label_items=tokens)

    def test_two_stack_tokens_stay_a_conflict(self):
        items = self.full_items(TAIL)
        items.append(dict(self.label_items("71")[0], w=35))
        info, regions = self.read(self.frame, full_items=items)
        self.assertFalse(info["_balance_verified"])
        self.assertNotIn(self.label, regions)

    def test_three_digit_label_cannot_be_a_tail_and_costs_no_ocr(self):
        for text, stack in (("71.5K", 71500), ("118K", 118000), ("5.00K", 5000)):
            with self.subTest(text=text):
                regions = self.assert_balance(
                    stack,
                    True,
                    full_items=self.full_items(text),
                    crop_items=self.label_items(text),
                )
                self.assertEqual(regions, [self.crop])

    def test_opponent_stacks_are_not_read_again(self):
        items = self.full_items(WHOLE)
        next(it for it in items if it["t"] == "22.0K")["t"] = "2K"
        _, regions = self.read(self.frame, full_items=items)
        self.assertEqual(regions, [self.crop])

    def test_failed_label_crop_gives_no_frame_to_press_on(self):
        """Review 2026-12-07: the crop may time out after 5 s, and the buttons are as old by then."""
        with self.assertRaises(IOError):
            self.read(
                self.frame,
                full_items=self.full_items("46K"),
                label_items=IOError("OCR timed out"),
            )


class TestCutLabelVerification(CutLabelCase):
    def assert_conflict(self, **changed):
        """The readings disagree: the stack has no bounds, so nothing is decided or pressed by it."""
        info, regions = self.read(self.frame, **changed)
        self.assertEqual(info["ME"]["stack_step"], 0)
        self.assertIsNone(amounts.bounds(info["ME"]["stack"], 0))
        self.assertFalse(info["_balance_verified"])
        self.assertEqual(regions, [self.label, self.crop])

    def test_label_crop_alone_leaves_the_stack_unknown(self):
        for text in (None, "Y8LL", "J"):
            with self.subTest(text=text):
                self.assert_conflict(
                    crop_items=[] if text is None else self.crown_items(text)
                )

    def test_label_crop_with_a_wrong_first_digit_is_refused(self):
        """11.5K for 71.5K would be a push/fold stack at a 1K big blind."""
        self.assert_conflict(label_items=self.label_items("11.5K"))

    def test_balance_crop_that_read_another_amount_still_blocks(self):
        """Also the same tail: 5,000 read twice is no stack while the label crop sees 71.5K."""
        for text in (TAIL, "71.6K", "7.15K"):
            with self.subTest(text=text):
                self.assert_conflict(crop_items=self.label_items(text))

    def test_conflict_does_not_depend_on_where_the_crop_draws_its_token(self):
        """Review 2026-12-07: 16 px apart the two tokens were no longer one line and one was lost."""
        y = self.frame["label_items"][0]["y"]
        for shift in (-24, -16, 12):
            with self.subTest(shift=shift):
                self.assert_conflict(label_items=self.label_items("11.5K", y=y + shift))

    def test_confirmed_label_keeps_the_line_of_the_full_frame(self):
        y = self.frame["label_items"][0]["y"]
        for shift in (-24, -16, 12):
            with self.subTest(shift=shift):
                self.assert_balance(
                    71500, True, label_items=self.label_items(WHOLE, y=y + shift)
                )

    def test_restored_frame_is_encoded_once(self):
        """Review 2026-12-07: the balance crop is already read, so the PNG is not written again."""
        for frame in self.frames:
            with self.subTest(time=frame["time"]):
                info, _ = self.read(frame, pngs=["frame.png"])
                self.assertTrue(info["_balance_verified"])

    def test_whole_short_label_is_kept_and_read_once(self):
        tail = next(it for it in self.frame["full_items"] if it["t"] == TAIL)
        for shift in (0, layout.HERO_LABEL_LOST_DIGIT + 2):
            own = self.label_items(TAIL, x=tail["x"] - shift, w=tail["w"] + shift)
            for crop in (own, []):
                with self.subTest(shift=shift, crop=len(crop)):
                    regions = self.assert_balance(
                        5000, True, crop_items=crop, label_items=own
                    )
                    self.assertEqual(regions, [self.label, self.crop])


class TestCutLabelInput(CutLabelCase):
    hole, board = ["Ac", "Kd"], []

    def run_input(self, function, recorded):
        """Call `function` on a fresh frame with the given OCR; returns its result, taps and crops."""
        regions = {None: 0, self.label: 1, self.crop: 2}

        def ocr(_, region=None, **__):
            return deepcopy(recorded[regions[region]])

        done = SimpleNamespace(returncode=0)
        with (
            mock.patch.object(image, "png_from", return_value="frame.png"),
            mock.patch.object(android, "grab", side_effect=green_frame),
            mock.patch.object(android, "ocr", side_effect=ocr) as calls,
            mock.patch.object(android, "tap", return_value=done) as tap,
            mock.patch.object(turn_execution.time, "sleep"),
            mock.patch.object(table, "our_turn", return_value=True),
            mock.patch.object(table, "badge", return_value=False),
            mock.patch.object(
                cards, "read_cards", return_value=(self.hole, self.board, [])
            ),
            mock.patch.object(actions.storage, "keep_debug", return_value="shot.png"),
            mock.patch.object(actions.logger, "log"),
        ):
            result = function(SessionState(pause_rng=random.Random(1)))
        return result, tap, [call.args[1:] for call in calls.call_args_list]

    def test_unconfirmed_label_never_authorizes_an_all_in(self):
        """Review 2026-12-07: 46K was whole, but '1.46K' ends with it. A 1,460 stack would let a
        raise to 3,000 press the right All-in button for all 46,000."""
        full = self.full_items("46K", x=534, w=70)
        next(it for it in full if it["t"] == "Raise")["t"] = "All-in"
        y = self.frame["label_items"][0]["y"]
        whole = self.label_items("46K", x=534, w=72)
        above = self.crown_items("11.46K", y=1612, h=30)
        touching = self.crown_items("11.46K", x=CROWN_EDGE - 1, w=107)
        for name, label_y, crop in (
            ("same line", y, whole),
            ("label crop drawn higher", y - 20, whole),
            ("extra digit above the crown", y, above),
            ("box only touches the crown", y, touching),
        ):
            with self.subTest(name=name):
                _, tap, _ = self.run_input(
                    lambda session: actions.do_raise(
                        session,
                        3000,
                        max_amount=4000,
                        expected_cards=(tuple(self.hole), tuple(self.board)),
                    ),
                    [full, self.label_items("1.46K", y=label_y), crop],
                )
                self.assertEqual(tap.call_count, 1)
                self.assertNotEqual(tap.call_args.args, layout.BUTTONS["right"])

    def test_middle_button_check_reads_no_stack_crop(self):
        """Review 2026-12-07: the pause compares buttons only, so a stack crop could just fail it."""
        full = self.full_items("46K")
        with mock.patch.object(android, "ocr", return_value=deepcopy(full)):
            info = table.read_table("frame.png")
        for ring in (True, False):
            with self.subTest(ring=ring):
                result, _, reads = self.run_input(
                    lambda session: self.pause(session, info, ring), [full, [], []]
                )
                self.assertTrue(result)
                self.assertEqual(reads, [()])

    def pause(self, session, info, ring):
        with mock.patch.object(table, "our_turn", return_value=ring):
            return turn_execution.think_pause(session, {}, self.hole, self.board, info)


class TestUnreadHeroStack(CutLabelCase):
    """2026-12-07: full-frame OCR missed the label (10:33:45, the turn passed) or lost its K ('111'
    for 111K, '93.1' for 93.1K), while both stack crops read it whole on all six frames."""

    def setUp(self):
        super().setUp()
        self.unread = load("hero-stack-unread-20261207.json.gz")["frames"]
        self.missing = next(
            f for f in self.unread if f["time"] == "2026-12-07T10:33:45"
        )
        self.bare = next(f for f in self.unread if f["time"] == "2026-12-07T11:03:38")

    def stack(self, frame, **changed):
        info, regions = self.read(frame, **changed)
        me = info["ME"]
        return me["stack"], me["stack_step"], info["_balance_verified"], regions

    def test_recorded_frames_take_the_label_both_crops_read(self):
        for frame in self.unread:
            with self.subTest(time=frame["time"]):
                self.assertEqual(
                    self.stack(frame, pngs=["frame.png"]),
                    (
                        frame["expected_stack"],
                        frame["expected_step"],
                        True,
                        [self.label, self.crop],
                    ),
                )

    def test_missed_turn_is_played_on_its_first_frame(self):
        session, screen = SessionState(balance_bb=500), SimpleNamespace()
        info, _ = self.read(self.missing, screen)
        self.assertTrue(
            tracking.check_balance(session, info, bb=500, pos="CO", observation=screen)
        )

    def test_crops_that_disagree_leave_a_missing_stack_unknown(self):
        for name, changed in (
            ("another amount", {"crop_items": self.label_items("11.1K")}),
            ("empty balance crop", {"crop_items": []}),
            ("empty label crop", {"label_items": []}),
            ("no unit", {"label_items": self.label_items("111")}),
            ("in the crown", {"label_items": self.label_items("111K", x=490)}),
        ):
            with self.subTest(name=name):
                stack, step, verified, _ = self.stack(self.missing, **changed)
                self.assertEqual((stack, step, verified), (None, 0, False))

    def test_bare_number_disputed_by_one_crop_is_unknown(self):
        """'93.1' alone would be a 93-chip stack, and any raise more than half of it."""
        for text in ("93.1", "93.7K", "9.31K"):
            with self.subTest(text=text):
                _, step, verified, _ = self.stack(
                    self.bare, crop_items=self.label_items(text)
                )
                self.assertEqual((step, verified), (0, False))

    def test_whole_small_stack_is_kept(self):
        own = self.label_items("640", x=545, w=62)
        items = self.full_items("640", x=545, w=62)
        stack, step, verified, _ = self.stack(
            self.frame, full_items=items, label_items=own, crop_items=own
        )
        self.assertEqual((stack, step, verified), (640, 1, True))

    def test_bare_number_of_another_label_is_not_completed(self):
        for text, geometry in (("640", {}), ("93.1", {"x": 540, "w": 60})):
            with self.subTest(text=text):
                items = deepcopy(self.bare["full_items"])
                next(it for it in items if it["t"] == "93.1").update(t=text, **geometry)
                stack, _, verified, _ = self.stack(self.bare, full_items=items)
                self.assertNotEqual(stack, 93100)
                self.assertFalse(verified)

    def test_crops_are_read_only_on_our_turn(self):
        for frame in self.unread:
            with self.subTest(time=frame["time"]):
                _, _, verified, regions = self.stack(frame, turn=False)
                self.assertFalse(verified)
                self.assertNotIn(self.label, regions)


class TestCropDeadline(CutLabelCase):
    """Review 2026-12-07: two crops of 4 s each returned in time and a Call went out on a frame
    8.5 s old. Both now share one limit, and a late answer is refused too."""

    def restore(self, *durations):
        clock, timeouts = [100.0], []
        answers = [self.label_items(WHOLE), self.label_items(WHOLE)]

        def ocr(_, region, timeout):
            timeouts.append(timeout)
            clock[0] += durations[len(timeouts) - 1]
            return answers[len(timeouts) - 1]

        items = self.full_items(TAIL)
        with (
            mock.patch.object(android, "ocr", side_effect=ocr),
            mock.patch.object(table.time, "monotonic", side_effect=lambda: clock[0]),
        ):
            try:
                table.restore_hero_label(items, "frame.png", True)
            except IOError:
                return None, timeouts
        return table.read_seats(items, HERO, precision=True)["ME"]["stack"], timeouts

    def test_second_crop_gets_the_rest_of_the_limit(self):
        stack, timeouts = self.restore(0.7, 0.2)
        self.assertEqual(stack, 71500)
        self.assertAlmostEqual(timeouts[0], settings.HERO_CROPS_TIMEOUT)
        self.assertAlmostEqual(timeouts[1], settings.HERO_CROPS_TIMEOUT - 0.7)

    def test_late_crops_fail_the_frame(self):
        for durations, reads in (((0.6, 0.6), 2), ((1.1, 0.1), 1)):
            with self.subTest(durations=durations):
                stack, timeouts = self.restore(*durations)
                self.assertIsNone(stack)
                self.assertEqual(len(timeouts), reads)


class TestCrownInTheBalanceCrop(CutLabelCase):
    def test_crown_glyph_is_dropped_for_a_whole_full_frame_label(self):
        for text in ("471.5K", "J 71.5K", "- 71.5K", "171,5K"):
            with self.subTest(text=text):
                regions = self.assert_balance(
                    71500,
                    True,
                    full_items=self.full_items(WHOLE),
                    crop_items=self.crown_items(text),
                )
                self.assertEqual(regions, [self.crop])

    def test_only_one_glyph_is_dropped(self):
        """'471.7K' must not confirm the tail '1.7K' of a label nothing restored."""
        for tail, text in (("1.5K", "471.5K"), ("5K", "71.5K"), ("5K", "J 71.5K")):
            with self.subTest(tail=tail, text=text):
                self.assert_balance(
                    table.parse_amount(tail),
                    False,
                    full_items=self.full_items(tail),
                    label_items=[],
                    crop_items=self.crown_items(text),
                )

    def test_extra_digit_of_a_box_that_does_not_cover_the_crown_blocks(self):
        for x in (CROWN_EDGE + 1, CROWN_EDGE - 1, CROWN_EDGE - 30):
            with self.subTest(x=x):
                self.assert_balance(
                    71500,
                    False,
                    full_items=self.full_items(WHOLE),
                    crop_items=self.crown_items("471.5K", x=x, w=607 - x),
                )

    def test_glyph_of_a_token_above_or_below_the_crown_is_kept(self):
        for y in (1612, 1662):
            with self.subTest(y=y):
                self.assert_balance(
                    71500,
                    False,
                    full_items=self.full_items(WHOLE),
                    crop_items=self.crown_items("471.5K", y=y, h=30),
                )

    def test_glyph_that_may_belong_to_the_label_is_kept(self):
        for full, text in (
            ("5.50K", "15.5K"),
            ("0.50K", "40.50K"),
            ("1.5K", "401.5K"),
            ("1.5K", "4O1.5K"),
        ):
            with self.subTest(text=text):
                info, _ = self.read(
                    self.frame,
                    full_items=self.full_items(full),
                    label_items=[],
                    crop_items=self.crown_items(text),
                )
                self.assertFalse(info["_balance_verified"])


if __name__ == "__main__":
    unittest.main()
