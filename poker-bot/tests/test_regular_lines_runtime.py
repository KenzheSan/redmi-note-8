"""The approved postflop adjustments go through the normal action executor."""

import unittest
from copy import deepcopy
from types import SimpleNamespace

from tests import test_cbet_runtime
from tests.test_regular_lines_audit import bluff, journal, overpair, thin_value


class TestRegularLinesRuntime(unittest.TestCase):
    def play(self, rows, **kwargs):
        *prefix, original = journal(deepcopy(rows))
        for row in prefix:
            if row.get("type") == "snapshot":
                row["seats"]["TR"] = row["seats"].pop("BR")
                row["seat_order"] = ["ME", "TR"]
            for key in ("seat", "actor"):
                if row.get(key) == "BR":
                    row[key] = "TR"
        latest = next(row for row in reversed(prefix) if row["type"] == "snapshot")
        hand = SimpleNamespace(
            previous=deepcopy(latest),
            events=prefix,
            frame=latest["frame"],
            profile_ids={"TR": "label:villain"},
            folded=set(),
            pot_ledger=SimpleNamespace(folded=set(), all_in=set()),
        )
        call = original["call"]
        settings = dict(
            hole=prefix[0]["hole"],
            observed_hand=hand,
            hand_complete=True,
            effective_stack=60000,
            bb=original["bb"],
            pot=original["pot"],
            displayed_amounts={
                "call": call,
                "buttons": [
                    ("Fold", 140, 2150),
                    (f"Call {call}" if call else "Check", 500, 2140),
                    ("Raise", 835, 2150),
                ],
            },
            villain=original["villain"],
            villain_detail={
                "seat": "TR",
                "profile_id": "label:villain",
                "reason": "classified",
            },
            baseline_decision=(
                original["action"],
                original["why"],
                original["pot"] // 2 if original["action"] == "raise" else 0,
            ),
        )
        settings.update(kwargs)
        return test_cbet_runtime.TestCbetRuntime.run_turn(self, **settings)

    def test_overpair_folds_to_an_expensive_second_barrel(self):
        rows, bet, tap, _ = self.play(overpair("6s"), baseline_decision=None)
        self.assertEqual(tap.call_args.kwargs["action"], "fold")
        bet.assert_not_called()
        decision = next(r for r in rows if r["type"] == "decision")
        self.assertEqual(decision["action"], "fold")
        self.assertTrue(decision["why"].startswith("overpair_turn "))

    def test_stale_frame_or_money_conflict_preserves_overpair_call(self):
        for settings in ({"stale": True}, {"conflict": True}):
            with self.subTest(settings=settings):
                _, bet, tap, _ = self.play(overpair(), **settings)
                self.assertEqual(tap.call_args.kwargs["action"], "call")
                bet.assert_not_called()

    def test_river_bluff_becomes_a_check_after_the_paid_turn_bet(self):
        hand = bluff()
        rows, bet, tap, _ = self.play(
            hand, baseline_decision=None, delivered_board=hand[-1]["board"][:4]
        )
        tap.assert_called_once()
        self.assertEqual(tap.call_args.kwargs["action"], "check")
        bet.assert_not_called()
        decision = next(r for r in rows if r["type"] == "decision")
        self.assertTrue(decision["why"].startswith("river_bluff "))

    def test_delivered_flop_bet_alone_keeps_the_ordinary_river_bluff(self):
        hand = bluff()
        _, bet, tap, _ = self.play(
            hand, baseline_decision=None, delivered_board=hand[-1]["board"][:3]
        )
        bet.assert_called_once()
        tap.assert_not_called()

    def test_second_pair_bet_uses_one_third_as_the_executor_ceiling(self):
        rows, bet, tap, session = self.play(thin_value(), baseline_decision=None)
        bet.assert_called_once()
        self.assertEqual(bet.call_args.args[1], 1106)
        self.assertEqual(bet.call_args.kwargs["max_amount"], 1165)
        self.assertEqual(bet.call_args.kwargs["minimum_amount"], 995)
        tap.assert_not_called()
        self.assertEqual(
            session.hand.capped_pair_bet_board, tuple(thin_value()[-1]["board"])
        )
        decision = next(r for r in rows if r["type"] == "decision")
        self.assertEqual(decision["action"], "raise")

    def test_decision_records_the_dealer_the_policies_used(self):
        # The offline audit proves position from the same source as play (review 2026-11-25).
        rows, _, _, _ = self.play(thin_value(), baseline_decision=None)
        decision = next(r for r in rows if r["type"] == "decision")
        self.assertEqual(decision["dealer"], "ME")

    def test_second_pair_checks_after_an_attempt_or_against_a_regular(self):
        for settings in ({"attempted": True}, {"villain": "reg"}):
            with self.subTest(settings=settings):
                _, bet, tap, _ = self.play(thin_value(), **settings)
                bet.assert_not_called()
                self.assertEqual(tap.call_args.kwargs["action"], "check")


if __name__ == "__main__":
    unittest.main()
