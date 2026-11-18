"""QT's short-stack call travels through the real loop, with only I/O replaced."""

import unittest
from contextlib import ExitStack
from types import SimpleNamespace
from unittest.mock import patch

from pokerbot.engine import loop
from pokerbot.engine.state import HandState, SessionState
from tests.test_short_stack_bound import recorded_hand


class TestShortStackBoundRuntime(unittest.TestCase):
    def run_scene(self, *, stale=False, gap=False, dry_run=False):
        hand, _ = recorded_hand()
        if gap:
            index = next(i for i, e in enumerate(hand.events) if e["seq"] == 53)
            hand.events[index] = {"type": "gap", "reason": "unknown_action", "seq": 53}
        rows = []
        hand.pot_ledger.context = lambda call: {
            "required": False,
            "known": False,
            "reasons": ["initial_pot_rounded"],
            "obligations": {},
        }
        journal = SimpleNamespace(
            hand=hand,
            key=1,
            disabled=False,
            event=lambda kind, now, **fields: rows.append(dict(type=kind, **fields)),
        )
        session = SessionState(
            history=journal,
            hand=HandState(
                hole=tuple(hand.hole),
                history_id=1,
                observed=True,
                aggressor=True,
                dealer="BR",
                dealer_confirmed=True,
                depth_low=8746,
                street_actions={3: "raise"},
            ),
        )
        raw = {
            "items": [],
            "bb": 5000,
            "pot": 171000,
            "pot_step": 1000,
            "call": 9810,
            "call_step": 10,
            "call_known": True,
            "buttons": [
                ("Fold", 140, 2150),
                ("Call 9.81K", 500, 2140),
                ("Raise", 835, 2150),
            ],
        }
        info = dict(raw, pot=170500)
        screen = SimpleNamespace()
        args = SimpleNamespace(
            dry_run=dry_run, bb=None, varied_lines=False, auto_notes=False
        )
        with ExitStack() as stack:

            def mocked(obj, name, **kwargs):
                return stack.enter_context(patch.object(obj, name, **kwargs))

            grab = mocked(loop.android, "grab", return_value=screen)
            mocked(
                loop.events,
                "timestamp",
                return_value="later" if stale else hand.previous["time"],
            )
            mocked(
                loop.cards,
                "read_cards",
                return_value=(hand.hole, hand.previous["board"], []),
            )
            read = mocked(loop.observations, "read_frame_table", return_value=raw)
            mocked(loop.observations, "decision_table", return_value=info)
            mocked(loop.observations, "observe_history")
            mocked(loop.observations, "observe_shown")
            mocked(loop.actions, "handle_open_panel", return_value=False)
            mocked(loop.table, "screen_kind", return_value="table")
            mocked(loop.tracking, "track_hand")
            mocked(loop, "pre_step")
            mocked(loop.player_notes, "maybe_start", return_value=False)
            mocked(loop.tracking, "hand_position", return_value=("BTN", 5, 5))
            mocked(
                loop.tracking,
                "table_context",
                return_value=(
                    [(n, 0, 0) for n in hand.previous["seats"]],
                    hand.previous["seats"],
                    ["BL"],
                    None,
                ),
            )
            mocked(loop.hand_analysis, "context", return_value=None)
            mocked(loop.range_diagnostics, "prepare", return_value=None)
            mocked(loop.range_diagnostics, "record")
            mocked(loop.logger, "log")
            mocked(loop.logger, "safe_log")
            tap = mocked(loop.actions, "tap")
            bet = mocked(loop.actions, "do_raise")
            result = loop.turn_step(session, args, [])
        self.assertTrue(result)
        selected = next(e for e in rows if e["type"] == "decision")
        self.assertIsNone(selected["eff"])
        grab.assert_called_once()
        read.assert_called_once()
        bet.assert_not_called()
        return selected, tap, session

    def test_real_qt_turn_calls_without_extra_capture_or_an_allin_path(self):
        selected, tap, session = self.run_scene()
        self.assertEqual(selected["action"], "call")
        self.assertEqual(selected["stack_bound"]["upper"], 9819)
        tap.assert_called_once_with(session, "mid", action="call")

    def test_a_stale_frame_or_intervening_gap_rejects_the_proof(self):
        # The proof is still refused; since 2026-11-18 the 5.4% call itself no longer needs it
        # (strategy.CHEAP_PAIR_CALL_PRICE lifts the eff_low third), so the scene calls anyway.
        for params in ({"stale": True}, {"gap": True}):
            with self.subTest(params=params):
                selected, tap, session = self.run_scene(**params)
                self.assertIsNone(selected["stack_bound"])
                self.assertEqual(selected["action"], "call")
                self.assertNotIn("upper", selected["why"])
                tap.assert_called_once_with(session, "mid", action="call")

    def test_dry_run_reports_the_call_but_does_not_send_it(self):
        selected, tap, _ = self.run_scene(dry_run=True)
        self.assertEqual(selected["action"], "call")
        tap.assert_not_called()


if __name__ == "__main__":
    unittest.main()
