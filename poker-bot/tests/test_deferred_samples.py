"""Opponents acting after our first preflop decision get their VPIP from the rest of the preflop.

13-16.11 59% of VPIP observations stayed unknown: they were taken at our first decision, before the
players behind us acted. Completing them at the hand's end proves 1092 entries and 556 folds (66%
entered, 74% of the already known ones); stations 62 -> 87 (agreed with the user 2026-11-16, numbers
after the review guards).
Proof stays symmetric: a gap of the seat leaves it unknown whichever way it acted."""

import unittest
from types import SimpleNamespace
from unittest import mock

from pokerbot.engine import observations, tracking
from pokerbot.engine.state import SessionState
from pokerbot.poker import opponent_samples as osm

ORDER = ["TL", "TR", "BR", "ME", "BL"]  # dealer TL: TR small blind, BR big blind
POSTED = {"TR": 250, "BR": 500}


def snap(seq, seats):
    return dict(type="snapshot", seq=seq, street="preflop", seats=seats)


def action(seq, seat, act, to, certainty="inferred"):
    return dict(
        type="action",
        seq=seq,
        street="preflop",
        seat=seat,
        action=act,
        to=to,
        amount=to,
        certainty=certainty,
    )


# Modeled on fee3b8808e58:41 (16.11 02:18): the blinds post with ambiguous names, we fold 6c2h in MP
# (ME acts first here), then BL raises to 1750, TL calls and BR folds.
PREFIX = [
    dict(type="hand_start", seq=1, street="preflop", partial=True, players={}),
    dict(
        type="gap",
        seq=5,
        street="preflop",
        reason="ambiguous_actions",
        seats=["TR", "BR"],
    ),
    action(6, "TR", "contribution", 250, "unknown"),
    action(7, "BR", "contribution", 437, "unknown"),
    dict(
        type="gap", seq=11, street="preflop", reason="unknown_action", seat="BR", to=500
    ),
    action(12, "BR", "contribution", 500, "unknown"),
    dict(type="decision", seq=17, street="preflop", action="fold"),
]
AFTER = [
    action(27, "BL", "raise", 1750),
    action(30, "TL", "call", 1750),
    snap(31, {"BR": {"cards": False, "badge": "fold", "bet": 0}}),
    dict(type="street", seq=43, street="flop", board=["5d", "Jh", "3h"]),
    action(46, "BR", "call", 1000),  # a later street never counts
]
EVENTS = PREFIX + AFTER


class TestAfterDecision(unittest.TestCase):
    def test_blind_posting_leaves_the_blinds_untouched(self):
        clean = osm.untouched(PREFIX, ORDER, POSTED)
        self.assertEqual(clean, {"TL", "TR", "BR", "BL"})

    def test_real_hand_entries_and_fold(self):
        self.assertEqual(osm.after_decision(EVENTS, "BL", 0, True, 17), (True, True))
        # A call with no later raise or gap of the seat proves pfr=False (review 2026-11-16).
        self.assertEqual(osm.after_decision(EVENTS, "TL", 0, True, 17), (True, False))
        self.assertEqual(
            osm.after_decision(EVENTS, "BR", 500, True, 17), (False, False)
        )

    def test_a_fold_of_a_seat_that_acted_before_is_no_negative(self):
        self.assertIsNone(osm.after_decision(EVENTS, "BR", 500, False, 17))

    def test_a_gap_of_the_seat_hides_both_directions(self):
        for later in (
            action(28, "BL", "raise", 1750),
            snap(28, {"BL": {"cards": False, "badge": "fold"}}),
        ):
            with self.subTest(later=later["type"]):
                events = PREFIX + [
                    dict(
                        type="gap",
                        seq=26,
                        street="preflop",
                        reason="unread_bet",
                        seat="BL",
                    ),
                    later,
                ]
                self.assertIsNone(osm.after_decision(events, "BL", 0, True, 17))

    def test_fold_safe_gaps_and_other_seats_gaps_do_not_hide(self):
        events = PREFIX + [
            dict(
                type="gap",
                seq=26,
                street="preflop",
                reason="cards_disappeared",
                seat="BL",
            ),
            dict(type="gap", seq=27, street="preflop", reason="unread_bet", seat="TL"),
            action(28, "BL", "fold", 0, "observed"),
        ]
        self.assertEqual(osm.after_decision(events, "BL", 0, True, 17), (False, False))

    def test_a_call_followed_by_a_gap_keeps_pfr_unknown(self):
        events = PREFIX + [
            action(30, "TL", "call", 1750),
            dict(type="gap", seq=31, street="preflop", reason="unread_bet", seat="TL"),
        ]
        self.assertEqual(osm.after_decision(events, "TL", 0, True, 17), (True, None))

    def test_a_fold_then_leaving_the_table_keeps_the_fold(self):
        events = PREFIX + [
            action(28, "BL", "fold", 0, "observed"),
            dict(type="gap", seq=29, street="preflop", reason="seat_left", seat="BL"),
        ]
        self.assertEqual(osm.after_decision(events, "BL", 0, True, 17), (False, False))

    def test_unproven_blinds_or_changed_seats_stop_deferral(self):
        self.assertIsNone(osm.posted_blinds(ORDER, None, 500))
        self.assertEqual(osm.posted_blinds(ORDER, "TL", 500), POSTED)
        self.assertFalse(osm.seat_changed(PREFIX))
        gap = dict(type="gap", seq=16, street="preflop", reason="seat_left", seat="TR")
        self.assertTrue(osm.seat_changed(PREFIX + [gap]))

    def test_a_blind_first_seen_without_an_amount_stays_untouched(self):
        blind = dict(action(14, "TR", "contribution", 250, "unknown"), amount=None)
        self.assertIn("TR", osm.untouched(PREFIX + [blind], ORDER, POSTED))

    def test_a_visible_bet_above_the_blind_proves_entry(self):
        events = PREFIX + [
            snap(28, {"BL": {"cards": True, "bet": 1500, "bet_step": 1}})
        ]
        self.assertEqual(osm.after_decision(events, "BL", 0, True, 17), (True, None))
        # The big blind's own 500 is no entry.
        events = PREFIX + [snap(28, {"BR": {"cards": True, "bet": 500, "bet_step": 1}})]
        self.assertIsNone(osm.after_decision(events, "BR", 500, True, 17))


class TestObserveDeferred(unittest.TestCase):
    def session(self):
        session = SessionState()
        session.pending_samples = dict(
            hand_id="s:41",
            after_seq=17,
            seats={
                "BL": dict(identity="label:bot1", pfr=None, clean=True, posted=0),
                "BR": dict(identity="label:bot2", pfr=None, clean=True, posted=500),
                "TL": dict(identity="label:bot3", pfr=None, clean=True, posted=0),
            },
        )
        return session

    def test_the_finished_hand_records_each_once(self):
        session = self.session()
        finished = SimpleNamespace(
            hand_id="s:41",
            events=EVENTS,
            profile_ids={},
        )
        observations.observe_deferred(session, finished)
        bl, br, tl = (
            session.players[k] for k in ("label:bot1", "label:bot2", "label:bot3")
        )
        self.assertEqual((bl["vpip"], bl["vpip_hands"], bl["pfr"]), (1, 1, 1))
        self.assertEqual((br["vpip"], br["vpip_hands"], br["vpip_unknown"]), (0, 1, 0))
        self.assertEqual((tl["vpip"], tl["pfr_hands"], tl["pfr"]), (1, 1, 0))
        self.assertIsNone(session.pending_samples)

    def test_a_seat_change_before_the_proof_keeps_it_unknown(self):
        session = self.session()
        gap = dict(
            type="gap", seq=20, street="preflop", reason="player_changed", seat="TL"
        )
        finished = SimpleNamespace(hand_id="s:41", events=PREFIX + [gap] + AFTER)
        observations.observe_deferred(session, finished)
        tl = session.players["label:bot3"]
        self.assertEqual((tl["vpip_hands"], tl["vpip_unknown"]), (0, 1))

    def test_closing_the_session_flushes_them_as_unknown(self):
        session = self.session()
        with mock.patch.object(tracking.storage, "save_players") as save:
            tracking.finish_results(session)
        save.assert_called_once()
        self.assertIsNone(session.pending_samples)
        self.assertTrue(all(p["vpip_unknown"] == 1 for p in session.players.values()))

    def test_another_hand_or_a_flush_keeps_them_unknown(self):
        session = self.session()
        observations.observe_deferred(
            session, SimpleNamespace(hand_id="s:42", events=[], profile_ids={})
        )
        self.assertTrue(
            all(
                p["vpip_unknown"] == 1 and p["vpip_hands"] == 0
                for p in session.players.values()
            )
        )
        self.assertIsNone(session.pending_samples)


if __name__ == "__main__":
    unittest.main()
