"""QQ+/AK 3-bet four raise sizes from CO/BTN over a raise of at most 5bb (agreed 2026-12-11).

Every hand is a real 3-bet from the journal 13.11-11.12. Nobody folded to the 23 such 3-bets, and the
pool folds to 14% of its own 3-bets of about four sizes. A regular at the table keeps the old size."""

import unittest
from types import SimpleNamespace
from unittest import mock

from pokerbot.engine import (
    actions,
    decision_context,
    observations,
    tracking,
    turn_execution,
    turn_policies,
)
from pokerbot.engine.state import SessionState
from pokerbot.poker import preflop, rule_report
from pokerbot.poker import strategy as st
from pokerbot.settings import Settings


def three_bet(hole, call, pot, bb, low, pos="BTN", opponents=3, **ctx):
    ctx.setdefault("eff_low", low)
    ctx.setdefault("single_raise", True)
    return st.decide(hole, [], call, pot, bb, pos, 5, False, opponents, ctx)


class TestBiggerThreeBet(unittest.TestCase):
    def test_real_three_bets_grow(self):
        for hand_id, pos, hole, call, pot, bb, opponents, low, target in (
            ("e6669b5f06f6:18", "BTN", ["Ks", "Kd"], 700, 995, 200, 3, 21001, 2800),
            ("0016e6c3d6b9:8", "BTN", ["Ah", "Ac"], 1750, 2495, 500, 3, 15800, 7000),
            ("2dbf3fef8488:45", "CO", ["Ks", "Kc"], 1750, 2495, 500, 4, 121500, 7000),
            (
                "05663b9380fe:93",
                "BTN",
                ["As", "Kh"],
                4500,
                6995,
                1000,
                4,
                276001,
                18000,
            ),
            ("84ae0c94e1bb:24", "CO", ["Ac", "Ks"], 3500, 4995, 1000, 4, 47750, 14000),
            ("e3793a542a09:36", "BTN", ["Qd", "Qc"], 2000, 3495, 1000, 3, 58245, 8000),
            (
                "9adec955c1f7:137",
                "BTN",
                ["Ah", "Kd"],
                3500,
                4995,
                1000,
                3,
                96845,
                14000,
            ),
        ):
            with self.subTest(hand=hand_id):
                action, why, amount = three_bet(
                    hole, call, pot, bb, low, pos, opponents
                )
                self.assertEqual((action, amount), ("raise", target))
                self.assertTrue(why.endswith(preflop.BIG_THREE_BET), why)

    def test_real_squeezes_keep_the_raise_size_per_caller(self):
        for hole, call, pot, low, target in (
            (["Ad", "Kh"], 1370, 3495, 26466, 6850),
            (["Ah", "Kh"], 1750, 4245, 61351, 8750),
        ):
            with self.subTest(call=call):
                self.assertEqual(
                    three_bet(hole, call, pot, 500, low, opponents=4)[2], target
                )

    def test_a_raise_above_five_blinds_keeps_three_sizes(self):
        for hole, call, pot, bb, opponents, low, target in (
            (["Qs", "Qc"], 1220, 1515, 200, 3, 14950, 3660),
            (["Ah", "Kh"], 2920, 3215, 200, 3, 50850, 8760),
            (["Ad", "Ks"], 6740, 14850, 1000, 4, 112000, 26960),
        ):
            with self.subTest(call=call):
                result = three_bet(hole, call, pot, bb, low, opponents=opponents)
                self.assertEqual(result[::2], ("raise", target))
                self.assertNotIn(preflop.BIG_THREE_BET, result[1])

    def test_five_blinds_is_the_border(self):
        hole = ["Ks", "Kd"]
        self.assertEqual(three_bet(hole, 2500, 3245, 500, 99000)[2], 10000)
        self.assertEqual(three_bet(hole, 2505, 3250, 500, 99000)[2], 7515)

    def test_rounded_call_button_uses_the_full_raise_proven_by_the_frame(self):
        for bet, step, label_step, target in (
            (5005, 1, 10, 15000),
            (5000, 10, 10, 15000),
            (5000, 10, 1, 20000),
            (5000, 1, 10, 20000),
        ):
            with self.subTest(bet=bet, step=step, label_step=label_step):
                session = SessionState()
                seats = {
                    seat: dict(bet=amount, bet_step=precision, stack=60000, cards=True)
                    for seat, amount, precision in (
                        ("ME", 0, 1),
                        ("TL", bet, step),
                        ("BL", 500, 1),
                        ("BR", 1000, 1),
                    )
                }
                frame = SimpleNamespace(_bot_call_seats=seats)
                info = observations.decision_table(
                    session,
                    frame,
                    dict(
                        call=5000,
                        call_step=label_step,
                        call_known=True,
                        pot=6505,
                        bb=1000,
                    ),
                )
                ctx, _, call = decision_context.build(
                    session,
                    frame,
                    [],
                    info,
                    history_hand=None,
                    seat_info=seats,
                    in_hand=["TL", "BL", "BR"],
                    eff=None,
                    bb=1000,
                )
                self.assertTrue(ctx["single_raise"])
                self.assertEqual(
                    three_bet(["Ks", "Kd"], call, 6505, 1000, None, **ctx)[2], target
                )

    def test_cold_reraise_with_missing_open_in_history_keeps_the_old_size(self):
        self.assertEqual(
            three_bet(["Ks", "Kd"], 1750, 3495, 500, 99000, single_raise=False),
            ("raise", "KK BTN 3bet", 7000),
        )

    def test_call_above_visible_bets_blocks_the_increase_with_an_unread_hero_stack(
        self,
    ):
        seats = {
            "ME": dict(bet=0, stack=None, cards=True),
            "TL": dict(bet=5000, stack=60000, cards=True),
            "BR": dict(bet=1000, stack=60000, cards=True),
            "BL": dict(bet=500, stack=60000, cards=True),
        }
        call, bb, pot = 5500, 1000, 6500
        ctx = tracking.allin_call_values(
            seats, call, bb, shown=(call, 10), pot=(pot, 1), preflop=True
        )
        self.assertIsNone(ctx["single_raise_bounds"])
        self.assertEqual(
            three_bet(["Ks", "Kd"], call, pot, bb, None, **ctx),
            ("raise", "KK BTN 3bet", 16500),
        )
        ctx = tracking.allin_call_values(
            seats, 4500, bb, shown=(4500, 10), pot=(pot, 1), preflop=True
        )
        self.assertEqual(ctx["single_raise_bounds"], (5000, 5000))
        seats["ME"]["stack"] = 60000
        frame = SimpleNamespace(
            _bot_call_seats=seats, _bot_call_conflicts=["ME:stack:display_mismatch"]
        )
        ctx = tracking.allin_call_context(
            SessionState(),
            frame,
            call,
            bb,
            shown=(call, 10),
            pot=(pot, 1),
            preflop=True,
        )
        self.assertTrue(ctx["hero_stack_conflict"])
        self.assertIsNone(ctx["single_raise_bounds"])

    def test_rounded_allin_can_hide_a_second_level_above_the_original_raise(self):
        seats = {
            "ME": dict(bet=0, stack=50000, cards=True),
            "TL": dict(bet=3000, bet_step=10, stack=50000, cards=True),
            "TR": dict(bet=3000, bet_step=10, stack=0, cards=True, badge="allin"),
            "BR": dict(bet=1000, stack=60000, cards=True),
            "BL": dict(bet=500, stack=60000, cards=True),
        }
        call, bb, pot = 3000, 1000, 7505
        ctx = tracking.allin_call_values(
            seats, call, bb, shown=(call, 10), pot=(pot, 1), preflop=True
        )
        self.assertIsNone(ctx["single_raise_bounds"])
        self.assertEqual(
            three_bet(["Ks", "Kd"], call, pot, bb, None, opponents=4, **ctx),
            ("raise", "KK BTN 3bet", 12000),
        )
        seats["TR"].pop("badge")
        ctx = tracking.allin_call_values(
            seats, call, bb, shown=(call, 10), pot=(pot, 1), preflop=True
        )
        self.assertIsNone(ctx["single_raise_bounds"])
        seats["TL"]["bet_step"] = seats["TR"]["bet_step"] = 1
        ctx = tracking.allin_call_values(
            seats, call, bb, shown=(call, 10), pot=(7500, 1), preflop=True
        )
        self.assertEqual(ctx["single_raise_bounds"], (3000, 3000))

    def test_allin_without_visible_cards_still_needs_a_read_bet(self):
        seats = {
            "ME": dict(bet=0, stack=50000, cards=True),
            "TL": dict(bet=3000, stack=50000, cards=True),
            "TR": dict(bet=None, bet_step=0, stack=None, cards=False, badge="allin"),
            "BR": dict(bet=1000, stack=60000, cards=True),
            "BL": dict(bet=500, stack=60000, cards=True),
        }
        for bet, step, expected in ((None, 0, None), (3000, 1, (3000, 3000))):
            with self.subTest(allin_bet=bet):
                seats["TR"].update(bet=bet, bet_step=step)
                ctx = tracking.allin_call_values(
                    seats, 3000, 1000, shown=(3000, 10), preflop=True
                )
                self.assertEqual(ctx["single_raise_bounds"], expected)

    def test_unproven_raise_level_keeps_the_old_size(self):
        self.assertEqual(
            three_bet(["Ks", "Kd"], 1750, 2495, 500, 99000, single_raise=None),
            ("raise", "KK BTN 3bet", 5250),
        )

    def test_half_the_known_stack_caps_the_size(self):
        for depth, target in ((12000, 6000), (10000, 5250)):
            for key in ("eff", "eff_low"):
                with self.subTest(depth=depth, key=key):
                    result = three_bet(
                        ["Ks", "Kd"], 1750, 2495, 500, None, **{key: depth}
                    )
                    self.assertEqual(result[::2], ("raise", target))

    def test_an_unread_stack_keeps_four_sizes(self):
        self.assertEqual(three_bet(["Ks", "Kd"], 1750, 2495, 500, None)[2], 7000)

    def test_our_read_stack_caps_the_increase_when_the_opponents_stack_is_hidden(self):
        for own, expected in ((6500, 5250), (12000, 6000)):
            with self.subTest(own=own):
                result = three_bet(
                    ["Ks", "Kd"], 1750, 2495, 500, None, hero_stack_low=own
                )
                self.assertEqual(result[::2], ("raise", expected))

    def test_executor_receives_the_cap_for_the_bigger_squeeze(self):
        hole, info = ["Ah", "Kh"], {"pot": 4245, "call": 1750}
        session, args = SessionState(), Settings()
        in_hand = ["TL", "TR", "BL", "BR"]
        for eff, low in ((15000, None), (None, 15000), (None, None)):
            with self.subTest(eff=eff, low=low):
                ctx = dict(
                    eff=eff,
                    eff_low=low,
                    hero_stack_low=15000,
                    single_raise=True,
                    four_bet_current=False,
                )
                decision = turn_policies.decide(
                    session,
                    args,
                    SimpleNamespace(),
                    hole,
                    [],
                    1750,
                    500,
                    info,
                    displayed=(),
                    pos="BTN",
                    size=5,
                    table_context=([], {}, in_hand, eff),
                    history_hand=None,
                    ctx=ctx,
                    villain_info={},
                    call_unread=False,
                    pot_unread=False,
                )
                self.assertEqual(decision.amount, 7500)
                with mock.patch.object(
                    actions, "do_raise", return_value="raise state changed; waiting;"
                ) as do_raise:
                    turn_execution.execute(
                        session,
                        args,
                        (),
                        hole,
                        [],
                        info,
                        decision,
                        button="mid",
                        final="call",
                        call=1750,
                        bb=500,
                        eff=eff,
                        raise_checks_freshness=True,
                        float_applied=False,
                    )
                self.assertEqual(do_raise.call_args.kwargs.get("max_amount"), 7500)
                self.assertEqual(do_raise.call_args.kwargs["minimum_amount"], 7000)

    def test_a_regular_keeps_three_sizes(self):
        for ctx in (dict(regular_seated=True), dict(villain="reg")):
            with self.subTest(ctx=ctx):
                result = three_bet(["Ks", "Kd"], 1750, 2495, 500, 99000, **ctx)
                self.assertEqual(result, ("raise", "KK BTN 3bet", 5250))

    def test_the_blinds_and_other_hands_keep_their_size(self):
        self.assertEqual(
            three_bet(["Ks", "Kd"], 1500, 2495, 500, 99000, "SB")[1:],
            ("KK SB 3bet", 7000),
        )
        self.assertEqual(
            three_bet(["Ah", "Qh"], 1750, 2495, 500, 99000)[1:], ("AQs BTN 3bet", 5250)
        )

    def test_a_reraise_of_our_open_is_not_a_bigger_three_bet(self):
        result = st.decide(
            ["Qs", "Qd"], [], 1000, 4245, 500, "BTN", 5, True, 1, {"eff_low": 99000}
        )
        self.assertNotIn(preflop.BIG_THREE_BET, result[1])


class TestRegularSeated(unittest.TestCase):
    REGULAR = dict(hands=891, vpip=178, vpip_hands=891, pfr=107, pfr_hands=860)

    def session(self):
        session = SessionState()
        session.players["label:fatifs"] = dict(self.REGULAR)
        return session

    def test_only_statistics_mark_a_regular(self):
        for label, expected in (
            ("fatifs", True),
            ("Fatifs", True),
            ("ufl", False),
            ("vasya", False),
            ("xZaur", False),
            (None, False),
        ):
            with self.subTest(label=label):
                info = {"TL": {"label": label}, "ME": {"stack": 5000}, "TR": None}
                self.assertIs(tracking.regular_seated(self.session(), info), expected)

    def test_the_decision_context_carries_the_regular(self):
        for label, expected in (("fatifs", True), ("ufl", False)):
            with self.subTest(label=label):
                ctx, _, _ = decision_context.build(
                    self.session(),
                    SimpleNamespace(),
                    [],
                    {"call": 1750, "pot": 2495, "bb": 500},
                    history_hand=None,
                    seat_info={"TL": {"label": label}},
                    in_hand=["BL"],
                    eff=None,
                    bb=500,
                )
                self.assertIs(ctx["regular_seated"], expected)


class TestReports(unittest.TestCase):
    def test_the_bigger_three_bet_has_its_own_rule_row(self):
        row = next(r for r in rule_report.RULES if r[0] == "big_three_bet")
        self.assertEqual(row[2:], (preflop.BIG_THREE_BET, ("raise",), "preflop"))


if __name__ == "__main__":
    unittest.main()
