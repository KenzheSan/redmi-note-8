"""Recorded KcJd continuity without treating journal times as capture times."""

import json
import unittest
from pathlib import Path
from unittest import mock

from pokerbot.engine import tracking
from pokerbot.engine.state import HandState, SessionState

FIXTURE = Path(__file__).parent / "fixtures" / "kj-stalled-hand-20261109.json"


def recorded_events():
    return json.loads(FIXTURE.read_text())["events"]


def recorded_event(hand, seq):
    return next(
        event
        for event in recorded_events()
        if event["hand_id"] == f"2b8ac4d46a60:{hand}" and event["seq"] == seq
    )


class TestKjRecordedPrefix(unittest.TestCase):
    def test_prefix_preserves_raise_and_conflicting_stack_precision(self):
        start = recorded_event(14, 1)
        decision = recorded_event(14, 25)
        sent = recorded_event(14, 27)
        false_start = recorded_event(15, 1)
        snapshot = recorded_event(15, 4)
        self.assertEqual(start["hole"], ["Kc", "Jd"])
        self.assertEqual(start["dealer"], "BR")
        self.assertEqual(false_start["hole"], start["hole"])
        self.assertEqual(false_start["time"], "2026-11-09T13:28:10.087")
        self.assertEqual(false_start["dealer"], "ME")
        self.assertEqual(decision["action"], "raise")
        self.assertEqual(decision["requested_to"], 15000)
        self.assertEqual(sent["time"], "2026-11-09T13:28:07.253")
        self.assertEqual(sent["actual_to"], 15000)
        self.assertFalse(sent["actual_to_exact"])
        self.assertEqual(sent["max_actual_to"], 15099)
        self.assertEqual(snapshot["seats"]["ME"]["stack"], 974000)
        self.assertEqual(snapshot["seats"]["ME"]["stack_step"], 0)
        self.assertFalse(snapshot["seats"]["ME"]["stack_exact"])

    def test_prefix_ends_at_the_first_flop_without_future_information(self):
        fixture = json.loads(FIXTURE.read_text())
        events = fixture["events"]
        self.assertEqual(fixture["source"], "history.jsonl")
        self.assertEqual(
            [(event["hand_id"].split(":")[-1], event["seq"]) for event in events],
            [
                ("14", 1),
                ("14", 9),
                ("14", 22),
                ("14", 25),
                ("14", 27),
                ("15", 1),
                ("15", 4),
                ("15", 10),
            ],
        )
        self.assertEqual(events[-1]["board"], ["Ks", "6s", "Qd"])
        self.assertEqual(events[-1]["time"], "2026-11-09T13:28:14.052")
        self.assertEqual(fixture["selection"]["through"]["seq"], 10)
        self.assertTrue(all(event["time"] <= events[-1]["time"] for event in events))
        self.assertTrue(all(len(event.get("board", [])) <= 3 for event in events))
        self.assertTrue(
            all(
                event["type"] in {"hand_start", "snapshot", "decision", "input_sent"}
                for event in events
            )
        )
        for event in events:
            self.assertFalse({"shown", "winner", "payout", "result"} & event.keys())

    def test_missing_br_read_remains_unknown(self):
        before = recorded_event(14, 9)["seats"]["BR"]
        changed = recorded_event(14, 22)
        after = recorded_event(15, 4)["seats"]["BR"]
        self.assertIsNone(before["name"])
        self.assertEqual(before["label"], "demon")
        self.assertNotIn("BR", changed["seats"])
        self.assertEqual(changed["dealer"], "ME")
        self.assertIsNone(after["stack"])
        self.assertIsNone(after["name"])
        self.assertEqual(after["stack_step"], 0)
        self.assertEqual(after["label"], "demon")


class TestKjContinuity(unittest.TestCase):
    def _playing_hand(self, action=None):
        initial = recorded_event(14, 1)
        blind_snapshot = recorded_event(14, 9)
        decision = recorded_event(14, 25)
        sent = recorded_event(14, 27)
        session = SessionState(hand=HandState(history_id=13))
        with mock.patch.object(tracking.time, "monotonic", return_value=100.0):
            self.assertTrue(
                tracking.track_hand(
                    session,
                    initial["hole"],
                    board=[],
                    dealer=initial["dealer"],
                    observation=object(),
                )
            )
        with mock.patch.object(tracking.time, "monotonic", return_value=101.0):
            self.assertFalse(
                tracking.track_hand(
                    session,
                    initial["hole"],
                    board=[],
                    dealer=initial["dealer"],
                    observation=object(),
                )
            )
        pos = decision["why"].split()[-1]
        session.hand.position = (pos, initial["table_size"], initial["table_size"])
        for _ in range(2):
            tracking.record_hand_start(
                session,
                blind_snapshot["seats"],
                initial["bb"],
                pos,
                persist=False,
                observation=object(),
            )
        self.assertIsNotNone(session.hand.start)
        self.assertFalse(session.hand.start_pending)
        session.hand.observed = True
        action = sent["action"] if action is None else action
        session.hand.aggressor = action in ("raise", "allin")
        session.hand.street_actions[0] = action
        return session

    def _observe(
        self,
        session,
        now,
        *,
        observation=None,
        occupied=None,
        hole=None,
        board=None,
        dealer=None,
    ):
        snapshot = recorded_event(15, 4)
        with mock.patch.object(tracking.time, "monotonic", return_value=now):
            return tracking.track_hand(
                session,
                list(session.hand.hole) if hole is None else hole,
                board=snapshot["board"] if board is None else board,
                dealer=snapshot["dealer"] if dealer is None else dealer,
                observation=object() if observation is None else observation,
                occupied=occupied,
            )

    def _two_fresh_observations(self, session, occupied=None, elapsed=None):
        elapsed = 2 * tracking.DEALER_INITIAL_SECONDS if elapsed is None else elapsed
        now = session.hand.seen_at + elapsed
        interval = tracking.DEALER_CONFIRM_SECONDS / 2
        return [
            self._observe(session, now, occupied=occupied),
            self._observe(session, now + interval, occupied=occupied),
        ]

    @staticmethod
    def _continuity_state(session):
        hand = session.hand
        return (
            hand.history_id,
            hand.hole,
            hand.observed,
            hand.aggressor,
            hand.position,
            hand.start,
            hand.start_bounds,
            hand.start_history_id,
            hand.pos,
            hand.bb,
            dict(hand.street_actions),
            hand.seen_at,
        )

    def test_confirmed_new_dealer_after_nonfold_action_preserves_live_hand(self):
        seats = recorded_event(14, 9)["seat_order"]
        for action in ("raise", "check", "call", "allin"):
            for availability in ("all_five_seated", "unread"):
                with self.subTest(action=action, occupied=availability):
                    session = self._playing_hand(action)
                    before = self._continuity_state(session)
                    occupied = (
                        (lambda: seats) if availability == "all_five_seated" else None
                    )
                    self.assertEqual(
                        self._two_fresh_observations(session, occupied), [False, False]
                    )
                    self.assertEqual(session.hand.history_id, 14)
                    self.assertEqual(self._continuity_state(session), before)
                    self.assertEqual(session.hand.dealer, "ME")
                    self.assertTrue(session.hand.dealer_confirmed)
                    self.assertFalse(
                        self._observe(
                            session, 120, board=recorded_event(15, 10)["board"]
                        )
                    )
                    self.assertTrue(session.hand.board_seen)
                    self.assertEqual(self._continuity_state(session), before)

    def test_one_observation_cannot_confirm_a_changed_dealer(self):
        session = self._playing_hand()
        token = object()
        now = session.hand.seen_at + 2 * tracking.DEALER_INITIAL_SECONDS
        before = self._continuity_state(session)
        self.assertFalse(self._observe(session, now, observation=token))
        self.assertFalse(self._observe(session, now + 1, observation=token))
        self.assertEqual(session.hand.dealer, "BR")
        self.assertFalse(session.hand.dealer_candidate["confirmed"])
        self.assertEqual(self._continuity_state(session), before)
        self.assertFalse(self._observe(session, now + 2, observation=object()))
        self.assertEqual(session.hand.dealer, "ME")
        self.assertEqual(self._continuity_state(session), before)

    def test_interrupted_confirmation_needs_a_new_fresh_pair(self):
        session = self._playing_hand()
        now = session.hand.seen_at + 2 * tracking.DEALER_INITIAL_SECONDS
        self.assertFalse(self._observe(session, now))
        now += tracking.DEALER_CONFIRM_SECONDS + 1
        self.assertFalse(self._observe(session, now))
        self.assertEqual(session.hand.dealer, "BR")
        self.assertFalse(session.hand.dealer_candidate["confirmed"])
        self.assertFalse(self._observe(session, now + 1))
        self.assertEqual(session.hand.history_id, 14)
        self.assertEqual(session.hand.dealer, "ME")

    def _assert_new_hand(self, session):
        self.assertEqual(session.hand.history_id, 15)
        self.assertFalse(session.hand.observed)
        self.assertFalse(session.hand.aggressor)
        self.assertIsNone(session.hand.position)
        self.assertTrue(session.hand.start_pending)
        self.assertEqual(session.hand.street_actions, {})

    def test_unread_dealer_cannot_reuse_the_position_after_a_fold(self):
        hole = recorded_event(15, 1)["hole"]
        with mock.patch.object(tracking.table, "dealer_seat", return_value=None):
            for action in ("fold", "call", "raise", "check"):
                with self.subTest(action=action):
                    session = self._playing_hand(action)
                    token = object()
                    position = session.hand.position
                    self.assertFalse(
                        tracking.track_hand(session, hole, [], observation=token)
                    )
                    self.assertEqual(session.hand.history_id, 14)
                    self.assertEqual(
                        tracking.hand_position(session, token, [], observation=token),
                        None if action == "fold" else position,
                    )

    def test_fold_keeps_confirmed_dealer_change_as_a_real_boundary(self):
        for elapsed in (1, 2 * tracking.DEALER_INITIAL_SECONDS):
            for seats in (["TL", "TR", "BR", "ME", "BL"], ["TL", "TR", "ME", "BL"]):
                with self.subTest(elapsed=elapsed, occupied=seats):
                    session = self._playing_hand("fold")
                    self.assertEqual(
                        self._two_fresh_observations(session, lambda: seats, elapsed),
                        [False, True],
                    )
                    self._assert_new_hand(session)

    def test_observed_flop_keeps_next_confirmed_button_as_a_real_boundary(self):
        session = self._playing_hand()
        flop = recorded_event(15, 10)["board"]
        self.assertFalse(self._observe(session, 110, board=flop, dealer="BR"))
        self.assertTrue(session.hand.board_seen)
        self.assertEqual(
            self._two_fresh_observations(
                session, elapsed=3 * tracking.DEALER_INITIAL_SECONDS
            ),
            [False, True],
        )
        self._assert_new_hand(session)

    def test_new_cards_keep_a_real_boundary_after_our_raise(self):
        session = self._playing_hand()
        self.assertTrue(self._observe(session, 110, hole=["Ah", "Ad"]))
        self._assert_new_hand(session)

    def test_two_cardless_frames_keep_a_real_boundary_after_our_raise(self):
        session = self._playing_hand()
        self.assertFalse(self._observe(session, 110, hole=[]))
        self.assertFalse(self._observe(session, 111, hole=[]))
        self.assertTrue(session.hand.between_hands)
        self.assertTrue(self._observe(session, 112))
        self._assert_new_hand(session)


if __name__ == "__main__":
    unittest.main()
