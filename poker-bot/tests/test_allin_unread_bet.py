"""2026-11-22 holes 1 and 2.

1. An all-in whose own bet is unread is proven by the Call label: RST prints the total to call
   (our street bet plus the debt). 21.11 00:20 KhQc CO folded 655 into 2955 (18%) to BR's 8 BB
   shove with the badge on and the bet unread: no all-in rule could see it.
2. The unproven cheap re-raise call also runs when the journal proves our single re-raise but
   not the re-raiser's stack or seat order (before, any proof switched the branch off).
"""

import unittest
from copy import deepcopy
from types import SimpleNamespace
from unittest import mock

from pokerbot.engine import tracking
from pokerbot.poker import strategy as st
from tests.test_preflop_5max import history

# The 21.11 00:20 frame (bb 200): our 1000 raise, BR all-in with the bet unread, the rest folded.
KQ_RAW = {
    "TL": dict(bet=100, bet_step=1, cards=False, badge="fold", stack=None),
    "TR": dict(bet=200, bet_step=1, cards=False, badge="fold", stack=None),
    "BR": dict(bet=None, bet_step=0, cards=True, badge="allin", stack=0),
    "ME": dict(
        bet=1000, bet_step=10, cards=True, badge=None, stack=37200, stack_step=100
    ),
    "BL": dict(bet=0, bet_step=1, cards=False, badge="fold", stack=None),
}
# Call 1650 on the button: our 1000 plus the 650 debt (the real frame showed a 655 increment).
KQ_SHOWN = (1650, 1)


KQ_POT = (2955, 1)  # the read pot holds 100 + 200 + 1650 + 995..1009 + 0


def values(raw=None, call=650, shown=KQ_SHOWN):
    return tracking.allin_call_values(
        KQ_RAW if raw is None else raw, call, 200, shown=shown, pot=KQ_POT, preflop=True
    )


class UnreadAllInBetTest(unittest.TestCase):
    def test_the_call_label_proves_the_unread_shove(self):
        result = values()
        self.assertTrue(result["villain_allin"])
        self.assertTrue(result["allin_badge_max"])
        self.assertEqual(result["live_behind"], 0)
        # Owed: the label's total less our bet's lower bound (995 for a 10-step 1000).
        self.assertEqual(result["owed_high"], 1650 - 995)

    def test_without_the_label_nothing_changes(self):
        result = values(shown=None)
        self.assertFalse(result["villain_allin"])
        self.assertFalse(result["allin_badge_max"])
        self.assertIsNone(result["owed_high"])

    def test_a_rounded_label_keeps_its_bounds(self):
        # "1.65K": 1645-1659 at step 10 (amounts.bounds: rounding or truncation), still above
        # every other bet; our 10-step 1000 is 995-1009.
        result = values(shown=(1650, 10))
        self.assertTrue(result["villain_allin"])
        self.assertEqual(result["owed_high"], 1659 - 995)

    def test_no_proof_when_doubt_remains(self):
        # Two unread live bets: which one holds the top is unknown.
        two = deepcopy(KQ_RAW)
        two["BL"].update(bet=None, bet_step=0, cards=True, badge=None, stack=4000)
        # The unread bet without the badge is not an all-in.
        no_badge = deepcopy(KQ_RAW)
        no_badge["BR"].update(badge=None, stack=1450)
        # Another bet reaches the label: the unread seat may not hold the top bet.
        reached = deepcopy(KQ_RAW)
        reached["BL"].update(bet=1650, cards=True, badge=None, stack=3000)
        # Our stack does not cover the debt: a capped label hides a bigger shove.
        capped = deepcopy(KQ_RAW)
        capped["ME"].update(stack=600)
        for name, raw in (
            ("two", two),
            ("no_badge", no_badge),
            ("reached", reached),
            ("capped", capped),
        ):
            with self.subTest(name):
                result = values(raw)
                self.assertFalse(result["villain_allin"])
                self.assertFalse(result["allin_badge_max"])
        # A label below our own bet is no total to call.
        self.assertFalse(values(shown=(900, 1))["villain_allin"])

    def test_context_passes_the_label_through(self):
        screen = SimpleNamespace(_bot_call_seats=KQ_RAW)
        with mock.patch.object(tracking, "villain_kind", return_value=None):
            result = tracking.allin_call_context(
                SimpleNamespace(),
                screen,
                650,
                200,
                shown=KQ_SHOWN,
                pot=KQ_POT,
                preflop=True,
            )
        self.assertTrue(result["villain_allin"])

    def test_kqo_calls_the_proven_short_shove(self):
        ctx = dict(values(), aggressor=True, opponents=1, eff_low=1450, shown_call=1650)
        action, why, _ = st.preflop(["Kh", "Qc"], 655, 200, "CO", 5, 2955, ctx)
        self.assertEqual(action, "call", why)


class UnprovenFallbackTest(unittest.TestCase):
    """bb 100: our 300 open re-raised to 500 by BL, a 200 call at 13%."""

    def preflop(self, hole, events, **ctx):
        context = dict(
            aggressor=True,
            eff=20000,
            live_behind=0,
            shown_call=500,
            history_events=events,
        )
        context.update(ctx)
        return st.preflop(hole, 200, 100, "MP", 5, 1300, context)

    def test_unread_re_raiser_stack_falls_back_to_the_unproven_call(self):
        events = history("MP", [("ME", 300), ("BL", 500)], stacks={"BL": None})
        action, why, _ = self.preflop(["Kh", "Qd"], events)
        self.assertEqual(action, "call", why)
        self.assertIn("cheap unproven reraise", why)
        gate = st.cheap_reraise_diagnosis(
            ["Kh", "Qd"],
            200,
            1300,
            100,
            dict(
                aggressor=True,
                eff=20000,
                live_behind=0,
                shown_call=500,
                history_events=events,
            ),
        )
        self.assertEqual(gate, dict(proven="no_proven_reraise", unproven=None))

    def test_proven_refusals_stay(self):
        raises = [("ME", 300), ("BL", 500)]
        # A known short re-raiser keeps the 15-calls gate for KQo (not the strong part).
        short = history("MP", raises, stacks={"BL": 2000})
        self.assertEqual(self.preflop(["Kh", "Qd"], short)[0], "fold")
        # The re-raiser all-in by badge, even with his stack unread.
        allin = history("MP", raises, stacks={"BL": None}, badge="BL")
        self.assertEqual(self.preflop(["Kh", "Qd"], allin)[0], "fold")
        # A 4-bet after our 3-bet is never the unproven re-raise.
        four = history("BTN", [("TR", 300), ("ME", 900), ("TR", 2000)])
        self.assertEqual(
            st.preflop(
                ["Kh", "Qd"],
                1100,
                100,
                "BTN",
                5,
                3050,
                dict(
                    aggressor=True,
                    eff=50000,
                    live_behind=0,
                    shown_call=2000,
                    history_events=four,
                ),
            )[0],
            "fold",
        )
        # Someone still to act.
        unread = history("MP", raises, stacks={"BL": None})
        self.assertEqual(self.preflop(["Kh", "Qd"], unread, live_behind=1)[0], "fold")


class ReviewFindingsTest(unittest.TestCase):
    """Review of 0c82d30 (2026-11-22)."""

    # bb 100: we posted the BB, SB 50, BR shoved 1300 with the bet unread; the label reads
    # "Call 300" for the true 1300 (a 200 increment instead of 1200).
    RAW = {
        "BR": dict(bet=None, bet_step=0, cards=True, badge="allin", stack=0),
        "TL": dict(bet=50, bet_step=1, cards=False, badge="fold", stack=4000),
        "ME": dict(
            bet=100, bet_step=1, cards=True, badge=None, stack=20000, stack_step=1
        ),
    }

    def test_label_debt_never_settles_a_call_mismatch(self):
        # The misread label agrees with a pot read as 450 too; the ledger still disagrees.
        result = tracking.allin_call_values(
            self.RAW, 200, 100, shown=(300, 1), pot=(450, 1), preflop=True
        )
        self.assertTrue(result["villain_allin"])  # the all-in rules still see the shove
        ctx = dict(
            result,
            pots=dict(known=False, reasons=["call_mismatch"]),
            shown_call=300,
            hero_stack_low=20000,
            eff=20000,
        )
        # 200 into 2400 looks like 7.7%: the ledger disagrees and only the label backs the price.
        self.assertIsNone(st.cheap_call_price(200, 2400, ctx))
        self.assertEqual(
            st.preflop(["7c", "2d"], 200, 100, "BB", 5, 2400, ctx)[0], "fold"
        )

    def test_a_bet_or_own_stack_conflict_disables_the_label_proof(self):
        for reason in ("ME:bet:display_mismatch", "ME:stack:display_mismatch"):
            with self.subTest(reason):
                screen = SimpleNamespace(
                    _bot_call_seats=KQ_RAW, _bot_call_conflicts=[reason]
                )
                with mock.patch.object(tracking, "villain_kind", return_value=None):
                    result = tracking.allin_call_context(
                        SimpleNamespace(),
                        screen,
                        650,
                        200,
                        shown=KQ_SHOWN,
                        pot=KQ_POT,
                        preflop=True,
                    )
                self.assertFalse(result["villain_allin"])
                self.assertFalse(result["allin_badge_max"])
                self.assertFalse(result["owed_from_label"])

    def test_fallback_keeps_a_known_short_re_raiser(self):
        raises = [("ME", 300), ("BL", 500)]
        # The helper's journal keeps the stack after the raise: 2900 is 29 BB behind, under the
        # 15 calls (30 BB) of the 2 BB increment; 20000 is deep.
        for stack, expected in ((2900, "fold"), (20000, "call")):
            with self.subTest(stack=stack):
                events = history("MP", raises, stacks={"BL": stack})
                for event in events:
                    if event["type"] == "snapshot":
                        event["dealer"] = None  # the seat order is unread
                action, why, _ = st.preflop(
                    ["Kh", "Qd"],
                    200,
                    100,
                    "MP",
                    5,
                    1300,
                    dict(
                        aggressor=True,
                        eff=20000,
                        live_behind=0,
                        shown_call=500,
                        history_events=events,
                    ),
                )
                self.assertEqual(action, expected, why)


class ReviewRound2Test(unittest.TestCase):
    """Second review of the label proof (2026-11-22)."""

    POT = (2955, 1)  # 21.11 00:20: 100 + 200 + 1655 + 1000 + 0 on the table

    def label(self, raw=None, shown=KQ_SHOWN, pot=POT, preflop=True):
        return tracking.allin_call_values(
            KQ_RAW if raw is None else raw,
            650,
            200,
            shown=shown,
            pot=pot,
            preflop=preflop,
        )

    def test_the_real_frame_still_proves(self):
        result = self.label(shown=(1655, 1))
        self.assertTrue(result["villain_allin"])
        self.assertTrue(result["owed_from_label"])

    def test_an_ocr_conflict_is_not_an_unread_bet(self):
        from pokerbot.adapters.vision import table

        cx, cy = 500 * table.layout.K, 1500 * table.layout.K

        def token(text, x):
            return dict(t=text, c=1.0, x=int(cx + x - 20), y=int(cy - 170), w=40, h=20)

        record = table._seat_precision(
            [token("1650", -60), token("2500", 60)], 500, 1500, None, 3000
        )
        self.assertIsNone(record["bet"])
        self.assertTrue(record["bet_conflict"])
        unread = table._seat_precision([], 500, 1500, None, 3000)
        self.assertIsNone(unread["bet"])
        self.assertFalse(unread["bet_conflict"])
        disputed = deepcopy(KQ_RAW)
        disputed["BR"]["bet_conflict"] = True
        self.assertFalse(self.label(disputed, shown=(1655, 1))["villain_allin"])

    def test_the_pot_must_hold_the_label_total(self):
        # bb 100, SB 50 folded, we posted 100, the shove of 1800 unread, the label misread "Call 800":
        # the exact pot 1950 refutes 50 + 100 + 800 = 950.
        raw = {
            "BR": dict(bet=None, bet_step=0, cards=True, badge="allin", stack=0),
            "TL": dict(bet=50, bet_step=1, cards=False, badge="fold", stack=4000),
            "ME": dict(
                bet=100, bet_step=1, cards=True, badge=None, stack=20000, stack_step=1
            ),
        }
        refuted = tracking.allin_call_values(
            raw, 700, 100, shown=(800, 1), pot=(1950, 1), preflop=True
        )
        self.assertFalse(refuted["villain_allin"])
        held = tracking.allin_call_values(
            raw, 1700, 100, shown=(1800, 1), pot=(1950, 1), preflop=True
        )
        self.assertTrue(held["villain_allin"])
        # An unread pot or a later street proves nothing.
        for kwargs in (
            dict(pot=None, preflop=True),
            dict(pot=(1950, 1), preflop=False),
        ):
            with self.subTest(**kwargs):
                self.assertFalse(
                    tracking.allin_call_values(
                        raw, 1700, 100, shown=(1800, 1), **kwargs
                    )["villain_allin"]
                )

    def test_every_other_bet_must_be_read(self):
        # A seat without visible card backs, no fold badge and an unread bet may hold the top.
        hidden = deepcopy(KQ_RAW)
        hidden["BL"].update(bet=None, bet_step=0, cards=None, badge=None, stack=4000)
        self.assertFalse(self.label(hidden, shown=(1655, 1))["villain_allin"])

    def test_a_read_short_stack_beside_a_rounded_bet_keeps_the_veto(self):
        # The re-raiser shows 5 chips behind next to a 5K bet at step 10: _chips_behind cannot
        # subtract the bet's spread, but 5 behind is read and short.
        events = history("MP", [("ME", 300), ("BL", 500)], stacks={"BL": 5})
        for event in events:
            if event["type"] == "snapshot":
                event["dealer"] = None
                event["seats"]["BL"].update(
                    bet_step=10 if event["seats"]["BL"]["bet"] else 1
                )
        action, why, _ = st.preflop(
            ["Kh", "Qd"],
            200,
            100,
            "MP",
            5,
            1300,
            dict(
                aggressor=True,
                eff=None,
                live_behind=0,
                shown_call=500,
                history_events=events,
            ),
        )
        self.assertEqual(action, "fold", why)


class LoopPassesTheLabelTest(unittest.TestCase):
    def test_turn_step_gives_the_call_label_to_the_all_in_context(self):
        from tests.test_cheap_reraise_gates import DecisionJournalTest

        runner = DecisionJournalTest("test_other_decisions_carry_no_gate")
        with mock.patch.object(
            tracking, "allin_call_context", wraps=tracking.allin_call_context
        ) as context:
            runner.run_turn(
                ["Kc", "Qd"],
                board_cards=[],
                facing_bet=True,
                baseline_decision=("fold", "KQo CO", 0),
            )
        self.assertEqual(context.call_args.kwargs["shown"], (100, 1))
        self.assertTrue(context.call_args.kwargs["preflop"])
        self.assertEqual(context.call_args.kwargs["pot"][0], 3000)


if __name__ == "__main__":
    unittest.main()
