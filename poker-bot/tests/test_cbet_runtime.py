"""Selective betting is connected to the loop and capped executor."""

import unittest
from contextlib import ExitStack
from copy import deepcopy
from types import SimpleNamespace
from unittest import mock

from pokerbot.engine import loop
from pokerbot.engine.state import HandState, SessionState
from pokerbot.poker import players, strategy
from pokerbot.poker.history import HandHistory
from tests.test_cbet_context import current_hand


class TestCbetRuntime(unittest.TestCase):
    def run_turn(
        self,
        hole=None,
        *,
        dry_run=False,
        attempted=False,
        checked=True,
        conflict=False,
        facing_bet=False,
        stale=False,
        identity_gap=False,
        disabled=False,
        repeat_cancel=False,
        missing_dealer=False,
        blind_proof=False,
        unread_chip=False,
        button="ME",
        aggressor=True,
        board_cards=None,
        effective_stack=10000,
        bb=10,
        depth_low=None,
        pot=3000,
        displayed_amounts=None,
        varied_lines=False,
        opponents=None,
        seat_records=None,
        villain=None,
        villain_detail=None,
        hand_events=None,
        observed_hand=None,
        hand_complete=False,
        hand_id="test:1",
        previous_action=None,
        delivered_board=None,
        baseline_decision=None,
        current_action=None,
        repeat_frame=False,
        unread_stack_on_repeat=False,
        analysis_result=None,
        badge=None,
        timings_enabled=False,
        raise_handler=None,
        expected_captures=None,
        expected_acted=True,
        pause_rng=None,
    ):
        hole = hole or ["Ah", "Qh"]
        hand = current_hand() if observed_hand is None else observed_hand
        hand.hole = hole
        hand.hand_id = hand_id
        hand.partial = not hand_complete
        hand.previous["pot"] = pot
        if opponents is not None:
            hand.previous["seats"] = {
                n: {"cards": True, "stack": effective_stack, "bet": 0}
                for n in ["ME", *opponents]
            }
            hand.events[0]["players"] = hand.previous["seats"]
        hand.previous["dealer"] = button
        if badge is not None:
            hand.previous["seats"]["TR"]["badge"] = badge
        if board_cards is not None:
            hand.previous["board"] = list(board_cards)
        if observed_hand is None:
            hand.profile_ids = {}
        if hand_events is not None:
            hand.events = deepcopy(hand_events)
        if repeat_cancel:
            snapshot = deepcopy(hand.previous)
            snapshot.update(time="pre", board=[], actor="ME", bb=10)
            for record in snapshot["seats"].values():
                record["bet"] = 1500
            hand = HandHistory("test:1", hole)
            hand.observe(snapshot)
            snapshot.update(time="before", board=["Kd", "7h", "2c"], actor="TR")
            for record in snapshot["seats"].values():
                record["bet"] = 0
            hand.observe(snapshot)
        if identity_gap:
            hand.events.insert(
                1, {"type": "gap", "reason": "player_changed", "seat": "TR"}
            )
        if not checked:
            hand.events.pop()
        if repeat_cancel:
            pass
        elif conflict:
            hand.pot_ledger.context = lambda call: {
                "reasons": ["pot_mismatch"],
                "required": False,
                "obligations": [],
            }
        else:
            hand.pot_ledger.context = lambda call: {
                "reasons": [],
                "required": False,
                "obligations": [],
            }
        rows = []
        journal = SimpleNamespace(
            hand=hand,
            key=1,
            disabled=disabled,
            event=lambda kind, now, **fields: rows.append(dict(type=kind, **fields)),
        )
        session = SessionState(
            history=journal,
            hand=HandState(
                hole=tuple(hole),
                history_id=1,
                observed=True,
                aggressor=aggressor,
                dealer=button,
                dealer_confirmed=True,
                depth_low=depth_low,
            ),
            pause_rng=pause_rng,
        )
        if unread_chip:
            hand.previous["dealer"] = None
        if missing_dealer:
            session.hand.dealer = None
            session.hand.dealer_confirmed = False
            hand.previous["dealer"] = None
            if blind_proof:
                posted = deepcopy(hand.previous)
                posted.update(type="snapshot", board=[], bb=10)
                posted["seats"]["ME"]["bet"] = 5
                posted["seats"]["TR"]["bet"] = 10
                hand.events.insert(1, posted)
            else:
                session.hand.position = ("BTN", 2, 2)
        board = hand.previous["board"]
        if attempted:
            session.hand.raised_board = tuple(board)
        if previous_action is not None:
            session.hand.street_actions[3] = previous_action
        if delivered_board is not None:
            session.hand.bet_delivered_board = tuple(delivered_board)
            session.hand.street_actions[len(delivered_board)] = "raise"
        if current_action is not None:
            session.hand.street_actions[len(board)] = current_action
        info = {
            "items": [],
            "bb": bb,
            "pot": pot,
            "call": 100 if facing_bet else 0,
            "buttons": [
                ("Fold", 140, 2150),
                ("Call 100" if facing_bet else "Check", 500, 2140),
                ("Raise", 835, 2150),
            ],
        }
        if displayed_amounts is not None:
            info.update(displayed_amounts)
        screen = SimpleNamespace()
        observed_frames = 0

        def observe(*args, **kwargs):
            nonlocal observed_frames
            observed_frames += 1
            if repeat_frame and observed_frames > 1:
                return
            if repeat_cancel:
                snapshot.update(time=screen._history_time, actor="ME")
                snapshot["seats"]["TR"]["badge"] = "check_call"
                hand.observe(snapshot)
            elif not stale:
                hand.previous["time"] = screen._history_time

        with ExitStack() as stack:

            def patch(obj, name, **kwargs):
                return stack.enter_context(mock.patch.object(obj, name, **kwargs))

            grab = patch(loop.android, "grab", return_value=screen)
            read_cards = patch(loop.cards, "read_cards", return_value=(hole, board, []))
            patch(loop.observations, "read_frame_table", return_value=info)
            patch(loop.observations, "observe_history", side_effect=observe)
            patch(loop.observations, "observe_shown")
            patch(loop.actions, "handle_open_panel", return_value=False)
            patch(loop.table, "screen_kind", return_value="table")
            patch(loop.tracking, "track_hand")
            patch(loop, "pre_step")
            if missing_dealer:
                position = patch(loop.table, "position", return_value=("BTN", 2, 2))
            else:
                patch(loop.tracking, "hand_position", return_value=("BTN", 2, 2))
            current_seats = (
                hand.previous["seats"] if seat_records is None else seat_records
            )
            table_context = patch(
                loop.tracking,
                "table_context",
                return_value=(
                    [(n, 0, 0) for n in current_seats],
                    current_seats,
                    ["TR"] if opponents is None else opponents,
                    effective_stack,
                ),
            )
            patch(loop.tracking, "villain_kind", return_value=villain)
            if villain_detail is not None:
                patch(loop.tracking, "villain_diagnostics", return_value=villain_detail)
            patch(loop.tracking, "villain_pusher", return_value=False)
            analysis = patch(
                loop.hand_analysis, "context", return_value=analysis_result
            )
            patch(loop.range_diagnostics, "prepare", return_value=None)
            patch(loop.range_diagnostics, "record")
            patch(loop.logger, "log")
            patch(loop.logger, "safe_log")
            if baseline_decision is not None:
                patch(loop.strategy, "decide", return_value=baseline_decision)
            elif facing_bet:
                patch(loop.strategy, "decide", return_value=("call", "legacy", 0))
            raise_bet = patch(
                loop.actions,
                "do_raise",
                return_value="cancelled",
                side_effect=raise_handler,
            )
            tap = patch(loop.actions, "tap", return_value=SimpleNamespace(returncode=0))
            self.assertEqual(
                loop.turn_step(
                    session,
                    SimpleNamespace(
                        dry_run=dry_run,
                        bb=bb,
                        varied_lines=varied_lines,
                        timings=timings_enabled,
                    ),
                    [],
                ),
                expected_acted,
            )
            if repeat_cancel or repeat_frame:
                accepted_at = hand.previous["time"]
                session.action_ready_at = 0
                if unread_stack_on_repeat:
                    positions, _, live, _ = table_context.return_value
                    unread_seats = {
                        n: dict(record, stack=None, shown_stack=None)
                        if n in live
                        else record
                        for n, record in current_seats.items()
                    }
                    table_context.return_value = (positions, unread_seats, live, None)
                patch(loop.events, "timestamp", return_value="later")
                self.assertTrue(
                    loop.turn_step(
                        session,
                        SimpleNamespace(
                            dry_run=False if repeat_cancel else dry_run,
                            bb=bb,
                            varied_lines=varied_lines,
                        ),
                        [],
                    )
                )
                self.assertEqual(hand.previous["time"], accepted_at)
            if missing_dealer and blind_proof:
                self.assertEqual(position.call_args.kwargs["dealer"], "ME")
            self.assertEqual(
                grab.call_count,
                expected_captures
                if expected_captures is not None
                else (2 if repeat_cancel or repeat_frame else 1),
            )
            self.assertEqual(read_cards.call_count, grab.call_count)
            self.assertEqual(
                analysis.call_count, 2 if repeat_cancel or repeat_frame else 1
            )
            self.assertEqual(
                analysis.call_args.kwargs.get("observed_at"), screen._history_time
            )
        return rows, raise_bet, tap, session

    def test_value_and_bluff_reach_executor_with_their_target_and_one_cap(self):
        # The bluff bets 2/3 on this dry flop since 2026-11-18 (one size per board; was 3/4).
        for hole, line, target in (
            (["Ah", "Qh"], "cbet_bluff", 2000),
            (["Ad", "Kh"], "cbet_value", 950),
        ):
            rows, bet, tap, session = self.run_turn(hole)
            bet.assert_called_once_with(
                session,
                target,
                allin=False,
                expected_cards=(tuple(hole), ("Kd", "7h", "2c")),
                templates=[],
                lower_bound_push=False,
                max_amount=3333 if line == "cbet_bluff" else 1000,
                minimum_amount=10 if line == "cbet_bluff" else 855,
            )
            tap.assert_not_called()
            policy = next(r for r in rows if r["type"] == "bet_policy")
            self.assertEqual(policy["line"], line)
            self.assertEqual(session.hand.raised_board, ("Kd", "7h", "2c"))

    def test_bluff_stack_limit_reaches_the_executor(self):
        # AK on 9-9-3: a paired flop is outside the policy window, so the strategy's own bluff runs.
        # Its requested size alone would let a preset round past half the stack.
        board = ["9h", "9c", "3s"]
        with mock.patch.object(strategy, "bluff_limit", return_value=500) as limit:
            rows, bet, _, session = self.run_turn(["Ah", "Kd"], board_cards=board)
        limit.assert_called()
        self.assertEqual(bet.call_args.kwargs["max_amount"], 500)
        self.assertLessEqual(bet.call_args.args[1], 500)

    def test_unknown_depth_bluff_over_the_cap_checks_without_opening_the_panel(self):
        rows, bet, tap, _ = self.run_turn(
            ["Ah", "Kd"],
            board_cards=["9h", "9c", "3s"],
            effective_stack=None,
            pot=30000,
        )
        bet.assert_not_called()
        self.assertEqual(tap.call_args.kwargs["action"], "check")
        self.assertEqual(
            next(r for r in rows if r["type"] == "decision")["action"], "check"
        )

    def test_unknown_depth_bluff_takes_the_one_pair_share_to_the_executor(self):
        # Agreed 2026-11-14: eff and eff_low unknown, bb 10 and our 10000 read: the cap is
        # min(40 BB, 10000) // 3 = 133. A 150 pot fits 3/4 (112), so the bluff bets within it.
        _, bet, _, _ = self.run_turn(
            ["Ah", "Kd"],
            board_cards=["9h", "9c", "3s"],
            effective_stack=None,
            pot=150,
        )
        self.assertEqual(bet.call_args.kwargs["max_amount"], 133)
        self.assertLessEqual(bet.call_args.args[1], 133)

    def test_unknown_depth_and_unread_own_stack_check_without_the_panel(self):
        # Review: with our stack unread too, the old "bluff stack limit unknown" check stays.
        with mock.patch.object(loop.tracking, "hero_stack_low", return_value=None):
            rows, bet, tap, _ = self.run_turn(
                ["Ah", "Kd"],
                board_cards=["9h", "9c", "3s"],
                effective_stack=None,
                pot=150,
            )
        bet.assert_not_called()
        decision = next(r for r in rows if r["type"] == "decision")
        self.assertEqual(decision["action"], "check")
        self.assertIn("bluff stack limit unknown", decision["why"])

    def test_remembered_bluff_stack_still_caps_the_executor(self):
        _, bet, tap, _ = self.run_turn(
            ["Ah", "Kd"],
            board_cards=["9h", "9c", "3s"],
            effective_stack=None,
            depth_low=20000,
            pot=30000,
        )
        bet.assert_called_once()
        self.assertEqual(bet.call_args.args[1], 10000)
        self.assertEqual(bet.call_args.kwargs["max_amount"], 10000)
        tap.assert_not_called()

    def test_decision_journals_depth_and_profile_refusal_without_more_reads(self):
        rows, _, _, _ = self.run_turn(depth_low=8000)
        decision = next(r for r in rows if r["type"] == "decision")
        self.assertEqual(decision.get("eff"), 10000)
        self.assertEqual(decision.get("eff_low"), 8000)
        self.assertIsNone(decision["villain"])
        self.assertEqual(decision["villain_info"]["reason"], "label_unread")
        self.assertFalse(decision["money_known"])
        self.assertEqual(decision["money_reasons"], [])

    def test_conflict_and_repeated_attempt_never_open_panel(self):
        # A missing check alone restores the bounded bluff since 2026-11-15 (tests below); a money
        # conflict too big for the unknown-depth cap and a repeated attempt still check.
        for kwargs in ({"conflict": True}, {"attempted": True}):
            rows, bet, tap, _ = self.run_turn(**kwargs)
            bet.assert_not_called()
            self.assertEqual(tap.call_args.kwargs["action"], "check")
            self.assertEqual(
                next(r for r in rows if r["type"] == "decision")["action"], "check"
            )

    def test_dry_run_logs_proposal_without_any_input(self):
        rows, bet, tap, _ = self.run_turn(dry_run=True)
        bet.assert_not_called()
        tap.assert_not_called()
        self.assertEqual(
            next(r for r in rows if r["type"] == "bet_policy")["action"], "raise"
        )

    def test_facing_bet_preserves_existing_call_rule(self):
        rows, bet, tap, _ = self.run_turn(facing_bet=True)
        bet.assert_not_called()
        self.assertEqual(tap.call_args.kwargs["action"], "call")
        self.assertFalse(any(r["type"] == "bet_policy" for r in rows))

    def test_lost_evidence_never_falls_back_to_legacy_aggression(self):
        for kwargs in (
            {"stale": True},
            {"identity_gap": True},
            {"disabled": True},
            {"stale": True, "attempted": True},
        ):
            with self.subTest(kwargs=kwargs):
                _, bet, tap, _ = self.run_turn(["Ah", "Qh"], **kwargs)
                bet.assert_not_called()
                self.assertEqual(tap.call_args.kwargs["action"], "check")
        _, bet, tap, _ = self.run_turn(["Ad", "Kh"], stale=True, attempted=True)
        bet.assert_not_called()
        self.assertEqual(tap.call_args.kwargs["action"], "check")

    def assert_bounded_value(self, rows, bet, tap):
        # The fallback still proposes half; the deep one-pair cap is applied last.
        self.assertEqual(bet.call_args.args[1], 950)
        self.assertEqual(bet.call_args.kwargs["max_amount"], 1000)
        self.assertFalse(bet.call_args.kwargs["allin"])
        tap.assert_not_called()
        policy = next(r for r in rows if r["type"] == "value_fallback")
        self.assertEqual(policy["reasons"], ["money_unproven_value"])
        self.assertEqual((policy["amount"], policy["max_amount"]), (1500, 3333))

    def test_lost_evidence_keeps_a_bounded_top_pair_value_bet(self):
        for kwargs in ({"stale": True}, {"identity_gap": True}, {"disabled": True}):
            with self.subTest(kwargs=kwargs):
                rows, bet, tap, _ = self.run_turn(["Ad", "Kh"], **kwargs)
                self.assert_bounded_value(rows, bet, tap)

    def test_explicit_all_in_or_sent_check_keeps_the_refusal(self):
        for kwargs in ({"badge": "allin"}, {"current_action": "check"}):
            with self.subTest(kwargs=kwargs):
                rows, bet, tap, _ = self.run_turn(["Ad", "Kh"], stale=True, **kwargs)
                bet.assert_not_called()
                policy = next(r for r in rows if r["type"] == "value_fallback")
                self.assertEqual(policy["action"], "check")
                reason = (
                    "already_checked"
                    if "current_action" in kwargs
                    else ("opponent_all_in")
                )
                self.assertIn(reason, policy["reasons"])

    def test_value_fallback_is_not_marked_as_a_cbet(self):
        rows, bet, _, _ = self.run_turn(["Ad", "Kh"], stale=True)
        bet.assert_called_once()
        decision = next(r for r in rows if r["type"] == "decision")
        self.assertNotIn("c-bet", decision["why"])
        policy = next(r for r in rows if r["type"] == "value_fallback")
        self.assertEqual(policy["rule_amount"], 2250)

    def test_unknown_stack_value_bet_has_no_all_in_cap(self):
        rows, bet, tap, _ = self.run_turn(
            ["Ad", "Kh"],
            stale=True,
            effective_stack=None,
            seat_records={
                "ME": {"stack": 10000, "bet": 0, "cards": True},
                "TR": {"stack": None, "bet": 0, "cards": True},
            },
        )
        self.assertEqual(bet.call_args.args[1], 1500)
        self.assertNotIn("max_amount", bet.call_args.kwargs)
        self.assertFalse(bet.call_args.kwargs["allin"])
        tap.assert_not_called()

    def test_real_duplicate_frame_after_cancel_does_not_retry(self):
        _, bet, tap, _ = self.run_turn(repeat_cancel=True)
        self.assertEqual(bet.call_count, 1)
        self.assertEqual(bet.call_args.kwargs["max_amount"], 3333)
        self.assertEqual(tap.call_args.kwargs["action"], "check")

    def test_blinds_prove_button_when_chip_is_unread(self):
        _, bet, tap, _ = self.run_turn(
            ["Ad", "Kh"], missing_dealer=True, blind_proof=True
        )
        self.assertEqual(bet.call_args.args[1], 950)
        self.assertEqual(bet.call_args.kwargs["max_amount"], 1000)
        tap.assert_not_called()

    def test_blind_proof_on_stale_frame_keeps_only_bounded_value(self):
        _, bet, tap, _ = self.run_turn(
            ["Ah", "Qh"], missing_dealer=True, blind_proof=True, stale=True
        )
        bet.assert_not_called()
        self.assertEqual(tap.call_args.kwargs["action"], "check")
        rows, bet, tap, _ = self.run_turn(
            ["Ad", "Kh"], missing_dealer=True, blind_proof=True, stale=True
        )
        self.assert_bounded_value(rows, bet, tap)

    def test_fixed_position_without_dealer_proof_cannot_restore_legacy_bet(self):
        _, bet, tap, _ = self.run_turn(["Ah", "Qh"], missing_dealer=True)
        bet.assert_not_called()
        self.assertEqual(tap.call_args.kwargs["action"], "check")
        rows, bet, tap, _ = self.run_turn(["Ad", "Kh"], missing_dealer=True)
        self.assert_bounded_value(rows, bet, tap)

    def test_confirmed_hand_button_survives_unread_current_chip(self):
        _, bet, _, _ = self.run_turn(["Ad", "Kh"], unread_chip=True)
        self.assertEqual(bet.call_args.args[1], 950)
        self.assertEqual(bet.call_args.kwargs["max_amount"], 1000)

    def test_proven_out_of_position_preserves_value_with_the_pair_cap(self):
        _, bet, _, _ = self.run_turn(["Ad", "Kh"], button="TR")
        self.assertEqual(bet.call_args.args[1], 950)
        self.assertEqual(bet.call_args.kwargs["max_amount"], 1000)

    def response_stats(self, rows, response):
        decision = next(r for r in rows if r["type"] == "decision")
        db = {}
        players.observe_hand(
            db,
            [
                dict(decision, seq=1, street="flop"),
                {
                    "type": "action",
                    "seq": 2,
                    "street": "flop",
                    "seat": "TR",
                    "action": response,
                    "certainty": "observed",
                },
            ],
            {"TR": "Bob"},
        )
        return db["bob"]

    def test_new_cbet_responses_keep_existing_statistics(self):
        for hole, board in (
            (["Ah", "Qh"], ["Kd", "7h", "2c"]),
            (["Ad", "Kh"], ["Kd", "7h", "2c"]),
            (["Ah", "Qh"], ["Kd", "7h", "2h"]),
        ):
            rows, bet, _, _ = self.run_turn(hole, board_cards=board)
            bet.assert_called_once()
            for response in ("fold", "call", "raise"):
                with self.subTest(hole=hole, board=board, response=response):
                    stats = self.response_stats(rows, response)
                    self.assertEqual(
                        (stats["cbet_faced"], stats["cbet_folded"]),
                        (1, int(response == "fold")),
                    )

    def bluff_policy(self, rows):
        return next(r for r in rows if r["type"] == "bluff_fallback")

    def test_unproven_check_keeps_a_bounded_bluff_cbet(self):
        # Agreed 2026-11-15: the window refused only for proofs, so the strategy's bluff returns
        # under bluff_limit (half the 10000 stack), as a regular raise without our All-in. Its size
        # is 2/3 on this dry board since 2026-11-18 (one size per board; was 3/4).
        rows, bet, tap, _ = self.run_turn(checked=False)
        self.assertEqual(bet.call_args.args[1], 2000)
        self.assertEqual(bet.call_args.kwargs["max_amount"], 5000)
        self.assertFalse(bet.call_args.kwargs["allin"])
        tap.assert_not_called()
        self.assertEqual(self.bluff_policy(rows)["reasons"], ["money_unproven_bluff"])
        decision = next(r for r in rows if r["type"] == "decision")
        self.assertTrue(decision["why"].startswith("bluff-fallback-v1"))
        for response in ("fold", "call"):
            with self.subTest(response=response):
                stats = self.response_stats(rows, response)
                self.assertEqual(
                    (stats["cbet_faced"], stats["cbet_folded"]),
                    (1, int(response == "fold")),
                )

    def test_bluff_fallback_refusals_keep_the_check(self):
        cases = {
            # Lost history: a table-only refusal never grants a bet.
            "table_only_refusal": dict(stale=True),
            "opponent_all_in": dict(checked=False, badge="allin"),
            "already_checked": dict(checked=False, current_action="check"),
            "conflict_over_cap": dict(conflict=True),
        }
        for reason, kwargs in cases.items():
            with self.subTest(reason=reason):
                rows, bet, tap, _ = self.run_turn(**kwargs)
                bet.assert_not_called()
                self.assertEqual(tap.call_args.kwargs["action"], "check")
                policy = next((r for r in rows if r["type"] == "bluff_fallback"), None)
                if policy is not None:
                    self.assertEqual(policy["action"], "check")
                    if reason != "opponent_all_in":
                        self.assertIn(reason, policy["reasons"])

    def test_value_hands_do_not_journal_a_bluff_fallback(self):
        rows, _, _, _ = self.run_turn(["Ad", "Kh"], stale=True)
        self.assertFalse(any(r["type"] == "bluff_fallback" for r in rows))

    def test_non_aggressor_semibluff_is_not_counted_as_cbet(self):
        rows, bet, _, _ = self.run_turn(
            ["As", "Ks"], aggressor=False, board_cards=["2s", "7s", "Jd"]
        )
        bet.assert_called_once()
        stats = self.response_stats(rows, "fold")
        self.assertEqual((stats["cbet_faced"], stats["cbet_folded"]), (0, 0))

    def test_refused_new_cbet_is_not_counted(self):
        rows, bet, _, _ = self.run_turn(attempted=True)
        bet.assert_not_called()
        stats = self.response_stats(rows, "fold")
        self.assertEqual((stats["cbet_faced"], stats["cbet_folded"]), (0, 0))
