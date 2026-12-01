"""Approved limped-pot entries and their paid-small-pair postflop boundary."""

import unittest
from types import SimpleNamespace
from unittest import mock

from pokerbot.engine import actions, loop, tracking
from pokerbot.engine.state import SessionState
from pokerbot.poker import strategy as st
from pokerbot.poker import varied_lines
from tests import test_cbet_runtime as scenes


class TestLimpEntries(unittest.TestCase):
    def act(
        self, hole, *, pos="SB", call=100, pot=700, eff=10000, aggressor=False, **ctx
    ):
        return st.decide(
            hole,
            [],
            call,
            pot,
            200,
            pos,
            5,
            aggressor=aggressor,
            ctx=dict(eff=eff, **ctx),
        )

    def test_real_six_sb_folds_become_completes_without_history_proof(self):
        # d54eacecaa2d hands 17, 50, 73, 140, 78 and 104 (12 November).
        for hole in (
            ["Ah", "Td"],
            ["Kh", "Td"],
            ["Qh", "Jd"],
            ["Jh", "Td"],
            ["7h", "6h"],
            ["9h", "7h"],
        ):
            with self.subTest(hole=hole):
                action, why, amount = self.act(hole, eff=None, eff_low=10000)
                self.assertEqual((action, amount), ("call", 0))
                self.assertIn("limp complete", why)

    def test_unlisted_real_sb_hands_and_value_raises_stay_unchanged(self):
        for hole in (["Ah", "3d"], ["Kh", "2d"], ["Jh", "8h"], ["6h", "3d"]):
            self.assertEqual(self.act(hole)[0], "fold")
        for rank in "7TJQ":
            self.assertEqual(self.act([rank + "h", rank + "d"])[0], "raise")

    def test_small_pairs_complete_and_overlimp_but_never_isolate(self):
        for rank in "23456":
            for pos, call in (("SB", 100), ("CO", 200), ("BTN", 200)):
                with self.subTest(rank=rank, pos=pos):
                    result = self.act(
                        [rank + "h", rank + "d"], pos=pos, call=call, eff=4000
                    )
                    self.assertEqual(result[0], "call")
                    self.assertIn(
                        "limp complete" if pos == "SB" else "overlimp small pair",
                        result[1],
                    )

    def test_depth_bounds_and_short_stack_priority(self):
        hole = ["4h", "4d"]
        self.assertEqual(self.act(hole, pos="BTN", call=200, eff=3999)[0], "fold")
        self.assertEqual(
            self.act(hole, pos="BTN", call=200, eff=None, eff_low=4000)[0], "call"
        )
        for eff, low in ((None, None), (2400, 10000), (0, 10000), (None, 2400)):
            self.assertEqual(self.act(hole, eff=eff, eff_low=low)[0], "fold")
        self.assertEqual(self.act(hole, eff=None, eff_low=2401)[0], "call")
        self.assertEqual(self.act(["Ah", "Td"], eff=2000)[0], "allin")

    def test_remaining_small_pair_exclusions_and_maniac(self):
        hole = ["2h", "2d"]
        for kwargs in (
            dict(pos="MP", call=200),
            dict(pos="SB", pot=300),
            # Since 2026-12-02 the BB set-mines a raise up to 4bb (test_bb_defense_wider); a bigger
            # raise or a shallow stack still folds.
            dict(pos="BB", call=1000),
            dict(pos="BB", call=200, eff=3999),
            dict(pos="BTN", call=400),
            dict(villain="maniac"),
            dict(aggressor=True),
        ):
            self.assertEqual(self.act(hole, **kwargs)[0], "fold")
        self.assertEqual(self.act(["Ah", "Td"], villain="maniac")[0], "fold")
        for size in (6, 9):
            self.assertEqual(
                st.decide(hole, [], 100, 700, 200, "SB", size, ctx={"eff": 10000})[0],
                "fold",
            )

    def test_new_price_after_our_complete_is_a_raise_even_for_one_bb_increment(self):
        for hole in (["2h", "2d"], ["Kh", "Td"]):
            result = self.act(
                hole, call=200, pot=1200, limped_preflop=True, shown_call=400
            )
            self.assertEqual(result[0], "fold")
            self.assertNotIn("limp complete", result[1])
        self.assertEqual(
            self.act(["Ah", "Td"], limped_preflop=True, shown_call=200)[0], "fold"
        )

    def test_playability_includes_new_positions_but_not_mp_small_pairs(self):
        # The BB joined on 2026-12-02 (set-mine, test_bb_defense_wider).
        for pos in ("SB", "CO", "BTN", "BB"):
            self.assertTrue(st.playable_preflop(["2h", "2d"], pos, 5, 10000, 200))
        for pos in ("MP", None):
            self.assertFalse(st.playable_preflop(["2h", "2d"], pos, 5, 10000, 200))


class TestSmallPairLimpPostflop(unittest.TestCase):
    def test_no_set_blocks_cheap_calls_draws_overpairs_and_money_ev_in_both_paths(self):
        for hole, board in (
            (["3h", "3d"], ["Kh", "9s", "7c"]),
            (["3h", "3d"], ["4c", "5s", "6d"]),
            (["3h", "3d"], ["9h", "8h", "7h"]),
            (["6h", "6d"], ["2s", "3d", "5c"]),
        ):
            for call in (0, 10, 200):
                ctx = {
                    "small_pair_limp": True,
                    "eff": 10000,
                    "bb": 200,
                    "equity": {
                        "required": True,
                        "known": True,
                        "call_ev": 1000,
                        "stderr_return": 1,
                        "call_cost": call,
                        "hole": hole,
                        "board": board,
                    },
                }
                for decide in (st.decide, st.postflop):
                    with self.subTest(
                        hole=hole, board=board, call=call, path=decide.__name__
                    ):
                        action, why, amount = decide(
                            hole,
                            board,
                            call,
                            1000,
                            ctx=ctx,
                            **({"bb": 200} if decide is st.decide else {}),
                        )
                        self.assertEqual(
                            (action, amount), ("check" if call == 0 else "fold", 0)
                        )
                        self.assertIn("small pair limp no set", why)

    def test_made_hands_and_free_bb_keep_the_previous_decision(self):
        for hole, board in (
            (["3h", "3d"], ["3c", "Kh", "9s"]),
            (["6h", "6d"], ["3h", "3c", "3s"]),
            (["3h", "3d"], ["4c", "5s", "6d", "7c"]),
            (["3h", "3d"], ["4h", "5h", "6h", "7h"]),
        ):
            for path in (st.decide, st.postflop):
                for call in (0, 100):
                    ctx = {"eff": 10000, "bb": 200}
                    kwargs = {"bb": 200} if path is st.decide else {}
                    self.assertEqual(
                        path(
                            hole,
                            board,
                            call,
                            1000,
                            ctx=dict(ctx, small_pair_limp=True),
                            **kwargs,
                        ),
                        path(hole, board, call, 1000, ctx=ctx, **kwargs),
                    )
        hole, board = ["6h", "6d"], ["2s", "3d", "5c"]
        self.assertEqual(
            st.decide(hole, board, 0, 1000, 200, ctx={"eff": 10000})[0], "raise"
        )
        self.assertEqual(
            st.decide(
                ["Ah", "Ad"],
                board,
                0,
                1000,
                200,
                ctx={"small_pair_limp": True, "eff": 10000},
            )[0],
            "raise",
        )


class TestLimpRuntime(unittest.TestCase):
    def setUp(self):
        for obj, name, value in (
            (loop.table, "table_layout", []),
            (loop.table, "dealer_seat", "ME"),
        ):
            patcher = mock.patch.object(obj, name, return_value=value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_paid_small_pair_guard_survives_runtime_policy_replacements(self):
        def session_factory(*args, **kwargs):
            session = SessionState(*args, **kwargs)
            session.hand.small_pair_limp = True
            return session

        with (
            mock.patch.object(scenes, "SessionState", side_effect=session_factory),
            mock.patch.object(
                varied_lines,
                "evaluate",
                return_value={"handled": False, "reasons": []},
            ) as varied,
        ):
            rows, bet, tap, _ = scenes.TestCbetRuntime().run_turn(
                ["6h", "6d"],
                board_cards=["2s", "3d", "5c"],
                checked=False,
                aggressor=False,
                varied_lines=True,
                opponents=["TR"],
                baseline_decision=("raise", "pair_top flop dry vs1 value", 750),
                bb=200,
                pot=1000,
            )
        self.assertEqual(
            next(x for x in rows if x["type"] == "decision")["action"], "check"
        )
        bet.assert_not_called()
        varied.assert_not_called()
        self.assertEqual(tap.call_args.kwargs["action"], "check")

    def test_only_successful_delivered_new_calls_set_state_and_boundary_resets_it(self):
        captured = []

        def factory(*args, **kwargs):
            session = SessionState(*args, **kwargs)
            captured.append(session)
            return session

        for hole, why, small in (
            (["2h", "2d"], "22 SB limp complete", True),
            (["4h", "4d"], "44 BTN overlimp small pair", True),
            (["Ah", "Td"], "ATo SB limp complete", False),
            (["4h", "4d"], "legacy", False),
        ):
            for dry_run in (False, True):
                with mock.patch.object(scenes, "SessionState", side_effect=factory):
                    _, _, _, session = scenes.TestCbetRuntime().run_turn(
                        hole,
                        board_cards=[],
                        facing_bet=True,
                        aggressor=False,
                        baseline_decision=("call", why, 0),
                        dry_run=dry_run,
                        bb=200,
                        pot=700,
                    )
                self.assertEqual(
                    getattr(session.hand, "small_pair_limp", False),
                    small and not dry_run,
                )
                self.assertEqual(
                    getattr(session.hand, "preflop_limp", False),
                    ("limp" in why) and not dry_run,
                )
                tracking.track_hand(session, ["Kh", "Qd"], [], observation=object())
                self.assertFalse(session.hand.small_pair_limp)
                self.assertFalse(session.hand.preflop_limp)

    def test_failed_or_uncertain_call_does_not_mark_a_delivered_entry(self):
        captured = []

        def factory(*args, **kwargs):
            session = SessionState(*args, **kwargs)
            captured.append(session)
            return session

        original = loop.actions.tap
        for failure in (
            SimpleNamespace(returncode=1),
            actions.InputUncertain("unknown"),
        ):

            def fail_call(*args, **kwargs):
                if isinstance(failure, Exception):
                    raise failure
                return failure

            original_button = actions.button_for

            def map_button(*args, **kwargs):
                loop.actions.tap.side_effect = fail_call
                return original_button(*args, **kwargs)

            with (
                mock.patch.object(scenes, "SessionState", side_effect=factory),
                mock.patch.object(loop.actions, "button_for", side_effect=map_button),
            ):
                if isinstance(failure, Exception):
                    with self.assertRaises(actions.InputUncertain):
                        scenes.TestCbetRuntime().run_turn(
                            ["2h", "2d"],
                            board_cards=[],
                            facing_bet=True,
                            aggressor=False,
                            baseline_decision=("call", "22 SB limp complete", 0),
                            bb=200,
                            pot=700,
                        )
                else:
                    scenes.TestCbetRuntime().run_turn(
                        ["2h", "2d"],
                        board_cards=[],
                        facing_bet=True,
                        aggressor=False,
                        baseline_decision=("call", "22 SB limp complete", 0),
                        bb=200,
                        pot=700,
                    )
            self.assertFalse(getattr(captured[-1].hand, "small_pair_limp", False))
        self.assertIs(loop.actions.tap, original)
