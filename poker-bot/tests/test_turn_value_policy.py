"""After our flop bet, one pair stops betting a turn where the better hands are who pay."""

import unittest
from contextlib import ExitStack
from types import SimpleNamespace
from unittest import mock

from pokerbot.engine import loop, turn_execution
from pokerbot.engine.state import HandState, SessionState
from pokerbot.poker import (
    cbet_policy,
    opponent_ranges,
    session_report,
    turn_value_policy,
)
from tests.test_cbet_context import current_hand

HOLE = ["Qh", "Qc"]
FLOP = ["Td", "2s", "6h"]
TURN = FLOP + ["Th"]
SEATS = ("TL", "TR", "BL")


def flop_events(seats=SEATS, board=None):
    """The real shape of a journal: the flop street and every opponent's seen call of our bet."""
    return [{"type": "street", "street": "flop", "board": (board or FLOP)[:3]}] + [
        {
            "type": "action",
            "street": "flop",
            "seat": seat,
            "action": "call",
            "certainty": "observed",
            "to": 10000,
            "amount": 10000,
        }
        for seat in seats
    ]


def decision_ranges(hole=None, board=None, seats=SEATS, events=None):
    hole, board = hole or HOLE, TURN if board is None else board
    events = flop_events(seats, board) if events is None else events
    return {
        "hole": list(hole),
        "board": list(board),
        "opponents": list(seats),
        "model": opponent_ranges.build(hole, board, list(seats), events),
    }


def rate(**changes):
    args = dict(
        hole=HOLE,
        board=TURN,
        call=0,
        action="raise",
        flop_bet_delivered=True,
        ranges=decision_ranges(),
        in_hand=SEATS,
        possible_all_in=False,
        events=[],
        stacks={seat: 50000 for seat in SEATS},
    )
    args.update(changes)
    return turn_value_policy.evaluate(**args)


class TestPolicy(unittest.TestCase):
    def test_overpair_on_a_paired_turn_into_three_callers_checks(self):
        result = rate()
        self.assertEqual(result["version"], turn_value_policy.VERSION)
        self.assertLess(result["hs"], 0.5)
        self.assertEqual(result["opponents"], 3)

    def test_same_hand_heads_up_keeps_betting(self):
        ranges = decision_ranges(seats=("TL",))
        self.assertIsNone(rate(ranges=ranges, in_hand=("TL",)))

    def test_boat_keeps_betting(self):
        hole, board = ["6c", "5s"], ["6h", "Qh", "6s", "Qd"]
        ranges = decision_ranges(hole, board)
        self.assertIsNone(rate(hole=hole, board=board, ranges=ranges))

    def test_one_pair_with_a_strong_redraw_keeps_betting(self):
        # Top pair with 12 outs into two callers: HS alone would hide the redraw.
        hole, board = ["8s", "Ts"], ["7d", "Th", "9s", "7h"]
        seats = ("TL", "TR")
        ranges = decision_ranges(hole, board, seats)
        value = turn_value_policy.hand_value.evaluate(
            hole, board, ranges["model"]["ranges"], potentials=False
        )
        self.assertLess(value["hs"], 0.5)
        self.assertIsNone(rate(hole=hole, board=board, ranges=ranges, in_hand=seats))

    def test_only_a_delivered_flop_bet_counts(self):
        self.assertIsNone(rate(flop_bet_delivered=False))

    def test_only_the_turn_counts(self):
        river = TURN + ["3c"]
        self.assertIsNone(rate(board=FLOP, ranges=decision_ranges(board=FLOP)))
        self.assertIsNone(rate(board=river, ranges=decision_ranges(board=river)))

    def test_paid_decisions_and_checks_are_untouched(self):
        self.assertIsNone(rate(call=100))
        self.assertIsNone(rate(action="check"))
        self.assertIsNone(rate(action="call"))

    def test_all_in_bet_also_checks(self):
        self.assertIsNotNone(rate(action="allin"))

    def test_foreign_or_missing_model_changes_nothing(self):
        for ranges in (
            None,
            decision_ranges(board=FLOP + ["3c"]),
            decision_ranges(hole=["Qd", "Qs"]),
        ):
            with self.subTest(ranges=bool(ranges)):
                self.assertIsNone(rate(ranges=ranges))


class TestEvidence(unittest.TestCase):
    def test_model_without_an_observed_flop_call_changes_nothing(self):
        lost = [{"type": "gap", "street": "flop", "reason": "frame_lost"}]
        self.assertIsNone(rate(ranges=decision_ranges(events=lost)))

    def test_one_silent_opponent_changes_nothing(self):
        events = flop_events(("TL", "TR"))
        self.assertIsNone(rate(ranges=decision_ranges(events=events)))

    def test_deferred_action_changes_nothing(self):
        gap = {
            "type": "gap",
            "street": "flop",
            "seat": "TL",
            "reason": "deferred_amount_unconfirmed",
        }
        ranges = decision_ranges(events=flop_events() + [gap])
        self.assertIsNone(rate(ranges=ranges))

    def test_hidden_action_of_an_opponent_changes_nothing(self):
        for reason, seat, street in (
            ("unknown_action", "TL", "turn"),
            ("player_changed", "TR", "flop"),
            ("ambiguous_actions", None, "flop"),
        ):
            gap = {"type": "gap", "reason": reason, "seat": seat, "street": street}
            with self.subTest(reason=reason):
                self.assertIsNone(rate(events=[gap]))

    def test_frame_reading_gap_or_another_seat_keeps_the_rule(self):
        for gap in (
            {"type": "gap", "reason": "bet_decreased", "seat": "TL", "street": "turn"},
            {"type": "gap", "reason": "unknown_action", "seat": "BR", "street": "turn"},
            {
                "type": "gap",
                "reason": "unknown_action",
                "seat": "TL",
                "street": "preflop",
            },
        ):
            with self.subTest(gap=gap):
                self.assertIsNotNone(rate(events=[gap]))

    def test_model_seats_must_match_the_seats_still_in(self):
        # A phantom seat from the money context would multiply HS below the threshold.
        self.assertIsNone(rate(in_hand=("TL",)))
        self.assertIsNone(rate(in_hand=("TL", "TR", "BL", "BR")))

    def test_possible_all_in_changes_nothing(self):
        self.assertIsNone(rate(possible_all_in=True))


class TestUnprovenPayer(unittest.TestCase):
    def test_unobserved_end_of_the_flop_for_an_opponent_changes_nothing(self):
        # HandHistory lists the seats in "seats": their later answer to a raise was never seen.
        for street in ("flop", "turn"):
            gap = {
                "type": "gap",
                "reason": "street_end_unobserved",
                "street": street,
                "seats": ["TL"],
            }
            with self.subTest(street=street):
                self.assertIsNone(rate(events=[gap]))

    def test_unobserved_end_for_another_seat_keeps_the_rule(self):
        gap = {
            "type": "gap",
            "reason": "street_end_unobserved",
            "street": "flop",
            "seats": ["BR"],
        }
        self.assertIsNotNone(rate(events=[gap]))

    def test_ambiguous_actions_block_only_the_seats_they_name(self):
        named = {"type": "gap", "reason": "ambiguous_actions", "street": "turn"}
        self.assertIsNone(rate(events=[dict(named, seats=["TR"])]))
        self.assertIsNotNone(rate(events=[dict(named, seats=["BR"])]))

    def test_every_opponent_must_have_chips_left_to_pay(self):
        for stack in (None, 0, "?", True):
            stacks = {"TL": 50000, "TR": stack, "BL": 50000}
            with self.subTest(stack=stack):
                self.assertIsNone(rate(stacks=stacks))
        self.assertIsNone(rate(stacks={"TL": 50000, "BL": 50000}))


class TestThreshold(unittest.TestCase):
    def test_boundary_is_strictly_below_half(self):
        hole, board = HOLE, TURN
        below = {"hs": 0.4999}
        self.assertTrue(turn_value_policy.checks(hole, board, below))
        self.assertFalse(turn_value_policy.checks(hole, board, {"hs": 0.5}))
        self.assertFalse(turn_value_policy.checks(hole, board, {"hs": None}))


class TestRuntime(unittest.TestCase):
    def run_turn(
        self,
        delivered=True,
        dry_run=False,
        disabled=False,
        key=1,
        fresh=True,
        handled=False,
        all_in=(),
        stack=50000,
        extra_events=(),
    ):
        hand = current_hand()
        hand.hole = list(HOLE)
        hand.previous["board"] = list(TURN)
        hand.profile_ids = {}
        hand.pot_ledger.context = lambda call: {
            "reasons": [],
            "required": False,
            "obligations": [],
        }
        hand.pot_ledger.all_in = set(all_in)
        hand.events.extend(extra_events)
        for seat in SEATS:
            hand.previous["seats"][seat] = {"cards": True, "stack": stack, "bet": 0}
        hand.decision_ranges = decision_ranges()
        rows = []
        journal = SimpleNamespace(
            hand=hand,
            key=key,
            disabled=disabled,
            event=lambda kind, now, **fields: rows.append(dict(type=kind, **fields)),
        )
        session = SessionState(
            history=journal,
            hand=HandState(
                hole=tuple(HOLE),
                history_id=1,
                observed=True,
                aggressor=True,
                dealer="ME",
                dealer_confirmed=True,
                bet_delivered_board=tuple(FLOP) if delivered else None,
            ),
        )
        info = {
            "items": [],
            "bb": 5000,
            "pot": 100000,
            "call": 0,
            "buttons": [
                ("Fold", 140, 2150),
                ("Check", 500, 2140),
                ("Raise", 835, 2150),
            ],
        }
        analysis = {"known": False, "reasons": ["x"], "scope": "showdown"}
        with ExitStack() as stack:

            def patch(obj, name, **kwargs):
                return stack.enter_context(mock.patch.object(obj, name, **kwargs))

            patch(loop.android, "grab", return_value=SimpleNamespace())
            patch(loop.cards, "read_cards", return_value=(HOLE, TURN, []))
            patch(loop.observations, "read_frame_table", return_value=info)
            patch(loop.observations, "decision_table", return_value=info)
            patch(loop.observations, "observe_history")
            patch(loop.observations, "observe_shown")
            patch(loop.actions, "handle_open_panel", return_value=False)
            patch(loop.table, "screen_kind", return_value="table")
            patch(loop.tracking, "track_hand")
            patch(loop, "pre_step")
            patch(loop.tracking, "hand_position", return_value=("BTN", 4, 5))
            patch(
                loop.tracking,
                "table_context",
                return_value=(
                    [("ME", 0, 0), ("TR", 0, 0)],
                    hand.previous["seats"],
                    list(SEATS),
                    500000,
                ),
            )
            patch(loop.tracking, "villain_kind", return_value=None)
            patch(loop.tracking, "villain_pusher", return_value=False)
            patch(loop.hand_analysis, "context", return_value=analysis)
            patch(loop.range_diagnostics, "prepare", return_value=None)
            patch(loop.range_diagnostics, "record")
            patch(loop.logger, "log")
            patch(loop.logger, "safe_log")
            patch(turn_execution, "decision_still_current", return_value=fresh)
            decide = patch(
                loop.strategy,
                "decide",
                return_value=("raise", "pair_top turn dry vs3 value", 75000),
            )
            if handled:
                patch(
                    cbet_policy,
                    "evaluate",
                    return_value={
                        "handled": True,
                        "action": "raise",
                        "amount": 30000,
                        "max_amount": 30000,
                        "version": "selective-cbet-v1",
                        "reasons": ["x"],
                    },
                )
            raise_bet = patch(loop.actions, "do_raise", return_value="raised via x=1")
            tap = patch(loop.actions, "tap")
            loop.turn_step(session, SimpleNamespace(dry_run=dry_run, bb=5000), [])
            self.decide_ctx = decide.call_args.args[9]
        return rows, raise_bet, tap, session

    def policy_rows(self, rows):
        return [r for r in rows if r["type"] == "turn_value_policy"]

    def test_bet_becomes_a_check_and_is_journaled(self):
        rows, raise_bet, tap, session = self.run_turn()
        raise_bet.assert_not_called()
        tap.assert_called_once_with(session, "mid", action="check")
        decision = next(r for r in rows if r["type"] == "decision")
        self.assertEqual(decision["action"], "check")
        self.assertIsNone(decision["requested_to"])
        policy = self.policy_rows(rows)[0]
        self.assertEqual(policy["rule_action"], "raise")
        self.assertEqual(policy["rule_to"], 75000)

    def test_reason_names_the_rule_and_the_replaced_decision(self):
        rows, _, _, _ = self.run_turn()
        why = next(r for r in rows if r["type"] == "decision")["why"]
        self.assertRegex(why, r"^turn-value-v1 check hs\d+\.\d% ")
        self.assertIn("was[pair_top turn dry vs3 value]", why)

    def test_session_report_names_the_rule(self):
        rows, _, _, _ = self.run_turn()
        decision = next(r for r in rows if r["type"] == "decision")
        self.assertIn("ловцом блефов", session_report._decision_reason(decision))

    def test_check_does_not_mark_a_raise_attempt(self):
        _, _, _, session = self.run_turn()
        self.assertIsNone(session.hand.raised_board)

    def test_without_a_delivered_flop_bet_the_rule_stays_silent(self):
        rows, raise_bet, _, _ = self.run_turn(delivered=False)
        raise_bet.assert_called_once()
        self.assertEqual(self.policy_rows(rows), [])

    def test_stale_frame_writes_neither_decision_nor_policy(self):
        rows, raise_bet, tap, _ = self.run_turn(fresh=False)
        raise_bet.assert_not_called()
        tap.assert_not_called()
        self.assertEqual(self.policy_rows(rows), [])
        self.assertFalse(any(r["type"] == "decision" for r in rows))

    def test_dry_run_journals_the_check_without_input(self):
        rows, raise_bet, tap, _ = self.run_turn(dry_run=True)
        raise_bet.assert_not_called()
        tap.assert_not_called()
        self.assertEqual(len(self.policy_rows(rows)), 1)
        decision = next(r for r in rows if r["type"] == "decision")
        self.assertEqual(decision["action"], "check")

    def test_disabled_history_or_another_hand_keeps_the_bet(self):
        for changes in ({"disabled": True}, {"key": 2}):
            with self.subTest(changes=changes):
                _, raise_bet, _, _ = self.run_turn(**changes)
                raise_bet.assert_called_once()

    def test_confirmed_all_in_keeps_the_bet(self):
        _, raise_bet, _, _ = self.run_turn(all_in=("TL",))
        raise_bet.assert_called_once()

    def test_unread_opponent_stack_keeps_the_bet(self):
        _, raise_bet, _, _ = self.run_turn(stack=None)
        raise_bet.assert_called_once()

    def test_strategy_learns_about_the_raiser_and_our_flop_bet(self):
        raise_event = {
            "type": "action",
            "seat": "TL",
            "action": "raise",
            "street": "preflop",
            "certainty": "observed",
        }
        self.run_turn(extra_events=[raise_event])
        self.assertIs(self.decide_ctx["villain_raised_preflop"], True)
        self.assertIs(self.decide_ctx["flop_bet_delivered"], True)
        self.run_turn(delivered=False)
        self.assertIs(self.decide_ctx["villain_raised_preflop"], False)
        self.assertIs(self.decide_ctx["flop_bet_delivered"], False)

    def test_handled_bet_policy_is_not_overridden(self):
        rows, raise_bet, _, _ = self.run_turn(handled=True)
        raise_bet.assert_called_once()
        self.assertEqual(self.policy_rows(rows), [])


if __name__ == "__main__":
    unittest.main()
