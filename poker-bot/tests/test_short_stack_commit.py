"""Agreed with the user 2026-12-05 (handoff item 4): a value bet with one pair or better shoves when
the only live opponent's read stack is at most a third of the pot.

Real hands: Q♠Q♦ 05.12 14:56 on 5♥6♣7♦ bet 1033 of the 3265 left behind while the all-in A♥A♣
(stack 0 with step 1 and the All-in badge on the same frame) counted as a second opponent; K♠J♥
26.11 on the turn, Q♠J♠ 28.11 on the turn and the river against a station and Q♣T♣ 30.11 on the flop
bet a third to a half of a stack that was at most a third of the pot."""

import os
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from pokerbot.adapters import journal
from pokerbot.adapters.vision import layout, table
from pokerbot.engine import decision_context, observations, tracking
from pokerbot.engine.state import HandState, SessionState
from pokerbot.poker import rule_report
from pokerbot.poker import strategy as st
from tests.test_allin_raise_call_runtime import TestAllinRaiseCallRuntime
from tests.test_amount_accounting import opening, raised
from tests.test_turn_value_policy import TestRuntime as TurnValueRuntime

QQ_SEATS = {
    "TL": {
        "stack": 245000,
        "stack_step": 0,
        "bet": 0,
        "bet_step": 1,
        "badge": "fold",
        "cards": False,
        "label": "bot2303",
    },
    "TR": {
        "stack": None,
        "stack_step": 0,
        "bet": 0,
        "bet_step": 1,
        "badge": "fold",
        "cards": False,
        "label": "bot2321",
    },
    "BR": {
        "stack": 0,
        "stack_step": 1,
        "bet": 0,
        "bet_step": 1,
        "badge": "allin",
        "cards": True,
        "label": "bot374",
    },
    "ME": {
        "stack": 72600,
        "stack_step": 100,
        "bet": 0,
        "bet_step": 1,
        "badge": None,
        "cards": True,
        "label": None,
    },
    "BL": {
        "stack": 3270,
        "stack_step": 10,
        "bet": 0,
        "bet_step": 1,
        "badge": None,
        "cards": True,
        "label": "bot2319",
    },
}

RUNTIME_SEATS = {
    seat: {field: value for field, value in rec.items() if field != "badge"}
    for seat, rec in QQ_SEATS.items()
}

QQ = (["Qs", "Qd"], ["5h", "6c", "7d"], 50650, 3265, 500)


def free(hole, board, pot, eff, bb, opponents=1, live=None, aggressor=True, **ctx):
    options = dict(bb=bb, eff=eff, eff_low=eff, live_opponents=live)
    options.update(ctx)
    return st.postflop(hole, board, 0, pot, aggressor, opponents, options)


def qq(**ctx):
    hole, board, pot, eff, bb = QQ
    options = dict(opponents=2, live={"BL": None}, hero_stack_low=72550)
    options.update(ctx)
    return free(hole, board, pot, options.pop("eff", eff), bb, **options)


class TestLiveOpponents(unittest.TestCase):
    def test_qq_all_in_seat_is_not_a_live_opponent(self):
        self.assertEqual(tracking.live_opponents(QQ_SEATS, ["BR", "BL"]), ["BL"])

    def test_any_gap_in_the_proof_keeps_the_seat_live(self):
        for change in (
            dict(stack_step=0),
            dict(stack_step=100),
            dict(badge=None),
            dict(stack=None),
            dict(stack=False),
            dict(stack_step=True),
        ):
            with self.subTest(change=change):
                seats = dict(QQ_SEATS, BR=dict(QQ_SEATS["BR"], **change))
                self.assertEqual(
                    tracking.live_opponents(seats, ["BR", "BL"]), ["BR", "BL"]
                )


class TestLiveOpponentsFromTheFrame(unittest.TestCase):
    def test_the_frame_seats_prove_the_all_in_the_table_read_cannot(self):
        self.assertEqual(
            tracking.live_opponents(RUNTIME_SEATS, ["BR", "BL"]), ["BR", "BL"]
        )
        frame = SimpleNamespace(_bot_call_seats=QQ_SEATS)
        kinds = decision_context.live_opponents(
            SessionState(), frame, QQ[1], RUNTIME_SEATS, ["BR", "BL"]
        )
        self.assertEqual(list(kinds), ["BL"])

    def test_without_the_frame_seats_every_seat_stays_live(self):
        kinds = decision_context.live_opponents(
            SessionState(), SimpleNamespace(), QQ[1], RUNTIME_SEATS, ["BR", "BL"]
        )
        self.assertEqual(list(kinds), ["BR", "BL"])

    def test_preflop_has_no_live_opponents(self):
        frame = SimpleNamespace(_bot_call_seats=QQ_SEATS)
        self.assertIsNone(
            decision_context.live_opponents(
                SessionState(), frame, [], RUNTIME_SEATS, ["BR", "BL"]
            )
        )


class TestShortStackCommit(unittest.TestCase):
    def test_qq_shoves_the_rest_of_the_only_live_stack(self):
        action, why, amount = qq()
        self.assertEqual((action, amount), ("allin", 3265))
        self.assertIn(st.SHORT_STACK_COMMIT, why)
        self.assertIn(st.SPR_COMMIT, why)

    def test_real_heads_up_bets_at_a_third_of_the_pot_shove(self):
        cases = (
            (["Ks", "Jh"], ["Kh", "7c", "2h", "2d"], 21350, 5855, 1000, None),
            (["Qs", "Js"], ["Qd", "2s", "3c", "9h"], 13150, 4095, 500, "station"),
            (
                ["Qs", "Js"],
                ["Qd", "2s", "3c", "9h", "5c"],
                15750,
                2795,
                500,
                "station",
            ),
            (["Qc", "Tc"], ["Kh", "Qd", "7s"], 9535, 2335, 500, "station"),
        )
        for hole, board, pot, eff, bb, villain in cases:
            with self.subTest(hole=hole, board=board):
                action, why, amount = free(
                    hole,
                    board,
                    pot,
                    eff,
                    bb,
                    live={"TR": villain},
                    villain=villain,
                )
                self.assertEqual((action, amount), ("allin", eff))
                self.assertIn(st.SHORT_STACK_COMMIT, why)

    def test_outside_the_rule_the_bet_stays(self):
        cases = (
            dict(live={"BR": None, "BL": None}),
            dict(live=None),
            dict(live={}),
            dict(live={"BL": "reg"}),
            dict(live={"BL": "nit"}),
            dict(villain="reg"),
            dict(eff=16884),
            dict(eff_low=300),
            dict(eff_low=0),
            dict(eff_low=None),
            dict(amount_conflict=True),
            dict(hero_stack_conflict=True),
            dict(pot_conflict=True),
            dict(raised_this_street=True),
        )
        for ctx in cases:
            with self.subTest(ctx=ctx):
                action, why, _ = qq(**ctx)
                self.assertNotIn(st.SHORT_STACK_COMMIT, why)
                self.assertNotEqual(action, "allin")

    def test_below_a_big_blind_the_rule_stays_out(self):
        _, why, _ = qq(eff=400)
        self.assertNotIn(st.SHORT_STACK_COMMIT, why)

    def test_kj_flop_above_a_third_of_the_pot_keeps_its_bet(self):
        action, why, _ = free(
            ["Ks", "Jh"], ["Kh", "7c", "2h"], 15950, 8565, 1000, live={"TR": None}
        )
        self.assertEqual(action, "raise")
        self.assertNotIn(st.SHORT_STACK_COMMIT, why)

    def test_check_to_the_preflop_raiser_stays_a_check(self):
        action, why, _ = qq(aggressor=False, raiser_to_act=True)
        self.assertEqual(action, "check")
        self.assertNotIn(st.SHORT_STACK_COMMIT, why)

    def test_bluffs_and_checks_are_not_value_bets(self):
        ctx = dict(bb=500, eff=2335, eff_low=2335, live_opponents={"TR": None})
        for decision in (
            ("raise", "pair_mid flop dry vs1" + st.BLUFF_CBET, 1167),
            ("raise", "pair_mid flop dry vs1" + st.MULTIWAY_DRAW, 1167),
            ("check", "pair_mid flop dry vs1", 0),
        ):
            with self.subTest(decision=decision):
                self.assertEqual(
                    st.short_stack_commit(
                        ["Qc", "Tc"],
                        ["Kh", "Qd", "7s"],
                        9535,
                        "pair_mid",
                        ctx,
                        decision,
                    ),
                    decision,
                )

    def test_a_delayed_bet_with_a_pair_and_a_draw_shoves_too(self):
        action, why, amount = free(
            ["Ah", "Ks"],
            ["Kd", "8s", "3s", "2s"],
            10000,
            2000,
            500,
            live={"TR": None},
            prev_street_action="check",
        )
        self.assertEqual((action, amount), ("allin", 2000))
        self.assertIn(" delayed c-bet", why)
        self.assertIn(st.SHORT_STACK_COMMIT, why)

    def test_no_own_pair_no_shove(self):
        decision = ("raise", "weak flop dry vs1 c-bet", 1167)
        ctx = dict(bb=500, eff=2335, eff_low=2335, live_opponents={"TR": None})
        self.assertEqual(
            st.short_stack_commit(
                ["Ac", "Jd"], ["Kh", "Qd", "7s"], 9535, "weak", ctx, decision
            ),
            decision,
        )


def sent(why):
    return [
        dict(
            type="decision",
            hand_id="h",
            street="flop",
            action="allin",
            why=why,
            time="2026-12-05T14:56:00",
        ),
        dict(type="input_sent", hand_id="h", action="allin"),
        dict(type="hand_result", result_hand_id="h", delta_bb=6.5),
    ]


class TestShortStackReport(unittest.TestCase):
    def test_rule_report_has_its_own_row(self):
        keys = {rule[0]: rule for rule in rule_report.RULES}
        self.assertEqual(keys["short_stack_commit"][2], st.SHORT_STACK_COMMIT)

    def test_summarize_counts_the_sent_shove_in_its_own_row(self):
        why = "pair_top flop dry vs1" + st.SHORT_STACK_COMMIT + " allin"
        self.assertEqual(
            sorted(rule_report.summarize(sent(why))), ["short_stack_commit"]
        )

    def test_the_old_spr_commit_shove_keeps_its_row(self):
        why = "pair_top flop vs1" + st.SPR_COMMIT + " value allin"
        self.assertEqual(sorted(rule_report.summarize(sent(why))), ["spr_commit"])


class TestTurnValueGuardOverTheShove(unittest.TestCase):
    def decision(self, why):
        rows, _, _, _ = TurnValueRuntime().run_turn(decision=("allin", why, 75000))
        return next(r for r in rows if r["type"] == "decision")

    def test_turn_value_check_cancels_the_short_stack_shove(self):
        why = "pair_top turn dry vs3 value" + st.SHORT_STACK_COMMIT + " allin"
        decision = self.decision(why)
        self.assertEqual(decision["action"], "check")
        self.assertRegex(decision["why"], r"^turn-value-v1 check hs")

    def test_the_older_spr_commit_shove_keeps_its_agreed_bypass(self):
        why = "pair_top turn vs1" + st.SPR_COMMIT + " value allin"
        self.assertEqual(self.decision(why)["action"], "allin")


class TestLiveOpponentsReachStrategy(unittest.TestCase):
    def test_the_loop_passes_live_opponents_and_journals_them(self):
        seen = []

        def capture(*args, **kwargs):
            seen.append(kwargs.get("ctx") or args[-1])
            return "fold", "captured", 0

        with patch.object(st, "decide", side_effect=capture):
            selected, _, _ = TestAllinRaiseCallRuntime().run_scene()
        self.assertEqual(list(seen[0]["live_opponents"]), ["BL"])
        self.assertEqual(selected["live_opponents"], seen[0]["live_opponents"])


class TestFramePotConflict(unittest.TestCase):
    """A Pot label against exact contributions on the decision frame reaches both rules as
    ctx["pot_conflict"] (review 2026-12-05); a matching label does not."""

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.session = SessionState(
            hand=HandState(hole=("Qd", "Td"), history_id=1),
            history=journal.Journal(
                os.path.join(temporary.name, "history.jsonl"), session_id="s"
            ),
        )

    def observe(self, seats, pot):
        screen = SimpleNamespace()
        info = dict(items=[], bb=2000, pot=pot, pot_step=1, buttons=[])
        with (
            patch.object(table, "table_layout", return_value=layout.SEATS_5),
            patch.object(table, "read_history_seats", return_value=seats),
            patch.object(table, "acting_seat", return_value="ME"),
            patch.object(table, "dealer_seat", return_value="TR"),
            patch.object(observations.raise_watch, "check"),
            patch.object(observations.logger, "safe_log"),
        ):
            observations.observe_history(
                self.session,
                screen,
                SimpleNamespace(bb=None),
                ["Qd", "Td"],
                [],
                info=info,
                force=True,
            )
        return tracking.allin_call_context(self.session, screen, 0, 2000)

    def test_a_pot_label_against_exact_contributions_is_a_conflict(self):
        self.observe(opening()["seats"], 3000)
        self.assertIs(self.observe(raised()["seats"], 3000)["pot_conflict"], True)

    def test_a_matching_pot_label_is_no_conflict(self):
        self.observe(opening()["seats"], 3000)
        self.assertIs(self.observe(raised()["seats"], 14000)["pot_conflict"], False)


if __name__ == "__main__":
    unittest.main()
