"""River overcall protection approved on 2026-11-12, based on the logged AA hand."""

import unittest
from copy import deepcopy

from pokerbot.poker import history_events, strategy


class TestBetCallBeforeHero(unittest.TestCase):
    def events(self):
        return [
            dict(
                type="action",
                street="river",
                seat="BL",
                action="bet",
                to=5630,
                certainty="inferred",
                frame=21,
            ),
            dict(
                type="action",
                street="river",
                seat="TL",
                action="call",
                to=5630,
                certainty="inferred",
                frame=22,
            ),
        ]

    def test_real_bet_call_and_unrelated_fold(self):
        events = self.events() + [
            dict(
                type="action",
                street="river",
                seat="TR",
                action="fold",
                certainty="observed",
            )
        ]
        self.assertEqual(
            history_events.bet_call_before_hero(events, "river"), ("BL", "TL")
        )

    def test_missing_caller_same_player_wrong_price_and_hero_do_not_count(self):
        bet, call = self.events()
        for events in (
            [bet],
            [call, bet],
            [bet, dict(call, seat="BL")],
            [bet, dict(call, seat="ME")],
            [dict(bet, seat="ME"), call],
            [bet, dict(call, to=5000)],
            [bet, dict(call, to=None)],
            [bet, dict(call, street="turn")],
        ):
            with self.subTest(events=events):
                self.assertIsNone(history_events.bet_call_before_hero(events, "river"))

    def test_gap_and_unknown_action_invalidate_before_or_after_call(self):
        bet, call = self.events()
        for blocker in (
            dict(type="gap", street="river", reason="unknown_action"),
            dict(
                type="action",
                street="river",
                seat="BR",
                action="contribution",
                to=5630,
                certainty="unknown",
            ),
            dict(type="input_sent", street="river", action="call"),
            dict(
                type="action",
                street="river",
                seat="BR",
                action="raise",
                to=12000,
                certainty="inferred",
            ),
        ):
            for events in ([bet, blocker, call], [bet, call, blocker]):
                with self.subTest(events=events):
                    self.assertIsNone(
                        history_events.bet_call_before_hero(events, "river")
                    )

    def test_fold_by_bettor_or_only_caller_invalidates(self):
        for seat in ("BL", "TL"):
            events = self.events() + [
                dict(
                    type="action",
                    street="river",
                    seat=seat,
                    action="fold",
                    certainty="observed",
                )
            ]
            self.assertIsNone(history_events.bet_call_before_hero(events, "river"))

    def test_same_frame_requires_proven_sequence_and_snapshot(self):
        bet, call = [dict(e, frame=27, sequence=True) for e in self.events()]
        snapshot = dict(
            type="snapshot",
            street="river",
            frame=27,
            seat_order=["TL", "TR", "BR", "ME", "BL"],
            actor="ME",
        )
        # In this rotation BL acts before TL; dictionary order alone is not chronology.
        self.assertEqual(
            history_events.bet_call_before_hero([call, bet, snapshot], "river"),
            ("BL", "TL"),
        )
        for events in (
            [bet, call],
            [dict(bet, sequence=False), dict(call, sequence=False), snapshot],
            [bet, call, dict(snapshot, actor=None)],
            [bet, call, dict(snapshot, seat_order=["TL", "TR", "ME"])],
            [bet, dict(type="gap", street="river"), call, snapshot],
        ):
            with self.subTest(events=events):
                self.assertIsNone(history_events.bet_call_before_hero(events, "river"))

    def test_new_bet_can_establish_a_new_round_after_gap(self):
        events = [
            dict(type="gap", street="river", reason="street_end_unobserved")
        ] + self.events()
        self.assertEqual(
            history_events.bet_call_before_hero(events, "river"), ("BL", "TL")
        )
        events += [dict(type="street", street="turn", board=["Kd", "Qc", "7h", "5h"])]
        self.assertIsNone(history_events.bet_call_before_hero(events, "river"))

    def test_unsequenced_fold_cannot_bridge_two_sequenced_batches(self):
        # A variant of the logged same-frame bet/call: actual rotation is TL before BL.
        bet, call = [dict(e, frame=27, sequence=True) for e in self.events()]
        fold = dict(
            type="action",
            street="river",
            frame=27,
            seat="TR",
            action="fold",
            certainty="observed",
        )
        snapshot = dict(
            type="snapshot",
            street="river",
            frame=27,
            seat_order=["TL", "TR", "BL", "ME"],
            actor="ME",
        )
        self.assertIsNone(
            history_events.bet_call_before_hero([bet, fold, call, snapshot], "river")
        )


class TestRiverOvercallOnePair(unittest.TestCase):
    hole = ["As", "Ah"]
    board = ["Kd", "Qc", "7h", "5h", "Jd"]

    def decide(self, call=5630, pot=16850, direct=False, events=None, **ctx):
        ctx = dict(
            ctx,
            history_events=TestBetCallBeforeHero().events()
            if events is None
            else events,
        )
        if direct:
            return strategy.postflop(
                self.hole, self.board, call, pot, opponents=2, ctx=dict(ctx, bb=200)
            )
        return strategy.decide(
            self.hole, self.board, call, pot, 200, opponents=2, ctx=ctx
        )

    def test_real_aa_bet_call_folds_in_both_paths(self):
        for direct in (False, True):
            with self.subTest(direct=direct):
                self.assertEqual(
                    self.decide(direct=direct),
                    ("fold", "river overcall one-pair fold price25%", 0),
                )

    def test_cheap_and_exact_boundary_preserve_previous_decision(self):
        for call, pot in ((900, 9100), (1000, 9000)):
            self.assertEqual(self.decide(call, pot), self.decide(call, pot, events=[]))
            self.assertIsNone(
                strategy.river_overcall_one_pair_fold(
                    self.hole,
                    self.board,
                    call,
                    pot,
                    {"history_events": TestBetCallBeforeHero().events()},
                )
            )
        self.assertIn("river overcall one-pair", self.decide(1001, 9000)[1])

    def test_heads_up_and_maniac_do_not_trigger(self):
        self.assertNotIn(
            "river overcall",
            self.decide(events=TestBetCallBeforeHero().events()[:1])[1],
        )
        self.assertNotIn("river overcall", self.decide(villain="maniac")[1])

    def test_real_showdown_hands_and_one_card_hands_outside_window(self):
        for hole, board in (
            ("Ac 9h", "2c 7d As 9d 2s"),
            ("Kh 5c", "5d Kd Ts 4c As"),
            ("7c 7s", "7d Ks 8h 2c 3d"),
            ("7d 5d", "6c 9d 4s 2d 6d"),
            ("Ac 2d", "Th Js Qd Kc Kh"),
            ("Ks Th", "4c 4d 3c 5d Ac"),
        ):
            with self.subTest(hole=hole):
                self.assertIsNone(
                    strategy.river_overcall_one_pair_fold(
                        hole.split(),
                        board.split(),
                        5630,
                        16850,
                        {"history_events": TestBetCallBeforeHero().events()},
                    )
                )

    def test_no_change_on_free_river_or_turn(self):
        ctx = {"history_events": TestBetCallBeforeHero().events()}
        for board, call in ((self.board, 0), (self.board[:-1], 5630)):
            self.assertIsNone(
                strategy.river_overcall_one_pair_fold(
                    self.hole, board, call, 16850, ctx
                )
            )

    def test_guard_precedes_positive_money_ev(self):
        equity = dict(
            required=True, known=True, call_ev=10000, stderr_return=1, call_cost=5630
        )
        self.assertEqual(self.decide(events=[], equity=equity)[0], "call")
        self.assertEqual(
            self.decide(equity=equity),
            ("fold", "river overcall one-pair fold price25%", 0),
        )

    def test_shared_hand_check_preserves_a_and_input_is_not_mutated(self):
        events = TestBetCallBeforeHero().events()
        saved = deepcopy(events)
        self.decide(events=events)
        self.assertEqual(events, saved)
        self.assertTrue(strategy.own_one_pair(self.hole, self.board))


if __name__ == "__main__":
    unittest.main()
