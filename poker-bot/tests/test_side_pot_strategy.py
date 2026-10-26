"""Approved decision changes use eligible pots; ordinary decisions keep their original inputs."""

import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pokerbot.adapters import journal as journal_adapter
from pokerbot.cli import history as history_cli
from pokerbot.poker import history, pots, strategy
from tests.test_pots import snapshot


def exact_context():
    return pots.call_context(
        {"A": 100, "ME": 100, "B": 500, "C": 500},
        {"A": 0, "ME": 0, "B": 400, "C": 400},
        {"A": 0, "ME": 100, "B": 0, "C": 0},
        set(),
        "ME",
        400,
        {"A", "B", "C"},
    )


class TestSidePotStrategy(unittest.TestCase):
    def test_inaccessible_deep_side_pot_does_not_make_gutshot_call_profitable(self):
        # 98 gutshot without overcards: 4 outs.
        args = (["9d", "8c"], ["Qh", "Jh", "2c", "7s"], 100, 1200, 10)
        self.assertEqual(strategy.decide(*args)[0], "call")
        self.assertEqual(
            strategy.decide(*args, ctx={"pots": exact_context()})[0], "fold"
        )

    def test_unknown_required_context_falls_back_to_displayed_amounts(self):
        # Rounded K/M stacks rarely prove side pots: a set must not fold to an all-in.
        unknown = {"required": True, "known": False, "reasons": ["late_start"]}
        args = (["As", "Ad"], ["Ac", "7d", "2s"], 100, 1000, 10)
        self.assertEqual(
            strategy.decide(*args, ctx={"pots": unknown}), strategy.decide(*args)
        )

    def test_live_aces_call_an_all_in_with_unknown_side_pots(self):
        # 14:56:36 AA CO at 1K/2K: raised to 9K, faced an 80.5K all-in and folded as side_pot_unknown.
        unknown = {
            "required": True,
            "known": False,
            "reasons": [
                "call_mismatch",
                "contributions_unknown",
                "initial_pot_rounded",
            ],
        }
        action, why, _ = strategy.decide(
            ["Ad", "Ac"],
            [],
            80500,
            99500,
            2000,
            "CO",
            5,
            True,
            2,
            ctx={"pots": unknown},
        )
        self.assertEqual(action, "call")
        self.assertIn("vs big raise", why)

    def test_unknown_required_context_chooses_free_check(self):
        r = strategy.decide(
            ["As", "Ad"],
            ["Ac", "7d", "2s"],
            0,
            1000,
            10,
            ctx={
                "pots": {"required": True, "known": False, "reasons": ["pot_mismatch"]}
            },
        )
        self.assertEqual(
            r, strategy.decide(["As", "Ad"], ["Ac", "7d", "2s"], 0, 1000, 10)
        )

    def test_ordinary_unknown_accounting_does_not_change_old_decision(self):
        args = (["Ah", "Kd"], ["Qh", "Jh", "2c", "7s"], 100, 1200, 10)
        self.assertEqual(
            strategy.decide(*args),
            strategy.decide(*args, ctx={"pots": {"required": False, "known": False}}),
        )

    def test_short_call_uses_actual_cost_and_accessible_bank(self):
        with mock.patch.object(
            strategy, "postflop", return_value=("call", "test", 0)
        ) as post:
            strategy.decide(
                ["As", "Ad"],
                ["Ac", "7d", "2s"],
                400,
                1200,
                10,
                ctx={"pots": exact_context()},
            )
        self.assertEqual(post.call_args.args[2:4], (100, 600))

    def test_short_all_in_call_does_not_reclassify_a_raise_as_an_open_push(self):
        money = pots.call_context(
            {"ME": 5, "A": 500},
            {"ME": 5, "A": 500},
            {"ME": 5, "A": 0},
            set(),
            "ME",
            495,
            {"A"},
        )
        for hole in (["Ah", "2h"], ["Kh", "9h"], ["7h", "7s"]):
            with self.subTest(hole=hole):
                self.assertEqual(
                    strategy.decide(
                        hole, [], 495, 505, 10, "SB", ctx={"eff": 10, "pots": money}
                    )[0],
                    "fold",
                )

    def test_capped_call_button_still_faces_a_raise_from_street_obligations(self):
        money = pots.call_context(
            {"ME": 5, "A": 500},
            {"ME": 5, "A": 500},
            {"ME": 5, "A": 0},
            set(),
            "ME",
            5,
            {"A"},
        )
        self.assertEqual(
            strategy.decide(
                ["Ah", "2h"], [], 5, 505, 10, "SB", ctx={"eff": 10, "pots": money}
            )[0],
            "fold",
        )

    def test_premium_reshove_keeps_the_existing_short_call_range(self):
        money = pots.call_context(
            {"ME": 5, "A": 500},
            {"ME": 5, "A": 500},
            {"ME": 5, "A": 0},
            set(),
            "ME",
            495,
            {"A"},
        )
        r = strategy.decide(
            ["Ah", "Kh"], [], 495, 505, 10, "SB", ctx={"eff": 10, "pots": money}
        )
        self.assertEqual(r[0], "allin")
        self.assertIn("reshove", r[1])


class TestSidePotHistory(unittest.TestCase):
    def test_hand_ledger_reads_raw_values_even_when_action_order_is_ambiguous(self):
        h = history.HandHistory("s:1", ["Qd", "Td"])
        h.observe(snapshot({"ME": 0, "A": 0, "B": 0}))
        h.observe(snapshot({"ME": 0, "A": 100, "B": 100}, {"A": 0, "B": 0}))
        self.assertTrue(h.pot_ledger.context(100)["known"])
        self.assertEqual(h.pot_ledger.context(100)["eligible_pot_after_call"], 300)

    def test_new_hand_gets_new_ledger_even_after_file_write_failure(self):
        with tempfile.TemporaryDirectory() as folder:
            j = journal_adapter.Journal(
                folder
            )  # directory cannot be opened as the journal file
            j.observe(1, ["Qd", "Td"], snapshot({"ME": 0, "A": 100}, {"A": 0}))
            first = j.hand.pot_ledger
            self.assertTrue(j.disabled)
            self.assertTrue(first.context(100)["known"])
            j.observe(2, ["Qd", "Td"], snapshot({"ME": 0, "A": 0}))
            self.assertIsNot(j.hand.pot_ledger, first)
            self.assertEqual(
                j.hand.pot_ledger.context(0)["contributions"], {"ME": 0, "A": 0}
            )

    def test_reader_explains_eligible_pot_and_unknown_accounting(self):
        rows = [
            {"type": "pot_context", **exact_context()},
            {
                "type": "pot_context",
                "required": True,
                "known": False,
                "reasons": ["late_start"],
            },
        ]
        text = history_cli.render(rows)
        self.assertIn("700", text)
        self.assertIn("100", text)
        self.assertIn("late_start", text)

    def test_confirmed_return_is_journaled_without_an_invented_negative_action(self):
        h = history.HandHistory("s:1", ["Qd", "Td"])
        h.observe(snapshot({"ME": 50, "A": 100}, {"ME": 0, "A": 0}))
        events = h.observe(snapshot({"ME": 50, "A": 50}, {"ME": 0, "A": 50}, pot=100))
        refunds = [e for e in events if e["type"] == "uncalled_return"]
        self.assertEqual([(e["seat"], e["amount"]) for e in refunds], [("A", 50)])
        self.assertFalse(any(e.get("reason") == "bet_decreased" for e in events))

    def test_new_participant_invalidates_money_but_minor_ocr_variant_does_not(self):
        h = history.HandHistory("s:1", ["Qd", "Td"])
        s = snapshot({"ME": 100, "A": 100}, {"A": 0})
        s["seats"]["A"]["name"] = "Alice"
        h.observe(s)
        s["seats"]["A"]["name"] = "Alice…"
        h.observe(s)
        self.assertTrue(h.pot_ledger.context(0)["known"])
        s["seats"]["A"].update(
            name="Robert", stack=555
        )  # a new player brings his own chips
        h.observe(s)
        self.assertFalse(h.pot_ledger.context(0)["known"])


if __name__ == "__main__":
    unittest.main()
