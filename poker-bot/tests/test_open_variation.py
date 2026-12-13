"""An unraised preflop raise grows by a random 0-20% (agreed with the user 2026-12-13).

The journal 07.12-13.12 shows 639 preflop raises in five exact sizes (3/5/6/7/8 bb), so the size
alone names the strategy branch. Only an open or isolation into an unraised pot varies, never
below the planned size; every rule keyed to the planned size (sized_open, open_scale) still reads
the planned one. Hands are real journal decisions."""

import unittest
from types import SimpleNamespace
from unittest import mock

from pokerbot.engine import (
    actions,
    events,
    turn_execution,
    turn_policies,
    turn_reporting,
)
from pokerbot.engine.state import SessionState
from pokerbot.poker import preflop
from pokerbot.settings import Settings
from tests.io_isolation import load_tests as load_tests


class FixedShare:
    def __init__(self, share):
        self.share = share

    def random(self):
        return self.share


def varied(
    raise_to, share, bb=500, shown=500, stack=99650, depth=73701, why="", street=None
):
    return preflop.varied_open_to(
        raise_to, share, bb, shown, stack, depth, why=why, street_call=street
    )


class TestVariedOpenTo(unittest.TestCase):
    def test_real_sb_open_grows_up_to_a_fifth_in_tenths_of_a_blind(self):
        self.assertEqual(varied(3000, 0.0), 3000)
        self.assertEqual(varied(3000, 0.5), 3300)
        self.assertEqual(varied(3000, 0.37), 3200)
        self.assertEqual(varied(3000, 0.999), 3550)

    def test_real_loose_callers_open_of_five_blinds_stays_within_six(self):
        self.assertEqual(varied(2500, 0.999, stack=93750, depth=48950), 2950)
        self.assertEqual(varied(2500, 0.5, stack=93750, depth=48950), 2750)

    def test_a_raised_pot_keeps_the_planned_size(self):
        self.assertEqual(varied(3000, 0.5, shown=30100), 3000)
        self.assertEqual(varied(3000, 0.5, shown=501), 3000)

    def test_real_three_bet_over_a_limp_keeps_its_size(self):
        self.assertEqual(
            varied(8000, 0.5, 1000, 1000, 149500, 56545, why="AKo BB 3bet"), 8000
        )
        self.assertEqual(varied(3000, 0.5, why="QQ CO 4bet"), 3000)

    def test_a_raised_journal_level_keeps_the_planned_size(self):
        self.assertEqual(varied(3000, 0.5, street=1500), 3000)
        self.assertEqual(varied(3000, 0.5, street=500), 3300)

    def test_an_unread_amount_keeps_the_planned_size(self):
        for kwargs in (
            dict(stack=None),
            dict(stack=0),
            dict(shown=None),
            dict(bb=None),
        ):
            with self.subTest(**kwargs):
                self.assertEqual(varied(3000, 0.5, **kwargs), 3000)

    def test_a_share_outside_zero_to_one_keeps_the_planned_size(self):
        for share in (-0.1, 1.0, 2.0, None):
            with self.subTest(share=share):
                self.assertEqual(varied(3000, share), 3000)

    def test_the_grown_size_keeps_four_times_its_room_in_stack_and_depth(self):
        self.assertEqual(varied(2500, 0.5, depth=2976), 2500)
        self.assertEqual(varied(3000, 0.5, stack=13199), 3000)
        self.assertEqual(varied(3000, 0.5, stack=13200), 3300)
        self.assertEqual(varied(3000, 0.5, depth=13199), 3000)
        self.assertEqual(varied(3000, 0.5, depth=13200), 3300)

    def test_any_panel_choice_stays_under_half_a_short_depth(self):
        self.assertEqual(varied(3000, 0.5, 1000, 1000, 99000, 6950), 3000)
        self.assertEqual(varied(7000, 0.93, 1000, 1000, 99000, 16600), 7000)
        self.assertEqual(varied(7000, 0.93, 1000, 1000, 99000, 33200), 8300)

    def test_an_unread_depth_keeps_the_planned_size(self):
        self.assertEqual(varied(3000, 0.999, depth=None), 3000)
        self.assertEqual(varied(6000, 0.5, 1000, 1000, 99000, None), 6000)


class TestOpenScaleReadsThePlannedOpen(unittest.TestCase):
    def test_real_three_bet_over_our_loose_callers_open(self):
        self.assertAlmostEqual(
            preflop.open_scale(15300, 10275, 1000, 5000), 5025 / 3000
        )
        grown = (5000, 5800, 5800)
        self.assertEqual(preflop.open_scale(16100, 10275, 1000, 5000), 1.0)
        self.assertAlmostEqual(
            preflop.open_scale(16100, 10275, 1000, 5000, grown), 5000 / 3000
        )

    def test_slider_overshoot_of_the_grown_open_keeps_the_scale(self):
        grown = (5000, 5811, 6195)
        self.assertAlmostEqual(
            preflop.open_scale(16445, 10275, 1000, 5000, grown), 5000 / 3000
        )

    def test_real_plain_open_grown_into_the_pot_preset_scales_as_three_blinds(self):
        self.assertEqual(preflop.open_scale(9750, 6755, 1000), 1.0)
        self.assertAlmostEqual(preflop.open_scale(10255, 6755, 1000), 3500 / 3000)
        self.assertEqual(
            preflop.open_scale(10255, 6755, 1000, None, (3000, 3500, 3500)), 1.0
        )

    def test_an_allin_capped_by_our_stack_is_not_rescaled(self):
        grown = (5000, 5713, 6090)
        capped = dict(pots=dict(known=True, call_cost=6900, street_call=7300))
        self.assertAlmostEqual(
            preflop.open_scale(13100, 6900, 1000, 5000, grown), 5000 / 3000
        )
        self.assertEqual(
            preflop.open_scale(13100, 6900, 1000, 5000, grown, capped), 1.0
        )
        paid = dict(pots=dict(known=True, call_cost=7300, street_call=7300))
        self.assertAlmostEqual(
            preflop.open_scale(13100, 7300, 1000, 5000, grown, paid), 5000 / 3000
        )

    def test_a_bet_far_from_the_sent_size_is_not_rescaled(self):
        self.assertAlmostEqual(
            preflop.open_scale(10050, 6650, 1000, None, (3000, 4400, 4400)),
            3400 / 3000,
        )


def decide(session, hole, call, info, bb, pos, ctx, eff):
    return turn_policies.decide(
        session,
        Settings(),
        SimpleNamespace(),
        hole,
        [],
        call,
        bb,
        info,
        displayed=(),
        pos=pos,
        size=5,
        table_context=([], {}, ["TL", "TR", "BL", "BR"], eff),
        history_hand=None,
        ctx=ctx,
        villain_info={},
        call_unread=False,
        pot_unread=False,
    )


def sb_open_context():
    return dict(
        eff=None,
        eff_low=73701,
        hero_stack_low=99650,
        four_bet_current=False,
        table_read={"vpip": 0.44, "known": 1, "nit": False, "loose": 0, "reg": False},
    )


class TestDecisionVariation(unittest.TestCase):
    def setUp(self):
        self.info = {"pot": 1745, "call": 500}

    def test_real_sb_open_sends_the_grown_size_and_keeps_the_planned_one(self):
        session = SessionState()
        session.size_rng = FixedShare(0.5)
        session.hand.depth_low = 73701
        decision = decide(
            session, ["As", "Ts"], 250, self.info, 500, "SB", sb_open_context(), None
        )
        self.assertEqual((decision.action, decision.why), ("raise", "ATs SB"))
        self.assertEqual((decision.amount, decision.base_amount), (3300, 3000))

    def test_a_raised_level_in_the_pot_ledger_keeps_the_planned_size(self):
        for owed, expected in ((1500, (3000, None)), (250, (3300, 3000))):
            with self.subTest(owed=owed):
                session = SessionState()
                session.size_rng = FixedShare(0.5)
                session.hand.depth_low = 73701
                ctx = dict(sb_open_context(), pots=dict(known=True, street_call=owed))
                decision = decide(
                    session, ["As", "Ts"], 250, self.info, 500, "SB", ctx, None
                )
                self.assertEqual(decision.action, "raise")
                self.assertEqual((decision.amount, decision.base_amount), expected)

    def test_without_a_size_generator_the_decision_is_unchanged(self):
        decision = decide(
            SessionState(),
            ["As", "Ts"],
            250,
            self.info,
            500,
            "SB",
            sb_open_context(),
            None,
        )
        self.assertEqual((decision.amount, decision.base_amount), (3000, None))

    def test_a_three_bet_keeps_its_size(self):
        session = SessionState()
        session.size_rng = FixedShare(0.5)
        ctx = dict(
            eff=15000,
            eff_low=None,
            hero_stack_low=15000,
            single_raise=True,
            four_bet_current=False,
        )
        decision = decide(
            session,
            ["Ah", "Kh"],
            1750,
            {"pot": 4245, "call": 1750},
            500,
            "BTN",
            ctx,
            15000,
        )
        self.assertEqual(decision.action, "raise")
        self.assertIsNone(decision.base_amount)
        self.assertEqual(decision.amount, 7500)

    def test_the_journal_records_both_sizes(self):
        session = SessionState()
        session.size_rng = FixedShare(0.5)
        session.hand.depth_low = 73701
        decision = decide(
            session, ["As", "Ts"], 250, self.info, 500, "SB", sb_open_context(), None
        )
        emitted = []
        with mock.patch.object(
            events, "emit_history", lambda s, kind, **f: emitted.append((kind, f))
        ):
            turn_reporting.record(
                session,
                Settings(),
                ["As", "Ts"],
                [],
                250,
                500,
                dict(self.info, items=[], buttons=[]),
                decision,
                position=("SB", 4, 5),
                eff=None,
                opp=3,
                ctx=dict(
                    sb_open_context(), villain=None, **{k: None for k in _REPORT_KEYS}
                ),
                villain_info={"reason": None},
                equity_result=None,
                money_note="",
            )
        fields = next(f for kind, f in emitted if kind == "decision")
        self.assertEqual((fields["requested_to"], fields["base_to"]), (3300, 3000))


_REPORT_KEYS = (
    "limped_preflop",
    "small_pair_limp",
    "stack_bound",
    "raise_allin_proof",
    "raise_allin_kinds",
)


class History:
    def __init__(self, events):
        self.key = 0
        self.hand = SimpleNamespace(events=events)


def sent(requested, low, high, preset="slider"):
    return dict(
        type="input_sent",
        action="raise",
        requested_to=requested,
        actual_to=requested if preset == "slider" else low,
        min_actual_to=low,
        max_actual_to=high,
        preset=preset,
    )


class TestExecutionKeepsThePlannedOpen(unittest.TestCase):
    def run_open(self, why, amount, base, events=None):
        session = SessionState()
        if events is not None:
            session.history = History(events)
        decision = turn_policies.TurnDecision("raise", why, amount, base_amount=base)
        with (
            mock.patch.object(
                actions, "do_raise", return_value=f"raised via slider to {amount}"
            ) as do_raise,
            mock.patch.object(turn_execution.time, "sleep") as sleep,
        ):
            turn_execution.execute(
                session,
                Settings(),
                (),
                ["As", "Ts"],
                [],
                {"pot": 750, "call": 500},
                decision,
                button="right",
                final="raise",
                call=500,
                bb=500,
                eff=48950,
                raise_checks_freshness=False,
                float_applied=False,
            )
        self.assertLessEqual(sleep.call_count, 1)
        return session, do_raise

    def test_real_loose_callers_open_sends_the_grown_size(self):
        session, do_raise = self.run_open("ATs CO loose callers", 2750, 2500)
        self.assertEqual(do_raise.call_args.args[1], 2750)
        self.assertEqual(session.hand.open_to, 2500)
        self.assertEqual(session.hand.open_varied, (2500, 2750, 2750))

    def test_the_variation_keeps_the_delivered_bounds(self):
        events = [sent(1500, 1500, 1500, "plus2"), sent(2750, 2713, 2888)]
        session, _ = self.run_open("ATs CO loose callers", 2750, 2500, events)
        self.assertEqual(session.hand.open_varied, (2500, 2713, 2888))
        events = [sent(1650, 1750, 1750, "pot")]
        session, _ = self.run_open("KJs CO", 1650, 1500, events)
        self.assertEqual(session.hand.open_varied, (1500, 1750, 1750))

    def test_a_panel_fallback_to_the_planned_size_records_no_variation(self):
        events = [
            dict(type="decision", action="raise", requested_to=1900),
            dict(type="input_sent", action="open_raise_panel"),
            dict(type="raise_size_fallback", requested_to=1900, fallback_to=1750),
            sent(1750, 1500, 1500, "plus2"),
        ]
        session, _ = self.run_open("AQs CO loose table", 1900, 1750, events)
        self.assertEqual(session.hand.open_to, 1750)
        self.assertIsNone(session.hand.open_varied)

    def test_a_fallback_of_an_earlier_decision_does_not_count(self):
        events = [
            dict(type="raise_size_fallback", requested_to=3800, fallback_to=3500),
            dict(type="decision", action="raise", requested_to=2750),
            sent(2750, 2713, 2888),
        ]
        session, _ = self.run_open("ATs CO loose callers", 2750, 2500, events)
        self.assertEqual(session.hand.open_varied, (2500, 2713, 2888))

    def test_a_grown_open_falls_back_to_the_planned_size_on_the_panel(self):
        _, do_raise = self.run_open("ATs CO loose callers", 2750, 2500)
        self.assertEqual(do_raise.call_args.kwargs["fallback_to"], 2500)
        self.assertEqual(do_raise.call_args.kwargs["minimum_amount"], 2500)

    def test_a_grown_loose_table_open_stays_a_sized_open(self):
        session, _ = self.run_open("KQo CO loose table", 2100, 1750)
        self.assertEqual(session.hand.open_to, 1750)
        self.assertEqual(session.hand.open_varied, (1750, 2100, 2100))

    def test_an_unvaried_open_records_no_variation(self):
        session, do_raise = self.run_open("ATs CO loose callers", 2500, None)
        self.assertEqual(session.hand.open_to, 2500)
        self.assertIsNone(session.hand.open_varied)
        self.assertNotIn("fallback_to", do_raise.call_args.kwargs)
        self.assertEqual(do_raise.call_args.kwargs["minimum_amount"], 500)

    def test_the_three_bet_answer_receives_the_variation(self):
        ctx = dict(
            eff=99000,
            hero_open_to=5000,
            hero_open_varied=(5000, 5800, 5800),
            shown_call=16100,
        )
        with mock.patch.object(preflop, "open_scale", return_value=1.0) as scale:
            preflop.preflop(
                ["Qs", "Ts"], 10275, 1000, "CO", 5, 26350, dict(ctx, aggressor=True)
            )
        self.assertEqual(scale.call_args.args[3:5], (5000, (5000, 5800, 5800)))


if __name__ == "__main__":
    unittest.main()
