"""Trap after a proven hero check, agreed 2026-11-10."""

import unittest
from copy import deepcopy
from unittest import mock

from pokerbot.engine import tracking
from pokerbot.engine.state import SessionState
from pokerbot.poker import (
    history,
    opponent_actions,
    players,
    strategy,
    varied_context,
    varied_lines,
)
from tests import test_cbet_runtime
from tests.test_cbet_context import current_hand
from tests.test_history import frame, seat
from tests.test_opponent_actions import fragment
from tests.test_varied_lines import context


def scene(**changes):
    value = context(
        hole=["7h", "7c"],
        board=["7d", "Ks", "2h"],
        opponents=["TR"],
        hero_first=True,
        eff=10000,
        eff_low=10000,
        bb=100,
        history_complete=False,
        participation_known=False,
        stab_identity_confirmed=True,
        after_check={"bet": 5, "check": 1},
        opponent_kinds={"TR": None},
    )
    value.update(changes)
    return value


def evaluate(**changes):
    c = scene(**changes)
    action, reason, amount = strategy.decide(
        c["hole"], c["board"], 0, 1000, c["bb"], ctx={"eff": c["eff"]}
    )
    return varied_lines.evaluate(c, dict(action=action, reason=reason, amount=amount))


def checked_hand(action="bet"):
    events = fragment(action)
    # A delivered check at the accepted preceding snapshot.
    events.insert(
        2, dict(type="input_sent", seq=48, frame=14, street="turn", action="check")
    )
    for i, event in enumerate(events):
        event["seq"] = i + 1
    return events


class TestTrap(unittest.TestCase):
    def test_both_deterministic_halves(self):
        results = [evaluate(hand_id=f"real:{i}") for i in range(30)]
        self.assertEqual({r["action"] for r in results}, {"check", "raise"})
        for r in results:
            self.assertEqual(r["line"], "check_trap_stab")
            self.assertEqual(r["mix"]["check_frequency"], 0.5)
            self.assertEqual(
                r["action"], "check" if r["mix"]["sample"] < 0.5 else "raise"
            )
            self.assertIn("stab=5/6", r["reasons"])

    def test_refusals_preserve_bet(self):
        for changes in (
            {"after_check": {"bet": 2, "check": 4}},
            {"after_check": {"bet": 4, "check": 0}},
            {"after_check": {}},
            {"stab_identity_confirmed": False},
            {"villain": "station"},
            {"villain": "nit"},
            {"eff": 3000},
            {"eff_low": 3000},
            {"eff": None, "eff_low": None},
            {"board": ["7d", "Kd", "2d"]},
            {"board": ["7d", "Ks", "Kh"]},
            {"hero_first": False},
            {"rule_action": "allin"},
            {"possible_all_in": True},
            {"money_conflicts": ["pot_mismatch"]},
        ):
            with self.subTest(changes=changes):
                self.assertEqual(evaluate(**changes)["action"], "raise")

    def test_multiway(self):
        r = evaluate(opponents=["TR", "BR"], opponent_kinds={"TR": None, "BR": None})
        self.assertEqual(r["line"], "check_trap_stab")
        self.assertIn("multiway", r["reasons"])
        self.assertEqual(
            evaluate(
                opponents=["TR", "BR"], opponent_kinds={"TR": None, "BR": "station"}
            )["action"],
            "raise",
        )

    def test_two_tone_allowed_and_one_card_straight_excluded(self):
        self.assertEqual(evaluate(board=["7d", "Ks", "2d"])["line"], "check_trap_stab")
        r = evaluate(hole=["Ac", "2d"], board=["Th", "Js", "Qd", "Kc"])
        self.assertEqual(r["action"], "raise")
        self.assertNotEqual(r["line"], "check_trap_stab")

    def test_existing_paid_strong_and_no_repeat_raise(self):
        for attempted, action in ((False, "raise"), (True, "call")):
            r = strategy.decide(
                ["7h", "7c"],
                ["7d", "Ks", "2h"],
                200,
                1200,
                100,
                ctx={"eff": 10000, "raised_this_street": attempted},
            )
            self.assertEqual(r[0], action)

    def test_legacy_maniac_window_keeps_twenty_percent(self):
        r = evaluate(
            villain="maniac",
            identity_confirmed=True,
            history_complete=True,
            participation_known=True,
            effective_bounds=[10000, 10000],
        )
        self.assertEqual(r["line"], "check_trap")
        self.assertEqual(r["mix"]["check_frequency"], 0.2)

    def test_exact_thresholds_and_turn(self):
        for changes in (
            {"after_check": {"bet": 3, "check": 2}, "eff": 4000, "eff_low": 4000},
            {"board": ["7d", "Ks", "2h", "4d"]},
        ):
            self.assertEqual(evaluate(**changes)["line"], "check_trap_stab")

    def test_runtime_reaches_new_window_without_complete_history(self):
        harness = test_cbet_runtime.TestCbetRuntime()
        for opponents in (["TR"], ["TR", "BR"]):

            def hand_with_order():
                hand = current_hand()
                hand.previous["seat_order"] = ["ME", *opponents]
                return hand

            with mock.patch.object(
                test_cbet_runtime, "current_hand", side_effect=hand_with_order
            ):
                rows, bet, tap, _ = harness.run_turn(
                    ["7h", "7c"],
                    board_cards=["7d", "Ks", "2h"],
                    opponents=opponents,
                    varied_lines=True,
                    aggressor=False,
                    button=opponents[-1],
                    effective_stack=10000,
                    hand_id="trap:1",
                    villain_detail={
                        "profile_id": "label:oleg",
                        "reason": "too_few_known_hands",
                        "after_check": {"bet": 5, "check": 1},
                    },
                )
            policy = next(e for e in rows if e["type"] == "varied_policy")
            self.assertEqual(policy["line"], "check_trap_stab")
            if policy["mix"]["sample"] < 0.5:
                bet.assert_not_called()
                tap.assert_called_once()
            else:
                bet.assert_called_once()

    def test_multiway_context_requires_current_snapshot_and_dealer(self):
        hand = current_hand()
        evidence = dict(
            hole=hand.hole,
            board=hand.previous["board"],
            opponents=["TR", "BR"],
            dealer="TR",
            snapshot_time="now",
        )
        hand.previous["seat_order"] = ["TL", "TR", "BR", "ME", "BL"]
        # ME is not first: BR acts before ME.
        self.assertFalse(varied_context.extend(evidence, hand)["hero_first"])
        evidence["opponents"] = ["TR", "BL"]
        self.assertTrue(varied_context.extend(evidence, hand)["hero_first"])
        evidence["snapshot_time"] = "stale"
        self.assertFalse(varied_context.extend(evidence, hand)["hero_first"])

    def test_tracking_returns_old_zero_counts_and_confirmed_new_counts(self):
        session = SessionState()
        info = {"TR": {"label": "oleg", "cards": True}}
        for record, expected in (
            ({}, {"bet": 0, "check": 0}),
            ({"after_hero_check": {"bet": 5, "check": 1}}, {"bet": 5, "check": 1}),
        ):
            session.players = {"label:oleg": record}
            detail = tracking.villain_diagnostics(
                session, ["7d", "Ks", "2h"], info, ["TR"], None
            )
            self.assertEqual(detail["after_check"], expected)


class TestStabObservation(unittest.TestCase):
    def test_known_first_action(self):
        for action, expected in (
            ("bet", {"bet": 1, "check": 0}),
            ("check", {"bet": 0, "check": 1}),
        ):
            self.assertEqual(
                opponent_actions.collect_after_check(checked_hand(action)),
                {"label:oleg": expected},
            )

    def test_unknown_prior_bet_unfinished_and_identity_gaps(self):
        for kind in ("unknown", "prior", "unfinished", "label", "dry_run", "gap"):
            events = checked_hand()
            if kind == "unknown":
                events[3]["action"] = "unknown"
            if kind == "prior":
                events.insert(
                    2,
                    dict(type="action", seq=0, street="turn", action="bet", seat="ME"),
                )
            if kind == "unfinished":
                events[-1]["finished"] = False
            if kind == "label":
                events[-2]["seats"]["BL"]["label"] = "other"
            if kind == "dry_run":
                events[2]["dry_run"] = True
            if kind == "gap":
                events.insert(
                    3, dict(type="gap", street="turn", reason="unknown_action")
                )
            for i, e in enumerate(events):
                e["seq"] = i + 1
            with self.subTest(kind=kind):
                self.assertEqual(opponent_actions.collect_after_check(events), {})

    def test_old_profile_and_summary(self):
        self.assertEqual(players.after_check_counts({}), {"bet": 0, "check": 0})
        self.assertIn(
            "после нашего чека ставит 5 из 6",
            players.after_check_summary({"after_hero_check": {"bet": 5, "check": 1}}),
        )

    def test_first_action_only(self):
        events = checked_hand("check")
        more = deepcopy(events[3:5])
        more[0].update(action="bet", frame=16)
        more[1]["frame"] = 16
        events[-1:-1] = more
        for i, e in enumerate(events):
            e["seq"] = i + 1
        self.assertEqual(
            opponent_actions.collect_after_check(events),
            {"label:oleg": {"bet": 0, "check": 1}},
        )


def skipped_first_check_hand(observe_first=False, tick=True, echo_check=False):
    """ME checks; TR's first turn may be missed; BR bets; ME calls; TR raises."""
    hand = history.HandHistory("s:missed-check", ["7h", "7c"])
    s = frame(
        {
            "ME": seat(10000, 0),
            "TR": dict(seat(10000, 0), label="oleg"),
            "BR": dict(seat(10000, 0), label="misha"),
        },
        board=["7d", "Ks", "2h"],
        seat_order=["ME", "TR", "BR"],
        dealer="BR",
    )
    hand.observe(s)
    hand.record("input_sent", s["time"], action="check")
    if echo_check:
        s["time"] = "2026-10-21T09:02:31.000"
        hand.observe(s)  # A repeated hero-turn frame does not prove a completed orbit.
        s["seats"]["ME"]["badge"] = "check_call"
    if observe_first:
        s["actor"] = "TR"
        hand.observe(s)
    s["actor"] = "BR"
    if tick:
        s["seats"]["TR"]["badge"] = "check_call"
    hand.observe(s)
    s.update(actor="ME", pot=3500)
    s["seats"]["BR"].update(bet=500, stack=9500)
    hand.observe(s)
    s.update(actor="TR", pot=4000)
    s["seats"]["ME"].update(bet=500, stack=9500)
    hand.observe(s)
    s.update(actor="BR", pot=5500)
    s["seats"]["TR"].update(bet=1500, stack=8500, badge=None)
    hand.observe(s)
    hand.finish("new_hand", "later")
    return hand


def same_frame_responses(wagers=False, actor="ME", wager_seats=("TR", "BR")):
    """A delivered hero check followed by several actions before one capture."""
    order = ["TL", "TR", "BR", "ME", "BL"]
    hand = history.HandHistory("s:same-frame", ["7h", "7c"])
    s = frame(
        {n: dict(seat(10000, 0), label=n.lower()) for n in order},
        board=["7d", "Ks", "2h"],
        seat_order=order,
        dealer="BR",
        pot=3000,
    )
    hand.observe(s)
    hand.record("input_sent", s["time"], action="check")
    if wagers:
        s["actor"] = wager_seats[0]
        hand.observe(s)
        s.update(actor=actor, pot=4000)
        for n in wager_seats:
            s["seats"][n].update(bet=500, stack=9500)
    else:
        s["actor"] = "BL"
        hand.observe(s)
        s["actor"] = "TR"
        s["seats"]["BL"]["badge"] = "check_call"
        s["seats"]["TL"].update(cards=False, badge="fold")
    hand.observe(s)
    hand.finish("new_hand", "later")
    return hand


class TestObservationGuards(unittest.TestCase):
    def test_known_check_survives_a_later_fold_recorded_first_in_the_frame(self):
        hand = same_frame_responses()
        actions = [e for e in hand.events if e["type"] == "action"]
        self.assertEqual(
            [(e["seat"], e["action"]) for e in actions],
            [("TL", "fold"), ("BL", "check")],
        )
        self.assertEqual(
            opponent_actions.collect(hand.events)["label:bl"]["streets"]["flop"][
                "check"
            ],
            1,
        )
        self.assertEqual(
            opponent_actions.collect_after_check(hand.events),
            {"label:bl": {"bet": 0, "check": 1}},
        )

    def test_sequenced_bet_survives_ambiguous_actions_gap(self):
        hand = same_frame_responses(wagers=True)
        self.assertTrue(
            any(e.get("reason") == "ambiguous_actions" for e in hand.events)
        )
        actions = [e for e in hand.events if e["type"] == "action"]
        self.assertEqual(
            [(e["seat"], e["action"], e.get("sequence")) for e in actions],
            [("TR", "bet", True), ("BR", "call", True)],
        )
        self.assertEqual(
            opponent_actions.collect(hand.events)["label:tr"]["streets"]["flop"]["bet"],
            1,
        )
        self.assertEqual(
            opponent_actions.collect_after_check(hand.events),
            {"label:tr": {"bet": 1, "check": 0}},
        )

    def test_unresolved_multi_action_gap_still_excludes_first_responses(self):
        hand = same_frame_responses(wagers=True, actor=None)
        self.assertTrue(
            any(e.get("reason") == "ambiguous_actions" for e in hand.events)
        )
        self.assertFalse(
            any(e.get("sequence") for e in hand.events if e["type"] == "action")
        )
        self.assertEqual(opponent_actions.collect_after_check(hand.events), {})

    def test_sequenced_call_recorded_before_bet_does_not_erase_the_bet(self):
        hand = same_frame_responses(wagers=True, actor="TR", wager_seats=("BL", "TL"))
        actions = [e for e in hand.events if e["type"] == "action"]
        self.assertEqual(
            [(e["seat"], e["action"], e.get("sequence")) for e in actions],
            [("TL", "call", True), ("BL", "bet", True)],
        )
        self.assertEqual(
            opponent_actions.collect_after_check(hand.events),
            {"label:bl": {"bet": 1, "check": 0}},
        )

    def test_unread_first_action_duplicate_records_and_label_collision(self):
        original = checked_hand()
        self.assertEqual(
            opponent_actions.collect_after_check(original + [original[3]]),
            {"label:oleg": {"bet": 1, "check": 0}},
        )
        for reason in ("unread_bet", "unread_board", "screen_not_table"):
            events = deepcopy(original)
            events.insert(3, dict(type="gap", street="turn", seat="BL", reason=reason))
            for i, e in enumerate(events):
                e["seq"] = i + 1
            self.assertEqual(opponent_actions.collect_after_check(events), {})
        collision = deepcopy(original)
        collision[-2]["seats"]["TR"] = {"label": "oleg", "cards": True}
        self.assertEqual(opponent_actions.collect_after_check(collision), {})

    def test_missed_first_response_cannot_be_replaced_by_late_raise(self):
        for tick in (True, False):
            with self.subTest(tick=tick):
                hand = skipped_first_check_hand(tick=tick)
                tr = [
                    e["action"]
                    for e in hand.events
                    if e["type"] == "action" and e.get("seat") == "TR"
                ]
                self.assertEqual(tr, ["raise"])
                self.assertEqual(
                    opponent_actions.collect(hand.events)["label:oleg"]["streets"][
                        "flop"
                    ]["raise"],
                    1,
                )
                self.assertEqual(
                    opponent_actions.collect_after_check(hand.events),
                    {"label:misha": {"bet": 1, "check": 0}},
                )

    def test_observed_first_check_stays_check_when_player_later_raises(self):
        hand = skipped_first_check_hand(observe_first=True)
        self.assertEqual(
            opponent_actions.collect_after_check(hand.events),
            {
                "label:oleg": {"bet": 0, "check": 1},
                "label:misha": {"bet": 1, "check": 0},
            },
        )

    def test_hero_check_confirmation_and_repeated_frame_keep_real_first_responses(self):
        hand = skipped_first_check_hand(observe_first=True, echo_check=True)
        self.assertTrue(
            any(
                e["type"] == "action"
                and e.get("seat") == "ME"
                and e.get("action") == "check"
                for e in hand.events
            )
        )
        self.assertEqual(
            opponent_actions.collect_after_check(hand.events),
            {
                "label:oleg": {"bet": 0, "check": 1},
                "label:misha": {"bet": 1, "check": 0},
            },
        )

    def test_merge_is_bounded_and_does_not_mutate(self):
        a, b = {"bet": 3, "check": 1}, {"bet": 2, "check": 0}
        self.assertEqual(
            opponent_actions.merge_after_check(a, b), {"bet": 5, "check": 1}
        )
        self.assertEqual(a, {"bet": 3, "check": 1})
        self.assertEqual(b, {"bet": 2, "check": 0})
