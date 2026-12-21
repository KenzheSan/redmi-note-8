"""Source precision and all-in observations without touching the strategy's legacy seat reader."""

import os
import sys
import unittest
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pokerbot.adapters import android
from pokerbot.adapters.vision import layout
from pokerbot.adapters.vision import table as table_vision
from pokerbot.poker import pots
from tests import test_history as history_tests


class TestPotVision(unittest.TestCase):
    def test_live_all_in_arrows_have_a_separate_kind(self):
        s = history_tests.TestHistoryVision().recorded("live-badges.json.gz")
        got = {
            n: table_vision.action_badge(s, x, y, include_allin=True)
            for n, x, y in layout.SEATS_5
        }
        self.assertEqual(
            got, {"TL": "allin", "TR": "allin", "BR": "fold", "ME": "fold", "BL": None}
        )

    def test_amount_resolution_is_not_invented_precision(self):
        for text, step in (
            ("1000", 1),
            ("1,250", 1),
            ("1K", 10),
            ("1.25K", 10),
            ("1,5K", 10),
            ("12.8K", 100),
            ("118K", 1000),
            ("1.000K", 1),
            ("1.2M", 10000),
            ("1,250K", 1000),
            ("37.50", 0),
            ("37.00", 1),
            ("1.2505K", 0),
            ("1,234,567K", 1000),
        ):
            self.assertEqual(table_vision.amount_step(text), step, text)

    def test_pot_display_retains_resolution(self):
        with mock.patch.object(
            android, "ocr", return_value=[{"t": "Pot: 1.2K", "x": 440, "y": 815}]
        ) as ocr:
            info = table_vision.read_table("same.png")
        self.assertEqual((info["pot"], info["pot_step"]), (1200, 10))
        ocr.assert_called_once_with("same.png")

    def test_missing_malformed_or_conflicting_pot_has_no_step(self):
        for labels in ((), ("Pot: 2..5K",), ("Pot: 1000", "Pot: 2000")):
            with (
                self.subTest(labels=labels),
                mock.patch.object(
                    android,
                    "ocr",
                    return_value=[{"t": label, "x": 440, "y": 815} for label in labels],
                ),
            ):
                info = table_vision.read_table("same.png")
                self.assertIsNone(info["pot"])
                self.assertEqual(info["pot_step"], 0)

    def read(self, items, raw, badge=None):
        with (
            mock.patch.object(table_vision, "read_seats", return_value=raw),
            mock.patch.object(table_vision, "occupied", return_value=list(raw)),
            mock.patch.object(
                table_vision,
                "card_strip_seats",
                return_value=[n for n in raw if n != "ME"],
            ),
            mock.patch.object(table_vision, "action_badge", return_value=badge),
        ):
            return table_vision.read_history_seats(
                items,
                layout.SEATS_5,
                SimpleNamespace(px=lambda x, y: (71, 107, 141)),
                True,
            )

    def test_rounded_bet_and_stack_are_marked(self):
        items = [
            {"t": "1.2K", "x": 530, "y": 1570, "w": 70, "h": 30},
            {"t": "120K", "x": 546, "y": 1652, "w": 61, "h": 30},
        ]
        r = self.read(items, {"ME": {"stack": 120000, "bet": 1200, "name": None}})["ME"]
        self.assertEqual(r["bet"], 1200)
        self.assertFalse(r["bet_exact"])
        self.assertFalse(r["stack_exact"])
        self.assertEqual((r.get("bet_step"), r.get("stack_step")), (10, 1000))

    def test_skull_deck_card_backs_count_as_in_hand(self):
        seat = [("TL", 100, 300)]
        top = 300 + layout.IN_HAND_Y_OFFSETS[0]

        bottom = 300 + layout.IN_HAND_Y_OFFSETS[1]

        def frame(color_at, felt=(71, 107, 141)):
            def px(x, y):
                strip = (100 - layout.IN_HAND_HALF_WIDTH) * layout.K <= x < (
                    100 + layout.IN_HAND_HALF_WIDTH
                ) * layout.K and top * layout.K <= y < bottom * layout.K
                return color_at(x, y) if strip else felt

            return SimpleNamespace(px=px)

        skull = frame(lambda x, y: (20, 20, 20) if (x + y) % 2 else (230, 230, 230))
        red = frame(lambda x, y: (210, 40, 40))
        gold = frame(lambda x, y: (200, 160, 50))
        self.assertEqual(table_vision.in_hand_seats(gold, seat), ["TL"])
        name_on_blue = frame(
            lambda x, y: (240, 240, 240) if y < (top + 4) * layout.K else (71, 107, 141)
        )
        self.assertEqual(table_vision.in_hand_seats(skull, seat), ["TL"])
        self.assertEqual(table_vision.in_hand_seats(red, seat), ["TL"])
        self.assertEqual(table_vision.in_hand_seats(name_on_blue, seat), [])

    def ghost_fold_frame(self):
        """live-badges.json.gz with card backs painted under every avatar."""
        recorded = history_tests.TestHistoryVision().recorded("live-badges.json.gz")
        felt = (71, 107, 141)

        def px(x, y):
            for _, cx, cy in layout.SEATS_5:
                strip = (cx - layout.IN_HAND_HALF_WIDTH) * layout.K <= x < (
                    cx + layout.IN_HAND_HALF_WIDTH
                ) * layout.K and (cy + layout.IN_HAND_Y_OFFSETS[0]) * layout.K <= y < (
                    cy + layout.IN_HAND_Y_OFFSETS[1]
                ) * layout.K
                if strip:
                    return (210, 40, 40)
            try:
                return recorded.px(x, y)
            except KeyError:
                return felt

        return SimpleNamespace(px=px)

    def test_fold_badge_over_card_backs_is_not_in_hand(self):
        """Q♠Q♦ 2026-12-19 15:07: BR folded to our raise, yet its strip read as cards (opp=2)."""
        self.assertEqual(
            table_vision.in_hand_seats(self.ghost_fold_frame(), layout.SEATS_5),
            ["TL", "TR", "BL"],
        )

    def test_fold_badge_seat_stays_present_without_cards(self):
        """The strip still keeps a seat whose avatar was missed (vision.md, 18.12)."""
        with mock.patch.object(table_vision, "occupied", return_value=[]):
            got = table_vision.read_history_seats(
                [], layout.SEATS_5, self.ghost_fold_frame(), True
            )
        self.assertEqual(set(got), {"TL", "TR", "BR", "BL"})
        self.assertEqual(
            {n: (r["cards"], r["badge"]) for n, r in got.items()},
            {
                "TL": (True, "allin"),
                "TR": (True, "allin"),
                "BR": (False, "fold"),
                "BL": (True, None),
            },
        )

    def test_green_table_folded_seat_is_not_in_hand(self):
        seat = [("TL", 100, 300)]
        top = 300 + layout.IN_HAND_Y_OFFSETS[0]
        bottom = 300 + layout.IN_HAND_Y_OFFSETS[1]
        green = (0, 138, 92)

        def frame(strip_color):
            def px(x, y):
                strip = (100 - layout.IN_HAND_HALF_WIDTH) * layout.K <= x < (
                    100 + layout.IN_HAND_HALF_WIDTH
                ) * layout.K and top * layout.K <= y < bottom * layout.K
                return strip_color if strip else green

            return SimpleNamespace(px=px)

        self.assertEqual(table_vision.in_hand_seats(frame(green), seat), [])
        self.assertEqual(table_vision.in_hand_seats(frame((121, 67, 67)), seat), ["TL"])

    def test_draining_turn_timer_still_counts_as_our_turn(self):
        green, grey = (60, 200, 40), (120, 120, 120)
        right_top = layout.RING_RIGHT[0]
        draining = SimpleNamespace(
            px=lambda x, y: grey if x == right_top[0] and y < 1800 else green
        )
        idle = SimpleNamespace(px=lambda x, y: grey)
        self.assertTrue(table_vision.our_turn(draining))
        self.assertFalse(table_vision.our_turn(idle))

    def test_exact_and_million_displays_retain_their_steps(self):
        for bet, stack, values, steps in (
            ("1200", "120000", (1200, 120000), (1, 1)),
            ("1.000K", "1000000", (1000, 1000000), (1, 1)),
            ("1.2M", "2.3M", (1200000, 2300000), (10000, 10000)),
        ):
            items = [
                {"t": bet, "x": 530, "y": 1570, "w": 70, "h": 30},
                {"t": stack, "x": 546, "y": 1652, "w": 61, "h": 30},
            ]
            with self.subTest(bet=bet, stack=stack):
                r = self.read(
                    items,
                    {"ME": {"stack": values[1], "bet": values[0], "name": None}},
                )["ME"]
                self.assertEqual((r["bet"], r["stack"]), values)
                self.assertEqual((r.get("bet_step"), r.get("stack_step")), steps)
                self.assertEqual(r["bet_exact"], steps[0] == 1)
                self.assertEqual(r["stack_exact"], steps[1] == 1)

    def test_matching_duplicate_displays_keep_the_coarsest_step(self):
        items = [
            {"t": text, "x": 530, "y": y, "w": 70, "h": 30}
            for text, y in (
                ("1000", 1570),
                ("1K", 1570),
                ("1M", 1652),
                ("1000000", 1652),
            )
        ]
        r = self.read(items, {"ME": {"stack": 1000000, "bet": 1000, "name": None}})[
            "ME"
        ]
        self.assertEqual((r.get("bet_step"), r.get("stack_step")), (10, 10000))
        self.assertFalse(r["bet_exact"])
        self.assertFalse(r["stack_exact"])

    def test_conflicting_duplicate_bets_are_unknown(self):
        items = [
            {"t": text, "x": 530, "y": 1570, "w": 70, "h": 30}
            for text in ("1000", "2000")
        ]
        r = self.read(items, {"ME": {"stack": None, "bet": 2000, "name": None}})["ME"]
        self.assertIsNone(r["bet"])
        self.assertEqual(r.get("bet_step"), 0)
        self.assertFalse(r["bet_exact"])

    def test_conflicting_or_malformed_stack_tokens_are_inexact(self):
        for tokens in (("1000", "2000"), ("1000", "2..5K"), ("2000",)):
            items = [
                {"t": text, "x": 546, "y": 1652, "w": 61, "h": 30} for text in tokens
            ]
            with self.subTest(tokens=tokens):
                r = self.read(items, {"ME": {"stack": 1000, "bet": 0, "name": None}})[
                    "ME"
                ]
                self.assertEqual(r["stack"], 1000)
                self.assertEqual(r.get("stack_step"), 0)
                self.assertFalse(r["stack_exact"])

    def test_conflicting_stack_preserves_positive_counterevidence_against_all_in(self):
        for selected, tokens in ((1000, ("1000", "2000")), (0, ("0", "1000"))):
            items = [
                {"t": text, "x": 546, "y": 1652, "w": 61, "h": 30} for text in tokens
            ]
            with self.subTest(selected=selected, tokens=tokens):
                rec = self.read(
                    items,
                    {"ME": {"stack": selected, "bet": 0, "name": None}},
                    "allin",
                )["ME"]
                ledger = pots.PotLedger()
                ledger.observe(
                    {
                        "board": [],
                        "seats": {"ME": rec},
                        "pot": 0,
                        "pot_step": 1,
                        "bb": 10,
                    }
                )
                self.assertEqual(ledger.context(0)["all_in_states"]["ME"], "pending")
                self.assertNotIn("ME", ledger.all_in)
                self.assertEqual(rec["stack"], 1000)
                self.assertEqual(rec["stack_step"], 0)
                self.assertFalse(rec["stack_exact"])

    def test_missing_stack_tokens_do_not_invent_precision(self):
        r = self.read([], {"ME": {"stack": 120000, "bet": 0, "name": None}})["ME"]
        self.assertEqual(r["stack"], 120000)
        self.assertEqual(r.get("stack_step"), 0)
        self.assertFalse(r["stack_exact"])
        self.assertEqual((r["bet"], r.get("bet_step"), r["bet_exact"]), (0, 1, True))

    def test_unread_printed_bet_has_no_step(self):
        with mock.patch.object(table_vision.cards, "is_white", return_value=True):
            r = self.read([], {"ME": {"stack": None, "bet": 0, "name": None}})["ME"]
        self.assertIsNone(r["bet"])
        self.assertEqual(r.get("bet_step"), 0)
        self.assertFalse(r["bet_exact"])

    def test_legacy_seat_reader_keeps_its_values_and_dictionary_contract(self):
        items = [
            {"t": "1.2K", "x": 530, "y": 1570, "w": 70, "h": 30},
            {"t": "1300", "x": 530, "y": 1570, "w": 70, "h": 30},
            {"t": "120K", "x": 546, "y": 1652, "w": 61, "h": 30},
        ]
        self.assertEqual(
            table_vision.read_seats(items, [layout.SEATS_5[3]]),
            {"ME": {"stack": 120000, "bet": 1300, "name": None}},
        )

    def test_player_level_under_the_stack_does_not_unprove_it(self):
        cases = (
            (
                layout.SEATS_5[2],
                [
                    {"t": "X", "x": 920, "y": 1567, "w": 37, "h": 40},
                    {"t": "971K", "x": 957, "y": 1564, "w": 98, "h": 38},
                    {"t": "11", "x": 1025, "y": 1601, "w": 33, "h": 27},
                ],
                (971000, 1000),
            ),
            (
                layout.SEATS_5[4],
                [
                    {"t": "80", "x": 129, "y": 1601, "w": 30, "h": 27},
                    {"t": "12.8K", "x": 64, "y": 1571, "w": 95, "h": 30},
                ],
                (12800, 100),
            ),
        )
        for seat, items, expected in cases:
            with self.subTest(seat=seat[0]):
                rec = table_vision.read_seats(items, [seat], precision=True)[seat[0]]
                self.assertEqual((rec["stack"], rec["stack_step"]), expected)
        items = [
            {"t": "971K", "x": 957, "y": 1564, "w": 98, "h": 38},
            {"t": "97K", "x": 960, "y": 1566, "w": 80, "h": 36},
        ]
        rec = table_vision.read_seats(items, [layout.SEATS_5[2]], precision=True)["BR"]
        self.assertEqual(rec["stack_step"], 0)

    def test_explicitly_disabled_precision_keeps_the_legacy_dictionary(self):
        self.assertEqual(
            table_vision.read_seats([], [layout.SEATS_5[3]], precision=False),
            {"ME": {"stack": None, "bet": 0, "name": None}},
        )

    def test_opt_in_seat_precision_uses_current_items_without_history_work(self):
        items = [
            {"t": "1.2K", "x": 530, "y": 1570, "w": 70, "h": 30},
            {"t": "120K", "x": 546, "y": 1652, "w": 61, "h": 30},
        ]
        screen = SimpleNamespace(px=lambda x, y: (71, 107, 141))
        with (
            mock.patch.object(table_vision, "badge", return_value=False),
            mock.patch.object(android, "ocr") as ocr,
            mock.patch.object(table_vision, "occupied") as occupied,
            mock.patch.object(table_vision, "in_hand_seats") as in_hand,
            mock.patch.object(table_vision, "action_badge") as action_badge,
        ):
            rec = table_vision.read_seats(
                items, [layout.SEATS_5[3]], screen, precision=True
            )["ME"]
        self.assertEqual(
            rec,
            {
                "stack": 120000,
                "bet": 1200,
                "name": None,
                "stack_step": 1000,
                "bet_step": 10,
                "stack_exact": False,
                "bet_exact": False,
                "bet_conflict": False,
            },
        )
        for unnecessary in (ocr, occupied, in_hand, action_badge):
            unnecessary.assert_not_called()

    def test_opt_in_seat_precision_marks_exact_values(self):
        items = [
            {"t": "1200", "x": 530, "y": 1570, "w": 70, "h": 30},
            {"t": "120000", "x": 546, "y": 1652, "w": 61, "h": 30},
        ]
        rec = table_vision.read_seats(items, [layout.SEATS_5[3]], precision=True)["ME"]
        self.assertEqual((rec["bet_step"], rec["stack_step"]), (1, 1))
        self.assertTrue(rec["bet_exact"])
        self.assertTrue(rec["stack_exact"])

    def test_opt_in_seat_precision_keeps_hidden_positive_as_inexact_hint(self):
        items = [{"t": "120K", "x": 546, "y": 1652, "w": 61, "h": 30}]
        screen = SimpleNamespace(px=lambda x, y: (71, 107, 141))
        with mock.patch.object(table_vision, "badge", return_value=True):
            raw = table_vision.read_seats(items, [layout.SEATS_5[3]], screen)["ME"]
            self.assertEqual(raw, {"stack": None, "bet": 0, "name": None})
            rec = table_vision.read_seats(
                items, [layout.SEATS_5[3]], screen, precision=True
            )["ME"]
        self.assertEqual(rec["stack"], 120000)
        self.assertEqual(rec["stack_step"], 0)
        self.assertFalse(rec["stack_exact"])

    def test_opt_in_seat_precision_rejects_conflicting_or_malformed_tokens(self):
        for tokens in (("1000", "2000"), ("1000", "2..5K")):
            items = [
                {"t": text, "x": 530, "y": y, "w": 70, "h": 30}
                for y in (1570, 1652)
                for text in tokens
            ]
            with self.subTest(tokens=tokens):
                rec = table_vision.read_seats(
                    items, [layout.SEATS_5[3]], precision=True
                )["ME"]
                self.assertIsNone(rec["bet"])
                self.assertEqual(rec["stack"], 1000)
                self.assertEqual((rec["bet_step"], rec["stack_step"]), (0, 0))
                self.assertFalse(rec["bet_exact"])
                self.assertFalse(rec["stack_exact"])

    def test_hidden_positive_under_check_call_badge_revokes_previous_all_in(self):
        screen = SimpleNamespace(px=lambda x, y: (71, 107, 141))
        zero = [{"t": "0", "x": 1030, "y": 238, "w": 30, "h": 30}]
        positive = [{"t": "1000", "x": 1030, "y": 238, "w": 30, "h": 30}]
        with (
            mock.patch.object(table_vision, "badge", return_value=True),
            mock.patch.object(table_vision, "occupied", return_value=["TR"]),
            mock.patch.object(table_vision, "card_strip_seats", return_value=["TR"]),
            mock.patch.object(
                table_vision, "action_badge", side_effect=["allin", "check_call"]
            ),
        ):
            initial = table_vision.read_history_seats(
                zero, layout.SEATS_5, screen, False
            )["TR"]
            current = table_vision.read_history_seats(
                positive, layout.SEATS_5, screen, False
            )["TR"]
        ledger = pots.PotLedger()
        snapshot = {
            "board": [],
            "seats": {"TR": initial},
            "pot": 0,
            "pot_step": 1,
            "bb": 10,
        }
        ledger.observe(snapshot)
        self.assertIn("TR", ledger.all_in)
        snapshot["seats"] = {"TR": current}
        ledger.observe(snapshot)
        self.assertNotIn("TR", ledger.all_in)
        self.assertEqual(ledger.context(0)["all_in_states"]["TR"], "active")
        self.assertEqual(current["stack"], 1000)
        self.assertEqual(current["stack_step"], 0)
        self.assertFalse(current["stack_exact"])

    def test_opt_in_seat_precision_requires_pixels_to_prove_absent_bet(self):
        for screen, value, step in (
            (None, None, 0),
            (SimpleNamespace(px=lambda x, y: (255, 255, 255)), None, 0),
            (SimpleNamespace(px=lambda x, y: (71, 107, 141)), 0, 1),
        ):
            with (
                self.subTest(value=value, step=step),
                mock.patch.object(table_vision, "badge", return_value=False),
            ):
                rec = table_vision.read_seats(
                    [], [layout.SEATS_5[3]], screen, precision=True
                )["ME"]
                self.assertEqual((rec["bet"], rec["bet_step"]), (value, step))
                self.assertEqual(rec["bet_exact"], step == 1)

    def test_opt_in_seat_precision_keeps_matching_duplicate_steps(self):
        items = [
            {"t": text, "x": 530, "y": y, "w": 70, "h": 30}
            for text, y in (
                ("1000", 1570),
                ("1K", 1570),
                ("1M", 1652),
                ("1000000", 1652),
            )
        ]
        rec = table_vision.read_seats(items, [layout.SEATS_5[3]], precision=True)["ME"]
        self.assertEqual((rec["bet"], rec["stack"]), (1000, 1000000))
        self.assertEqual((rec["bet_step"], rec["stack_step"]), (10, 10000))
        self.assertFalse(rec["bet_exact"])
        self.assertFalse(rec["stack_exact"])

    def test_literal_zero_to_the_right_of_all_in_badge_is_readable(self):
        items = [{"t": "0", "x": 1030, "y": 238, "w": 30, "h": 30}]
        r = self.read(items, {"TR": {"stack": None, "bet": 0, "name": None}}, "allin")[
            "TR"
        ]
        self.assertEqual(r["stack"], 0)
        self.assertTrue(r["stack_exact"])
        self.assertEqual(r.get("stack_step"), 1)
        self.assertEqual(r["badge"], "allin")

    def test_conflicting_stack_beside_all_in_badge_cannot_prove_exact_zero(self):
        for tokens in (
            ("0", "1000"),
            ("1000", "2000"),
            ("1000", "2..5K"),
            ("1000",),
        ):
            items = [
                {"t": text, "x": 1030, "y": 238, "w": 30, "h": 30} for text in tokens
            ]
            screen = SimpleNamespace(px=lambda x, y: (71, 107, 141))
            with (
                self.subTest(tokens=tokens),
                mock.patch.object(table_vision, "badge", return_value=True),
                mock.patch.object(table_vision, "occupied", return_value=["TR"]),
                mock.patch.object(
                    table_vision, "card_strip_seats", return_value=["TR"]
                ),
                mock.patch.object(table_vision, "action_badge", return_value="allin"),
            ):
                raw = table_vision.read_seats(items, layout.SEATS_5, screen)
                self.assertIsNone(raw["TR"]["stack"])
                rec = table_vision.read_history_seats(
                    items, layout.SEATS_5, screen, False
                )["TR"]
                ledger = pots.PotLedger()
                ledger.observe(
                    {
                        "board": [],
                        "seats": {"TR": rec},
                        "pot": 0,
                        "pot_step": 1,
                        "bb": 10,
                    }
                )
                self.assertEqual(ledger.context(0)["all_in_states"]["TR"], "pending")
                self.assertNotIn("TR", ledger.all_in)
                self.assertEqual(rec["stack"], 1000)
                self.assertEqual(rec["stack_step"], 0)
                self.assertFalse(rec["stack_exact"])

    def test_no_zero_is_inferred_from_all_in_badge_alone(self):
        r = self.read([], {"TR": {"stack": None, "bet": 0, "name": None}}, "allin")[
            "TR"
        ]
        self.assertIsNone(r["stack"])
        self.assertEqual(r.get("stack_step"), 0)


HERO_SEAT = [("ME", 461, 1490)]
SPLIT_9K = [
    {"t": "9", "x": 489, "y": 1601, "w": 27, "h": 34},
    {"t": ".OK", "x": 519, "y": 1601, "w": 64, "h": 34},
    {"t": "188K", "x": 523, "y": 1652, "w": 84, "h": 30},
]
CHIPS_4120 = [
    {"t": "00", "x": 509, "y": 1537, "w": 108, "h": 51},
    {"t": "4.12K", "x": 478, "y": 1598, "w": 122, "h": 41},
    {"t": "277K", "x": 519, "y": 1649, "w": 91, "h": 34},
]


class TestHeroBetLabel(unittest.TestCase):
    def read(self, items):
        return table_vision.read_seats(items, HERO_SEAT, precision=True)["ME"]

    def test_split_label_reads_as_one_amount(self):
        r = self.read(SPLIT_9K)
        self.assertEqual((r["bet"], r["bet_step"]), (9000, 10))

    def test_chip_art_zero_does_not_unread_the_label(self):
        r = self.read(CHIPS_4120)
        self.assertEqual((r["bet"], r["bet_step"], r["bet_exact"]), (4120, 10, False))

    def test_legacy_bet_reads_the_same_amounts(self):
        for items, bet in ((SPLIT_9K, 9000), (CHIPS_4120, 4120)):
            with self.subTest(bet=bet):
                self.assertEqual(
                    table_vision.read_seats(items, HERO_SEAT)["ME"]["bet"], bet
                )

    def test_distant_or_complete_pieces_are_not_joined(self):
        for items in (
            [
                {"t": "9", "x": 470, "y": 1601, "w": 27, "h": 34},
                {"t": ".OK", "x": 540, "y": 1601, "w": 64, "h": 34},
            ],
            [
                {"t": "9", "x": 489, "y": 1601, "w": 27, "h": 34},
                {"t": "1000", "x": 519, "y": 1601, "w": 64, "h": 34},
            ],
        ):
            with self.subTest(items=[it["t"] for it in items]):
                r = self.read(items)
                self.assertIsNone(r["bet"])
                self.assertEqual(r["bet_step"], 0)

    def test_lone_zero_is_chip_art_not_a_proven_empty_bet(self):
        r = self.read([{"t": "00", "x": 509, "y": 1537, "w": 108, "h": 51}])
        self.assertEqual((r["bet"], r["bet_step"]), (None, 0))

    def test_review_variants_of_both_artifacts(self):
        chips_zero = {"t": "00", "x": 500, "y": 1537, "w": 108, "h": 51}
        cases = (
            ("split 1|00K", [piece("1", 489), piece("00K", 519)], 100000, 1000),
            (
                "chips over 9|.OK",
                [piece("9", 489), chips_zero, piece(".OK", 519)],
                9000,
                10,
            ),
            ("overlap", [piece("9", 489, 31), piece(".OK", 519)], 9000, 10),
            (
                "chips 100",
                [dict(chips_zero, t="100"), piece("4.12K", 478, 122)],
                4120,
                10,
            ),
        )
        for name, items, bet, step in cases:
            with self.subTest(case=name):
                r = self.read(items)
                self.assertEqual((r["bet"], r["bet_step"]), (bet, step))
                legacy = table_vision.read_seats(items, HERO_SEAT)["ME"]["bet"]
                self.assertEqual(legacy, bet)


def piece(text, x, w=27):
    """One OCR token on the label line of our seat (15.11 05:35 geometry)."""
    return {"t": text, "x": x, "y": 1601, "w": w if len(text) < 3 else 64, "h": 34}


if __name__ == "__main__":
    unittest.main()
