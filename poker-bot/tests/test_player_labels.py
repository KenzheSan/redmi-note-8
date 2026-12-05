"""Visible player notes from the supplied screenshot and controlled identity variants."""

import gzip
import json
import unittest
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from pokerbot.adapters.vision import layout, table
from pokerbot.poker import analysis, history, players
from pokerbot.poker.amounts import AmountTracker
from tests.test_amounts import qdtd, rounded
from tests.test_history import frame
from tests.test_pots import snapshot


class TestLabelVision(unittest.TestCase):
    def setUp(self):
        with gzip.open(
            Path(__file__).parent / "fixtures" / "player-labels.json.gz", "rt"
        ) as source:
            self.fixture = json.load(source)
        pixels = {(x, y): (r, g, b) for x, y, r, g, b in self.fixture["pixels"]}
        self.screen = SimpleNamespace(
            w=self.fixture["width"],
            h=self.fixture["height"],
            px=lambda x, y: pixels.get((x, y), (0, 130, 90)),
        )
        self.seats = [
            (seat, x / layout.K, y / layout.K)
            for seat, (x, y) in self.fixture["avatar_centres"].items()
        ]

    def read(self, items=None, screen=None):
        with mock.patch.object(table, "badge", return_value=None):
            return table.read_seats(
                self.fixture["items"] if items is None else items,
                self.seats,
                self.screen if screen is None else screen,
            )

    def test_user_screenshot_labels_are_separate_from_nicknames(self):
        result = self.read()
        self.assertEqual(
            {seat: rec.get("label") for seat, rec in result.items() if seat != "ME"},
            self.fixture["expected"],
        )
        self.assertNotIn("label", result["ME"])
        self.assertEqual(result["TR"]["name"], "Nico R.®")
        self.assertEqual(result["BL"]["name"], "Диасн")

    def test_white_text_in_label_position_is_not_a_label(self):
        screen = SimpleNamespace(w=505, h=917, px=lambda x, y: (230, 230, 230))
        self.assertFalse(
            any(rec.get("label") for rec in self.read(screen=screen).values())
        )

    def test_split_words_of_one_note_are_joined_in_screen_order(self):
        items = [it for it in self.fixture["items"] if it["t"] != "1 рейзит"]
        items += [
            {"t": "рейзит", "x": 22, "y": 824, "w": 52, "h": 16},
            {"t": "1", "x": 9, "y": 824, "w": 9, "h": 16},
        ]
        self.assertEqual(self.read(items)["BL"].get("label"), "1 рейзит")

    def test_amount_in_label_position_is_not_an_identity(self):
        items = deepcopy(self.fixture["items"])
        next(it for it in items if it["t"] == "dmu")["t"] = "928K"
        self.assertNotIn("label", self.read(items)["TL"])

    def test_showdown_captions_are_not_player_notes(self):
        for caption in (
            "High card",
            "One pair",
            "Ong pair",
            "Ong Rair",
            "Two pair",
            "Three of a kind",
            "Straight",
            "  STRAIGHT  ",
            "Flush",
            "Full house",
            "Four of a kind",
            "Straight flush",
            "Royal flush",
        ):
            with self.subTest(caption=caption):
                items = deepcopy(self.fixture["items"])
                next(it for it in items if it["t"] == "dmu")["t"] = caption
                self.assertNotIn("label", self.read(items)["TL"])

    def test_caption_word_inside_a_user_note_is_preserved(self):
        items = deepcopy(self.fixture["items"])
        next(it for it in items if it["t"] == "dmu")["t"] = "straight-player"
        self.assertEqual(self.read(items)["TL"]["label"], "straight-player")

    def test_two_text_lines_in_one_label_area_are_ambiguous(self):
        items = deepcopy(self.fixture["items"])
        items.append({"t": "second", "x": 25, "y": 35, "w": 33, "h": 12})
        screen = SimpleNamespace(w=505, h=917, px=lambda x, y: (210, 220, 30))
        self.assertNotIn("label", self.read(items, screen)["TL"])


class TestLabelIdentity(unittest.TestCase):
    def test_case_and_repeated_spaces_are_normalized_without_merging_scripts(self):
        self.assertEqual(players.label_key(" AL  FA "), players.label_key("al fa"))
        self.assertNotEqual(players.label_key("ALFA"), players.label_key("АLFA"))

    def test_ocr_spaces_inside_a_recorded_note_keep_the_same_profile(self):
        for before, after in (
            ("bot794", "bot7 94"),
            ("bot1 6nurs", "bot16nurs"),
            ("bot16nurs", "bot 1 6nurs"),
            ("bot759", "bo t759"),
        ):
            with self.subTest(before=before, after=after):
                self.assertEqual(players.label_key(before), players.label_key(after))
                self.assertEqual(players.profile_id(before), players.profile_id(after))
                self.assertFalse(players.label_changed(before, after))
        self.assertTrue(players.label_changed("bot794", "bot795"))

    def test_ocr_slash_for_seven_keeps_the_same_profile(self):
        for before, after in (
            ("bot742", "bot/42"),
            ("bot572", "bot5/2"),
            ("bot837", "bot83/"),
            ("bot760", "bot/ 60"),
            ("bot776", "bot7/6"),
        ):
            with self.subTest(before=before, after=after):
                self.assertEqual(players.label_key(before), players.label_key(after))
                self.assertEqual(players.profile_id(before), players.profile_id(after))
                self.assertFalse(players.label_changed(before, after))
        self.assertTrue(players.label_changed("bot742", "bot/43"))
        self.assertEqual(players.label_key("bot/ 60"), "bot760")
        self.assertEqual(players.label_key(players.label_key("bot/ 60")), "bot760")

    def test_dots_split_by_a_space_still_mark_a_clipped_note(self):
        for label in ("bot12. ..", "bot12.. .", "bot12 ...", "bot12…"):
            with self.subTest(label=label):
                self.assertEqual(players.label_key(label), "")
                self.assertEqual(players.profile_id(label), "")
                self.assertEqual(players.identities({"TL": {"label": label}}), {})
        for label in ("bot7 94", " AL  FA ", "1 рейзит"):
            with self.subTest(label=label):
                key = players.label_key(label)
                self.assertEqual(players.label_key(key), key)

    def test_dotless_i_cannot_prove_the_same_profile(self):
        self.assertNotEqual(players.label_key("nıran"), players.label_key("niran"))
        self.assertTrue(players.label_changed("niran", "nıran"))

    def test_similar_codes_and_long_notes_stay_distinct(self):
        seats = {
            "TL": {"label": "ALFA"},
            "TR": {"label": "ALFB"},
            "BL": {"label": "opponent-alpha"},
            "BR": {"label": "opponent-bravo"},
        }
        self.assertEqual(set(players.unique_labels(seats)), set(seats))

    def test_duplicates_and_incomplete_labels_are_not_evidence(self):
        seats = {
            "TL": {"label": "ALFA"},
            "TR": {"label": " alfa "},
            "BL": {"label": "BRAVO..."},
            "BR": {"label": "CHAR…"},
            "ME": {"label": "UNIQUE"},
        }
        self.assertEqual(players.unique_labels(seats), {})
        for value in (None, 123, "", "?", "1234"):
            self.assertEqual(players.label_key(value), "")


class TestLabeledHistory(unittest.TestCase):
    def opening(self, label="ALFA"):
        s = frame(pot=5000, at_start=True)
        s["seats"]["TR"].update(name="Pyonari", label=label)
        return s

    def test_same_label_preserves_player_through_recorded_ocr_variants(self):
        hand = history.HandHistory("labels:1", ["Ah", "Qh"])
        s = self.opening()
        hand.observe(s)
        for name in ("Руопані", "Рyoпai"):
            s["seats"]["TR"]["name"] = name
            events = hand.observe(s)
            self.assertFalse(any(e.get("reason") == "player_changed" for e in events))
            self.assertTrue(hand.pot_ledger.context(1000)["known"])
        self.assertEqual(hand.events[0]["players"]["TR"]["label"], "ALFA")

    def test_changed_label_invalidates_even_an_identical_nickname(self):
        hand = history.HandHistory("labels:1", ["Ah", "Qh"])
        s = self.opening()
        hand.observe(s)
        s["seats"]["TR"].update(label="BRAVO", stack=55555)
        events = hand.observe(s)
        gap = next((e for e in events if e.get("reason") == "player_changed"), None)
        self.assertIsNotNone(gap)
        self.assertEqual((gap["previous_label"], gap["label"]), ("ALFA", "BRAVO"))
        self.assertFalse(hand.pot_ledger.context(1000)["known"])

    def test_temporarily_hidden_label_is_retained_with_a_readable_name(self):
        hand = history.HandHistory("labels:1", ["Ah", "Qh"])
        s = self.opening()
        hand.observe(s)
        del s["seats"]["TR"]["label"]
        self.assertFalse(
            any(e.get("reason") == "player_changed" for e in hand.observe(s))
        )
        s["seats"]["TR"].update(name="Руопані", label="ALFA")
        self.assertFalse(
            any(e.get("reason") == "player_changed" for e in hand.observe(s))
        )

    def test_duplicate_or_clipped_label_cannot_hide_a_replacement(self):
        for label in ("ALFA", "ALFA…"):
            with self.subTest(label=label):
                hand = history.HandHistory("labels:1", ["Ah", "Qh"])
                s = self.opening(label)
                s["seats"]["TL"]["label"] = label
                hand.observe(s)
                s["seats"]["TR"].update(name="Other player", stack=55555)
                self.assertTrue(
                    any(e.get("reason") == "player_changed" for e in hand.observe(s))
                )

    def test_new_duplicate_cannot_reuse_the_remembered_unique_label(self):
        hand = history.HandHistory("labels:1", ["Ah", "Qh"])
        s = self.opening()
        hand.observe(s)
        s["seats"]["TL"]["label"] = "ALFA"
        s["seats"]["TR"].update(name="Other player", stack=55555)
        self.assertTrue(
            any(e.get("reason") == "player_changed" for e in hand.observe(s))
        )

    def test_a_hidden_duplicate_does_not_turn_a_shared_note_into_an_identity(self):
        hand = history.HandHistory("labels:1", ["Ah", "Qh"])
        s = self.opening()
        s["seats"]["TL"]["label"] = "ALFA"
        hand.observe(s)
        del s["seats"]["TL"]["label"]
        hand.observe(s)
        s["seats"]["TR"].update(name="Other player", stack=55555)
        self.assertTrue(
            any(e.get("reason") == "player_changed" for e in hand.observe(s))
        )

    def test_a_different_shared_note_still_contradicts_the_known_identity(self):
        hand = history.HandHistory("labels:1", ["Ah", "Qh"])
        s = self.opening()
        hand.observe(s)
        for rec in (s["seats"]["TL"], s["seats"]["TR"]):
            rec["label"] = "BRAVO"
        s["seats"]["TR"]["stack"] = 55555
        self.assertTrue(
            any(
                e.get("reason") == "player_changed" and e.get("seat") == "TR"
                for e in hand.observe(s)
            )
        )

    def test_unread_nickname_is_allowed_with_the_same_unique_label(self):
        hand = history.HandHistory("labels:1", ["Ah", "Qh"])
        s = self.opening()
        hand.observe(s)
        s["seats"]["TR"]["name"] = None
        self.assertFalse(
            any(e.get("reason") == "player_changed" for e in hand.observe(s))
        )
        self.assertTrue(hand.pot_ledger.context(1000)["known"])

    def test_leaving_a_seat_removes_its_remembered_label(self):
        hand = history.HandHistory("labels:1", ["Ah", "Qh"])
        s = self.opening()
        hand.observe(s)
        del s["seats"]["TR"]
        hand.observe(s)
        self.assertNotIn("TR", hand.labels)

    def test_unlabeled_frames_keep_the_existing_ocr_policy(self):
        hand = history.HandHistory("labels:1", ["Ah", "Qh"])
        s = self.opening()
        del s["seats"]["TR"]["label"]
        hand.observe(s)
        s["seats"]["TR"]["name"] = "Руопані"
        self.assertFalse(
            any(e.get("reason") == "player_changed" for e in hand.observe(s))
        )


class TestLabeledAmounts(unittest.TestCase):
    def opening(self):
        s = qdtd()
        s["seats"]["TL"].update(name="Pyonari", label="ALFA")
        return s

    def paid(self, s):
        s = deepcopy(s)
        s["seats"]["TL"]["stack"] = 62627
        rounded(s["seats"]["TL"], "bet", 10000)
        return s

    def test_same_label_keeps_exact_stack_anchor_after_name_ocr_changes(self):
        tracker = AmountTracker()
        s = self.opening()
        tracker.accept(s)
        after = self.paid(s)
        after["seats"]["TL"]["name"] = "Руопані"
        result, report = tracker.resolve(after)
        self.assertEqual(result["seats"]["TL"]["bet"], 10373)
        self.assertTrue(report["recoveries"])

    def test_changed_label_discards_anchor_even_if_nickname_stays(self):
        tracker = AmountTracker()
        s = self.opening()
        tracker.accept(s)
        after = self.paid(s)
        after["seats"]["TL"]["label"] = "BRAVO"
        result, report = tracker.resolve(after)
        self.assertEqual(result, after)
        self.assertFalse(report["recoveries"])

    def test_hidden_then_returning_label_keeps_only_the_same_player_anchor(self):
        for next_label, expected in (("ALFA", 10373), ("BRAVO", 10000)):
            with self.subTest(next_label=next_label):
                tracker = AmountTracker()
                s = self.opening()
                tracker.accept(s)
                hidden = deepcopy(s)
                del hidden["seats"]["TL"]["label"]
                tracker.resolve(hidden)
                after = self.paid(hidden)
                after["seats"]["TL"].update(name="Руопані", label=next_label)
                result, _ = tracker.resolve(after)
                self.assertEqual(result["seats"]["TL"]["bet"], expected)

    def test_an_unreliable_note_does_not_erase_the_last_reliable_note(self):
        for unreliable in ("BRAVO…", "duplicate"):
            with self.subTest(unreliable=unreliable):
                tracker = AmountTracker()
                s = self.opening()
                tracker.accept(s)
                middle = deepcopy(s)
                middle["seats"]["TL"]["label"] = (
                    "BRAVO" if unreliable == "duplicate" else unreliable
                )
                if unreliable == "duplicate":
                    middle["seats"]["TR"]["label"] = "BRAVO"
                tracker.resolve(middle)
                middle["seats"]["TL"]["label"] = "BRAVO"
                middle["seats"]["TR"].pop("label", None)
                tracker.resolve(middle)
                after = self.paid(middle)
                after["seats"]["TL"]["name"] = "Other player"
                result, report = tracker.resolve(after)
                self.assertEqual(result, after)
                self.assertFalse(report["recoveries"])

    def test_a_changed_shared_label_cannot_restore_money_from_the_old_player(self):
        tracker = AmountTracker()
        s = self.opening()
        tracker.accept(s)
        after = self.paid(s)
        after["seats"]["TL"]["label"] = "BRAVO"
        after["seats"]["TR"]["label"] = "BRAVO"
        result, report = tracker.resolve(after)
        self.assertEqual(result, after)
        self.assertFalse(report["recoveries"])

    def test_labels_do_not_cross_streets_or_seat_compositions(self):
        for change in ("board", "seats", "duplicate"):
            with self.subTest(change=change):
                tracker = AmountTracker()
                s = self.opening()
                tracker.accept(s)
                after = self.paid(s)
                after["seats"]["TL"]["name"] = "Руопані"
                if change == "board":
                    after["board"].append("Ah")
                elif change == "seats":
                    del after["seats"]["BL"]
                else:
                    after["seats"]["TR"]["label"] = "ALFA"
                result, report = tracker.resolve(after)
                self.assertEqual(result, after)
                self.assertFalse(report["recoveries"])


class TestRecordedLabelSpace(unittest.TestCase):
    def test_space_in_a_recorded_note_keeps_the_player_and_his_flop_wager(self):
        with gzip.open(
            Path(__file__).parent / "fixtures" / "label-space-20261201.json.gz", "rt"
        ) as source:
            fixture = json.load(source)
        hand = history.HandHistory(fixture["hand_id"], fixture["hole"])
        labels = set()
        for snapshot_ in fixture["snapshots"]:
            labels.add(snapshot_["seats"]["BR"]["label"])
            hand.observe(deepcopy(snapshot_))
        self.assertEqual(labels, {"bot794", "bot7 94"})
        self.assertFalse(any(e.get("reason") == "player_changed" for e in hand.events))
        last = fixture["snapshots"][-1]
        self.assertEqual(hand.profile_ids.get("BR"), "label:bot794")
        self.assertEqual(players.identities(last["seats"])["BR"], "label:bot794")
        wagers = [
            e
            for e in hand.events
            if e.get("type") == "action"
            and e.get("street") == "flop"
            and e.get("seat") == "BR"
        ]
        self.assertEqual(wagers[0]["action"], "bet")
        self.assertEqual(sum(e["amount"] for e in wagers), 1000)
        result = analysis.context(
            hand, fixture["hole"], last["board"], 0, seat_order=last["seat_order"]
        )
        self.assertTrue(result["known"], result["reasons"])


class TestRecordedLabelSlash(unittest.TestCase):
    def test_slash_read_for_seven_keeps_the_player_before_our_decision(self):
        with gzip.open(
            Path(__file__).parent / "fixtures" / "label-slash-20261119.json.gz", "rt"
        ) as source:
            fixture = json.load(source)
        hand = history.HandHistory(fixture["hand_id"], fixture["hole"])
        labels = []
        for snapshot_ in fixture["snapshots"]:
            labels.append(snapshot_["seats"]["TR"]["label"])
            hand.observe(deepcopy(snapshot_))
        self.assertEqual(labels, ["bot/60", "bot760"])
        self.assertFalse(any(e.get("reason") == "player_changed" for e in hand.events))
        self.assertEqual(hand.profile_ids.get("TR"), "label:bot760")
        last = fixture["snapshots"][-1]
        self.assertEqual(players.identities(last["seats"])["TR"], "label:bot760")
        self.assertNotIn("player_changed", hand.pot_ledger.context(500)["reasons"])


class TestLabeledEquity(unittest.TestCase):
    def test_label_preserves_equity_on_a_controlled_variant_of_a_recorded_hand(self):
        hole, board = ["As", "Ad"], ["Ac", "7d", "2s"]
        hand = history.HandHistory("labels:1", hole)
        opening = snapshot({"ME": 100, "A": 100}, {"ME": 1000, "A": 100})
        opening["seats"]["A"].update(name="Pyonari", label="ALFA")
        hand.observe(opening)
        after = snapshot(
            {"ME": 0, "A": 100}, {"ME": 1000, "A": 0}, board=board, pot=300
        )
        after["seats"]["A"].update(name="Руопані", label="ALFA")
        hand.observe(after)
        result = analysis.context(hand, hole, board, 100, seat_order=["A", "ME"])
        self.assertTrue(result["known"], result["reasons"])
        self.assertTrue(result["required"])
