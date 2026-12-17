"""The real note workflow never replaces an existing note or replays uncertain input."""

import importlib.util
import subprocess
import unittest
from contextlib import ExitStack
from types import SimpleNamespace
from unittest import mock

from pokerbot import settings
from pokerbot.adapters.vision import player_notes as note_vision
from pokerbot.engine import actions
from pokerbot.engine.state import HandState, SessionState
from pokerbot.poker import players
from pokerbot.poker.history import HandHistory
from tests.test_note_vision import recorded_note_frame

READ_NOTE_VIEW = note_vision.read


def note_module(test):
    test.assertIsNotNone(importlib.util.find_spec("pokerbot.engine.player_notes"))
    from pokerbot.engine import player_notes

    test.assertTrue(callable(getattr(player_notes, "maybe_start", None)))
    return player_notes


class TestPlayerNotes(unittest.TestCase):
    def setUp(self):
        self.now = 100.0
        self.frame = SimpleNamespace(
            w=1080, h=2340, _history_time="now", px=lambda x, y: (50, 90, 120)
        )
        self.hole = ["Ah", "Kd"]
        self.board = ["Qs", "8c", "3h"]
        self.hand = HandHistory("notes:1", self.hole)
        self.hand.previous = {
            "time": "now",
            "board": self.board,
            "table_size": 5,
            "pot": 2000,
            "seats": {
                "ME": {"cards": False, "badge": "fold"},
                "BR": {
                    "cards": True,
                    "name": "zyre03",
                    "label": None,
                    "stack": 2000,
                    "stack_step": 1,
                    "stack_exact": True,
                },
                "TL": {
                    "cards": True,
                    "name": "other",
                    "label": "regular",
                    "stack": 2000,
                    "stack_step": 1,
                    "stack_exact": True,
                },
            },
        }
        self.hand.events = [{"type": "input_sent", "action": "fold"}]
        self.rows = []
        self.journal = SimpleNamespace(
            hand=self.hand,
            key=1,
            disabled=False,
            event=lambda kind, now, **fields: self.rows.append(
                dict(type=kind, **fields)
            ),
        )
        self.session = SessionState(
            history=self.journal, hand=HandState(hole=tuple(self.hole), history_id=1)
        )
        self.args = settings.Settings(auto_notes=True)
        self.info = {"buttons": [], "items": []}

    def start(self, notes):
        return notes.maybe_start(
            self.session, self.args, self.frame, [], self.board, self.info
        )

    def io(self, notes):
        stack = ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(
            mock.patch.object(notes.time, "monotonic", side_effect=lambda: self.now)
        )
        stack.enter_context(mock.patch.object(notes.logger, "safe_log"))
        tap = stack.enter_context(
            mock.patch.object(
                notes.android, "tap", return_value=SimpleNamespace(returncode=0)
            )
        )
        stack.enter_context(
            mock.patch.object(
                notes.android, "type_text", return_value=SimpleNamespace(returncode=0)
            )
        )
        text = stack.enter_context(
            mock.patch.object(
                notes.android,
                "fill_note",
                return_value=SimpleNamespace(returncode=0),
                create=True,
            )
        )
        reserve = stack.enter_context(
            mock.patch.object(
                notes.storage, "reserve_player_note", return_value="bot002"
            )
        )
        stack.enter_context(
            mock.patch.object(notes.android, "grab_once", return_value=self.frame)
        )
        stack.enter_context(
            mock.patch.object(notes.image, "png_from", return_value="frame.png")
        )
        stack.enter_context(mock.patch.object(notes.android, "ocr", return_value=[]))
        view = stack.enter_context(
            mock.patch.object(
                notes.note_vision,
                "read",
                return_value={"kind": "unknown", "occluded": True},
            )
        )
        stack.enter_context(
            mock.patch.object(
                notes.cards, "read_cards", return_value=([], self.board, [])
            )
        )
        stack.enter_context(
            mock.patch.object(notes.table, "screen_kind", return_value="table")
        )
        stack.enter_context(
            mock.patch.object(
                notes.table, "read_seats", return_value={"BR": {"label": "bot002"}}
            )
        )
        return tap, text, reserve, view

    def test_real_module_exists(self):
        player_notes = note_module(self)
        self.assertTrue(callable(getattr(player_notes, "step", None)))

    def test_create_only_after_explicit_loaded_empty_profile_and_verify_save(self):
        notes = note_module(self)
        tap, text, reserve, view = self.io(notes)
        self.assertTrue(self.start(notes))
        self.assertEqual(tap.call_count, 1)
        view.return_value = {
            "kind": "profile_loading",
            "occluded": True,
            "close": (184, 735),
        }
        notes.step(self.session, self.args, [])
        reserve.assert_not_called()
        self.assertEqual(tap.call_count, 1)
        view.return_value = {
            "kind": "profile",
            "occluded": True,
            "empty": True,
            "name": "zyre03",
            "add": (335, 1197),
            "close": (184, 735),
        }
        notes.step(self.session, self.args, [])
        self.assertEqual(tap.call_count, 2)
        editor = {
            "kind": "editor",
            "occluded": True,
            "text": "",
            "cancel": (270, 610),
            "confirm": (808, 610),
            "yellow": (340, 448),
            "yellow_selected": False,
        }
        view.return_value = editor
        notes.step(self.session, self.args, [])
        text.assert_called_once()
        reserve.assert_called_once()
        self.assertEqual(tap.call_count, 2)
        view.return_value = dict(editor, text="bot002", yellow_selected=True)
        notes.step(self.session, self.args, [])
        self.assertEqual(tap.call_args.args[:2], (808, 610))
        view.return_value = {"kind": "unknown", "occluded": False}
        notes.step(self.session, self.args, [])
        self.assertFalse(notes.active(self.session))
        self.assertTrue(any(r.get("status") == "saved" for r in self.rows))
        self.assertFalse(self.start(notes))
        self.assertEqual(reserve.call_count, 1)

    def test_existing_note_of_any_color_is_only_closed(self):
        notes = note_module(self)
        tap, text, reserve, view = self.io(notes)
        self.start(notes)
        view.return_value = {
            "kind": "profile",
            "occluded": True,
            "empty": False,
            "name": "zyre03",
            "label": "my red note",
            "close": (184, 735),
        }
        notes.step(self.session, self.args, [])
        self.assertEqual(tap.call_args.args[:2], (184, 735))
        text.assert_not_called()
        reserve.assert_not_called()
        view.return_value = {"kind": "unknown", "occluded": False}
        notes.step(self.session, self.args, [])
        self.assertFalse(notes.active(self.session))

    def test_unread_profile_note_stays_pending_after_closing(self):
        notes = note_module(self)
        _, text, reserve, view = self.io(notes)
        self.start(notes)
        view.return_value = {
            "kind": "profile",
            "occluded": True,
            "name": "zyre03",
            "close": (184, 735),
        }
        notes.step(self.session, self.args, [])
        view.return_value = {"kind": "unknown", "occluded": False}
        notes.step(self.session, self.args, [])
        self.assertFalse(
            any(row.get("status") == "existing_preserved" for row in self.rows)
        )
        self.session.hand.history_id = self.journal.key = 2
        self.assertTrue(self.start(notes))
        text.assert_not_called()
        reserve.assert_not_called()

    def test_closed_profile_finishes_on_real_table_with_neutral_avatars(self):
        notes = note_module(self)
        from tests.test_note_vision import item, recorded_clear_table

        real_view = notes.note_vision.read
        real_kind = notes.table.screen_kind
        tap, text, reserve, view = self.io(notes)
        view.side_effect = real_view
        self.start(notes)
        self.session.player_notes["attempt"].update(
            stage="closing", result="existing_preserved"
        )
        items = [item("2.5K / 5K", 465, 134, 150, 38)]
        with (
            mock.patch.object(
                notes.android, "grab_once", return_value=recorded_clear_table()
            ),
            mock.patch.object(notes.android, "ocr", return_value=items),
            mock.patch.object(notes.table, "screen_kind", side_effect=real_kind),
        ):
            notes.step(self.session, self.args, [])
        self.assertFalse(notes.active(self.session))
        self.assertEqual(tap.call_count, 1)
        text.assert_not_called()
        reserve.assert_not_called()
        self.assertTrue(
            any(row.get("status") == "existing_preserved" for row in self.rows)
        )

    def test_disabled_and_dry_run_never_touch_phone_or_counter(self):
        notes = note_module(self)
        tap, text, reserve, _ = self.io(notes)
        for args in (
            settings.Settings(auto_notes=False),
            settings.Settings(auto_notes=True, dry_run=True),
        ):
            self.args = args
            self.assertFalse(self.start(notes))
        tap.assert_not_called()
        text.assert_not_called()
        reserve.assert_not_called()

    def test_fold_badge_and_delivered_fold_are_both_required(self):
        notes = note_module(self)
        tap, _, _, _ = self.io(notes)
        self.hand.events = [{"type": "decision", "action": "fold"}]
        self.assertFalse(self.start(notes))
        self.hand.events = [{"type": "input_sent", "action": "fold"}]
        self.hand.previous["seats"]["ME"]["badge"] = None
        self.assertFalse(self.start(notes))
        tap.assert_not_called()

    def test_heads_up_fold_does_not_open_a_profile(self):
        notes = note_module(self)
        tap, _, _, _ = self.io(notes)
        self.hand.previous["seats"].pop("TL")
        self.assertFalse(self.start(notes))
        tap.assert_not_called()

    def test_turn_and_river_defer_notes_until_another_hand(self):
        notes = note_module(self)
        tap, _, _, _ = self.io(notes)
        for board in (self.board + ["2d"], self.board + ["2d", "Tc"]):
            with self.subTest(board=board):
                self.session.player_notes.clear()
                tap.reset_mock()
                self.board = board
                self.hand.previous["board"] = board
                self.assertFalse(self.start(notes))
                tap.assert_not_called()

    def test_two_opponents_must_still_be_able_to_act(self):
        notes = note_module(self)
        tap, _, _, _ = self.io(notes)
        other = self.hand.previous["seats"]["TL"]
        for stack, badge in ((0, None), (None, None), (2000, "allin"), (2000, "fold")):
            with self.subTest(stack=stack, badge=badge):
                self.session.player_notes.clear()
                tap.reset_mock()
                other.update(stack=stack, badge=badge)
                self.assertFalse(self.start(notes))
                tap.assert_not_called()

    def test_conflicting_or_unproven_stack_cannot_supply_the_second_actor(self):
        notes = note_module(self)
        tap, text, reserve, _ = self.io(notes)
        other = self.hand.previous["seats"]["TL"]
        for reading in (
            {"stack": 2000, "stack_step": 0, "stack_exact": False},
            {"stack": 2000},
            {"stack": 2000, "stack_step": None, "stack_exact": False},
            {"stack": 2001, "stack_step": 10, "stack_exact": False},
            {"stack": 0, "stack_step": 10, "stack_exact": False},
        ):
            with self.subTest(reading=reading):
                self.session.player_notes.clear()
                tap.reset_mock()
                other.pop("stack_step", None)
                other.pop("stack_exact", None)
                other.update(reading)
                self.assertFalse(self.start(notes))
                tap.assert_not_called()
        text.assert_not_called()
        reserve.assert_not_called()

    def test_exact_and_rounded_positive_stacks_still_supply_the_second_actor(self):
        notes = note_module(self)
        tap, text, reserve, _ = self.io(notes)
        for label in ("2000", "2K", "1.17M"):
            with self.subTest(label=label):
                self.session.player_notes.clear()
                tap.reset_mock()
                step = notes.table.amount_step(label)
                self.hand.previous["seats"]["TL"].update(
                    stack=notes.table.parse_amount(label),
                    stack_step=step,
                    stack_exact=step == 1,
                )
                self.assertTrue(self.start(notes))
                tap.assert_called_once()
        text.assert_not_called()
        reserve.assert_not_called()

    def test_confirmed_folds_and_all_in_are_not_counted_as_actionable_opponents(self):
        notes = note_module(self)
        tap, _, _, _ = self.io(notes)
        for source in ("history_fold", "ledger_fold", "all_in"):
            self.session.player_notes.clear()
            tap.reset_mock()
            self.hand.folded.clear()
            self.hand.pot_ledger.folded.clear()
            self.hand.pot_ledger.all_in_status.states.clear()
            if source == "history_fold":
                self.hand.folded.add("TL")
            elif source == "ledger_fold":
                self.hand.pot_ledger.folded.add("TL")
            else:
                self.hand.pot_ledger.all_in_status.states["TL"] = "all_in"
            with self.subTest(source=source):
                self.assertFalse(self.start(notes))
                tap.assert_not_called()

    def test_cancelled_note_can_be_attempted_again_in_the_next_hand(self):
        notes = note_module(self)
        _, _, _, view = self.io(notes)
        self.assertTrue(self.start(notes))
        self.session.player_notes["attempt"].update(stage="closing")
        view.return_value = {"kind": "unknown", "occluded": False}
        notes.step(self.session, self.args, [])
        self.assertFalse(self.start(notes))
        self.session.hand.history_id = self.journal.key = 2
        self.assertTrue(self.start(notes))

    def test_cancelled_candidate_moves_behind_other_pending_players(self):
        notes = note_module(self)
        _, _, _, view = self.io(notes)
        self.hand.previous["seats"]["TR"] = {
            "cards": True,
            "name": "third",
            "label": None,
            "stack": 2000,
            "stack_step": 1,
            "stack_exact": True,
        }
        self.assertTrue(self.start(notes))
        self.assertEqual(self.session.player_notes["attempt"]["seat"], "TR")
        self.session.player_notes["attempt"].update(stage="closing")
        view.return_value = {"kind": "unknown", "occluded": False}
        notes.step(self.session, self.args, [])
        self.assertEqual(list(self.session.player_notes["pending"]), ["BR", "TR"])
        self.session.hand.history_id = self.journal.key = 2
        self.assertTrue(self.start(notes))
        self.assertEqual(self.session.player_notes["attempt"]["seat"], "BR")

    def test_pending_queue_drops_departed_replaced_and_already_marked_players(self):
        notes = note_module(self)
        self.io(notes)
        self.session.player_notes["pending"] = {
            "BR": "old-name",
            "TR": "gone",
            "TL": "other",
        }
        self.assertTrue(self.start(notes))
        self.assertEqual(
            self.session.player_notes["pending"], {"BR": players.skeleton("zyre03")}
        )

    def test_named_hero_is_never_a_note_candidate_on_a_fully_marked_table(self):
        notes = note_module(self)
        tap, _, _, _ = self.io(notes)
        self.hand.previous["seats"]["ME"].update(name="Luna", label=None)
        self.hand.previous["seats"]["BR"]["label"] = "known"
        self.assertFalse(self.start(notes))
        tap.assert_not_called()

    def nine_seats(self):
        self.session.table_size = 9
        seats = self.hand.previous["seats"]
        self.hand.previous["table_size"] = 9
        seats["ME"].update(name="Luna", label=None)
        seats["TL"]["label"] = None
        seats["BR"]["label"] = "known"
        for seat in ("T2", "T3", "TR", "B4", "B2", "BL"):
            seats[seat] = {
                "cards": True,
                "name": seat + "name",
                "label": None,
                "stack": 2000,
                "stack_step": 1,
                "stack_exact": True,
            }
        return seats

    def test_nine_seat_table_queues_every_unmarked_opponent(self):
        notes = note_module(self)
        tap, _, _, _ = self.io(notes)
        self.nine_seats()
        self.assertTrue(self.start(notes))
        self.assertEqual(
            set(self.session.player_notes["pending"]),
            {"TL", "T2", "T3", "TR", "B4", "B2", "BL"},
        )
        self.assertEqual(self.session.player_notes["attempt"]["seat"], "TL")
        self.assertEqual(tap.call_args.args[:2], (91, 339))

    def test_nine_seat_note_taps_the_new_seat_avatar(self):
        notes = note_module(self)
        tap, _, _, _ = self.io(notes)
        seats = self.nine_seats()
        seats["TL"]["label"] = "known"
        self.assertTrue(self.start(notes))
        self.assertEqual(self.session.player_notes["attempt"]["seat"], "T2")
        self.assertEqual(tap.call_args.args[:2], (316, 281))

    def test_no_note_when_the_snapshot_is_of_another_table_size(self):
        notes = note_module(self)
        tap, _, _, _ = self.io(notes)
        self.nine_seats()
        self.hand.previous["table_size"] = 5
        self.assertFalse(self.start(notes))
        self.session.table_size = 5
        self.hand.previous["table_size"] = 9
        self.assertFalse(self.start(notes))
        tap.assert_not_called()

    def test_queue_contains_only_the_four_opponents_when_every_player_has_a_name(self):
        notes = note_module(self)
        self.io(notes)
        seats = self.hand.previous["seats"]
        seats["ME"].update(name="Luna", label=None)
        seats["TL"]["label"] = None
        for seat in ("TR", "BL"):
            seats[seat] = {
                "cards": True,
                "name": seat,
                "label": None,
                "stack": 2000,
                "stack_step": 1,
                "stack_exact": True,
            }
        self.assertTrue(self.start(notes))
        self.assertEqual(
            set(self.session.player_notes["pending"]), {"TL", "TR", "BR", "BL"}
        )

    def test_changed_profile_identity_is_closed_without_adding_a_note(self):
        notes = note_module(self)
        tap, text, reserve, view = self.io(notes)
        self.start(notes)
        view.return_value = {
            "kind": "profile",
            "occluded": True,
            "empty": True,
            "name": "replacement",
            "add": (335, 1197),
            "close": (184, 735),
        }
        notes.step(self.session, self.args, [])
        self.assertEqual(tap.call_args.args[:2], (184, 735))
        text.assert_not_called()
        reserve.assert_not_called()

    def test_nearly_expired_work_budget_closes_instead_of_opening_the_editor(self):
        notes = note_module(self)
        tap, _, reserve, view = self.io(notes)
        self.start(notes)
        self.now = 100.0 + notes.BUDGET_SECONDS - 1
        view.return_value = {
            "kind": "profile",
            "occluded": True,
            "empty": True,
            "name": "zyre03",
            "add": (335, 1197),
            "close": (184, 735),
        }
        notes.step(self.session, self.args, [])
        self.assertEqual(tap.call_args.args[:2], (184, 735))
        reserve.assert_not_called()

    def test_composite_fill_requires_a_verified_yellow_control(self):
        notes = note_module(self)
        _, text, reserve, view = self.io(notes)
        self.start(notes)
        self.session.player_notes["attempt"]["stage"] = "editing"
        view.return_value = {
            "kind": "editor",
            "occluded": True,
            "text": "",
            "cancel": (270, 610),
            "confirm": (808, 610),
        }
        notes.step(self.session, self.args, [])
        reserve.assert_not_called()
        text.assert_not_called()

    def test_composite_fill_timeout_stops_and_is_never_repeated(self):
        notes = note_module(self)
        tap, text, _, view = self.io(notes)
        self.start(notes)
        self.session.player_notes["attempt"]["stage"] = "editing"
        view.return_value = {
            "kind": "editor",
            "occluded": True,
            "text": "",
            "cancel": (270, 610),
            "confirm": (808, 610),
            "yellow": (340, 448),
        }
        text.side_effect = subprocess.TimeoutExpired("adb", 0.2)
        for _ in range(2):
            with self.assertRaises(actions.InputUncertain):
                notes.step(self.session, self.args, [])
        self.assertEqual(text.call_count, 1)
        self.assertEqual(tap.call_count, 1)

    def test_fill_readback_must_verify_both_text_and_selected_color_before_ok(self):
        notes = note_module(self)
        tap, text, _, view = self.io(notes)
        for content, selected, reason in (
            ("wrong", True, "note_text_mismatch"),
            ("bot002", False, "note_color_unconfirmed"),
        ):
            with self.subTest(content=content, selected=selected):
                self.session.player_notes.clear()
                tap.reset_mock()
                self.start(notes)
                self.session.player_notes["attempt"].update(
                    stage="filled", label="bot002"
                )
                view.return_value = {
                    "kind": "editor",
                    "occluded": True,
                    "text": content,
                    "yellow_selected": selected,
                    "confirm": (808, 610),
                }
                notes.step(self.session, self.args, [])
                self.assertEqual(
                    self.session.player_notes["attempt"].get("reason"), reason
                )
                self.assertEqual(tap.call_count, 1)
        text.assert_not_called()

    def test_stale_snapshot_and_active_hero_turn_do_not_open_profile(self):
        notes = note_module(self)
        tap, _, _, _ = self.io(notes)
        self.hand.previous["time"] = "earlier"
        self.assertFalse(self.start(notes))
        self.hand.previous["time"] = "now"
        self.info["buttons"] = [("Fold", 100, 2150)]
        self.assertFalse(self.start(notes))
        tap.assert_not_called()

    def test_uncertain_open_is_not_replayed(self):
        notes = note_module(self)
        tap, _, _, _ = self.io(notes)
        tap.side_effect = subprocess.TimeoutExpired("adb", 0.2)
        with self.assertRaises(actions.InputUncertain):
            self.start(notes)
        with self.assertRaises(actions.InputUncertain):
            notes.step(self.session, self.args, [])
        self.assertEqual(tap.call_count, 1)

    def test_timeout_closes_only_a_verified_profile(self):
        notes = note_module(self)
        tap, text, reserve, view = self.io(notes)
        self.start(notes)
        self.now += notes.BUDGET_SECONDS + 0.1
        view.return_value = {
            "kind": "profile_loading",
            "occluded": True,
            "close": (184, 735),
        }
        notes.step(self.session, self.args, [])
        self.assertEqual(tap.call_args.args[:2], (184, 735))
        text.assert_not_called()
        reserve.assert_not_called()

    def test_unknown_window_after_cleanup_deadline_ends_without_blind_tap(self):
        notes = note_module(self)
        tap, _, _, _ = self.io(notes)
        self.start(notes)
        self.now += notes.BUDGET_SECONDS + 0.1
        notes.step(self.session, self.args, [])
        self.now += notes.CLEANUP_SECONDS
        notes.step(self.session, self.args, [])
        self.assertFalse(notes.active(self.session))
        self.assertEqual(tap.call_count, 1)

    def test_visible_new_hole_cards_cancel_instead_of_creating_a_note(self):
        notes = note_module(self)
        tap, text, reserve, view = self.io(notes)
        self.start(notes)
        view.return_value = {
            "kind": "profile",
            "occluded": True,
            "empty": True,
            "add": (335, 1197),
            "close": (184, 735),
        }
        with mock.patch.object(
            notes.cards, "read_cards", return_value=(["2s", "2d"], [], [])
        ):
            notes.step(self.session, self.args, [])
        self.assertEqual(tap.call_args.args[:2], (184, 735))
        text.assert_not_called()
        reserve.assert_not_called()

    def test_save_is_not_repeated_when_confirmation_frame_is_delayed(self):
        notes = note_module(self)
        tap, _, _, view = self.io(notes)
        self.start(notes)
        self.session.player_notes["attempt"].update(stage="saving", label="bot002")
        view.return_value = {
            "kind": "editor",
            "occluded": True,
            "text": "bot002",
            "yellow_selected": True,
            "confirm": (808, 610),
        }
        for _ in range(3):
            notes.step(self.session, self.args, [])
        self.assertEqual(tap.call_count, 1)

    def test_save_readback_has_a_bounded_budget_instead_of_an_avoidable_timeout(self):
        notes = note_module(self)
        tap, _, _, view = self.io(notes)
        self.start(notes)
        self.session.player_notes["attempt"].update(stage="filled", label="bot002")
        self.now = 105.0
        view.return_value = {
            "kind": "editor",
            "occluded": True,
            "text": "bot002",
            "yellow_selected": True,
            "confirm": (808, 610),
        }
        notes.step(self.session, self.args, [])
        self.assertEqual(tap.call_count, 2)
        self.now = 105.1
        view.return_value = {"kind": "unknown", "occluded": False}

        def capture(*, timeout):
            if timeout < 1.5:
                raise IOError("not enough time for a normal readback")
            self.now += 1.5
            return self.frame

        with mock.patch.object(notes.android, "grab_once", side_effect=capture):
            notes.step(self.session, self.args, [])
        self.assertFalse(notes.active(self.session))
        self.assertEqual(tap.call_count, 2)
        self.assertLessEqual(self.now, 108)

    def test_close_readback_never_extends_the_absolute_limit(self):
        notes = note_module(self)
        _, _, _, view = self.io(notes)
        self.start(notes)
        self.now = (
            100.0 + notes.BUDGET_SECONDS + notes.CLEANUP_SECONDS
        ) - notes.MIN_INPUT_SECONDS
        view.return_value = {
            "kind": "profile_loading",
            "occluded": True,
            "close": (184, 735),
        }
        notes.step(self.session, self.args, [])
        self.assertLessEqual(
            self.session.player_notes["attempt"]["cleanup_deadline"],
            100.0 + notes.BUDGET_SECONDS + notes.CLEANUP_SECONDS,
        )

    def test_budget_spent_between_read_and_close_ends_without_input(self):
        notes = note_module(self)
        tap, _, _, view = self.io(notes)
        self.start(notes)
        self.now = 100.0 + notes.BUDGET_SECONDS + notes.CLEANUP_SECONDS - 0.5

        def slow_read(*args):
            self.now += 1
            return {"kind": "profile_loading", "occluded": True, "close": (184, 735)}

        view.side_effect = slow_read
        self.assertTrue(notes.step(self.session, self.args, []))
        self.assertEqual(tap.call_count, 1)
        self.assertFalse(notes.active(self.session))
        self.assertIn("window_suspect", self.session.player_notes)
        statuses = [r.get("status") for r in self.rows if r["type"] == "player_note"]
        self.assertEqual(statuses[-1], "window_unverified")

    def test_recorded_editor_with_a_latin_header_saves_the_typed_label(self):
        notes = note_module(self)
        tap, _, _, view = self.io(notes)
        self.start(notes)
        self.session.player_notes["attempt"].update(stage="filled", label="bot2149")
        editor = recorded_note_frame("notes-editor-latin-header-20261203.json.gz")
        view.side_effect = READ_NOTE_VIEW
        with (
            mock.patch.object(notes.android, "grab_once", return_value=editor),
            mock.patch.object(notes.android, "ocr", return_value=editor.items),
        ):
            notes.step(self.session, self.args, [])
        self.assertEqual(tap.call_args.args[:2], (808, 610))
        self.assertEqual(self.session.player_notes["attempt"]["stage"], "saving")

    def test_ok_at_the_end_of_work_gets_a_timeout_it_can_meet(self):
        notes = note_module(self)
        tap, _, _, view = self.io(notes)
        self.start(notes)
        self.session.player_notes["attempt"].update(stage="filled", label="bot006")
        self.now = 100.0 + notes.BUDGET_SECONDS - 0.01
        view.return_value = {
            "kind": "editor",
            "occluded": True,
            "text": "bot006",
            "yellow_selected": True,
            "confirm": (808, 610),
        }
        notes.step(self.session, self.args, [])
        self.assertEqual(tap.call_args.args[:2], (808, 610))
        self.assertGreaterEqual(
            tap.call_args.kwargs["timeout"], notes.MIN_INPUT_SECONDS
        )

    def test_too_little_time_for_a_tap_ends_without_input(self):
        notes = note_module(self)
        tap, _, _, view = self.io(notes)
        self.start(notes)
        self.session.player_notes["attempt"]["cleanup_deadline"] = self.now + 1.4
        self.session.player_notes["attempt"]["stage"] = "cancelled"
        view.return_value = {
            "kind": "profile",
            "occluded": True,
            "close": (184, 735),
        }
        self.assertTrue(notes.step(self.session, self.args, []))
        self.assertEqual(tap.call_count, 1)
        self.assertFalse(notes.active(self.session))

    def test_one_misread_letter_of_the_table_name_is_the_same_player(self):
        notes = note_module(self)
        table = players.skeleton("бродята")
        self.assertTrue(notes._same_player("бродяга", table))
        self.assertFalse(notes._same_player("диван", table))

    def test_refusal_on_the_profile_keeps_its_frame(self):
        notes = note_module(self)
        _, _, _, view = self.io(notes)
        self.start(notes)
        view.return_value = {
            "kind": "profile",
            "occluded": True,
            "name": "zyre03",
            "close": (184, 735),
        }
        with mock.patch.object(
            notes.storage, "keep_debug", return_value="debug/x.png"
        ) as keep:
            notes.step(self.session, self.args, [])
        keep.assert_called_once_with("note-profile_note_unconfirmed")
        aborting = [r for r in self.rows if r.get("status") == "aborting"]
        self.assertEqual(aborting[-1]["shot"], "debug/x.png")

    EMPTY_EDITOR = {
        "kind": "editor",
        "occluded": True,
        "text": "",
        "cancel": (270, 610),
        "confirm": (808, 610),
        "yellow": (340, 448),
    }

    def type_note(self, notes, view):
        """Drive the real editor stage: an empty verified editor gets the reserved label."""
        self.session.player_notes["attempt"]["stage"] = "editing"
        view.return_value = dict(self.EMPTY_EDITOR)
        notes.step(self.session, self.args, [])
        self.assertEqual(self.session.player_notes["attempt"]["stage"], "filled")

    def unsaved_ends(self):
        return [r for r in self.rows if r.get("status") == "window_unverified"]

    def test_typed_note_running_out_of_budget_keeps_its_frame_and_last_reading(self):
        notes = note_module(self)
        _, text, _, view = self.io(notes)
        self.start(notes)
        self.type_note(notes, view)
        text.assert_called_once()
        editor = recorded_note_frame("notes-editor-latin-header-20261203.json.gz")
        header = "Введите метку, которая будет видна только Вaм"
        items = [
            dict(it, t="Введите метку, которая будет видна толbко вам")
            if it["t"] == header
            else it
            for it in editor.items
        ]
        view.side_effect = READ_NOTE_VIEW
        with ExitStack() as stack:
            stack.enter_context(
                mock.patch.object(notes.android, "grab_once", return_value=editor)
            )
            stack.enter_context(
                mock.patch.object(notes.android, "ocr", return_value=items)
            )
            keep = stack.enter_context(
                mock.patch.object(
                    notes.storage, "keep_debug", return_value="debug/unsaved.png"
                )
            )
            notes.step(self.session, self.args, [])
            self.now += notes.BUDGET_SECONDS
            notes.step(self.session, self.args, [])
            self.now += notes.CLEANUP_SECONDS
            notes.step(self.session, self.args, [])
        self.assertFalse(notes.active(self.session))
        keep.assert_called_once_with("note-unsaved")
        ended = self.unsaved_ends()
        self.assertEqual(len(ended), 1)
        self.assertEqual(ended[0]["label"], "bot002")
        self.assertEqual(ended[0]["stage"], "filled")
        self.assertEqual(ended[0]["shot"], "debug/unsaved.png")
        self.assertEqual(ended[0]["last_view"]["kind"], "unknown")
        self.assertEqual(ended[0]["last_view"]["frame"], ended[0]["shot_frame"])

    def test_frame_encoded_after_the_last_reading_is_marked_as_newer(self):
        notes = note_module(self)
        _, _, _, view = self.io(notes)
        self.start(notes)
        self.type_note(notes, view)
        self.now = 100.0 + notes.BUDGET_SECONDS + notes.CLEANUP_SECONDS - 0.5

        def slow_encode(*args):
            self.now += 1
            return "frame.png"

        with ExitStack() as stack:
            stack.enter_context(
                mock.patch.object(notes.image, "png_from", side_effect=slow_encode)
            )
            stack.enter_context(
                mock.patch.object(notes.storage, "keep_debug", return_value="x.png")
            )
            notes.step(self.session, self.args, [])
        self.assertFalse(notes.active(self.session))
        ended = self.unsaved_ends()
        self.assertEqual(ended[0]["last_view"]["frame"], 1)
        self.assertEqual(ended[0]["last_view"]["text"], "")
        self.assertEqual(ended[0]["shot_frame"], 2)

    def test_reserved_number_without_typed_text_keeps_no_unsaved_frame(self):
        notes = note_module(self)
        _, text, reserve, view = self.io(notes)
        self.start(notes)
        self.now = 100.0 + notes.BUDGET_SECONDS - notes.EDITOR_RESERVE_SECONDS - 0.5
        self.session.player_notes["attempt"]["stage"] = "editing"
        view.return_value = dict(self.EMPTY_EDITOR)

        def reserve_with_disk_delay(*args):
            self.now += 1
            return "bot002"

        reserve.side_effect = reserve_with_disk_delay
        with mock.patch.object(notes.storage, "keep_debug") as keep:
            notes.step(self.session, self.args, [])
            view.return_value = {"kind": "unknown", "occluded": True}
            self.now += notes.CLEANUP_SECONDS
            notes.step(self.session, self.args, [])
        text.assert_not_called()
        self.assertFalse(notes.active(self.session))
        keep.assert_not_called()
        self.assertNotIn("shot", self.unsaved_ends()[0])

    def test_budget_running_out_before_typing_keeps_no_extra_frame(self):
        notes = note_module(self)
        self.io(notes)
        self.start(notes)
        with mock.patch.object(notes.storage, "keep_debug") as keep:
            self.now += notes.BUDGET_SECONDS + 0.1
            notes.step(self.session, self.args, [])
            self.now += notes.CLEANUP_SECONDS
            notes.step(self.session, self.args, [])
        self.assertFalse(notes.active(self.session))
        keep.assert_not_called()
        ended = [r for r in self.rows if r.get("status") == "window_unverified"]
        self.assertNotIn("shot", ended[0])
        self.assertNotIn("last_view", ended[0])

    def test_one_failed_capture_is_retried_before_giving_up(self):
        notes = note_module(self)
        self.io(notes)
        self.start(notes)
        failing = mock.patch.object(
            notes.android, "grab_once", side_effect=IOError("single screencap failed")
        )
        with failing:
            notes.step(self.session, self.args, [])
        attempt = self.session.player_notes["attempt"]
        self.assertNotIn("reason", attempt)
        with failing:
            notes.step(self.session, self.args, [])
        self.assertEqual(attempt["reason"], "note_capture_failed")

    def test_loop_active_note_blocks_the_entire_game_path(self):
        notes = note_module(self)
        from pokerbot.engine import loop

        self.session.player_notes["attempt"] = {"stage": "opening"}
        with (
            mock.patch.object(notes, "step", return_value=True) as step,
            mock.patch.object(
                loop.android,
                "grab",
                side_effect=AssertionError("game path ran while note modal was active"),
            ) as grab,
            mock.patch.object(loop.actions, "tap") as game_tap,
        ):
            self.assertTrue(loop.turn_step(self.session, self.args, []))
        step.assert_called_once_with(self.session, self.args, [])
        grab.assert_not_called()
        game_tap.assert_not_called()

    def test_loop_starts_notes_only_after_normal_fold_observation(self):
        notes = note_module(self)
        from pokerbot.engine import loop

        tap, _, _, _ = self.io(notes)
        with ExitStack() as stack:
            for owner, name, value in (
                (loop.android, "grab", self.frame),
                (loop.cards, "read_cards", ([], self.board, [])),
                (loop.observations, "read_frame_table", self.info),
                (loop.table, "screen_kind", "table"),
                (loop.actions, "handle_open_panel", False),
                (loop.tracking, "track_hand", False),
                (loop.observations, "observe_history", None),
                (loop.observations, "observe_shown", None),
                (loop, "pre_step", None),
                (loop.events, "timestamp", "now"),
            ):
                stack.enter_context(mock.patch.object(owner, name, return_value=value))
            self.assertTrue(loop.turn_step(self.session, self.args, []))
        tap.assert_called_once()
        self.assertTrue(notes.active(self.session))

    def test_reappearing_same_cards_are_also_a_new_hand_warning(self):
        notes = note_module(self)
        tap, _, reserve, view = self.io(notes)
        self.start(notes)
        view.return_value = {
            "kind": "profile",
            "occluded": True,
            "empty": True,
            "add": (335, 1197),
            "close": (184, 735),
        }
        with mock.patch.object(
            notes.cards, "read_cards", return_value=(self.hole, [], [])
        ):
            notes.step(self.session, self.args, [])
        self.assertEqual(tap.call_args.args[:2], (184, 735))
        reserve.assert_not_called()

    def test_missing_frame_timestamps_cannot_authorize_notes(self):
        notes = note_module(self)
        tap, _, _, _ = self.io(notes)
        self.hand.previous.pop("time")
        del self.frame._history_time
        self.assertFalse(self.start(notes))
        tap.assert_not_called()

    def test_present_hero_cards_never_authorize_opening(self):
        notes = note_module(self)
        tap, _, _, _ = self.io(notes)
        self.assertFalse(
            notes.maybe_start(
                self.session, self.args, self.frame, self.hole, self.board, self.info
            )
        )
        tap.assert_not_called()

    def test_changed_hand_id_cancels_an_open_editor(self):
        notes = note_module(self)
        tap, text, reserve, view = self.io(notes)
        self.start(notes)
        self.session.player_notes["attempt"]["stage"] = "editing"
        self.session.hand.history_id += 1
        view.return_value = {
            "kind": "editor",
            "occluded": True,
            "text": "",
            "cancel": (270, 610),
        }
        notes.step(self.session, self.args, [])
        self.assertEqual(tap.call_args.args[:2], (270, 610))
        text.assert_not_called()
        reserve.assert_not_called()

    def test_each_read_receives_only_the_remaining_budget(self):
        notes = note_module(self)
        self.io(notes)
        self.start(notes)
        self.now += notes.BUDGET_SECONDS - 2.5

        def capture(*, timeout):
            self.assertEqual(timeout, 2.5)
            self.now += 2
            return self.frame

        with (
            mock.patch.object(notes.android, "grab_once", side_effect=capture),
            mock.patch.object(notes.android, "ocr", return_value=[]) as ocr,
        ):
            notes.step(self.session, self.args, [])
        self.assertEqual(ocr.call_args.kwargs["timeout"], 0.5)

    def test_cancel_editor_and_close_profile_are_not_repeated(self):
        notes = note_module(self)
        tap, text, reserve, view = self.io(notes)
        self.start(notes)
        self.session.player_notes["attempt"]["stage"] = "editing"
        self.now += notes.BUDGET_SECONDS + 0.1
        view.return_value = {"kind": "editor", "occluded": True, "cancel": (270, 610)}
        notes.step(self.session, self.args, [])
        notes.step(self.session, self.args, [])
        self.assertEqual(tap.call_count, 2)
        view.return_value = {"kind": "profile", "occluded": True, "close": (184, 735)}
        notes.step(self.session, self.args, [])
        notes.step(self.session, self.args, [])
        self.assertEqual(tap.call_count, 3)
        text.assert_not_called()
        reserve.assert_not_called()

    def test_cancel_then_close_share_one_cleanup_budget(self):
        notes = note_module(self)
        _, _, _, view = self.io(notes)
        self.start(notes)
        self.session.player_notes["attempt"]["stage"] = "editing"
        self.session.hand.history_id = 2
        self.now = 101.0
        view.return_value = {
            "kind": "editor",
            "occluded": True,
            "cancel": (270, 610),
        }
        notes.step(self.session, self.args, [])
        self.now = 101.5
        view.return_value = {
            "kind": "profile",
            "occluded": True,
            "close": (184, 735),
        }
        notes.step(self.session, self.args, [])
        self.assertLessEqual(
            self.session.player_notes["attempt"]["cleanup_deadline"],
            101.0 + notes.CLEANUP_SECONDS,
        )

    def test_visible_generated_labels_are_passed_to_allocator(self):
        notes = note_module(self)
        _, _, reserve, view = self.io(notes)
        self.hand.previous["seats"]["TL"] = {
            "cards": True,
            "name": "other",
            "label": "bot099",
            "stack": 2000,
            "stack_step": 1,
            "stack_exact": True,
        }
        self.start(notes)
        view.return_value = {
            "kind": "profile",
            "occluded": True,
            "empty": True,
            "name": "zyre03",
            "add": (335, 1197),
            "close": (184, 735),
        }
        notes.step(self.session, self.args, [])
        view.return_value = {
            "kind": "editor",
            "occluded": True,
            "text": "",
            "cancel": (270, 610),
            "confirm": (808, 610),
            "yellow": (340, 448),
        }
        notes.step(self.session, self.args, [])
        self.assertIn("bot099", reserve.call_args.args[1])

    def test_deadline_expiring_during_reservation_never_sends_text(self):
        notes = note_module(self)
        _, text, reserve, view = self.io(notes)
        self.start(notes)
        self.session.player_notes["attempt"]["stage"] = "editing"
        view.return_value = {
            "kind": "editor",
            "occluded": True,
            "text": "",
            "cancel": (270, 610),
            "confirm": (808, 610),
            "yellow": (340, 448),
        }

        def slow_reserve(*args):
            self.now += notes.BUDGET_SECONDS + notes.CLEANUP_SECONDS + 1
            return "bot002"

        reserve.side_effect = slow_reserve
        notes.step(self.session, self.args, [])
        text.assert_not_called()
        self.assertFalse(notes.active(self.session))
        finished = [r for r in self.rows if r.get("status") == "window_unverified"]
        self.assertEqual(len(finished), 1)

    def test_reservation_consuming_the_readback_reserve_cancels_before_fill(self):
        notes = note_module(self)
        _, text, reserve, view = self.io(notes)
        self.start(notes)
        self.now = 100.0 + notes.BUDGET_SECONDS - notes.EDITOR_RESERVE_SECONDS - 0.5
        self.session.player_notes["attempt"]["stage"] = "editing"
        view.return_value = {
            "kind": "editor",
            "occluded": True,
            "text": "",
            "cancel": (270, 610),
            "confirm": (808, 610),
            "yellow": (340, 448),
        }

        def reserve_with_disk_delay(*args):
            self.now += 1
            return "bot002"

        reserve.side_effect = reserve_with_disk_delay
        notes.step(self.session, self.args, [])
        reserve.assert_called_once()
        text.assert_not_called()

    def test_result_reports_stage_timings_without_extra_captures_or_ocr(self):
        notes = note_module(self)
        self.io(notes)
        self.start(notes)
        self.session.player_notes["attempt"].update(stage="closing")

        def delayed(result, seconds):
            def read(*args, **kwargs):
                self.now += seconds
                return result

            return read

        with (
            mock.patch.object(
                notes.android, "grab_once", side_effect=delayed(self.frame, 0.7)
            ) as grab,
            mock.patch.object(
                notes.image, "png_from", side_effect=delayed("frame.png", 0.1)
            ) as encode,
            mock.patch.object(
                notes.android, "ocr", side_effect=delayed([], 0.2)
            ) as ocr,
            mock.patch.object(
                notes.note_vision,
                "read",
                side_effect=delayed({"kind": "unknown", "occluded": False}, 0.05),
            ),
        ):
            notes.step(self.session, self.args, [])
        row = next(
            row for row in reversed(self.rows) if row.get("status") == "cancelled"
        )
        self.assertEqual(row.get("frames"), 1)
        self.assertEqual(
            row.get("timings"),
            {
                "capture": 0.7,
                "encode": 0.1,
                "ocr": 0.2,
                "vision": 0.05,
                "input": 0.0,
                "reserve": 0.0,
            },
        )
        self.assertIn("frames=1", notes.logger.safe_log.call_args.args[0])
        for call in (grab, encode, ocr):
            call.assert_called_once()

    def test_cross_module_loaded_profile_editor_color_and_table_confirmation(self):
        notes = note_module(self)
        from tests.test_note_vision import (
            FELT,
            YELLOW,
            editor_items,
            editor_screen,
            item,
            profile_items,
            profile_screen,
        )

        real_view = notes.note_vision.read
        real_seats = notes.table.read_seats
        tap, text, reserve, view = self.io(notes)
        view.side_effect = real_view
        clear = SimpleNamespace(
            w=1080,
            h=2340,
            px=lambda x, y: YELLOW if 930 <= x < 1038 and 1822 <= y < 1852 else FELT,
        )
        frames = [
            (profile_screen(), profile_items(name=None, label=None)),
            (profile_screen(), profile_items()),
            (editor_screen(field="caret"), editor_items(None)),
            (editor_screen("selected"), editor_items("bot002")),
            (clear, [item("bot002", 930, 1822, 108, 30)]),
        ]
        self.assertTrue(self.start(notes))
        with mock.patch.object(notes.table, "read_seats", side_effect=real_seats):
            for frame, items in frames:
                with (
                    mock.patch.object(notes.android, "grab_once", return_value=frame),
                    mock.patch.object(notes.android, "ocr", return_value=items),
                ):
                    before = tap.call_count + text.call_count
                    notes.step(self.session, self.args, [])
                    self.assertLessEqual(tap.call_count + text.call_count - before, 1)
                self.now += 1
        self.assertFalse(notes.active(self.session))
        reserve.assert_called_once()
        self.assertEqual(text.call_count, 1)
        self.assertEqual(tap.call_count, 3)
        self.assertTrue(any(r.get("status") == "saved" for r in self.rows))


SEAT_PICTURE = tuple(
    (float(i), float(2 * i % 97), float(3 * i % 89)) for i in range(64)
)
OTHER_PICTURE = tuple(reversed(SEAT_PICTURE))
PROFILE_VIEW = {
    "kind": "profile",
    "occluded": True,
    "empty": True,
    "add": (335, 1197),
    "close": (184, 735),
}


class TestIdentityRecovery(unittest.TestCase):
    """15.12: five profile_identity_changed cancels in the journal were all the right player
    under a misread nickname ('Hlenezzy' for 'Tenezzy', 'D+799-' for '+7 996*****32')."""

    setUp = TestPlayerNotes.setUp
    io = TestPlayerNotes.io
    start = TestPlayerNotes.start

    def hand_no(self, number):
        self.session.hand.history_id = self.journal.key = number

    def seat(self, name, dealer=False):
        self.hand.previous["seats"]["BR"]["name"] = name
        self.hand.previous["dealer"] = "BR" if dealer else None

    def remember(self, notes, number, name, dealer=False):
        self.hand_no(number)
        self.seat(name, dealer)
        notes.remember_names(self.session, self.frame)

    def open_profile(self, notes, view, profile_name):
        self.assertTrue(self.start(notes))
        view.return_value = dict(PROFILE_VIEW, name=profile_name)
        notes.step(self.session, self.args, [])
        return self.session.player_notes.get("attempt")

    def refuse(self, notes, view, number):
        self.hand_no(number)
        attempt = self.open_profile(notes, view, "replacement")
        self.assertEqual(attempt["reason"], "profile_identity_changed")
        view.return_value = {"kind": "unknown", "occluded": False}
        notes.step(self.session, self.args, [])
        self.assertFalse(notes.active(self.session))

    def test_cut_seat_text_is_the_exact_start_of_the_profile_name(self):
        notes = note_module(self)
        for shown, dealer, profile, expected in (
            ("KG.O", False, "KG.OSH.", True),
            ("KG.O....", False, "KG.OSH.", True),
            ("KG.O… ", False, "KG.OSH.", True),
            ("DKG.O...", True, "KG.OSH.", True),
            ("ДKG.O...", True, "KG.OSH.", True),
            ("DKG.O...", False, "KG.OSH.", False),
            ("kg.o...", False, "KG.OSH.", False),
            ("KG,O...", False, "KG.OSH.", False),
            ("KG....", False, "KG.OSH.", False),
            ("+7 99...", False, "+7 996*****32", True),
            ("+7 98...", False, "+7 996*****32", False),
        ):
            with self.subTest(shown=shown, dealer=dealer):
                attempt = {
                    "name": players.skeleton(shown),
                    "shown_name": shown,
                    "dealer": dealer,
                    "seat_picture": None,
                }
                self.assertIs(
                    notes._named_match(attempt, {"name": profile}, self.frame),
                    expected,
                )

    def test_attempt_keeps_the_raw_seat_text(self):
        notes = note_module(self)
        self.io(notes)
        self.seat("KG.O....")
        self.assertTrue(self.start(notes))
        attempt = self.session.player_notes["attempt"]
        self.assertEqual(attempt["shown_name"], "KG.O....")
        self.assertEqual(attempt["name"], players.skeleton("KG.O...."))

    def test_cut_seat_text_opens_the_editor_of_the_longer_profile(self):
        notes = note_module(self)
        tap, _, _, view = self.io(notes)
        self.seat("KG.O....")
        self.open_profile(notes, view, "KG.OSH.")
        self.assertEqual(tap.call_args.args[:2], (335, 1197))

    def test_second_identity_refusal_blocks_the_seat(self):
        notes = note_module(self)
        _, _, _, view = self.io(notes)
        with mock.patch.object(
            notes.note_vision, "seat_avatar", return_value=SEAT_PICTURE
        ):
            self.refuse(notes, view, 1)
            self.assertEqual(
                self.session.player_notes["identity_refusals"],
                {
                    "BR": {
                        "count": 1,
                        "picture": SEAT_PICTURE,
                        "names": [players.skeleton("zyre03")],
                    }
                },
            )
            self.refuse(notes, view, 2)
            self.hand_no(3)
            self.assertFalse(self.start(notes))
        self.assertEqual(
            self.session.player_notes["identity_refusals"]["BR"]["count"], 2
        )

    def test_letterless_attempt_counts_its_own_picture(self):
        notes = note_module(self)
        attempt = {
            "seat": "BR",
            "name": "",
            "reason": "profile_identity_changed",
            "picture": OTHER_PICTURE,
            "seat_picture": None,
            "started": 0.0,
        }
        with mock.patch.object(notes.logger, "safe_log"):
            notes._finish(self.session, attempt, "cancelled")
        self.assertEqual(
            self.session.player_notes["identity_refusals"],
            {"BR": {"count": 1, "picture": OTHER_PICTURE, "names": []}},
        )

    def test_other_cancels_are_not_identity_refusals(self):
        notes = note_module(self)
        attempt = {"seat": "BR", "name": "zyre03", "reason": "deadline", "started": 0.0}
        with mock.patch.object(notes.logger, "safe_log"):
            notes._finish(self.session, attempt, "cancelled")
        self.assertNotIn("identity_refusals", self.session.player_notes)

    def blocked(self):
        self.session.player_notes["identity_refusals"] = {
            "BR": {"count": 2, "picture": SEAT_PICTURE}
        }
        self.session.player_notes["seat_names"] = {
            "hands": [1],
            "seats": {"BR": [(1, "Tenezzy", False)], "TL": [(1, "other", False)]},
        }

    def vacate(self, notes, empty=True):
        self.hand.previous["seats"].pop("BR", None)
        with mock.patch.object(notes.table, "empty_seat", return_value=empty) as probe:
            notes.release_vacated(self.session, self.frame)
        return probe

    def test_seen_empty_seat_releases_the_block_and_forgets_its_readings(self):
        notes = note_module(self)
        self.blocked()
        probe = self.vacate(notes)
        self.assertEqual(self.session.player_notes["identity_refusals"], {})
        self.assertEqual(
            self.session.player_notes["seat_names"]["seats"],
            {"TL": [(1, "other", False)]},
        )
        x, y = next((x, y) for s, x, y in notes.table.table_layout(5) if s == "BR")
        probe.assert_called_once_with(self.frame, x, y)

    def test_absent_seat_without_a_seen_empty_box_keeps_the_block(self):
        notes = note_module(self)
        self.blocked()
        self.vacate(notes, empty=False)
        self.assertIn("BR", self.session.player_notes["identity_refusals"])
        self.assertIn("BR", self.session.player_notes["seat_names"]["seats"])

    def test_snapshot_of_another_frame_or_table_proves_no_empty_seat(self):
        notes = note_module(self)
        for change in (
            {"time": "earlier"},
            {"table_size": 9},
            {"seats": {"TL": {"name": "other"}}},
        ):
            with self.subTest(change=change):
                self.setUp()
                self.blocked()
                self.hand.previous.update(change)
                self.vacate(notes)
                self.assertIn("BR", self.session.player_notes["identity_refusals"])

    def test_present_seat_is_never_released_by_the_box_probe(self):
        notes = note_module(self)
        self.blocked()
        with mock.patch.object(notes.table, "empty_seat", return_value=True):
            notes.release_vacated(self.session, self.frame)
        self.assertIn("BR", self.session.player_notes["identity_refusals"])

    def test_proven_new_avatar_releases_the_block_and_its_readings(self):
        notes = note_module(self)
        self.io(notes)
        self.blocked()
        with mock.patch.object(
            notes.note_vision, "seat_avatar", return_value=OTHER_PICTURE
        ):
            self.assertTrue(self.start(notes))
        self.assertEqual(self.session.player_notes["identity_refusals"], {})
        self.assertNotIn("BR", self.session.player_notes["seat_names"]["seats"])

    def test_same_or_unmeasurable_avatar_keeps_the_block(self):
        notes = note_module(self)
        self.io(notes)
        for picture in (SEAT_PICTURE, None):
            with self.subTest(picture=picture):
                self.blocked()
                with mock.patch.object(
                    notes.note_vision, "seat_avatar", return_value=picture
                ):
                    self.assertFalse(self.start(notes))
                self.assertIn("BR", self.session.player_notes["identity_refusals"])

    def test_refusal_keeps_the_names_it_was_made_under(self):
        notes = note_module(self)
        _, _, _, view = self.io(notes)
        self.remember(notes, 1, "Tenezzy")
        self.remember(notes, 2, "Hlenezzy")
        self.refuse(notes, view, 2)
        self.refuse(notes, view, 3)
        self.assertEqual(
            self.session.player_notes["identity_refusals"]["BR"],
            {
                "count": 2,
                "picture": None,
                "names": sorted({players.skeleton(n) for n in ("Tenezzy", "Hlenezzy")}),
            },
        )

    def renamed(self, name, dealer=False):
        self.blocked()
        self.session.player_notes["identity_refusals"]["BR"].update(
            picture=None, names=[players.skeleton("Tenezzy")]
        )
        self.seat(name, dealer)

    def test_another_name_in_a_refused_seat_releases_a_pictureless_block(self):
        notes = note_module(self)
        self.io(notes)
        self.renamed("Газопровод")
        self.assertTrue(self.start(notes))
        self.assertEqual(self.session.player_notes["identity_refusals"], {})
        self.assertNotIn("BR", self.session.player_notes["seat_names"]["seats"])

    def test_misread_or_dealer_variant_of_the_refused_name_keeps_the_block(self):
        notes = note_module(self)
        self.io(notes)
        for name, dealer in (("Henezzy", False), ("DTenezzy", True), ("Tenezzy", True)):
            with self.subTest(name=name):
                self.renamed(name, dealer)
                self.assertFalse(self.start(notes))
                self.assertIn("BR", self.session.player_notes["identity_refusals"])

    def test_leaving_the_table_forgets_blocks_and_readings(self):
        notes = note_module(self)
        self.blocked()
        notes.forget_table(self.session)
        self.assertNotIn("identity_refusals", self.session.player_notes)
        self.assertNotIn("seat_names", self.session.player_notes)

    def test_readings_of_this_frame_are_kept_per_hand_without_duplicates(self):
        notes = note_module(self)
        self.hand.previous["seats"]["ME"]["name"] = "KAIRO"
        self.remember(notes, 1, "Tenezzy")
        self.remember(notes, 1, "Tenezzy")
        self.remember(notes, 1, "Hlenezzy")
        self.remember(notes, 2, "Tenezzy", dealer=True)
        state = self.session.player_notes["seat_names"]
        self.assertEqual(state["hands"], [1, 2])
        self.assertEqual(
            state["seats"]["BR"],
            [(1, "Tenezzy", False), (1, "Hlenezzy", False), (2, "Tenezzy", True)],
        )
        self.assertNotIn("ME", state["seats"])

    def test_readings_need_a_snapshot_of_this_frame_and_a_hand(self):
        notes = note_module(self)
        for change in ({"time": "earlier"}, {"table_size": 9}):
            with self.subTest(change=change):
                self.setUp()
                self.hand.previous.update(change)
                self.remember(notes, 1, "Tenezzy")
                self.assertNotIn("seat_names", self.session.player_notes)
        self.setUp()
        self.hand.previous["seats"].pop("ME")
        self.remember(notes, 1, "Tenezzy")
        self.assertNotIn("seat_names", self.session.player_notes)
        self.setUp()
        self.remember(notes, None, "Tenezzy")
        self.assertNotIn("seat_names", self.session.player_notes)

    def test_clean_reading_of_the_last_hand_confirms_a_misread_seat(self):
        notes = note_module(self)
        tap, _, _, view = self.io(notes)
        self.remember(notes, 1, "Tenezzy")
        self.remember(notes, 2, "Hlenezzy")
        attempt = self.open_profile(notes, view, "Tenezzy")
        self.assertEqual(
            attempt["seat_names"], [("Tenezzy", False), ("Hlenezzy", False)]
        )
        self.assertEqual(tap.call_args.args[:2], (335, 1197))
        self.assertNotIn("reason", attempt)

    def test_readings_never_confirm_another_players_profile(self):
        notes = note_module(self)
        _, _, _, view = self.io(notes)
        self.remember(notes, 1, "Tenezzy")
        self.remember(notes, 2, "Hlenezzy")
        attempt = self.open_profile(notes, view, "Газопровод")
        self.assertEqual(attempt["reason"], "profile_identity_changed")

    def test_dealer_and_cut_readings_confirm_the_phone_number_profile(self):
        notes = note_module(self)
        tap, _, _, view = self.io(notes)
        self.remember(notes, 25, "+7 99...")
        self.remember(notes, 26, "D+799-", dealer=True)
        self.open_profile(notes, view, "+7 996*****32")
        self.assertEqual(tap.call_args.args[:2], (335, 1197))

    def test_dealer_letter_is_dropped_only_at_the_dealer_seat(self):
        notes = note_module(self)
        attempt = {
            "name": players.skeleton("D+799-"),
            "shown_name": "D+799-",
            "dealer": True,
            "seat_picture": None,
            "seat_names": [("D+7 99", False)],
        }
        view = {"name": "+7 996*****32"}
        self.assertFalse(notes._named_match(attempt, view, self.frame))
        attempt["seat_names"] = [("D+7 99", True)]
        self.assertTrue(notes._named_match(attempt, view, self.frame))

    def test_readings_older_than_three_hands_do_not_confirm(self):
        notes = note_module(self)
        _, _, _, view = self.io(notes)
        self.remember(notes, 1, "Tenezzy")
        for number in (2, 3, 4):
            self.remember(notes, number, "Hlenezzy")
        attempt = self.open_profile(notes, view, "Tenezzy")
        self.assertNotIn("reason", attempt)
        self.setUp()
        _, _, _, view = self.io(notes)
        self.remember(notes, 1, "Tenezzy")
        for number in (2, 3, 4, 5):
            self.remember(notes, number, "Hlenezzy")
        self.assertEqual(self.session.player_notes["seat_names"]["hands"], [2, 3, 4, 5])
        attempt = self.open_profile(notes, view, "Tenezzy")
        self.assertEqual(attempt["reason"], "profile_identity_changed")

    def loop_patches(self, stack, loop, manager, info, screen):
        for owner, name, value in (
            (loop.android, "grab", self.frame),
            (loop.cards, "read_cards", ([], self.board, [])),
            (loop.observations, "read_frame_table", info),
            (loop.table, "screen_kind", screen),
            (loop.actions, "handle_open_panel", False),
            (loop.tracking, "track_hand", False),
            (loop.tracking, "finish_results", None),
            (loop.observations, "observe_shown", None),
            (loop, "pre_step", None),
            (loop, "check_table_size", True),
            (loop.events, "timestamp", "now"),
            (loop.logger, "safe_log", None),
            (loop.player_notes, "maybe_start", False),
            (loop.player_notes, "close_stray", False),
        ):
            stack.enter_context(mock.patch.object(owner, name, return_value=value))
        for owner, name in (
            (loop.observations, "observe_history"),
            (loop.player_notes, "release_vacated"),
            (loop.player_notes, "remember_names"),
            (loop.player_notes, "forget_table"),
        ):
            manager.attach_mock(
                stack.enter_context(mock.patch.object(owner, name)), name
            )

    def test_loop_reads_seats_right_after_recording_the_frame(self):
        from pokerbot.engine import loop

        manager = mock.Mock()
        with ExitStack() as stack:
            self.loop_patches(stack, loop, manager, self.info, "table")
            loop.turn_step(self.session, self.args, [])
        names = [call[0] for call in manager.mock_calls]
        self.assertEqual(
            names, ["observe_history", "release_vacated", "remember_names"]
        )
        self.assertEqual(
            manager.release_vacated.call_args.args, (self.session, self.frame)
        )
        self.assertEqual(
            manager.remember_names.call_args.args, (self.session, self.frame)
        )

    def test_loop_forgets_seats_when_the_table_is_left(self):
        from pokerbot.engine import loop

        manager = mock.Mock()
        self.session.screen_kind = "table"
        with ExitStack() as stack:
            self.loop_patches(stack, loop, manager, self.info, "other")
            loop.turn_step(self.session, self.args, [])
        manager.forget_table.assert_called_once_with(self.session)
        manager.remember_names.assert_not_called()


if __name__ == "__main__":
    unittest.main()
