"""Real river decisions from 17 and 27 November 2026, with offline money evidence."""

import gzip
import io
import json
import tempfile
import unittest
from contextlib import ExitStack, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from pokerbot import settings
from pokerbot.adapters.vision import cards, image, table
from pokerbot.cli import history as history_cli
from pokerbot.cli import river_block_bets
from pokerbot.engine import (
    actions,
    observations,
    tracking,
    turn_execution,
    turn_policies,
)
from pokerbot.engine.state import HandState, SessionState
from pokerbot.poker import river_block_bet, strategy
from pokerbot.poker.history import HandHistory
from tests.raise_fixtures import active_raise_frame

KQ_HAND = "b6cd29ded6d3:331"
AQ_HAND = "7a5fedba6fb7:10"


def recorded_scene(hand_id):
    with gzip.open(
        Path(__file__).parent / "fixtures/river-block-bet.json.gz", "rt"
    ) as file:
        return json.load(file)[hand_id]


def recorded_rows():
    scene = recorded_scene(KQ_HAND)
    spot = scene["decision"]
    snapshot = next(e for e in scene["events"] if e["seq"] == scene["snapshot"])
    snapshot["seats"][spot["villain_info"]["seat"]]["label"] = scene["label"].split(
        ":"
    )[1]
    return [
        dict(e, schema=1, hand_id=KQ_HAND)
        for e in (
            dict(type="hand_start", seq=1, hole=scene["hole"]),
            *scene["events"],
            dict(
                type="pot_context",
                seq=72,
                frame=snapshot["frame"],
                folded=scene["folded"],
            ),
            dict(
                spot,
                type="decision",
                seq=scene["cut"],
                frame=snapshot["frame"],
                street="river",
                action="check",
                call=0,
                opponents=1,
                all_in_signal=False,
                amount_conflict=False,
                hero_stack_low=46150,
            ),
        )
    ]


def play_river(
    hand_id=KQ_HAND,
    *,
    stale=False,
    in_position=False,
    all_in=False,
    unread_stack=False,
    inexact_unit_stack=False,
    amount_conflict=False,
    multiway=False,
    third_cards_lost=False,
    prior_action=None,
    no_flop_input=False,
    partial_turn_delivery=False,
    unexplained_turn_pot=False,
    inflated_river_pot=False,
    inflated_arrival_pot=False,
    conflicted_turn_delivery=False,
    recovered_pot=False,
    retried_flop=False,
    aggressive_profile=False,
    villain=None,
    args=None,
    size_cancelled=False,
):
    scene = recorded_scene(hand_id)
    spot, hole = scene["decision"], scene["hole"]
    board, bb, pot = spot["board"], spot["bb"], spot["pot"]
    player = spot["villain_info"]["seat"]
    hand = HandHistory(hand_id, hole)
    hand.events = scene["events"]
    hand.folded = set(scene["folded"])
    if third_cards_lost:
        hand.folded.discard("BR")
        hand.events = [
            e for e in hand.events if (e.get("seat"), e.get("action")) != ("BR", "fold")
        ]
    if no_flop_input:
        hand.events = [
            event
            for event in hand.events
            if (event["street"], event["type"]) != ("flop", "input_sent")
        ]
    if partial_turn_delivery:
        hand.events = [
            event
            for event in hand.events
            if not (
                event["street"] == "turn"
                and event["type"] == "snapshot"
                and (event["seats"]["ME"].get("bet") or 0) > 648
            )
        ]
    if aggressive_profile:
        spot["villain_info"]["postflop_observed"] = {
            "bet": 6,
            "raise": 2,
            "check": 1,
            "call": 1,
            "fold": 0,
        }
    snapshot = next(event for event in hand.events if event["seq"] == scene["snapshot"])
    if unexplained_turn_pot:
        for event in hand.events:
            if (
                event["type"] == "snapshot"
                and event["street"] in ("turn", "river")
                and event.get("pot") is not None
            ):
                event["pot"] += 1900
        pot += 1900
    if inflated_river_pot:
        snapshot["pot"], pot = 60000, 59950
    if inflated_arrival_pot:
        for event in hand.events:
            if (event["type"], event["street"]) == ("snapshot", "river"):
                event["pot"] = 60000
        pot = 59950
    if conflicted_turn_delivery:
        for event in hand.events:
            if (event["type"], event["street"]) == ("snapshot", "turn") and event[
                "seats"
            ]["ME"].get("bet"):
                event["amount_recovery"] = {
                    "conflicts": ["ME:stack_bet_total_mismatch"]
                }
    if retried_flop:
        index = next(
            i
            for i, event in enumerate(hand.events)
            if (event["type"], event["street"]) == ("decision", "flop")
        )
        first = hand.events[index]
        hand.events[index:index] = [
            dict(first),
            {"type": "gap", "street": "flop", "reason": "decision_stale_after_equity"},
        ]
    displayed = {"pot": snapshot["pot"], "pot_step": snapshot["pot_step"]}
    if recovered_pot:
        snapshot.update(pot=40000, pot_step=1)
        pot = 40000
    if in_position:
        snapshot["dealer"] = "ME"
    if unread_stack:
        snapshot["seats"][player]["stack_step"] = 0
    if inexact_unit_stack:
        snapshot["seats"][player].update(stack_step=1, stack_exact=False)
    in_hand = [player]
    if multiway:
        in_hand.append("BR")
        snapshot["seats"]["BR"]["cards"] = True
    hand.previous = snapshot
    hand.frame = snapshot["frame"]
    hand.profile_ids = {player: scene["label"]}
    seats = snapshot["seats"]
    session = SessionState(
        hand=HandState(
            aggressor=True,
            depth_low=spot["eff_low"],
            dealer=snapshot["dealer"],
            dealer_confirmed=True,
            street_actions={3: "raise", 4: "raise"},
        ),
        history=SimpleNamespace(hand=hand, disabled=False, key=0),
    )
    if prior_action:
        session.hand.street_actions[5] = prior_action
    if size_cancelled:
        session.hand.size_cancel_board = tuple(board)
    ctx = {
        "four_bet_current": not stale,
        "raised_this_street": prior_action == "raise",
        "hero_stack_low": tracking.hero_stack_low(seats),
        "eff": spot["eff"],
        "eff_low": spot["eff_low"],
        "villain": villain,
        "all_in_signal": all_in,
        "amount_conflict": amount_conflict,
        "prev_street_action": "raise",
        "turn_bet_delivered": True,
        "history_events": hand.events,
    }
    info = {"pot": pot, "pot_step": snapshot["pot_step"], "call": 0, "call_known": True}
    if size_cancelled:
        info["buttons"] = [
            ("Fold", 140, 2150),
            ("Check", 509, 2132),
            ("Bet", 835, 2150),
        ]
    return turn_policies.decide(
        session,
        args if args is not None else settings.Settings(),
        SimpleNamespace(_history_time=snapshot["time"] if not stale else "stale"),
        hole,
        board,
        0,
        bb,
        info,
        displayed=displayed,
        pos="CO",
        size=5,
        table_context=(
            [(name, None, None) for name in seats],
            seats,
            in_hand,
            spot["eff"],
        ),
        history_hand=hand,
        ctx=ctx,
        villain_info=spot["villain_info"],
        call_unread=False,
        pot_unread=False,
    )


class RiverBlockBetTests(unittest.TestCase):
    def test_normal_play_uses_the_block_bet_by_default(self):
        with mock.patch("sys.argv", ["bot.py"]):
            args = settings.parse_args()
        decision = play_river(args=args)
        self.assertEqual((decision.action, decision.amount), ("raise", 9487))
        self.assertTrue(settings.Settings().river_block_bet)

    def test_explicit_disable_keeps_the_recorded_kq_check(self):
        with mock.patch("sys.argv", ["bot.py", "--no-river-block-bet"]):
            args = settings.parse_args()
        self.assertEqual(play_river(args=args).action, "check")

    def test_kq_rejects_turn_pot_between_the_one_and_two_caller_totals(self):
        self.assertEqual(play_river(unexplained_turn_pot=True).action, "check")

    def test_kq_requires_two_calls_when_both_opponents_reach_the_turn(self):
        for first_seen, extra_pot, expected in (
            (56, 0, "— чек"),
            (57, 0, "— чек"),
            (56, 3900, "— блок-бет 10413"),
        ):
            with self.subTest(first_seen=first_seen, extra_pot=extra_pot):
                rows = recorded_rows()
                for event in rows:
                    if (event.get("type"), event.get("action"), event.get("seat")) == (
                        "action",
                        "fold",
                        "BR",
                    ):
                        event.update(street="turn", seq=69)
                    if (event.get("type"), event.get("street")) == (
                        "snapshot",
                        "turn",
                    ) and first_seen <= event["seq"] < 69:
                        event["seats"]["BR"].update(
                            cards=True, badge=None, bet=0, bet_step=1, bet_exact=True
                        )
                    if (
                        event.get("street") in ("turn", "river")
                        and event.get("pot") is not None
                    ):
                        event["pot"] += extra_pot
                self.assertIn(expected, river_block_bets.render(rows))

    def test_aq_delivery_uses_the_slider_floor_from_input(self):
        scene = recorded_scene(AQ_HAND)
        board = scene["decision"]["board"]
        events = scene["events"]
        for event in events:
            if (event.get("street"), event.get("type"), event.get("action")) == (
                "turn",
                "input_sent",
                "raise",
            ):
                event.update(min_actual_to=5108, max_actual_to=5288, preset="slider")
                command = event
            if event["seq"] == 89:
                event["seats"]["ME"].update(bet=5120, bet_step=1, bet_exact=True)
            if (event.get("street"), event.get("type")) == ("river", "snapshot"):
                event.update(pot=34240, pot_step=1)
        turn_pot = river_block_bet._pot_after_opening(
            events, "flop", board[:3], board[:4]
        )
        self.assertEqual(
            river_block_bet._pot_after_opening(
                events, "turn", board[:4], board, prior_pot=turn_pot
            ),
            (34240, 34240),
        )
        command["min_actual_to"] = 5121
        self.assertIsNone(
            river_block_bet._pot_after_opening(
                events, "turn", board[:4], board, prior_pot=turn_pot
            )
        )

    def test_replay_rejects_conflicting_recorded_dealer(self):
        rows = recorded_rows()
        rows[-1]["dealer"] = "ME"
        self.assertNotIn("9487", river_block_bets.render(rows))

    def test_replay_skips_abandoned_intent_before_free_river_decision(self):
        rows = recorded_rows()
        decision = rows[-1]
        seq = decision["seq"]
        rows[-1:] = [
            dict(decision, action="raise", why="abandoned"),
            dict(
                decision, type="gap", seq=seq + 1, reason="decision_stale_after_equity"
            ),
            dict(decision, seq=seq + 2),
        ]
        self.assertIn("9487", river_block_bets.render(rows))

    def test_kq_uses_quarter_of_lower_bound_as_executor_limit(self):
        decision = play_river()
        self.assertEqual(
            (decision.action, decision.amount, decision.max_amount),
            ("raise", 9487, 9987),
        )

    def test_kq_rejects_a_later_inflated_river_pot(self):
        self.assertEqual(play_river(inflated_river_pot=True).action, "check")
        self.assertEqual(play_river(inflated_arrival_pot=True).action, "check")

    def test_cli_reuses_recorded_delivery_without_writing(self):
        scene = recorded_scene(KQ_HAND)
        spot = scene["decision"]
        snapshot = next(e for e in scene["events"] if e["seq"] == scene["snapshot"])
        snapshot["seats"][spot["villain_info"]["seat"]]["label"] = scene["label"].split(
            ":"
        )[1]
        rows = [
            dict(type="hand_start", seq=1, hole=scene["hole"]),
            *scene["events"],
            dict(
                type="pot_context",
                seq=72,
                frame=snapshot["frame"],
                folded=scene["folded"],
            ),
            dict(
                spot,
                type="decision",
                seq=scene["cut"],
                frame=snapshot["frame"],
                street="river",
                action="check",
                call=0,
                opponents=1,
                all_in_signal=False,
                amount_conflict=False,
                hero_stack_low=46150,
            ),
        ]
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "history.jsonl"
            for include_inputs, expected in ((True, "9487"), (False, "чек")):
                with self.subTest(include_inputs=include_inputs):
                    raw = "".join(
                        json.dumps(dict(e, schema=1, hand_id=KQ_HAND)) + "\n"
                        for e in rows
                        if include_inputs or e["type"] != "input_sent"
                    )
                    path.write_text(raw)
                    output = io.StringIO()
                    with (
                        mock.patch(
                            "sys.argv",
                            ["history.py", "--file", str(path), "--river-block-bet"],
                        ),
                        redirect_stdout(output),
                    ):
                        history_cli.main()
                    self.assertIn(expected, output.getvalue())
                    self.assertEqual(path.read_text(), raw)

    def test_kq_rejects_a_conflicted_turn_wager_frame(self):
        self.assertEqual(play_river(conflicted_turn_delivery=True).action, "check")

    def test_kq_exact_recovery_keeps_the_ocr_ceiling(self):
        decision = play_river(recovered_pot=True)
        self.assertEqual(
            (decision.action, decision.amount, decision.max_amount),
            ("raise", 9487, 9987),
        )

    def test_kq_ignores_an_abandoned_flop_decision_before_the_sent_bet(self):
        decision = play_river(retried_flop=True)
        self.assertEqual((decision.action, decision.amount), ("raise", 9487))

    def test_executor_receives_proven_pot_and_the_hard_ceiling(self):
        decision = play_river()
        with mock.patch.object(
            actions, "do_raise", return_value="raise state changed; waiting;"
        ) as execute:
            turn_execution.execute(
                SessionState(),
                SimpleNamespace(dry_run=False),
                (),
                ["Ks", "Qs"],
                ["Qd", "9h", "8d", "9s", "Td"],
                {"call": 0},
                decision,
                button="mid",
                final="check",
                call=0,
                bb=500,
                eff=46150,
                raise_checks_freshness=True,
                float_applied=False,
            )
        self.assertEqual(
            execute.call_args.kwargs["block_bet_pot_bounds"], (39950, 40099)
        )
        self.assertEqual(execute.call_args.kwargs["max_amount"], 9987)

    def test_kq_fresh_pot_conflict_records_check_without_a_street_raise(self):
        scene = recorded_scene(KQ_HAND)
        hole, board = scene["hole"], scene["decision"]["board"]
        frame = active_raise_frame(bb=500)
        frame.update(pot=60_000, pot_step=100, call_known=True)
        session = SessionState()
        decision = play_river()
        with ExitStack() as patches:
            for module, name, value in (
                (actions.timings, "capture", mock.sentinel.frame),
                (cards, "read_cards", (hole, board, [])),
                (table, "our_turn", True),
                (observations, "felt_covered", False),
                (observations, "read_frame_table", frame),
                (image, "png_from", None),
                (actions.storage, "keep_debug", "debug/river-block-bet.png"),
                (turn_execution.time, "sleep", None),
            ):
                patches.enter_context(
                    mock.patch.object(module, name, return_value=value)
                )
            tap = patches.enter_context(
                mock.patch.object(
                    actions, "tap", return_value=SimpleNamespace(returncode=0)
                )
            )
            turn_execution.execute(
                session,
                SimpleNamespace(dry_run=False),
                (),
                hole,
                board,
                {"call": 0},
                decision,
                button="mid",
                final="check",
                call=0,
                bb=500,
                eff=46150,
                raise_checks_freshness=True,
                float_applied=False,
            )
        tap.assert_called_once_with(session, "mid", action="check")
        self.assertEqual(session.hand.street_actions[5], "check")
        self.assertIsNone(session.hand.raised_board)
        self.assertIsNone(session.hand.capped_pair_bet_board)
        self.assertIsNone(session.hand.bet_delivered_board)

    def test_aq_respects_existing_one_pair_stack_limit(self):
        decision = play_river(AQ_HAND)
        self.assertEqual(
            (decision.action, decision.amount, decision.max_amount),
            ("raise", 5343, 5625),
        )

    def test_aq_partial_turn_animation_does_not_prove_delivery(self):
        self.assertEqual(
            play_river(AQ_HAND, partial_turn_delivery=True).action, "check"
        )

    def test_unproven_or_already_used_opportunity_checks(self):
        for changes in (
            {"stale": True},
            {"in_position": True},
            {"all_in": True},
            {"unread_stack": True},
            {"inexact_unit_stack": True},
            {"amount_conflict": True},
            {"multiway": True},
            {"third_cards_lost": True},
            {"prior_action": "check"},
            {"prior_action": "raise"},
            {"no_flop_input": True},
            {"villain": "maniac"},
            {"villain": "reg"},
            {"villain": "nit"},
            {"aggressive_profile": True},
        ):
            with self.subTest(**changes):
                self.assertEqual(play_river(**changes).action, "check")

    def test_kq_expensive_raise_keeps_one_pair_veto(self):
        hole = ["Ks", "Qs"]
        board = ["Qd", "9h", "8d", "9s", "Td"]
        action, reason, _ = strategy.decide(
            hole,
            board,
            46200 - 9487,
            39950 + 9487 + 46200,
            500,
            "CO",
            5,
            True,
            1,
            {
                "bet_delivered_this_street": True,
                "raised_this_street": True,
                "shown_call": 46200,
            },
        )
        self.assertEqual(action, "fold")
        self.assertIn("river raise one-pair fold", reason)

    def test_aq_can_still_call_a_proven_profitable_closing_raise(self):
        hole = ["Ah", "Qs"]
        board = ["Qc", "4h", "6s", "5h", "8h"]
        call = 11300 - 5343
        pot = 34250 + 5343 + 11300
        action, reason, _ = strategy.decide(
            hole,
            board,
            call,
            pot,
            500,
            "BB",
            5,
            True,
            1,
            {
                "bet_delivered_this_street": True,
                "raised_this_street": True,
                "shown_call": 11300,
                "pots": {
                    "known": True,
                    "required": True,
                    "call_cost": call,
                    "street_call": call,
                    "eligible_pot_before_call": pot,
                },
                "equity": {
                    "known": True,
                    "required": True,
                    "call_cost": call,
                    "hole": hole,
                    "board": board,
                    "call_ev": 600,
                    "stderr_return": 100,
                },
            },
        )
        self.assertEqual(action, "call")
        self.assertIn("equity EV=", reason)
