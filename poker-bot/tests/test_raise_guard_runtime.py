"""Every raise intent reaches the fresh-frame guard, including night K6 and AK."""

import unittest
from unittest.mock import patch

from pokerbot.engine import loop
from tests import test_cbet_runtime as cbet_runtime


class TestRaiseGuardRouting(unittest.TestCase):
    def test_k6_call_or_unknown_bar_still_reaches_guard_without_loop_fallback(self):
        harness = cbet_runtime.TestCbetRuntime()
        with (
            patch.object(loop.table, "can_open_raise_panel", return_value=False),
            patch.object(loop.table, "lone_all_in_button", return_value=False),
        ):
            _, guarded, tap, _ = harness.run_turn(
                hole=["Kh", "6h"],
                board_cards=["6c", "Ah", "6s", "Ts"],
                baseline_decision=("raise", "strong turn dry value", 378000),
            )
        guarded.assert_called_once()
        tap.assert_not_called()

    def test_allin_intent_does_not_bypass_guard_for_lone_allin(self):
        harness = cbet_runtime.TestCbetRuntime()
        with (
            patch.object(loop.table, "can_open_raise_panel", return_value=False),
            patch.object(loop.table, "lone_all_in_button", return_value=True),
        ):
            _, guarded, tap, _ = harness.run_turn(
                hole=["As", "Kc"],
                board_cards=["Ad", "5h", "3d", "6h"],
                baseline_decision=("allin", "pair_top turn value allin", 4775),
                effective_stack=4775,
            )
        guarded.assert_called_once()
        tap.assert_not_called()
