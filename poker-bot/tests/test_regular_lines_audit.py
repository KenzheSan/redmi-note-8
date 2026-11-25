"""The proposed postflop rules are evaluated on recorded decisions only."""

import contextlib
import io
import json
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from unittest import mock

from pokerbot.cli import history as history_cli
from pokerbot.poker import regular_lines, regular_lines_audit, session_report
from tests.test_postflop_audit_strategy import action, frame_events, snapshot


def start(hole):
    return dict(type="hand_start", street="preflop", hole=hole)


def table(board, pot, hero=0, opponent=0, actor="ME"):
    row = snapshot(board, pot, (hero, 1), (opponent, 1), actor)
    row.update(pot_step=1, dealer="ME", seat_order=["ME", "BR"])
    for record in row["seats"].values():
        record["stack"] = 60000
    return row


def decision(board, action, pot, call=0, why="", villain="reg"):
    return dict(
        type="decision",
        street="turn" if len(board) == 4 else "river",
        action=action,
        board=board,
        pot=pot,
        call=call,
        bb=500,
        opponents=1,
        villain=villain,
        villain_info={"profile_id": "label:villain"},
        why=why,
    )


def journal(rows, ledger=True):
    """The play journal writes the pot ledger on the decision frame right before the decision."""
    if ledger and not any(row["type"] == "pot_context" for row in rows):
        rows = [
            part
            for row in rows
            for part in (
                [pot_context(row["street"]), row]
                if row["type"] == "decision"
                else [row]
            )
        ]
    return [
        dict(
            row,
            schema=1,
            session_id="s",
            hand_id="s:1",
            seq=i,
            dry_run=False,
            frame=row["frame"]
            - int(
                row["type"]
                in {
                    "decision",
                    "input_sent",
                    "equity_context",
                    "hand_end",
                    "pot_context",
                    "bet_policy",
                    "varied_policy",
                }
            ),
        )
        for i, row in enumerate(frame_events(rows), 1)
    ]


def pot_context(street, **fields):
    return dict(
        dict(type="pot_context", street=street, known=True, required=False, reasons=[]),
        **fields,
    )


def overpair(turn="2c"):
    # A variation on the QQ second-barrel example, with a third club on the turn.
    flop = ["Td", "8c", "4c"]
    board = [*flop, turn]
    return [
        start(["Qh", "Qs"]),
        action("flop", "BR", "bet", 3000),
        table(flop, 10000, opponent=3000),
        action("flop", "ME", "call", 3000),
        table(flop, 13000, hero=3000, opponent=3000, actor=None),
        table(board, 13000, actor="BR"),
        action("turn", "BR", "bet", 8000),
        table(board, 21000, opponent=8000),
        decision(board, "call", 21000, 8000),
    ]


def bluff(river="Td"):
    turn = ["Qd", "7s", "5h", "4h"]
    board = [*turn, river]
    return [
        start(["Kh", "Jh"]),
        table(turn[:3], 5000),
        table(turn, 5000),
        dict(type="input_sent", street="turn", action="raise", actual_to=3000),
        action("turn", "ME", "bet", 3000),
        table(turn, 8000, hero=3000, actor="BR"),
        action("turn", "BR", "call", 3000),
        table(turn, 11000, hero=3000, opponent=3000, actor=None),
        table(board, 11000),
        decision(board, "raise", 11000, why="weak river bluff"),
    ]


def thin_value():
    # QhQd checked after two checked streets on Nov 25, with complete check evidence.
    board = ["7h", "3d", "Kd", "9s", "2h"]
    rows = [start(["Qh", "Qd"])]
    for street, count in (("flop", 3), ("turn", 4), ("river", 5)):
        rows.extend(
            [
                action(street, "BR", "check", 0, "observed"),
                table(board[:count], 3495),
            ]
        )
        if count < 5:
            rows.append(dict(type="input_sent", street=street, action="check"))
    rows.append(decision(board, "check", 3495, villain=None))
    return rows


# The action each line replaced in play, the action it chose and a reason the strategy recorded.
PLAYED = {
    "overpair_turn": (overpair, "call", "fold", "pair_top call"),
    "river_bluff": (bluff, "raise", "check", "weak river bluff"),
    "thin_value": (thin_value, "check", "raise", "pair_mid check"),
}


def played(line):
    """The same hand after the line already changed the decision in play."""
    fixture, _, applied, why = PLAYED[line]
    rows = fixture()
    rows[-1].update(action=applied, why=f"{line} was[{why}]")
    if applied == "raise":
        rows[-1]["requested_to"] = 1106
    return rows


def scored_overpair():
    """The overpair Call that was paid and lost, with the exact confirmed result of the hand."""
    hand = overpair()
    board = hand[-1]["board"]
    paid = table(board, 29000, hero=8000, opponent=8000, actor=None)
    paid["seats"]["ME"]["stack"] = 52000
    rows = journal(
        [
            *hand,
            dict(type="input_sent", action="call", street="turn"),
            action("turn", "ME", "call", 8000),
            paid,
            dict(type="hand_end", street="turn", finished=True),
        ]
    )
    outcome = dict(
        type="hand_result",
        hand_id="s:2",
        result_hand_id="s:1",
        session_id="s",
        attributed=True,
        quality="confirmed_display",
        samples=2,
        bb=500,
        stack_start=70000,
        stack_end=52000,
        delta=-18000,
        delta_bounds=[-18000, -18000],
    )
    return rows, outcome


class TestRegularLinesAudit(unittest.TestCase):
    def candidate(self, rows):
        return regular_lines_audit.audit(journal(rows))["decisions"][0]

    def test_overpair_folds_in_the_shadow_after_a_proven_barrel_on_a_flush_turn(self):
        row = self.candidate(overpair())
        self.assertEqual(
            (row["line"], row["before"], row["candidate"]),
            ("overpair_turn", "call", "fold"),
        )
        self.assertIsNone(row["chips"])
        self.assertIsNone(self.candidate(overpair(turn="2s"))["candidate"])

    def test_old_decision_can_prove_heads_up_from_its_snapshot(self):
        rows = overpair()
        rows[-1].pop("opponents")
        self.assertEqual(self.candidate(rows)["candidate"], "fold")
        rows[-2]["seats"]["TL"] = dict(rows[-2]["seats"]["BR"], label="third")
        self.assertIsNone(self.candidate(rows)["candidate"])

    def test_pocket_pair_that_already_made_a_flush_is_outside_the_overpair_rule(self):
        rows = overpair()
        rows[0]["hole"] = ["Qc", "Qh"]
        for row in rows:
            if "board" in row:
                row["board"] = ["Tc", "8c", "7c", "6c"][: len(row["board"])]
        self.assertEqual(regular_lines_audit.audit(journal(rows))["decisions"], [])

    def test_overpair_keeps_call_at_the_price_boundary_or_with_a_proven_ev(self):
        rows = overpair()
        rows[-2].update(pot=24000)
        rows[-1].update(pot=24000)
        self.assertIsNone(self.candidate(rows)["candidate"])
        rows = overpair()
        rows.insert(
            -1,
            dict(
                type="equity_context",
                street="turn",
                known=True,
                required=True,
                call_cost=8000,
                call_ev=1000,
                stderr_return=50,
                board=rows[-1]["board"],
                hole=["Qh", "Qs"],
            ),
        )
        self.assertIsNone(self.candidate(rows)["candidate"])

    def test_river_missed_flush_draw_is_a_shadow_check_only_on_a_blank(self):
        row = self.candidate(bluff())
        self.assertEqual(
            (row["line"], row["before"], row["candidate"]),
            ("river_bluff", "raise", "check"),
        )
        self.assertIsNone(row["chips"])
        self.assertIsNone(self.candidate(bluff(river="6d"))["candidate"])

    def test_old_pair_on_board_does_not_make_a_blank_river_nonblank(self):
        rows = bluff()
        for row in rows:
            if "board" in row:
                row["board"] = ["Qd", "7s", "7h", "4h", "Td"][: len(row["board"])]
        self.assertEqual(self.candidate(rows)["candidate"], "check")

    def test_second_pair_is_a_shadow_bet_after_three_proven_opponent_checks(self):
        row = self.candidate(thin_value())
        self.assertEqual(
            (row["line"], row["candidate"], row["amount"]),
            ("thin_value", "raise", 1165),
        )
        self.assertIsNone(row["chips"])
        rows = thin_value()
        rows[-3]["certainty"] = "inferred"
        self.assertIsNone(self.candidate(rows)["candidate"])

    def test_thin_value_refuses_an_unread_pot_or_target_above_the_depth_cap(self):
        rows = thin_value()
        rows[-1]["pot"] = None
        self.assertIsNone(self.candidate(rows)["candidate"])
        rows = thin_value()
        rows[-2]["seats"]["BR"]["stack"] = 2000
        self.assertIsNone(self.candidate(rows)["candidate"])

    def test_missing_identity_or_future_observations_cannot_supply_evidence(self):
        rows = thin_value()
        rows[-1]["villain_info"] = {}
        self.assertIsNone(self.candidate(rows)["candidate"])
        rows = journal(thin_value())
        before = regular_lines_audit.audit(rows)
        future = dict(
            rows[-1],
            type="shown_cards",
            seat="BR",
            cards=["9h", "8s"],
            seq=rows[-1]["seq"] + 1,
        )
        self.assertEqual(regular_lines_audit.audit([*rows, future]), before)
        rows = journal(overpair())
        start = rows[0]
        rows[0] = dict(start, type="note")
        rows.append(dict(start, seq=rows[-1]["seq"] + 1))
        self.assertEqual(regular_lines_audit.audit(rows)["decisions"], [])

    def test_exact_confirmed_result_priced_from_the_turn_decision_only(self):
        rows, outcome = scored_overpair()
        row = regular_lines_audit.audit([*rows, outcome])["decisions"][0]
        self.assertEqual(row["chips"], 8000)
        unsettled = deepcopy(rows)
        unsettled[-2]["seats"]["ME"]["bet"] = 0
        row = regular_lines_audit.audit([*unsettled, outcome])["decisions"][0]
        self.assertIsNone(row["chips"])
        without_input = [e for e in rows if e.get("type") != "input_sent"]
        row = regular_lines_audit.audit([*without_input, outcome])["decisions"][0]
        self.assertIsNone(row["chips"])
        outcome["delta_bounds"] = [-18001, -17999]
        row = regular_lines_audit.audit([*rows, outcome])["decisions"][0]
        self.assertIsNone(row["chips"])

    def test_cli_reports_shadow_candidates_without_editing_the_journal(self):
        rows = journal(thin_value())
        original = deepcopy(rows)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "history.jsonl"
            raw = "".join(json.dumps(row) + "\n" for row in rows)
            path.write_text(raw)
            output = io.StringIO()
            argv = ["history.py", "--file", str(path), "--regular-lines-audit"]
            with mock.patch("sys.argv", argv), contextlib.redirect_stdout(output):
                history_cli.main()
            self.assertEqual(path.read_text(), raw)
        self.assertEqual(rows, original)
        self.assertIn("Чек → ставка 1165", output.getvalue())

    # Review 2026-11-25: the audit must see the decisions the lines already changed in play.
    def test_lines_already_applied_in_play_are_counted_as_changes(self):
        for line, (_, before, applied, _) in PLAYED.items():
            with self.subTest(line=line):
                report = regular_lines_audit.audit(journal(played(line)))
                self.assertEqual(len(report["decisions"]), 1)
                row = report["decisions"][0]
                self.assertEqual(
                    (row["line"], row["before"], row["candidate"], row["applied"]),
                    (line, before, applied, True),
                )
                self.assertIsNone(row["refusal"])
                self.assertIsNone(row["chips"])
                self.assertIn("применено ботом 1", regular_lines_audit.render(report))
        row = regular_lines_audit.audit(journal(played("thin_value")))["decisions"][0]
        self.assertEqual(row["amount"], 1106)

    def test_a_line_prefix_with_another_action_is_not_an_applied_line(self):
        rows = played("thin_value")
        rows[-1].update(action="check", why="thin_value was[pair_mid check]")
        row = self.candidate(rows)
        self.assertFalse(row["applied"])

    def test_dry_run_journal_is_audited_but_never_scored_in_chips(self):
        rows = [dict(row, dry_run=True) for row in journal(thin_value())]
        report = regular_lines_audit.audit(rows)
        self.assertEqual(report["hands"], 1)
        self.assertEqual(report["decisions"][0]["candidate"], "raise")
        rows, outcome = scored_overpair()
        rows = [dict(row, dry_run=True) for row in rows]
        row = regular_lines_audit.audit([*rows, outcome])["decisions"][0]
        self.assertEqual(row["candidate"], "fold")
        self.assertIsNone(row["chips"])

    def test_thin_value_reports_the_first_refusal_not_the_size_limit(self):
        rows = thin_value()
        rows[-1]["villain"] = "reg"
        rows[-2]["seats"]["BR"]["stack"] = 2000
        self.assertEqual(
            self.candidate(rows)["refusal"], "профиль вне окна тонкого добора"
        )

    def test_decision_owned_by_another_policy_or_guard_is_not_a_candidate(self):
        for event in (
            dict(type="varied_policy", street="river", handled=True),
            dict(type="bet_policy", street="river", handled=True),
        ):
            with self.subTest(event=event["type"]):
                rows = thin_value()
                rows.insert(-1, event)
                row = self.candidate(rows)
                self.assertIsNone(row["candidate"])
                self.assertEqual(row["refusal"], "решение приняла другая политика")
        for why in ("small pair limp no set", "sub_bb_opponent check eff<bb"):
            with self.subTest(why=why):
                rows = thin_value()
                rows[-1]["why"] = why
                self.assertIsNone(self.candidate(rows)["candidate"])
        rows = thin_value()
        rows.insert(-1, dict(type="varied_policy", street="river", handled=False))
        self.assertEqual(self.candidate(rows)["candidate"], "raise")

    def test_recorded_dealer_is_the_position_source_used_in_play(self):
        rows = thin_value()
        rows[-1]["dealer"] = None
        row = self.candidate(rows)
        self.assertIsNone(row["candidate"])
        self.assertEqual(row["refusal"], "позиция или чеки не доказаны")

    # Checklist of money rules (CLAUDE.md): ledger, side pots, all-in, rounding, short stacks.
    def test_unrecorded_pot_ledger_keeps_every_original_decision(self):
        for line, (fixture, _, _, _) in PLAYED.items():
            with self.subTest(line=line):
                rows = journal(fixture(), ledger=False)
                row = regular_lines_audit.audit(rows)["decisions"][0]
                self.assertIsNone(row["candidate"])
                self.assertEqual(row["refusal"], "учёт банка не прочитан")
        *prefix, current = journal(thin_value())
        refusal = regular_lines.evaluate(
            prefix,
            current,
            prefix[0]["hole"],
            current["board"],
            "thin_value",
            ledger={},
        )[2]
        self.assertEqual(refusal, "учёт банка не прочитан")

    def test_side_pots_money_conflict_or_all_in_keep_every_original_decision(self):
        cases = {
            "side pots": dict(ledger=pot_context("", required=True)),
            "pot mismatch": dict(ledger=pot_context("", reasons=["pot_mismatch"])),
            "all-in badge": dict(decision=dict(all_in_signal=True)),
            "villain all-in": dict(decision=dict(villain_allin=True)),
        }
        for line, (fixture, _, _, _) in PLAYED.items():
            for name, case in cases.items():
                with self.subTest(line=line, case=name):
                    rows = fixture()
                    rows[-1].update(case.get("decision", {}))
                    if "ledger" in case:
                        rows.insert(-1, dict(case["ledger"], street=rows[-1]["street"]))
                    row = self.candidate(rows)
                    self.assertIsNone(row["candidate"])
                    self.assertEqual(
                        row["refusal"], "суммы не подтверждены или возможен олл-ин"
                    )

    def test_overpair_keeps_call_against_maniac_short_stacks_or_a_strong_draw(self):
        rows = overpair()
        rows[-1]["villain"] = "maniac"
        self.assertEqual(self.candidate(rows)["refusal"], "против maniac")
        rows = overpair()
        rows[0]["hole"] = ["Qc", "Qh"]
        self.assertEqual(self.candidate(rows)["refusal"], "сильное дро")
        short = "короткий стек или доказанный выгодный колл"
        for seat, stack in (("ME", 8000), ("BR", 4000)):
            with self.subTest(seat=seat):
                rows = overpair()
                rows[-2]["seats"][seat]["stack"] = stack
                self.assertEqual(self.candidate(rows)["refusal"], short)
        rows = overpair()
        rows[-1]["call"] = None
        self.assertEqual(self.candidate(rows)["refusal"], "доплата не прочитана")

    def test_thin_value_sizes_from_the_lowest_rounded_pot_and_stack(self):
        rows = thin_value()
        rows[-2].update(pot=3500, pot_step=100)
        rows[-1]["pot"] = 3500
        # 3.5K is any pot from 3450: a third of it is 1150 at most.
        self.assertEqual(self.candidate(rows)["amount"], 1150)
        for stack, candidate in ((2400, "raise"), (2300, None)):
            with self.subTest(stack=stack):
                # 2.3K can be 2250, and half of it no longer covers 1150.
                rows[-2]["seats"]["BR"].update(stack=stack, stack_step=100)
                self.assertEqual(self.candidate(rows)["candidate"], candidate)

    def test_unread_bet_on_the_river_is_not_a_free_turn_to_act(self):
        rows = thin_value()
        rows[-2]["seats"]["BR"]["bet"] = None
        self.assertEqual(self.candidate(rows)["refusal"], "бесплатный ход не доказан")

    def test_session_report_names_the_applied_line_not_the_replaced_rule(self):
        expected = {
            "overpair_turn": "фолд оверпары на вторую ставку тёрна, закрывшего флеш или стрит",
            "river_bluff": "чек вместо блефа с промахнувшимся флеш-дро на ривере",
            "thin_value": "добор второй парой ⅓ банка после чеков соперника",
        }
        for line, (_, _, applied, why) in PLAYED.items():
            with self.subTest(line=line):
                event = dict(street="river", action=applied, why=f"{line} was[{why}]")
                self.assertEqual(session_report._decision_reason(event), expected[line])
