"""Regression cases from the 23–25 November postflop strategy audit."""

import unittest
from copy import deepcopy
from unittest import mock

from pokerbot.engine import actions
from pokerbot.poker import history, pots, strategy
from tests import test_bounded_raise as panel
from tests import test_cbet_runtime as scenes
from tests.test_history import frame, seat


def snapshot(board, pot, hero, opponent, actor="BR"):
    def seat(bet, step, label):
        return dict(
            bet=bet, bet_step=step, bet_exact=step == 1, cards=True, label=label
        )

    return dict(
        type="snapshot",
        street={3: "flop", 4: "turn", 5: "river"}[len(board)],
        board=board,
        pot=pot,
        pot_step=100,
        actor=actor,
        seats={"ME": seat(*hero, None), "BR": seat(*opponent, "villain")},
    )


def action(street, seat, kind, to, certainty="inferred"):
    return dict(
        type="action", street=street, seat=seat, action=kind, to=to, certainty=certainty
    )


def frame_events(events):
    frame = 1
    result = []
    for event in events:
        result.append(dict(event, frame=frame))
        if event["type"] == "snapshot":
            frame += 1
    return result


FLUSH_FLOP = ["2s", "Js", "3s"]
FLUSH_TURN = [*FLUSH_FLOP, "5h"]
FLUSH_PREFIX = [
    snapshot(FLUSH_FLOP, 10500, (0, 1), (1000, 10), "ME"),
    action("flop", "ME", "raise", 9550),
    snapshot(FLUSH_FLOP, 20000, (9550, 10), (1000, 10)),
    action("flop", "BR", "contribution", 9550, "unknown"),
    snapshot(FLUSH_FLOP, 28600, (0, 1), (9550, 10), None),
    snapshot(FLUSH_TURN, 28600, (0, 1), (0, 1)),
    action("turn", "BR", "bet", 14300),
    snapshot(FLUSH_TURN, 42900, (0, 1), (14300, 100), "ME"),
]

AA_FLOP = ["Td", "2s", "Qc"]
AA_TURN = [*AA_FLOP, "Qs"]
AA_RIVER = [*AA_TURN, "5c"]
AA_PREFIX = [
    action("flop", "ME", "contribution", 5290, "unknown"),
    snapshot(AA_FLOP, 12600, (5290, 10), (0, 1)),
    snapshot(AA_TURN, 17800, (0, 1), (0, 1), None),
    action("turn", "ME", "bet", 8200),
    snapshot(AA_TURN, 26100, (8200, 10), (0, 1)),
    snapshot(AA_RIVER, 34300, (0, 1), (0, 1)),
    action("river", "BR", "bet", 17100),
    snapshot(AA_RIVER, 51400, (0, 1), (17100, 100), "ME"),
]


class TestPostflopAuditStrategy(unittest.TestCase):
    def test_lower_two_pair_calls_its_real_multiway_flop(self):
        # 25.11 00:42:26, four opponents, 5 BB to call, equity 49.2%.
        hole, board = ["4d", "2d"], ["2s", "4c", "Ah"]
        equity = dict(known=True, hole=hole, board=board, equity=0.492)
        ctx = dict(eff_low=43950, equity=equity)
        result = strategy.decide(hole, board, 2500, 4995, 500, "BB", 5, False, 4, ctx)
        self.assertEqual(result[0], "call")
        self.assertIn("bottom two pair", result[1])
        for opponent_count, value in ((2, 0.492), (4, 0.55)):
            with self.subTest(opponents=opponent_count, equity=value):
                context = dict(ctx, equity=dict(equity, equity=value))
                self.assertEqual(
                    strategy.decide(
                        hole,
                        board,
                        2500,
                        4995,
                        500,
                        "BB",
                        5,
                        False,
                        opponent_count,
                        context,
                    )[0],
                    "raise",
                )
        for changes in (dict(pots={"required": True}), dict(all_in_signal=True)):
            with self.subTest(changes=changes):
                self.assertEqual(
                    strategy.decide(
                        hole,
                        board,
                        2500,
                        4995,
                        500,
                        "BB",
                        5,
                        False,
                        4,
                        dict(ctx, **changes),
                    )[0],
                    "raise",
                )

    def flush(self, events=FLUSH_PREFIX, hole=("Ks", "Ts"), **changes):
        ctx = dict(
            history_events=frame_events(events), villain="station", live_behind=0
        )
        ctx.update(changes)
        return strategy.decide(
            list(hole), FLUSH_TURN, 14300, 42850, 500, "CO", 5, True, 1, ctx
        )

    def test_king_high_flush_calls_the_turn_lead_after_real_flop_raise(self):
        action, why, size = self.flush()
        self.assertEqual((action, size), ("call", 0))
        self.assertIn("flop raise", why)

    def test_unread_first_turn_pot_can_be_confirmed_before_betting(self):
        clean = FLUSH_PREFIX[-3]
        unread = dict(clean, pot=None, pot_step=0)
        started = snapshot(FLUSH_TURN, None, (0, 1), (1000, 10), "ME")
        for prefix, expected in (
            ([unread, clean], "call"),
            ([started, clean], "raise"),
        ):
            with self.subTest(expected=expected):
                self.assertEqual(
                    self.flush(
                        events=[*FLUSH_PREFIX[:-3], *prefix, *FLUSH_PREFIX[-2:]]
                    )[0],
                    expected,
                )

    def test_observed_flop_call_proves_the_line_without_an_offer_to_act(self):
        events = [
            *FLUSH_PREFIX[:2],
            snapshot(FLUSH_FLOP, 20000, (9550, 10), (1000, 10), None),
            action("flop", "BR", "call", 9550, "observed"),
            snapshot(FLUSH_FLOP, 28600, (9550, 10), (9550, 10), None),
            *FLUSH_PREFIX[-3:],
        ]
        self.assertEqual(self.flush(events=events)[0], "call")

    def test_rounded_flop_call_matches_the_exact_raise(self):
        for raise_to, expected in ((9528, "call"), (9524, "raise")):
            with self.subTest(raise_to=raise_to):
                events = [
                    FLUSH_PREFIX[0],
                    action("flop", "ME", "raise", raise_to),
                    snapshot(FLUSH_FLOP, 20000, (raise_to, 1), (1000, 10), None),
                    dict(action("flop", "BR", "call", 9530), rounded=True),
                    snapshot(FLUSH_FLOP, 28600, (raise_to, 1), (9530, 10), None),
                    *FLUSH_PREFIX[-3:],
                ]
                self.assertEqual(self.flush(events=events)[0], expected)

    def test_flush_raises_without_matching_line_or_with_the_nuts(self):
        self.assertEqual(
            self.flush(events=FLUSH_PREFIX[:2] + FLUSH_PREFIX[-3:])[0], "raise"
        )
        self.assertEqual(self.flush(hole=("As", "Ts"))[0], "raise")
        self.assertEqual(self.flush(four_bet_current=False)[0], "raise")

    def aa(self, events=AA_PREFIX, **changes):
        ctx = dict(
            history_events=frame_events(events), villain="station", live_behind=0
        )
        ctx.update(changes)
        return strategy.decide(
            ["As", "Ac"], AA_RIVER, 17100, 51350, 500, "BTN", 5, True, 1, ctx
        )

    def test_aces_fold_to_real_river_lead_after_two_paid_bets(self):
        action, why, _ = self.aa()
        self.assertEqual(action, "fold")
        self.assertIn("river one-pair pressure", why)

    def test_short_river_call_keeps_the_eligible_pot_equity_decision(self):
        money = pots.call_context(
            {"ME": 17100, "BR": 34200},
            {"ME": 0, "BR": 17100},
            {"ME": 3000, "BR": 54700},
            (),
            "ME",
            17100,
        )
        self.assertTrue(money["known"])
        self.assertFalse(money["required"])
        self.assertEqual(money["call_cost"], 3000)
        self.assertEqual(money["eligible_pot_after_call"], 40200)
        equity = dict(
            required=True, known=True, call_cost=3000, call_ev=600, stderr_return=50
        )
        decision, reason, _ = self.aa(pots=money, equity=equity)
        self.assertEqual(decision, "call")
        self.assertIn("equity EV", reason)

    def test_ledger_rejected_river_pot_does_not_prove_the_price(self):
        hole = ["As", "Ac"]
        hand = history.HandHistory("test:mismatch", hole)
        s = frame(
            {
                "ME": seat(60000, 11750),
                "BR": dict(seat(60000, 11750), label="villain"),
            },
            pot=23500,
            bb=500,
        )
        hand.observe(s)
        for board in (AA_FLOP, AA_TURN):
            s.update(board=board, actor="BR")
            for record in s["seats"].values():
                record["bet"] = 0
            hand.observe(s)
        s.update(pot=31700, actor="ME")
        s["seats"]["BR"].update(stack=51800, bet=8200)
        hand.observe(s)
        s.update(pot=39900, actor=None)
        s["seats"]["ME"].update(stack=51800, bet=8200)
        hand.observe(s)
        s.update(board=AA_RIVER, actor="BR")
        for record in s["seats"].values():
            record["bet"] = 0
        hand.observe(s)
        self.assertTrue(hand.pot_ledger.context(0)["known"])

        s.update(pot=51300, actor="ME")
        s["seats"]["BR"].update(stack=34700, bet=17100)
        hand.observe(s)
        self.assertEqual(hand.pot_ledger.errors, {"pot_mismatch"})
        self.assertFalse(hand.pot_ledger.amount_recovery["conflicts"])
        for displayed_pot in (51300, 57000):
            with self.subTest(pot=displayed_pot):
                s["pot"] = displayed_pot
                hand.observe(s)
                decision, _, _ = strategy.decide(
                    hole,
                    AA_RIVER,
                    17100,
                    displayed_pot,
                    500,
                    "BTN",
                    5,
                    True,
                    1,
                    dict(history_events=hand.events, villain="station", live_behind=0),
                )
                self.assertEqual(decision, "call")

    def test_aces_fold_after_undelivered_river_bet_was_redirected_to_check(self):
        events = [
            *AA_PREFIX[:-2],
            dict(type="decision", street="river", action="raise"),
            action("river", "ME", "check", 0, "observed"),
            snapshot(AA_RIVER, 34300, (0, 1), (0, 1)),
            *AA_PREFIX[-2:],
        ]
        result = self.aa(events=events, raised_this_street=True)
        self.assertEqual(result[0], "fold")
        self.assertIn("river one-pair pressure", result[1])
        _, delivered_reason, _ = self.aa(
            events=events, raised_this_street=True, bet_delivered_this_street=True
        )
        self.assertNotIn("river one-pair pressure", delivered_reason)

    def test_conflicting_frame_does_not_prove_a_paid_bet_or_river_lead(self):
        for index in (1, 2, 4, 5, 7):
            with self.subTest(frame=index):
                events = deepcopy(AA_PREFIX)
                events[index]["amount_recovery"] = {
                    "conflicts": ["pot:contribution_sum_mismatch"]
                }
                self.assertEqual(self.aa(events=events)[0], "call")

    def test_conflicting_frame_does_not_prove_a_recorded_call(self):
        events = [
            FLUSH_PREFIX[0],
            FLUSH_PREFIX[1],
            dict(FLUSH_PREFIX[2], actor=None),
            action("flop", "BR", "call", 9550),
            dict(
                snapshot(FLUSH_FLOP, 28600, (9550, 10), (9550, 10), None),
                amount_recovery={"conflicts": ["pot:contribution_sum_mismatch"]},
            ),
            *FLUSH_PREFIX[-3:],
        ]
        self.assertEqual(self.flush(events=events)[0], "raise")

    def test_aces_keep_the_old_call_with_unproven_action_or_maniac(self):
        self.assertEqual(self.aa(events=AA_PREFIX[2:])[0], "call")
        self.assertEqual(self.aa(villain="maniac")[0], "call")
        changed = deepcopy(AA_PREFIX)
        changed[-1]["seats"]["BR"]["label"] = "new_player"
        self.assertEqual(self.aa(events=changed)[0], "call")

    def test_settled_pot_does_not_prove_the_later_bettors_identity(self):
        gap = dict(type="gap", reason="player_changed", seat="BR")
        aa = [*AA_PREFIX[:-2], gap, *AA_PREFIX[-2:]]
        flush = [*FLUSH_PREFIX[:-2], gap, *FLUSH_PREFIX[-2:]]
        self.assertEqual(self.aa(events=aa)[0], "call")
        self.assertEqual(self.flush(events=flush)[0], "raise")

    def test_turn_bet_from_the_previous_occupant_cannot_prove_the_line(self):
        before = snapshot(AA_TURN, 26100, (0, 1), (8200, 10), "ME")
        before["seats"]["BR"]["label"] = "old player"
        events = [
            action("turn", "BR", "bet", 8200),
            before,
            dict(type="gap", street="turn", reason="player_changed", seat="BR"),
            snapshot(AA_TURN, 26100, (0, 1), (8200, 10), "ME"),
            snapshot(AA_TURN, 34300, (8200, 10), (8200, 10), None),
            *AA_PREFIX[-3:],
        ]
        for prefix in (events, [event for event in events if event["type"] != "gap"]):
            self.assertEqual(self.aa(events=prefix)[0], "call")

    def test_earlier_duplicate_label_remains_unconfirmed(self):
        early = snapshot(AA_FLOP, 7300, (0, 1), (0, 1), "ME")
        early["seats"]["TL"] = dict(early["seats"]["BR"], cards=False)
        self.assertEqual(self.aa(events=[early, *AA_PREFIX], villain=None)[0], "call")

    def test_observed_flop_call_survives_first_turn_frame_with_a_bet(self):
        events = [
            action("flop", "ME", "bet", 5290),
            AA_PREFIX[1],
            action("flop", "BR", "call", 5290, "observed"),
            snapshot(AA_FLOP, 17800, (5290, 10), (5290, 10), None),
            *AA_PREFIX[3:],
        ]
        self.assertEqual(self.aa(events=events)[0], "fold")

    def test_rounding_below_the_river_price_floor_keeps_the_old_call(self):
        events = [
            *AA_PREFIX[:-2],
            action("river", "BR", "bet", 15900),
            snapshot(AA_RIVER, 50200, (0, 1), (15900, 100), "ME"),
        ]
        ctx = dict(
            history_events=frame_events(events), villain="station", live_behind=0
        )
        result = strategy.decide(
            ["As", "Ac"], AA_RIVER, 15900, 50150, 500, "BTN", 5, True, 1, ctx
        )
        self.assertEqual(result[0], "call")

    def test_confirmed_turn_and_river_barrels_fold_aces(self):
        events = [
            action("turn", "BR", "bet", 8200),
            snapshot(AA_TURN, 26100, (0, 1), (8200, 10), "ME"),
            snapshot(AA_TURN, 34300, (8200, 10), (8200, 10), None),
            *AA_PREFIX[-3:],
        ]
        self.assertEqual(self.aa(events=events)[0], "fold")

    def test_turn_call_counts_when_third_player_folds_after_it(self):
        offered = snapshot(AA_TURN, 26100, (0, 1), (8200, 10), "ME")
        paid = snapshot(AA_TURN, 34300, (8200, 10), (8200, 10), "TL")
        for turn_frame in (offered, paid):
            turn_frame["seats"]["TL"] = dict(
                turn_frame["seats"]["ME"], bet=0, label="third"
            )
        prefix = [action("turn", "BR", "bet", 8200), offered]
        suffix = [paid, action("turn", "TL", "fold", None), *AA_PREFIX[-3:]]
        for hero_call, expected in (
            ([action("turn", "ME", "call", 8200)], "fold"),
            ([], "call"),
        ):
            with self.subTest(recorded_call=bool(hero_call)):
                self.assertEqual(
                    self.aa(events=[*prefix, *hero_call, *suffix])[0], expected
                )


class TestPostflopAuditSizing(unittest.TestCase):
    run_turn = scenes.TestCbetRuntime.run_turn

    def test_bottom_two_pair_prices_a_rounded_call_at_its_upper_bound(self):
        hole, board = ["4d", "2d"], ["2s", "4c", "Ah"]
        equity = dict(
            known=True,
            required=False,
            scope="showdown",
            money_reasons=[],
            hole=hole,
            board=board,
            equity=0.492,
            samples=100,
        )
        for call, call_step, pot, pot_step, expected in (
            (13400, 100, 25000, 100, "raise"),
            (13499, 1, 25019, 1, "raise"),
            (13400, 1, 24950, 1, "call"),
            (13300, 100, 25000, 100, "call"),
        ):
            with self.subTest(call=call, call_step=call_step):
                rows, _, _, _ = self.run_turn(
                    hole,
                    dry_run=True,
                    board_cards=board,
                    bb=500,
                    pot=pot,
                    effective_stack=150000,
                    displayed_amounts=dict(
                        call=call,
                        call_step=call_step,
                        pot_step=pot_step,
                        buttons=[("Fold", 1, 1), ("Call", 2, 2), ("Raise", 3, 3)],
                    ),
                    opponents=["TR", "BR", "TL", "BL"],
                    analysis_result=equity,
                )
                decision = next(row for row in rows if row["type"] == "decision")
                self.assertEqual(decision["action"], expected)

    def queens(self, *, varied_lines=True, **kwargs):
        return self.run_turn(
            ["Qd", "Qc"],
            board_cards=["4s", "6h", "9h"],
            opponents=["TR"],
            bb=500,
            pot=33650,
            effective_stack=116500,
            depth_low=116500,
            varied_lines=varied_lines,
            villain="maniac",
            button="TR",
            **kwargs,
        )

    def test_aces_river_checks_identity_from_rejected_frames(self):
        unread = [*AA_TURN, "?c"]
        contradictory = [*AA_TURN, "6c"]
        for original_label, rejected_board, duplicate, replacement, expected in (
            ("watcher", None, True, None, "call"),
            (None, None, True, None, "call"),
            ("watcher", None, False, None, "fold"),
            ("watcher", unread, True, None, "call"),
            (None, unread, False, None, "fold"),
            (None, unread, False, "new player", "call"),
            (None, unread, False, "incomplete...", "fold"),
            (None, contradictory, False, "new player", "call"),
            (None, AA_TURN, False, "new player", "call"),
        ):
            with self.subTest(
                original_label=original_label,
                rejected_board=rejected_board,
                duplicate=duplicate,
                replacement=replacement,
            ):
                hole = ["As", "Ac"]
                hand = history.HandHistory("test:1", hole)
                s = frame(
                    {
                        "ME": seat(80000, 0),
                        "TR": dict(seat(80000, 0), label="villain"),
                        "TL": dict(seat(80000, 0, cards=False), label=original_label),
                    },
                    board=AA_TURN,
                    pot=17800,
                    actor="TR",
                    dealer="TR",
                    bb=500,
                )
                hand.observe(s)
                s.update(pot=26000, actor="ME")
                s["seats"]["TR"].update(stack=71800, bet=8200)
                hand.observe(s)
                s.update(pot=34200, actor=None)
                s["seats"]["ME"].update(stack=71800, bet=8200)
                hand.observe(s)
                s.update(board=AA_RIVER, actor="TR")
                for record in s["seats"].values():
                    record["bet"] = 0
                hand.observe(s)
                if rejected_board is not None:
                    s.update(board=rejected_board, pot=51300, actor=None)
                    s["seats"]["TR"].update(stack=54700, bet=17100)
                else:
                    s.update(pot=38200, actor=None)
                    s["seats"]["TR"].update(stack=54700, bet=4000)
                if duplicate:
                    s["seats"]["TL"]["label"] = "villain"
                if replacement:
                    s["seats"]["TR"]["label"] = replacement
                rejected = hand.observe(s)
                self.assertFalse(any(e["type"] == "snapshot" for e in rejected))
                still_confirmed = not duplicate and replacement != "new player"
                self.assertEqual("TR" in hand.profile_ids, still_confirmed)
                if rejected_board == unread:
                    self.assertTrue(
                        any(e.get("reason") == "unread_board" for e in rejected)
                    )
                if rejected_board is not None:
                    self.assertEqual(hand.pot_ledger.bets["TR"], 0)
                    self.assertIsNone(hand.pot_ledger.resolved)
                s.update(board=AA_RIVER, pot=51300, actor="ME")
                s["seats"]["TR"].update(bet=17100, label="villain")
                s["seats"]["TL"]["label"] = original_label
                hand.observe(s)
                self.assertEqual("TR" in hand.profile_ids, still_confirmed)
                rows, _, _, _ = self.run_turn(
                    hole,
                    observed_hand=hand,
                    dry_run=True,
                    bb=500,
                    pot=51300,
                    displayed_amounts=dict(
                        call=17100,
                        buttons=[("Fold", 1, 1), ("Call 17.1K", 2, 2), ("Raise", 3, 3)],
                    ),
                    villain="station",
                )
                decision = next(row for row in rows if row["type"] == "decision")
                self.assertEqual(decision["action"], expected)

    def test_heads_up_flop_cap_uses_current_stack_behind(self):
        for opponent, effective_stack, expected_cap in (
            (seat(None, 0), 24500, 24500 // 2),
            (seat(19500, 0), 19500, 19500 // 2),
            (seat(20000, 0), 20000, 10000 // 3),
            (dict(seat(None, 0), shown_stack=20000, stack_step=100), 24500, 24500 // 2),
            (dict(seat(None, 0), shown_stack=20100, stack_step=100), 24500, 10000 // 3),
        ):
            with self.subTest(opponent=opponent, eff=effective_stack):
                _, bet, _, _ = self.run_turn(
                    ["Qd", "Qc"],
                    board_cards=["4s", "6h", "9h"],
                    bb=500,
                    pot=10000,
                    effective_stack=effective_stack,
                    button="TR",
                    villain="maniac",
                    seat_records={"ME": seat(80000, 0), "TR": opponent},
                )
                self.assertEqual(bet.call_args.kwargs["max_amount"], expected_cap)

    def test_heads_up_flop_cap_keeps_the_pair_with_combo_draw_exception(self):
        _, bet, _, _ = self.run_turn(
            ["9h", "8h"],
            board_cards=["9s", "7h", "6h"],
            opponents=["TR"],
            bb=500,
            pot=10000,
            effective_stack=24500,
            button="TR",
            villain="maniac",
        )
        self.assertEqual(bet.call_args.args[1], 7500)
        self.assertEqual(bet.call_args.kwargs["max_amount"], 24500 // 2)

    def test_heads_up_flop_cap_requires_twice_the_rounded_pot_upper_bound(self):
        for pot, step, stack, expected_cap in (
            (10100, 100, 20100, 20100 // 2),
            (10100, 100, 20397, 20397 // 2),
            (10100, 100, 20398, 10050 // 3),
            (10050, 1, 20100, 10050 // 3),
        ):
            with self.subTest(step=step, stack=stack):
                _, bet, _, _ = self.run_turn(
                    ["Qd", "Qc"],
                    board_cards=["4s", "6h", "9h"],
                    opponents=["TR"],
                    bb=500,
                    pot=pot,
                    displayed_amounts=dict(pot_step=step),
                    effective_stack=stack,
                    button="TR",
                    villain="maniac",
                )
                self.assertEqual(bet.call_args.kwargs["max_amount"], expected_cap)

    def test_queens_large_heads_up_flop_caps_the_executor(self):
        _, bet, _, _ = self.queens()
        cap, target = bet.call_args.kwargs["max_amount"], bet.call_args.args[1]
        self.assertEqual(cap, 33650 // 3)
        shove = (116500, 712, 1190)
        minimum = (500, 712, 1900)
        plan = actions.slider_plan(target, {"min": minimum, "slider": minimum}, shove)
        self.assertIsNotNone(plan)
        self.assertGreater(target, 10000)
        self.assertLessEqual(plan.upper, cap)

    def test_queens_cannot_send_one_blind_when_the_slider_is_unread(self):
        _, bet, _, _ = self.queens()
        presets = {
            "min": (500, 712, 1900),
            "half": (16825, 712, 1551),
            "pot": (33650, 712, 1370),
            "max": (116500, 712, 1190),
        }
        case = panel.TestBoundedRaise()
        case.setUp()
        self.addCleanup(case.doCleanups)
        result = case.raise_with(
            presets,
            bet.call_args.args[1],
            bet.call_args.kwargs["max_amount"],
            minimum_amount=bet.call_args.kwargs["minimum_amount"],
        )
        self.assertEqual(result, "panel no safe preset; cancelled")

    def test_after_cancelling_the_capped_bet_the_next_free_action_checks(self):
        _, bet, tap, _ = self.queens(varied_lines=False, attempted=True)
        bet.assert_not_called()
        self.assertEqual(tap.call_args.kwargs["action"], "check")

    def test_cancelled_capped_bet_checks_even_after_losing_the_stack_read(self):
        _, bet, tap, _ = self.queens(
            varied_lines=False,
            repeat_frame=True,
            unread_stack_on_repeat=True,
            raise_handler=lambda *args, **kwargs: "panel no safe preset; cancelled",
        )
        bet.assert_called_once()
        self.assertEqual(bet.call_args.kwargs["max_amount"], 33650 // 3)
        tap.assert_called_once()
        self.assertEqual(tap.call_args.kwargs["action"], "check")

    def test_king_queen_multiway_caps_the_executor_at_half_pot(self):
        with mock.patch.object(
            scenes.loop.tracking, "hero_stack_low", return_value=154000
        ):
            _, bet, _, _ = self.run_turn(
                ["Kc", "Qd"],
                board_cards=["2s", "4s", "Kd"],
                opponents=["TR", "BR"],
                bb=500,
                pot=9950,
                effective_stack=None,
                depth_low=9326,
                varied_lines=True,
            )
        self.assertEqual(bet.call_args.kwargs["max_amount"], 9950 // 2)
        self.assertLessEqual(bet.call_args.args[1], 9950 // 2)
