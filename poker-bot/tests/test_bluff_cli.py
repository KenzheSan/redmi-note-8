"""The explicit audit command only reads selected local history rows."""

import contextlib
import io
import json
import os
import tempfile
import unittest
from copy import deepcopy
from unittest import mock

from pokerbot.adapters import android, journal, storage
from pokerbot.cli import bluffs
from pokerbot.cli import history as history_cli


def report(**changes):
    result = {
        "hand_id": "s:1",
        "seq": 7,
        "time": "12:30:00",
        "hole": ["As", "Qs"],
        "board": ["2s", "7s", "Jd"],
        "call": 0,
        "pot": 300,
        "pot_step": 1,
        "opponents": ["TL"],
        "position": "BTN",
        "last_to_act": True,
        "opponent_checked": True,
        "effective_stack": 1000,
        "possible_all_in": False,
        "identity_known": True,
        "villain": None,
        "action": "check",
        "aggressor": False,
        "candidate": True,
        "category": "semi_bluff",
        "reasons": [],
        "amount": 100,
        "max_amount": 333,
        "outs": 9,
        "clean_outs": None,
        "ev_known": False,
        "zero_equity_fold_threshold": 0.25,
    }
    result.update(changes)
    return result


class TestBluffRenderer(unittest.TestCase):
    def test_invalid_board_refusal_can_be_rendered_end_to_end(self):
        from tests.test_bluff_audit import prefix

        rows = prefix()
        rows[-1]["board"] = 42
        output = bluffs.render(history_cli.bluff_audit.audit(rows))
        self.assertIn("cards_invalid", output)
        self.assertIn("улица неизвестна", output)
        self.assertIn("кандидатов: 0", output)

    def test_candidate_exposes_sources_and_does_not_claim_profit(self):
        rows = [report()]
        before = deepcopy(rows)
        text = bluffs.render(rows)
        for expected in (
            "кандидат для проверки",
            "s:1",
            "seq=7",
            "12:30:00",
            "флоп",
            "As Qs",
            "2s 7s Jd",
            "TL",
            "BTN",
            "300",
            "шаг 1",
            "1000",
            "чек соперника: да",
            "ауты: 9",
            "чистые ауты: неизвестно",
            "100",
            "333",
            "25.0%",
            "одной улицы",
            "нулевой equity",
            "не оценка вероятности фолда",
            "EV неизвестен",
            "офлайн",
            "не разрешает ставку",
            "положительный EV не доказан",
        ):
            with self.subTest(expected=expected):
                self.assertIn(expected, text)
        self.assertEqual(rows, before)
        self.assertNotIn("прибыльная ставка", text)

    def test_rejection_preserves_reason_codes_and_missing_sources(self):
        text = bluffs.render(
            [
                report(
                    candidate=False,
                    category="rejected",
                    amount=None,
                    reasons=["opponents_unknown", "future_reason"],
                    opponents=None,
                    position=None,
                    opponent_checked=None,
                    effective_stack=None,
                    zero_equity_fold_threshold=None,
                )
            ]
        )
        self.assertIn("отказ", text)
        self.assertIn("opponents_unknown", text)
        self.assertIn("future_reason", text)
        self.assertIn("неизвестно", text)
        self.assertIn("кандидатов: 0", text)
        self.assertNotIn("25.0%", text)

    def test_empty_audit_reports_no_postflop_decisions(self):
        text = bluffs.render([])
        self.assertIn("Постфлоп-решений нет", text)
        self.assertIn("положительный EV не доказан", text)

    def test_success_reasons_are_not_called_refusals(self):
        text = bluffs.render(
            [report(reasons=["strong_draw", "conservative_clean_outs"])]
        )
        self.assertIn("Основания допуска", text)
        self.assertIn("сильное дро [strong_draw]", text)
        self.assertIn("conservative_clean_outs", text)
        self.assertNotIn("Причины отказа", text)


class TestBluffCli(unittest.TestCase):
    def run_main(self, args):
        output = io.StringIO()
        with (
            mock.patch("sys.argv", ["history.py", *args]),
            contextlib.redirect_stdout(output),
        ):
            history_cli.main()
        return output.getvalue()

    def test_non_string_action_does_not_abort_output_for_other_hands(self):
        from tests.test_bluff_audit import prefix

        for action in ([], {}, ["check"], {"kind": "check"}, 42, True, None):
            with self.subTest(action=action):
                rows = prefix()
                rows[-1]["action"] = action
                next_hand = prefix()
                for row in next_hand:
                    row["hand_id"] = "s:2"
                rows += next_hand
                with tempfile.TemporaryDirectory() as folder:
                    path = os.path.join(folder, "history.jsonl")
                    original = "\n".join(json.dumps(row) for row in rows) + "\n"
                    with open(path, "w") as stream:
                        stream.write(original)
                    output = self.run_main(
                        ["--file", path, "--bluff-audit", "--last", "2"]
                    )
                    with open(path) as stream:
                        self.assertEqual(stream.read(), original)
                self.assertIn("решений: 2; кандидатов: 1", output)
                self.assertIn("Раздача s:1", output)
                self.assertIn("записанное решение: неизвестно", output)
                self.assertIn("записанное решение неизвестно [action_unknown]", output)
                self.assertIn("Раздача s:2", output)
                self.assertIn("записанное решение: чек", output)

    def test_incompatible_modes_are_rejected_before_loading(self):
        for extra in (
            ["--replay-ranges"],
            ["--range-sizing"],
            ["--reveal", "TL", "Ah", "Ad"],
        ):
            with (
                self.subTest(extra=extra),
                mock.patch.object(journal, "load") as load,
                contextlib.redirect_stderr(io.StringIO()) as error,
                self.assertRaises(SystemExit) as caught,
            ):
                self.run_main(["--bluff-audit", *extra])
            self.assertEqual(caught.exception.code, 2)
            self.assertIn("--bluff-audit", error.getvalue())
            load.assert_not_called()

    def test_selected_local_rows_are_audited_without_phone_or_writes(self):
        rows = [
            {"type": "hand_start", "hand_id": "s:1", "hole": ["As", "Qs"]},
            {"type": "hand_end", "hand_id": "s:1", "reason": "stop"},
            {"type": "hand_start", "hand_id": "s:2", "hole": ["Ah", "Qh"]},
        ]
        for row in rows:
            row["schema"] = 1
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "history.jsonl")
            original = "\n".join(json.dumps(row) for row in rows) + "\n"
            with open(path, "w") as stream:
                stream.write(original)
            for selector, expected in (
                (["--last", "1"], rows[2:]),
                (["--hand", "s:1"], rows[:2]),
            ):
                with (
                    self.subTest(selector=selector),
                    mock.patch.object(
                        history_cli.bluff_audit, "audit", return_value=[report()]
                    ) as audit,
                    mock.patch.object(android, "grab") as grab,
                    mock.patch.object(android, "tap") as tap,
                    mock.patch.object(storage, "save_players") as save_players,
                    mock.patch.object(storage, "append_hand") as append_hand,
                    mock.patch.object(
                        history_cli,
                        "render",
                        side_effect=AssertionError("ordinary output"),
                    ),
                ):
                    output = self.run_main(["--file", path, "--bluff-audit", *selector])
                audit.assert_called_once_with(expected)
                grab.assert_not_called()
                tap.assert_not_called()
                save_players.assert_not_called()
                append_hand.assert_not_called()
                self.assertIn("кандидат для проверки", output)
                self.assertNotIn("Конец записи", output)
                with open(path) as stream:
                    self.assertEqual(stream.read(), original)
                self.assertEqual(os.listdir(folder), ["history.jsonl"])

    def test_dry_run_selects_diagnostic_journal(self):
        with (
            mock.patch.object(journal, "load", return_value=[]) as load,
            mock.patch.object(
                history_cli.bluff_audit, "audit", return_value=[]
            ) as audit,
        ):
            self.assertIn(
                "Постфлоп-решений нет", self.run_main(["--bluff-audit", "--dry-run"])
            )
        load.assert_called_once_with(journal.DRY_PATH)
        audit.assert_called_once_with([])

    def test_ordinary_history_is_preserved_without_flag(self):
        rows = [{"type": "hand_start", "hand_id": "s:1", "hole": ["As", "Qs"]}]
        with (
            mock.patch.object(journal, "load", return_value=rows),
            mock.patch.object(
                history_cli.bluff_audit,
                "audit",
                side_effect=AssertionError("implicit audit"),
            ),
        ):
            self.assertEqual(self.run_main([]), history_cli.render(rows) + "\n")


if __name__ == "__main__":
    unittest.main()
