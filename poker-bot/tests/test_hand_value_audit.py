"""The offline audit judges recorded decisions only from their verified prefix."""

import contextlib
import io
import json
import os
import tempfile
import unittest
from itertools import combinations
from unittest import mock

from pokerbot.cli import history as history_cli
from pokerbot.poker import (
    analysis,
    hand_value_audit,
    opponent_ranges,
    range_replay,
    strategy,
)

BOARD = ["3c", "3h", "Kd"]


def journal(hole, board=None):
    """A hand with one recorded flop decision followed by its range request."""
    board = BOARD if board is None else board
    rows = [
        {"type": "hand_start", "hole": hole, "partial": False},
        {"type": "street", "street": "preflop", "board": []},
        {
            "type": "action",
            "street": "preflop",
            "seat": "TR",
            "action": "raise",
            "certainty": "inferred",
            "to": 12000,
            "amount": 10000,
        },
        {"type": "street", "street": "flop", "board": board},
        {
            "type": "action",
            "street": "flop",
            "seat": "TR",
            "action": "bet",
            "certainty": "inferred",
            "to": 12000,
            "amount": 12000,
        },
    ]
    for seq, row in enumerate(rows, 1):
        row.update(hand_id="s:1", seq=seq, frame=seq)
        row.setdefault("street", "preflop")
    context = {
        "hand_id": "s:1",
        "through_seq": len(rows),
        "hole": hole,
        "board": board,
        "opponents": ["TR"],
        "profiles": {"TR": "unknown"},
        "positions": {"TR": "BTN"},
        "table_size": 5,
        "baseline_source": "equity_analysis",
        "analysis_known": True,
        "analysis_required": False,
    }
    baseline = opponent_ranges.build(
        hole,
        board,
        ["TR"],
        analysis.decision_events(rows),
        {"TR": "unknown"},
        {"TR": "BTN"},
        table_size=5,
    )
    decision = {
        "type": "decision",
        "hand_id": "s:1",
        "seq": len(rows) + 1,
        "frame": len(rows),
        "street": "flop",
        "action": "raise",
        "requested_to": 36000,
        "why": "strong flop dry vs1 raise for value",
        "call": 12000,
        "pot": 36000,
        "bb": 5000,
        "board": board,
    }
    request = dict(
        range_replay.make_request(context, baseline),
        type="range_request",
        seq=len(rows) + 2,
        frame=len(rows),
        street="flop",
    )
    return rows + [decision, request]


class TestAudit(unittest.TestCase):
    def test_strong_decision_gets_its_relative_bucket(self):
        rows = hand_value_audit.audit(journal(["Kh", "Kc"]))
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(row["kind"], "strong")
        self.assertEqual(row["hole"], ["Kh", "Kc"])
        self.assertEqual(row["action"], "raise")
        self.assertEqual(row["requested_to"], 36000)
        self.assertEqual(row["value"]["bucket"], "near_nuts")

    def test_events_after_the_decision_do_not_change_the_result(self):
        history = journal(["Kh", "Kc"])
        future = dict(
            history[4], seq=len(history) + 1, frame=9, seat="TR", action="raise", to=9e4
        )
        self.assertEqual(
            hand_value_audit.audit(history),
            hand_value_audit.audit(history + [future]),
        )

    def test_hand_without_a_made_class_is_not_audited(self):
        self.assertEqual(hand_value_audit.audit(journal(["Qd", "Td"])), [])

    def test_preflop_decision_is_not_audited(self):
        rows = journal(["Kh", "Kc"])
        rows[5]["board"] = []
        self.assertEqual(hand_value_audit.audit(rows), [])

    def test_decision_without_request_is_refused_not_guessed(self):
        rows = hand_value_audit.audit(journal(["Kh", "Kc"])[:-1])
        self.assertEqual(rows[0]["refusal"], "no_request")
        self.assertNotIn("value", rows[0])

    def test_request_of_another_board_does_not_prove_the_decision(self):
        history = journal(["Kh", "Kc"])
        history[5]["board"] = BOARD + ["2d"]
        rows = hand_value_audit.audit(history)
        self.assertEqual(rows[0]["refusal"], "no_request")

    def test_damaged_prefix_is_refused(self):
        history = journal(["Kh", "Kc"])
        del history[2]
        rows = hand_value_audit.audit(history)
        self.assertEqual(rows[0]["refusal"], "replay_refused")


class TestTurnPlan(unittest.TestCase):
    def test_our_flop_bet_gets_a_turn_plan_and_a_raise_response(self):
        row = hand_value_audit.audit(journal(["Kh", "Kc"]))[0]
        plan = row["turn_plan"]
        self.assertEqual(sum(map(len, plan["classes"].values())), 47)
        self.assertEqual(row["raise_response"], "reraise")

    def test_flop_all_in_keeps_card_ratings_but_no_further_betting(self):
        history = journal(["Kh", "Kc"])
        history[5]["action"] = "allin"
        row = hand_value_audit.audit(history)[0]
        plan = row["turn_plan"]
        self.assertEqual(sum(map(len, plan["classes"].values())), 47)
        self.assertFalse(plan["betting_applicable"])
        self.assertEqual(plan["bets_into_bluff_catcher"], [])
        self.assertIsNone(row["raise_response"])

    def test_all_in_lists_no_bets_even_on_a_bluff_catcher_turn(self):
        # fd797616b5e4:3 shape: a raise here lists Qd Qc Qs, an all-in leaves nothing to bet.
        hole, board = ["6c", "5s"], ["6h", "Qh", "6s"]
        rest = [c for c in strategy.DECK if c not in hole + board]
        entries = [(pair, 1.0) for pair in combinations(rest, 2)]
        plan = hand_value_audit.turn_plan(
            hole,
            board,
            {"TL": entries, "TR": entries},
            pot=44850,
            bb=5000,
            aggressor=True,
            villain=None,
            betting=False,
        )
        self.assertIn("Qd", plan["classes"]["bluff_catcher"])
        self.assertEqual(plan["bets_into_bluff_catcher"], [])

    def test_flop_check_has_no_plan(self):
        history = journal(["Kh", "Kc"])
        history[5]["action"] = "check"
        self.assertNotIn("turn_plan", hand_value_audit.audit(history)[0])

    def test_rule_bets_into_a_bluff_catcher_are_listed(self):
        # fd797616b5e4:3: 65 on 6-Q-6 turns a boat on a queen, but only queens and sixes pay.
        hole, board = ["6c", "5s"], ["6h", "Qh", "6s"]
        known = hole + board
        rest = [c for c in strategy.DECK if c not in known]
        entries = [(pair, 1.0) for pair in combinations(rest, 2)]
        plan = hand_value_audit.turn_plan(
            hole,
            board,
            {"TL": entries, "TR": entries},
            pot=44850,
            bb=5000,
            aggressor=True,
            villain=None,
        )
        self.assertEqual(set(plan["bets_into_bluff_catcher"]), {"Qd", "Qc", "Qs"})


class TestPlanMatchesTheGame(unittest.TestCase):
    def test_one_pair_bets_the_game_now_checks_are_not_listed(self):
        # Three flat QQ ranges on T-2-6: a paired turn is a bluff catcher, and the game checks it.
        hole, board = ["Qh", "Qc"], ["Td", "2s", "6h"]
        known = hole + board
        rest = [c for c in strategy.DECK if c not in known]
        entries = [(pair, 1.0) for pair in combinations(rest, 2)]
        plan = hand_value_audit.turn_plan(
            hole,
            board,
            {"TL": entries, "TR": entries, "BL": entries},
            pot=100000,
            bb=5000,
            aggressor=True,
            villain=None,
        )
        self.assertIn("Th", plan["classes"]["bluff_catcher"])
        self.assertNotIn("Th", plan["bets_into_bluff_catcher"])


class TestCommand(unittest.TestCase):
    def run_command(self, *flags, rows=None):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "history.jsonl")
            with open(path, "w") as handle:
                for row in journal(["Kh", "Kc"]) if rows is None else rows:
                    handle.write(json.dumps(dict(row, schema=1)) + "\n")
            output = io.StringIO()
            argv = ["history.py", "--file", path, "--hand-value", *flags]
            with mock.patch("sys.argv", argv), contextlib.redirect_stdout(output):
                history_cli.main()
        return output.getvalue()

    def test_report_shows_the_decision_and_a_summary(self):
        text = self.run_command()
        self.assertIn("Kh Kc", text)
        self.assertIn("3c 3h Kd", text)
        self.assertIn("почти натс", text)
        self.assertIn("strong: почти натс 1", text)
        self.assertIn("план на рейз: ререйз", text)
        self.assertIn("тёрн (только HS, без NPot):", text)

    def test_all_in_report_marks_betting_as_not_applicable(self):
        history = journal(["Kh", "Kc"])
        history[5]["action"] = "allin"
        text = self.run_command(rows=history)
        self.assertIn("тёрн (только HS, без NPot):", text)
        self.assertIn("план на рейз: неприменимо, уже олл-ин", text)
        self.assertNotIn("ререйз", text)

    def test_refusal_is_visible_in_the_report(self):
        text = self.run_command(rows=journal(["Kh", "Kc"])[:-1])
        self.assertIn("нет сохранённого запроса", text)
        self.assertIn("отказов: 1", text)

    def test_mode_rejects_range_replay_flags(self):
        with contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit):
                self.run_command("--replay-ranges")


if __name__ == "__main__":
    unittest.main()
