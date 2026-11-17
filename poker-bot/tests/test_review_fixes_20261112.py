"""Review findings on the 2026-11-12 changes (998105a..3c3540f), each as a reproduced scenario."""

import unittest

from pokerbot.adapters import storage
from pokerbot.engine import tracking
from pokerbot.poker import varied_lines
from tests import test_hands_csv_gaps as csv_gaps
from tests.test_varied_lines import baseline, context


class _CsvScene(unittest.TestCase):
    """Reuse the recorded-hand helpers without re-running that module's tests."""

    setUp = csv_gaps.TestHandsCsvGaps.setUp
    _event = csv_gaps.TestHandsCsvGaps._event
    _session = csv_gaps.TestHandsCsvGaps._session
    _new_hand = csv_gaps.TestHandsCsvGaps._new_hand
    _events = csv_gaps.TestHandsCsvGaps._events


class TestPartlyReadBoard(_CsvScene):
    """Finding 1: one recognised board card proves a postflop entry."""

    def test_joined_flop_with_one_unread_card_discards_the_previous_start(self):
        session = self._session(66, ("Ac", "5h"), 51100)
        self.assertTrue(self._new_hand(session, ("3h", "3c"), ["Kd", "?h", "7c"]))
        self.assertFalse(session.hand.start_pending)
        self.assertIsNone(session.hand.start)
        reasons = [e["reason"] for e in self._events(session, "hand_result_missing")]
        self.assertIn("joined_postflop", reasons)
        # A flickering empty board later cannot close hand 66 at a mid-hand stack.
        tracking.track_hand(session, ("3h", "3c"), board=[], observation=object())
        for _ in range(2):
            tracking.record_hand_start(
                session,
                {"ME": {"stack": 49000, "bet": 0}, "_balance_verified": True},
                200,
                "BB",
                board=[],
                observation=object(),
            )
        self.assertEqual(storage.load_hands(), [])

    def test_only_unread_symbols_still_wait_for_the_preflop_read(self):
        session = self._session(66, ("Ac", "5h"), 51100)
        self.assertTrue(self._new_hand(session, ("3h", "3c"), ["?d", "?s", "?s", "?h"]))
        self.assertTrue(session.hand.start_pending)
        self.assertEqual(session.hand.start, 51100)

    def test_board_started(self):
        self.assertFalse(tracking.board_started([]))
        self.assertFalse(tracking.board_started(["?d", "?s", "?s"]))
        self.assertTrue(tracking.board_started(["?d", "Ks", "?s"]))


class TestFinishReason(_CsvScene):
    """Finding 5: a stop while the next start is pending keeps the stop reason."""

    def test_session_close_reason_reaches_the_discarded_result(self):
        session = self._session(66, ("Ac", "5h"), 51100)
        self._new_hand(session, ("3h", "3c"), [])
        self.assertTrue(session.hand.start_pending)
        tracking.finish_results(session)
        reasons = {
            e["result_hand_id"]: e["reason"]
            for e in self._events(session, "hand_result_missing")
        }
        self.assertEqual(reasons[f"{session.history.session_id}:66"], "session_closed")


class TestUnidentifiedMissingResults(_CsvScene):
    """Finding 6: results without an id are not deduplicated against each other."""

    def test_two_untracked_results_are_both_journalled(self):
        session = self._session(66, ("Ac", "5h"))
        tracking._missing_result(session, None, "session_start_untracked")
        tracking._missing_result(session, None, "next_start_unconfirmed")
        reasons = [e["reason"] for e in self._events(session, "hand_result_missing")]
        self.assertEqual(reasons, ["session_start_untracked", "next_start_unconfirmed"])

    def test_identified_result_is_still_journalled_once(self):
        session = self._session(66, ("Ac", "5h"))
        target = f"{session.history.session_id}:65"
        tracking._missing_result(session, target, "start_unconfirmed")
        tracking._missing_result(session, target, "start_unconfirmed")
        self.assertEqual(len(self._events(session, "hand_result_missing")), 1)


class TestDryRunGap(_CsvScene):
    """Finding 7: dry-run journals the gap but still writes no CSV row."""

    def test_dry_run_reports_gap_without_csv(self):
        session = self._session(66, ("Ac", "5h"), 51100)
        self._new_hand(session, ("3h", "3c"), [])
        tracking.commit_start(session)
        self.assertIsNotNone(session.result_gap)
        self._new_hand(session, ("Kd", "4s"), [])
        for _ in range(2):
            tracking.record_hand_start(
                session,
                {"ME": {"stack": 58900, "bet": 100}, "_balance_verified": True},
                200,
                "SB",
                board=[],
                persist=False,
                observation=object(),
            )
        gaps = self._events(session, "hand_result_gap")
        self.assertEqual(len(gaps), 1)
        self.assertEqual(gaps[0]["delta"], 59000 - 51100)
        self.assertEqual(storage.load_hands(), [])


class TestVillainSeatWithoutRecord(unittest.TestCase):
    """Finding 4: a seat in the hand without a record is unknown, not a zero bet."""

    def test_missing_record_is_ambiguous(self):
        info = {"TL": {"bet": 600}}
        self.assertIsNone(tracking.villain_seat([], info, ["TL", "TR"]))

    def test_read_seat_without_a_bet_still_counts_as_zero(self):
        info = {"TL": {"bet": 600}, "TR": {"bet": 0}}
        self.assertEqual(tracking.villain_seat([], info, ["TL", "TR"]), "TL")


class TestUnknownDepthOwnStack(unittest.TestCase):
    """Finding 2: the absolute unknown-depth cap never exceeds a third of our own stack."""

    def scene(self, **changes):
        value = context(
            hole=["As", "Ah"],
            board=["Kd", "Qc", "7h"],
            pot_low=6000,
            bb=200,
            eff=None,
            eff_low=None,
            opponents=["BL", "TL"],
            history_complete=False,
            villain="nit",  # the third-of-stack cap stays for a nit/reg (2026-11-17)
        )
        value.update(changes)
        return value

    def test_short_own_stack_bounds_the_bet(self):
        result = varied_lines.evaluate(
            self.scene(hero_stack_low=1600), baseline("raise", 4500)
        )
        self.assertEqual(result["action"], "raise")
        self.assertEqual(result["max_amount"], 1600 // 3)
        self.assertLessEqual(result["amount"], 1600 // 3)

    def test_unread_own_stack_keeps_the_old_check(self):
        result = varied_lines.evaluate(self.scene(), baseline("raise", 4500))
        self.assertEqual(result["action"], "check")
        self.assertIn("effective_lower_unknown", result["reasons"])

    def test_hero_stack_low_reads_fine_rounded_label(self):
        seat_info = {"ME": {"stack": None, "shown_stack": 53500, "stack_step": 100}}
        self.assertEqual(tracking.hero_stack_low(seat_info), 53450)
        self.assertIsNone(tracking.hero_stack_low({}))


if __name__ == "__main__":
    unittest.main()
