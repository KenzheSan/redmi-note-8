"""Offline regressions for the observed 12 November result gaps."""

import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from pokerbot.adapters import journal, storage
from pokerbot.engine import observations, tracking
from pokerbot.engine.state import HandState, SessionState
from pokerbot.poker.history import HandHistory

FIXTURE = Path(__file__).with_name("fixtures") / "hands-csv-gaps-20261112.json"
SESSION = "d54eacecaa2d"


class TestHandsCsvGaps(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        patch = mock.patch.object(
            storage, "HANDS", str(Path(self.tmp.name) / "hands.csv")
        )
        patch.start()
        self.addCleanup(patch.stop)
        with FIXTURE.open() as stream:
            self.fixture = json.load(stream)

    def _event(self, hand, seq, session_id=SESSION):
        return next(
            event
            for event in self.fixture["events"]
            if event["hand_id"] == f"{session_id}:{hand}" and event["seq"] == seq
        )

    def _session(self, hand_id, hole, start=None, session_id=SESSION):
        history = journal.Journal(
            str(Path(self.tmp.name) / f"{session_id}.jsonl"), session_id=session_id
        )
        history.key = hand_id
        history.hand = HandHistory(f"{session_id}:{hand_id}", hole)
        return SessionState(
            history=history,
            hand=HandState(
                history_id=hand_id,
                hole=tuple(hole),
                prev_hole=tuple(hole) if start is not None else None,
                start=start,
                start_bounds=(start, start) if start is not None else None,
                start_history_id=hand_id if start is not None else None,
                bb=200,
                pos="MP",
                start_pending=start is None,
            ),
        )

    def _new_hand(self, session, hole, board):
        previous = session.history.hand
        changed = tracking.track_hand(session, hole, board=board, observation=object())
        if changed:
            session.finished_history = previous
            session.history.key = session.hand.history_id
            session.history.hand = HandHistory(
                f"{session.history.session_id}:{session.hand.history_id}", hole
            )
        return changed

    def _read(
        self, session, event, pos, *, verified=True, observation=None, persist=True
    ):
        raw = event["ME"]
        info = {
            "ME": dict(
                raw,
                shown_stack=raw["stack"],
                shown_bet=raw["bet"],
                stack=raw["stack"] if raw.get("stack_exact", True) else None,
                bet=raw["bet"] if raw.get("bet_exact", True) else None,
            ),
            "_balance_verified": verified,
        }
        # This is a replay precondition, not proof recovered from the saved snapshot.
        tracking.record_hand_start(
            session,
            info,
            event.get("bb", 200),
            pos,
            board=event.get("board", []),
            persist=persist,
            observation=object() if observation is None else observation,
        )

    def _events(self, session, kind):
        return [
            event
            for event in journal.load(session.history.path)
            if event["type"] == kind
        ]

    def test_unread_board_before_33_keeps_start_open_and_records_7900(self):
        session = self._session(66, ("Ac", "5h"), 51100)
        unknown = self._event(67, 1)["board"]
        self.assertTrue(self._new_hand(session, ("3h", "3c"), unknown))
        self.assertTrue(session.hand.start_pending)
        tracking.record_hand_start(
            session, {"ME": {"stack": 50900, "bet": 200}}, 200, "BB", board=unknown
        )
        self.assertTrue(session.hand.start_pending)
        self.assertIsNone(session.hand.start_candidate)
        self.assertEqual(session.hand.start, 51100)

        for seq in (5, 6):
            tracking.track_hand(session, ("3h", "3c"), board=[], observation=object())
            self._read(session, self._event(67, seq), "BB")
        self.assertFalse(session.hand.start_pending)
        self.assertEqual(session.hand.start, 51100)

        self._new_hand(session, ("Kd", "4s"), [])
        for seq in (4, 7):
            self._read(session, self._event(68, seq), "SB")
        rows = storage.load_hands()
        self.assertEqual(
            [(row["hole"], row["delta"], row["delta_bb"]) for row in rows],
            [("Ac5h", "0", "0.0"), ("3h3c", "7900", "39.5")],
        )
        starts = self._events(session, "hand_balance_start")
        self.assertEqual(len(starts), 2)
        self.assertTrue(all(event["samples"] == 2 for event in starts))
        self.assertTrue(all(event["persist"] is True for event in starts))

    def test_saved_stack_without_independent_verification_does_not_make_result(self):
        session = self._session(66, ("Ac", "5h"), 51100)
        self._new_hand(session, ("3h", "3c"), self._event(67, 1)["board"])
        for seq in (5, 6):
            self._read(session, self._event(67, seq), "BB", verified=False)
        self.assertTrue(session.hand.start_pending)
        self._new_hand(session, ("Kd", "4s"), [])
        for seq in (4, 7):
            self._read(session, self._event(68, seq), "SB")
        self.assertEqual(storage.load_hands(), [])
        missing = self._events(session, "hand_result_missing")
        self.assertTrue(
            any(event["result_hand_id"] == f"{SESSION}:66" for event in missing)
        )
        self.assertTrue(
            any(event["result_hand_id"] == f"{SESSION}:67" for event in missing)
        )
        self.assertEqual(
            [event["delta"] for event in self._events(session, "hand_result_gap")],
            [7900],
        )

    def test_one_read_of_qd8c_produces_missing_and_gap_without_merged_csv(self):
        session = self._session(108, ("Qc", "4s"), 55500)
        self._new_hand(session, ("Qd", "8c"), [])
        self._read(session, self._event(109, 4), "BTN")
        self.assertTrue(session.hand.start_pending)
        tracking.track_hand(
            session,
            ("Qd", "8c"),
            board=self._event(109, 5)["board"],
            observation=object(),
        )
        self.assertTrue(session.hand.start_pending)
        self._read(session, self._event(109, 14), "BTN")
        self._new_hand(session, ("Jh", "7d"), [])
        for seq in (4, 9):
            self._read(session, self._event(110, seq), "CO")
        self.assertEqual(storage.load_hands(), [])
        missing = self._events(session, "hand_result_missing")
        self.assertEqual(
            {(event["result_hand_id"], event["reason"]) for event in missing},
            {
                (f"{SESSION}:108", "next_start_unconfirmed"),
                (f"{SESSION}:109", "start_unconfirmed"),
            },
        )
        for event in missing:
            self.assertIsNone(event["stack_end"])
        gap = self._events(session, "hand_result_gap")
        self.assertEqual(len(gap), 1)
        self.assertEqual(gap[0]["delta"], -100)

    def test_a_valid_flop_still_closes_an_unconfirmed_start(self):
        session = self._session(108, ("Qc", "4s"), 55500)
        self._new_hand(session, ("Qd", "8c"), [])
        self._read(session, self._event(109, 4), "BTN")
        tracking.track_hand(session, ("Qd", "8c"), board=["Kh", "8s", "2d"])
        self.assertFalse(session.hand.start_pending)
        self.assertIsNone(session.hand.start)
        self._read(session, self._event(109, 4), "BTN")
        self._read(session, self._event(109, 4), "BTN")
        self.assertEqual(storage.load_hands(), [])

    def test_discarded_gap_never_computes_a_delta_across_blind_levels(self):
        # Variant of the recorded Qd8c gap: the next confirmed start belongs to another limit.
        session = self._session(108, ("Qc", "4s"), 55500)
        self._new_hand(session, ("Qd", "8c"), [])
        self._read(session, self._event(109, 4), "BTN")
        tracking.commit_start(session)
        self._new_hand(session, ("Jh", "7d"), [])
        for seq in (4, 9):
            self._read(session, dict(self._event(110, seq), bb=500), "CO")
        self.assertEqual(storage.load_hands(), [])
        gap = self._events(session, "hand_result_gap")[0]
        self.assertEqual((gap["bb"], gap["end_bb"]), (200, 500))
        self.assertEqual(gap["reason"], "blind_level_changed")
        self.assertIsNone(gap["delta"])
        self.assertIsNone(gap["delta_bb"])

    def test_same_frame_cannot_confirm_a_start(self):
        session = self._session(67, ("3h", "3c"))
        observation = object()
        for _ in range(2):
            self._read(session, self._event(67, 5), "BB", observation=observation)
        self.assertTrue(session.hand.start_pending)
        self.assertEqual(self._events(session, "hand_balance_start"), [])
        self._read(session, self._event(67, 6), "BB")
        self.assertFalse(session.hand.start_pending)
        self.assertEqual(len(self._events(session, "hand_balance_start")), 1)

    def test_finalizer_records_unknown_end_once_without_csv(self):
        session = self._session(147, ("As", "9c"), 53900)
        tracking.finish_results(session)
        tracking.finish_results(session)
        missing = self._events(session, "hand_result_missing")
        self.assertEqual(len(missing), 1)
        self.assertEqual(missing[0]["result_hand_id"], f"{SESSION}:147")
        self.assertEqual(missing[0]["reason"], "session_closed")
        self.assertEqual(missing[0]["stack_start"], 53900)
        self.assertIsNone(missing[0]["stack_end"])
        self.assertEqual(storage.load_hands(), [])

    def test_finalizer_does_not_duplicate_an_existing_result(self):
        session = self._session(147, ("As", "9c"), 53900)
        session.history.event(
            "unattributed_balance_change",
            "2026-11-12T12:08:32",
            result_hand_id=f"{SESSION}:147",
        )
        tracking.finish_results(session)
        self.assertEqual(self._events(session, "hand_result_missing"), [])

    def test_restart_bootstraps_53100_without_assigning_minus_800(self):
        old_session = self._session(147, ("As", "9c"), 53900)
        tracking.finish_results(old_session)
        old_session.history.close("session_closed", "2026-11-12T12:09:36")
        new_session = self._session(1, ("6s", "6c"), session_id="2051eb16752a")
        for seq in (4, 10):
            self._read(new_session, self._event(1, seq, "2051eb16752a"), "SB")
        self.assertEqual(new_session.hand.start, 53100)
        self.assertEqual(storage.load_hands(), [])
        self.assertEqual(self._events(new_session, "hand_result_gap"), [])
        missing = self._events(new_session, "hand_result_missing")
        self.assertEqual(len(missing), 1)
        self.assertEqual(missing[0]["reason"], "session_start_untracked")
        self.assertIsNone(missing[0]["result_hand_id"])
        self.assertIsNone(missing[0]["stack_start"])
        self.assertEqual(missing[0]["stack_end"], 53100)

    def test_diagnostic_start_explicitly_records_persist_false(self):
        session = self._session(67, ("3h", "3c"))
        for seq in (5, 6):
            self._read(session, self._event(67, seq), "BB", persist=False)
        starts = self._events(session, "hand_balance_start")
        self.assertEqual(len(starts), 1)
        self.assertIs(starts[0]["persist"], False)
        self.assertEqual(storage.load_hands(), [])

    def test_restart_after_unmeasured_js3s_never_merges_the_800_gap(self):
        old_session = self._session(147, ("As", "9c"), 53900)
        self._new_hand(old_session, ("Js", "3s"), [])
        self._read(old_session, self._event(148, 4), "BTN")
        self.assertTrue(old_session.hand.start_pending)
        self._read(old_session, self._event(148, 13), "BTN")
        tracking.finish_results(old_session)
        self.assertEqual(storage.load_hands(), [])
        missing = self._events(old_session, "hand_result_missing")
        self.assertEqual(
            {e["result_hand_id"] for e in missing},
            {f"{SESSION}:147", f"{SESSION}:148"},
        )
        new_session = self._session(1, ("6s", "6c"), session_id="2051eb16752a")
        for seq in (4, 10):
            self._read(new_session, self._event(1, seq, "2051eb16752a"), "SB")
        self.assertEqual(storage.load_hands(), [])
        self.assertEqual(self._events(new_session, "hand_result_gap"), [])
        self.assertEqual(
            self._events(new_session, "hand_result_missing")[0]["reason"],
            "session_start_untracked",
        )

    def test_unsure_input_with_unread_board_closes_pending_start(self):
        from tests import test_cbet_runtime

        def pending_hand(**fields):
            fields.update(observed=False, start_pending=True)
            return HandState(**fields)

        with mock.patch.object(
            test_cbet_runtime, "HandState", side_effect=pending_hand
        ):
            rows, bet, tap, session = test_cbet_runtime.TestCbetRuntime().run_turn(
                ["3h", "3c"], board_cards=["?d", "?s", "?s", "?h"]
            )
        self.assertFalse(session.hand.start_pending)
        # A later readable preflop must still run the existing balance verification.
        self.assertFalse(session.hand.observed)
        self.assertTrue(any(row.get("why") == "unsure" for row in rows))
        bet.assert_not_called()
        tap.assert_called_once()

    def test_dry_observation_keeps_previous_hand_for_missing_result_identity(self):
        session = self._session(1, ("As", "9c"), session_id="dry")
        session.history.dry_run = True
        tracking.commit_start(session)
        previous = session.history.hand
        hole = ["Qh", "Jd"]
        frame = SimpleNamespace()
        tracking.track_hand(session, hole, board=[], observation=frame)
        raw = {
            "ME": dict(stack=10000, bet=0, cards=True),
            "TR": dict(stack=10000, bet=200, cards=True),
        }
        with (
            mock.patch.object(
                observations.table,
                "table_layout",
                return_value=[("ME", 0, 0), ("TR", 1, 1)],
            ),
            mock.patch.object(
                observations.table, "read_history_seats", return_value=raw
            ),
            mock.patch.object(observations.table, "dealer_seat", return_value="ME"),
            mock.patch.object(observations.table, "acting_seat", return_value="ME"),
            mock.patch.object(observations.storage, "save_players") as save,
        ):
            observations.observe_history(
                session,
                frame,
                SimpleNamespace(dry_run=True, bb=200),
                hole,
                [],
                info=dict(items=[], bb=200, pot=200),
                force=True,
            )
        self.assertIs(session.finished_history, previous)
        save.assert_not_called()
        for seq in (5, 6):
            self._read(session, self._event(67, seq), "BB", persist=False)
        missing = self._events(session, "hand_result_missing")
        self.assertEqual(len(missing), 1)
        self.assertEqual(missing[0]["result_hand_id"], "dry:1")


if __name__ == "__main__":
    unittest.main()
