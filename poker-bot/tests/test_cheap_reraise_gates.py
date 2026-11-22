"""2026-11-22: strong hands call a cheap re-raise without the 15-calls depth gate; refusals are
named for the decision journal (strategy.cheap_reraise_diagnosis)."""

import unittest
from unittest import mock

from pokerbot.engine import loop
from pokerbot.poker import strategy as st
from tests import test_cbet_runtime
from tests.test_preflop_5max import history
from tests.test_unproven_cheap_reraise import KJ, KJ_EVENTS

# 20.11 23:20 KcQc MP, scaled to bb = 100: our open 300 re-raised to 500, a 200 call at 14%,
# 13.5 calls behind (eff_low 2700); one player still to act.
KQ_RAISES = [("ME", 300), ("BL", 500)]
KQ_POT = 1200


def reraise(hole, eff=2700, raises=KQ_RAISES, events=None, **ctx):
    context = dict(
        aggressor=True,
        eff=None,
        eff_low=eff,
        live_behind=1,
        shown_call=500,  # the re-raise total on the Call label: our 300 plus the 200 call
        history_events=history("MP", raises) if events is None else events,
    )
    context.update(ctx)
    return st.preflop(hole, 200, 100, "MP", 5, KQ_POT, context)


class CheapReraiseGatesTest(unittest.TestCase):
    def test_kqs_with_13_calls_behind_now_calls(self):
        action, why, _ = reraise(["Kc", "Qc"])
        self.assertEqual(action, "call", why)
        self.assertIn("vs cheap reraise price14%", why)
        # Same with nobody behind.
        self.assertEqual(reraise(["Kc", "Qc"], live_behind=0)[0], "call")

    def test_speculative_hands_keep_the_depth_gate(self):
        # KQo is "any hand we opened", not the strong part: still needs 15 calls behind.
        self.assertEqual(reraise(["Kc", "Qd"], live_behind=0)[0], "fold")
        self.assertEqual(reraise(["Kc", "Qd"], eff=20000, live_behind=0)[0], "call")
        # T9s (21.11 02:43, 11.8 calls) and ATo (16.11 03:49, 9.6 calls) stay folds.
        self.assertEqual(reraise(["Tc", "9c"], live_behind=0)[0], "fold")

    def test_short_re_raiser_no_longer_blocks_strong_hands(self):
        short = history("MP", KQ_RAISES, stacks={"BL": 2000})  # 1500 behind < 15 calls
        self.assertEqual(reraise(["Kc", "Qc"], eff=20000, events=short)[0], "call")
        self.assertEqual(
            reraise(["Kc", "Qd"], eff=20000, events=short, live_behind=0)[0], "fold"
        )

    def test_unknown_depth_and_all_in_still_fold(self):
        self.assertEqual(reraise(["Kc", "Qc"], eff=None)[0], "fold")
        allin = history("MP", KQ_RAISES, badge="BL")
        self.assertEqual(reraise(["Kc", "Qc"], events=allin)[0], "fold")
        self.assertEqual(reraise(["Kc", "Qc"], villain_allin=True)[0], "fold")
        self.assertEqual(reraise(["Kc", "Qc"], villain="nit")[0], "fold")

    def test_unproven_branch_skips_the_depth_gate_for_strong_hands(self):
        # The 18.11 KsJs journal with a shallow read depth: AQo (strong) calls, KJs does not.
        shallow = dict(KJ, eff=40000)  # 12.3 calls of 3245
        action, why, _ = st.preflop(["Ah", "Qd"], 3245, 500, "SB", 5, 12650, shallow)
        self.assertEqual(action, "call", why)
        self.assertIn("cheap unproven reraise", why)
        self.assertEqual(
            st.preflop(["Ks", "Js"], 3245, 500, "SB", 5, 12650, shallow)[0], "fold"
        )

    def test_diagnosis_names_the_refusing_gate(self):
        hole = ["Kc", "Qd"]
        ctx = dict(
            aggressor=True,
            eff_low=2700,
            live_behind=0,
            history_events=history("MP", KQ_RAISES),
        )
        self.assertEqual(
            st.cheap_reraise_diagnosis(hole, 200, KQ_POT, 100, ctx),
            dict(proven="depth_calls", unproven="hero_bet_unread"),
        )
        self.assertEqual(
            st.cheap_reraise_diagnosis(
                hole, 200, KQ_POT, 100, dict(ctx, history_events=())
            )["proven"],
            "no_proven_reraise",
        )
        self.assertEqual(
            st.cheap_reraise_diagnosis(
                ["Ks", "Js"], 3245, 12650, 500, dict(KJ, live_behind=1)
            ),
            dict(proven="no_proven_reraise", unproven="live_behind"),
        )
        self.assertEqual(
            st.cheap_reraise_diagnosis(
                ["Ks", "Js"], 3245, 12650, 500, dict(KJ, all_in_signal=True)
            )["unproven"],
            "all_in_signal",
        )
        # A call that goes through reports no refusal.
        self.assertEqual(
            st.cheap_reraise_diagnosis(["Ks", "Js"], 3245, 12650, 500, KJ)["unproven"],
            None,
        )
        self.assertTrue(KJ_EVENTS)


class DecisionJournalTest(unittest.TestCase):
    """Step 0 (2026-11-22): the decision row keeps the inputs of the re-raise rules and, for a
    preflop fold after our raise, which gate of each cheap re-raise call refused."""

    def run_turn(self, *args, **kwargs):
        # The shared runner fakes the screen without pixels: a preflop frame samples the felt.
        with (
            mock.patch.object(loop.table, "non_table_share", return_value=0.0),
            mock.patch.object(loop.table, "dealer_seat", return_value="ME"),
            mock.patch.object(loop.table, "table_layout", return_value=None),
        ):
            return test_cbet_runtime.TestCbetRuntime.run_turn(self, *args, **kwargs)

    def test_preflop_fold_after_our_raise_names_the_gates(self):
        rows, _, _, _ = self.run_turn(
            ["Kc", "Qd"],
            board_cards=[],
            facing_bet=True,
            baseline_decision=("fold", "KQo MP", 0),
            aggressor=True,
        )
        decision = next(r for r in rows if r["type"] == "decision")
        self.assertIs(decision["aggressor"], True)
        self.assertEqual(decision["shown_call"], 100)
        for key in ("opponents", "live_behind", "villain_allin", "all_in_signal"):
            self.assertIn(key, decision)
        gate = decision["reraise_gate"]
        self.assertEqual(set(gate), {"proven", "unproven"})
        self.assertIsInstance(gate["proven"], str)

    def test_other_decisions_carry_no_gate(self):
        rows, _, _, _ = self.run_turn(
            ["Kc", "Qd"],
            board_cards=[],
            facing_bet=True,
            baseline_decision=("call", "KQo MP", 0),
            aggressor=True,
        )
        self.assertIsNone(
            next(r for r in rows if r["type"] == "decision")["reraise_gate"]
        )
        rows, _, _, _ = self.run_turn(
            facing_bet=True, baseline_decision=("fold", "x", 0)
        )
        self.assertIsNone(
            next(r for r in rows if r["type"] == "decision")["reraise_gate"]
        )


if __name__ == "__main__":
    unittest.main()
