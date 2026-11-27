"""History skips a frame whose felt sample is covered.

Journal 18-22.11: 1337 frames lost seats that came back a frame later (seat_left/seat_joined). The
felt colour comes from one sample below the board; showdown chips, a profile card, the emoji menu or
the bet panel over it widened the bounds until avatars read as felt. A remembered felt colour did not
help: the overlay over a seat probe then read as an invented player (review 2026-11-22). Pixels are
the felt sample of real screenshots of 2026-11-22.
"""

import contextlib
import gzip
import json
import os
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from pokerbot.adapters import journal
from pokerbot.adapters.vision import layout, table
from pokerbot.adapters.vision.image import Screen
from pokerbot.engine import input_recovery, loop, observations, turn_execution
from pokerbot.engine.state import HandState, SessionState
from pokerbot.poker import history
from tests.test_amount_accounting import opening

with gzip.open(
    Path(__file__).parent / "fixtures" / "felt-sample-20261122.json.gz", "rt"
) as source:
    FRAMES = json.load(source)["frames"]


def frame(name):
    w, h = layout.SCREEN_SIZE
    data = bytearray(w * h * 4)
    for x, y, r, g, b in FRAMES[name]:
        i = (y * w + x) * 4
        data[i : i + 4] = bytes((r, g, b, 255))
    return Screen(bytes(data), w, h, 0)


ORDER = ["TL", "TR", "BR", "ME", "BL"]


def seat(stack, bet=0, cards=True):
    return {
        "stack": stack,
        "bet": bet,
        "name": None,
        "cards": cards,
        "badge": None,
        "bet_step": 1,
        "stack_step": 1,
    }


def snapshot(time, seats, covered=False, board=()):
    return {
        "time": time,
        "board": list(board),
        "pot": 1500,
        "pot_step": 1,
        "bb": 1000,
        "dealer": "TL",
        "actor": None,
        "table_size": 5,
        "seat_order": list(ORDER),
        "seats": seats,
        "at_start": False,
        "felt_covered": covered,
    }


# The 12:32:32 profile card: TL, BR and BL read as gone on the covered frame.
FULL = {
    "TL": seat(64600),
    "TR": seat(9500, 500),
    "BR": seat(9500),
    "ME": seat(230000, 1000),
    "BL": seat(25300),
}
COVERED = {name: FULL[name] for name in ("TR", "ME")}


class FeltCoveredTests(unittest.TestCase):
    def test_real_overlays_cover_the_sample(self):
        for name, covered in (
            ("clean", False),
            ("showdown", True),
            ("profile_card", True),
            ("emoji_menu", True),
            ("bet_panel", True),
            ("white_screen", True),
        ):
            with self.subTest(frame=name):
                self.assertIs(table.felt_covered(frame(name)), covered)

    def test_observe_history_flags_the_frame(self):
        self.assertIs(observations.felt_covered(frame("profile_card")), True)
        self.assertIs(observations.felt_covered(frame("clean")), False)
        # A frame object without pixels (tests, replays) is not covered.
        self.assertIs(observations.felt_covered(SimpleNamespace()), False)


class HistorySkipTests(unittest.TestCase):
    def observe(self, *frames):
        hand = history.HandHistory("x:1", ["Ah", "Kd"])
        out = [hand.observe(deepcopy(f)) for f in frames]
        return hand, out

    def test_covered_frame_records_nothing_and_loses_no_seat(self):
        hand, out = self.observe(
            snapshot("t1", FULL),
            snapshot("t2", COVERED, covered=True),
            snapshot("t3", FULL),
        )
        self.assertEqual(out[1], [])
        reasons = [e.get("reason") for e in hand.events if e["type"] == "gap"]
        self.assertNotIn("seat_left", reasons)
        self.assertNotIn("seat_joined", reasons)
        # t3 repeats t1: nothing changed under the card, so nothing is recorded at all.
        self.assertEqual(
            [e["time"] for e in hand.events if e["type"] == "snapshot"], ["t1"]
        )

    def test_a_real_change_shows_on_the_next_clean_frame(self):
        left = {name: rec for name, rec in FULL.items() if name != "BL"}
        hand, _ = self.observe(
            snapshot("t1", FULL),
            snapshot("t2", COVERED, covered=True),
            snapshot("t3", left),
        )
        gaps = [e for e in hand.events if e["type"] == "gap"]
        self.assertEqual(
            [(e["reason"], e.get("seat")) for e in gaps], [("seat_left", "BL")]
        )
        self.assertEqual(gaps[0]["time"], "t3")

    def test_covered_first_frame_waits_for_a_clean_one(self):
        hand, out = self.observe(
            snapshot("t1", COVERED, covered=True), snapshot("t2", FULL)
        )
        self.assertEqual(out[0], [])
        start = hand.events[0]
        self.assertEqual((start["type"], start["time"]), ("hand_start", "t2"))
        self.assertEqual(set(start["players"]), set(ORDER))

    def test_hand_ending_under_cover_is_partial(self):
        # Review 2026-11-22: the last actions (a river call or fold) may hide under the chips.
        hand, _ = self.observe(
            snapshot("t1", FULL), snapshot("t2", COVERED, covered=True)
        )
        end = hand.finish("new_hand", "t3")
        self.assertIs(end["partial"], True)
        clean, _ = self.observe(
            snapshot("t1", FULL),
            snapshot("t2", COVERED, covered=True),
            snapshot("t3", FULL),
        )
        self.assertIs(clean.covered, False)

    def test_cover_during_the_blind_wait_ends_it(self):
        # The covered frame may be the only one with a turn at an unread seat.
        from tests.test_sit_out_blinds import BLINDS, FIRST

        covered = deepcopy(BLINDS)
        covered.update(time="2026-11-18T23:40:48.000", felt_covered=True)
        hand, _ = self.observe(FIRST, covered, BLINDS)
        self.assertEqual([e for e in hand.events if e["type"] == "blinds_posted"], [])

    def test_card_collection_after_cover_keeps_the_hand_partial(self):
        # The cover lifts while the cards are collected: the shortened board is rejected and the
        # hidden last action stays missed.
        flop = ["Ah", "7c", "2d"]
        hand, _ = self.observe(
            snapshot("t1", FULL, board=flop),
            snapshot("t2", COVERED, covered=True, board=flop),
            snapshot("t3", FULL, board=[]),
        )
        self.assertIs(hand.covered, True)
        self.assertIs(hand.finish("new_hand", "t4")["partial"], True)


class ObserveHistoryCoveredTests(unittest.TestCase):
    """observe_history on a covered frame (review 2026-11-22)."""

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.session = SessionState(
            hand=HandState(hole=("Qd", "Td"), history_id=1),
            history=journal.Journal(
                os.path.join(temporary.name, "history.jsonl"), session_id="s"
            ),
        )

    def observe(self, screen, seats):
        info = dict(items=[], bb=2000, pot=3000, pot_step=1, buttons=[])
        with (
            mock.patch.object(table, "table_layout", return_value=layout.SEATS_5),
            mock.patch.object(table, "read_history_seats", return_value=seats),
            mock.patch.object(table, "acting_seat", return_value="ME"),
            mock.patch.object(table, "dealer_seat", return_value="TR"),
            mock.patch.object(observations.raise_watch, "check") as watch,
            mock.patch.object(observations.logger, "safe_log") as log,
        ):
            observations.observe_history(
                self.session,
                screen,
                SimpleNamespace(bb=None),
                ["Qd", "Td"],
                [],
                info=info,
                force=True,
            )
        return watch, log

    def test_throttled_covered_frame_still_ends_the_blind_wait(self):
        seats = opening()["seats"]
        self.observe(SimpleNamespace(), seats)
        hand = self.session.history.hand
        hand.awaiting_blinds = True
        self.session.history_last_at = observations.time.monotonic()
        info = dict(items=[], bb=2000, pot=3000, pot_step=1, buttons=[])
        observations.observe_history(
            self.session,
            frame("profile_card"),
            SimpleNamespace(bb=None),
            ["Qd", "Td"],
            [],
            info=info,
        )
        self.assertIs(hand.awaiting_blinds, False)
        self.assertIs(hand.covered, True)
        # The first clean frame after the cover passes the throttle.
        self.assertEqual(self.session.history_last_at, 0.0)

    def test_covered_frame_gets_no_amounts_and_a_conflict(self):
        seats = opening()["seats"]
        self.observe(SimpleNamespace(), seats)
        covered = frame("profile_card")
        self.session.history_last_at = 0.0
        watch, log = self.observe(covered, seats)
        self.assertIsNone(observations.current_amounts(self.session, covered))
        self.assertEqual(covered._bot_call_conflicts, ["felt_covered"])
        watch.assert_not_called()
        # The first clean frame after the overlay is not throttled.
        self.assertEqual(self.session.history_last_at, 0.0)
        log.assert_called_once_with("history: felt sample covered, frames skipped")


class _Decided(Exception):
    pass


class CoveredTurnTests(unittest.TestCase):
    """Agreed with the user 2026-11-22: no input on our turn until a clean frame."""

    def turn(self, name, dry_run=True, panel=False, stray=False):
        session = SessionState()
        s = frame(name)
        emitted = []
        patches = [
            (loop.timings, "capture", dict(return_value=s)),
            (loop.cards, "read_cards", dict(return_value=(["Ah", "Kd"], [], []))),
            (loop.observations, "read_frame_table", dict(return_value={"items": []})),
            (loop.player_notes, "close_stray", dict(return_value=stray)),
            (loop.table, "screen_kind", dict(return_value="table")),
            (loop.actions, "handle_open_panel", dict(return_value=panel)),
            (loop.time, "sleep", {}),
            (loop.table, "dealer_seat", dict(return_value=None)),
            (loop.tracking, "track_hand", {}),
            (loop.observations, "observe_history", {}),
            (loop.tracking, "observe_depth", {}),
            (loop.observations, "observe_shown", {}),
            (loop, "pre_step", {}),
            (input_recovery, "input_blocked", dict(return_value=False)),
            (loop.player_notes, "maybe_start", dict(return_value=False)),
            (loop.table, "button_state", dict(return_value="active")),
            (
                loop.events,
                "emit_history",
                dict(side_effect=lambda *a, **k: emitted.append(k)),
            ),
            (loop.logger, "safe_log", {}),
            (turn_execution, "mark_covered", {}),
            (loop.tracking, "hand_position", dict(side_effect=_Decided)),
        ]
        with contextlib.ExitStack() as stack:
            mocks = {
                attr: stack.enter_context(mock.patch.object(obj, attr, **kw))
                for obj, attr, kw in patches
            }
            self.calls = dict(
                depth=mocks["observe_depth"],
                pre=mocks["pre_step"],
                note=mocks["maybe_start"],
                mark=mocks["mark_covered"],
            )
            try:
                result = loop._turn_step(session, SimpleNamespace(dry_run=dry_run), [])
            except _Decided:
                return "decided", emitted
        return ("cleanup" if result is True else "waited"), emitted

    def test_covered_frame_feeds_no_cache_start_or_note(self):
        # Reviews 2026-11-22: a rejected frame must not seed the depth cache or the hand start.
        self.turn("profile_card")
        for name in ("depth", "pre", "note"):
            self.calls[name].assert_not_called()
        self.turn("clean")
        for name in ("depth", "pre", "note"):
            self.calls[name].assert_called_once()

    def test_panel_cleanup_still_marks_the_covered_frame(self):
        result, _ = self.turn("profile_card", dry_run=False, panel=True)
        self.assertEqual(result, "cleanup")
        self.calls["mark"].assert_called()

    def test_stray_window_cleanup_still_marks_the_covered_frame(self):
        # Review 2026-11-22: a profile window closed on its first frame must still break proofs.
        result, _ = self.turn("profile_card", stray=True)
        self.assertEqual(result, "cleanup")
        self.calls["mark"].assert_called()

    def test_covered_table_with_unreadable_controls_is_a_wait(self):
        # Review 2026-11-22: the overlay hides the turn ring and the buttons; the header still
        # names the table. A wait, not a stale decision or an attempted raise.
        s = frame("profile_card")
        with (
            mock.patch.object(loop.timings, "capture", return_value=s),
            mock.patch.object(loop.table, "our_turn", return_value=False),
            mock.patch.object(loop.observations, "read_frame_table", return_value={}),
            mock.patch.object(loop.table, "screen_kind", return_value="table"),
            mock.patch.object(loop.table, "button_state", return_value="hidden"),
            mock.patch.object(
                loop.cards, "read_cards", return_value=(["Ah", "Kd"], [], [])
            ),
        ):
            self.assertIs(
                turn_execution._fresh_decision_frame(
                    SessionState(), [], ["Ah", "Kd"], []
                ),
                turn_execution.COVERED,
            )
            self.assertEqual(
                loop.actions.do_raise(
                    SessionState(), 3000, expected_cards=(("Ah", "Kd"), ())
                ),
                loop.actions.FELT_COVERED,
            )

    def test_covered_turn_waits_without_input(self):
        # No hand_start yet: the wait is logged as text only (review 2026-11-22).
        result, emitted = self.turn("profile_card")
        self.assertEqual(result, "waited")
        self.assertEqual(emitted, [])

    def test_wait_is_journaled_only_after_hand_start(self):
        session = SessionState()
        hand = SimpleNamespace(
            events=[{"type": "hand_start"}], skip_covered=mock.Mock()
        )
        session.history = SimpleNamespace(hand=hand, key=1)
        session.hand.history_id = 1
        with (
            mock.patch.object(loop.events, "emit_history") as emit,
            mock.patch.object(loop.logger, "safe_log") as log,
        ):
            turn_execution.felt_wait(session)
            turn_execution.felt_wait(session)
        emit.assert_called_once_with(session, "decision_wait", reason="felt_covered")
        log.assert_called_once()
        # The hand's journal marks the skip on every wait (review 2026-11-22).
        self.assertEqual(hand.skip_covered.call_count, 2)
        hand.events = []
        session.start_wait_reason = None
        with mock.patch.object(loop.events, "emit_history") as emit:
            with mock.patch.object(loop.logger, "safe_log"):
                turn_execution.felt_wait(session)
        emit.assert_not_called()

    def test_cover_on_the_fresh_frame_is_a_wait_not_a_stale_decision(self):
        # Review 2026-11-22: a covered check frame after the pause must not mark the hand stale.
        s = frame("profile_card")
        with (
            mock.patch.object(loop.timings, "capture", return_value=s),
            mock.patch.object(loop.table, "our_turn", return_value=True),
            mock.patch.object(loop.time, "sleep"),
        ):
            session = SessionState()
            session.pause_rng = SimpleNamespace(uniform=lambda a, b: 0)
            self.assertIs(
                turn_execution.think_pause(session, [], ["Ah", "Kd"], [], {}),
                turn_execution.COVERED,
            )
            self.assertIs(
                turn_execution.decision_still_current(session, [], ["Ah", "Kd"], []),
                turn_execution.COVERED,
            )

    def test_clean_turn_goes_on_to_the_decision(self):
        self.assertEqual(self.turn("clean")[0], "decided")

    def test_lost_screen_stays_a_stale_decision(self):
        # A white screen is no covered table: the old refusal with its gap stays.
        with (
            mock.patch.object(
                loop.timings, "capture", return_value=frame("white_screen")
            ),
            mock.patch.object(loop.table, "our_turn", return_value=False),
            mock.patch.object(
                loop.observations, "read_frame_table", return_value={"items": []}
            ),
        ):
            self.assertIs(
                turn_execution._fresh_decision_frame(
                    SessionState(), [], ["Ah", "Kd"], []
                ),
                None,
            )

    def test_covered_frame_measures_no_hand_start(self):
        # Review 2026-11-22: hand_balance_start must not precede hand_start.
        session = SessionState()
        session.hand.start_pending = True
        with (
            mock.patch.object(loop.table, "position", return_value=("BTN", 5, 5)),
            mock.patch.object(loop.tracking, "track_hand", return_value=False),
            mock.patch.object(
                loop.tracking, "table_context", return_value=(None, {}, None, None)
            ),
            mock.patch.object(loop.tracking, "record_hand_start") as record,
        ):
            loop.pre_step(
                session,
                frame("profile_card"),
                SimpleNamespace(bb=None),
                [],
                hole=["Ah", "Kd"],
                board=[],
                info={"items": []},
            )
        record.assert_not_called()

    def test_pre_input_frame_must_be_clean_too(self):
        # Review 2026-11-22: an overlay after the decision frame (the think pause, the freshness
        # check) must not authorize the tap.
        for name, fresh in (("profile_card", False), ("clean", True)):
            with self.subTest(frame=name):
                s = frame(name)
                with (
                    mock.patch.object(loop.timings, "capture", return_value=s),
                    mock.patch.object(loop.table, "our_turn", return_value=True),
                    mock.patch.object(
                        loop.cards, "read_cards", return_value=(["Ah", "Kd"], [], [])
                    ),
                ):
                    found = turn_execution._fresh_decision_frame(
                        SessionState(), [], ["Ah", "Kd"], []
                    )
                self.assertIs(found is s, fresh)


if __name__ == "__main__":
    unittest.main()
