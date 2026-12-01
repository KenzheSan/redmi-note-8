"""Wider big-blind defence by the guides (agreed with the user 2026-12-02).

Every case is a real BB fold from the journal 13.11-02.12 (time, hand id, call, pot, bb and the
depth the decision saw); the guides' advice: defend wide against small opens, multiway only with
hands that play well multiway, dominated offsuit hands heads-up only, set-mine small pairs deep.
"""

import unittest
from unittest import mock

from pokerbot.engine import loop, tracking
from pokerbot.engine.state import SessionState
from pokerbot.poker import session_report
from pokerbot.poker import strategy as st
from tests import test_cbet_runtime as scenes


def bb(hole, call, pot, big, opponents=1, **ctx):
    # The live frame proves one raise level (tracking.allin_call_values) in 50 of the 68 changed
    # journal spots; a frame without that proof keeps the old charts.
    ctx.setdefault("single_raise", True)
    return st.decide(hole, [], call, pot, big, "BB", 5, False, opponents, ctx)


class TestSuitedWide(unittest.TestCase):
    """A: suited hands below the chart call a small or well-priced raise, any number of callers."""

    def test_real_suited_folds_become_calls(self):
        for hole, call, pot, big, opponents, low in (
            # 13.11 13:12 e141a4e48185:17 K2s, heads-up 3bb raise at 23.6%.
            (["Kh", "2h"], 400, 1295, 200, 1, 11450),
            # 14.11 12:22 4aa8b3fb2e8a:10 K6s, one caller, 20%.
            (["Ks", "6s"], 1000, 3995, 500, 2, 20350),
            # 13.11 09:03 cb167c1410ce:58 43s, three callers, 14%.
            (["4d", "3d"], 500, 2995, 200, 4, 12901),
        ):
            with self.subTest(hole=hole):
                action, why, _ = bb(hole, call, pot, big, opponents, eff_low=low)
                self.assertEqual(action, "call")
                self.assertTrue(why.endswith(st.BB_WIDE_SUITED), why)

    def test_qh8h_at_a_multiway_price_now_calls(self):
        # 10:27 Qh8h folded 10000 into 44950 (18%; 2026-10-26): Q8s plays multiway (deep).
        self.assertEqual(
            bb(["Qh", "8h"], 10000, 44950, 5000, 3, eff_low=500000)[0], "call"
        )

    def test_expensive_heads_up_raise_and_unread_pot_keep_the_fold(self):
        # K2s heads-up against 4bb (33%): no small raise, no good price.
        self.assertEqual(bb(["Kh", "2h"], 1500, 2995, 500)[0], "fold")
        # An unread pot never widens the defence.
        self.assertEqual(bb(["Kh", "2h"], 400, 0, 200)[0], "fold")

    def test_after_our_own_raise_a_reraise_is_no_defence(self):
        # The BB isolated limpers and faces a re-raise: the wide charts do not apply.
        result = st.decide(
            ["Ks", "6s"], [], 1000, 3995, 500, "BB", 5, True, 2, {"eff_low": 20350}
        )
        self.assertEqual(result[0], "fold")

    def test_regular_and_nit_keep_the_old_chart(self):
        for villain in ("reg", "nit"):
            with self.subTest(villain=villain):
                self.assertEqual(
                    bb(["Ks", "6s"], 1000, 3995, 500, 2, villain=villain)[0], "fold"
                )


class TestOffsuitHeadsUp(unittest.TestCase):
    """B: dominated offsuit hands call a small raise heads-up only."""

    def test_real_heads_up_folds_become_calls(self):
        for hole, call, pot, big, eff, low in (
            # 18.11 14:36 4a8800d9ed86:15 A5o against a 2bb raise.
            (["As", "5d"], 500, 750, 500, 113500, 113500),
            # 28.11 23:03 5d84b1ad016a:136 98o.
            (["9c", "8d"], 500, 750, 500, 24050, 24050),
            # 26.11 22:13 8d8c387a6c77:33 A9o against a station, 23.6%.
            (["Ah", "9c"], 1000, 3245, 500, None, 32750),
        ):
            with self.subTest(hole=hole):
                action, why, _ = bb(hole, call, pot, big, 1, eff=eff, eff_low=low)
                self.assertEqual(action, "call")
                self.assertTrue(why.endswith(st.BB_WIDE_OFFSUIT_HU), why)

    def test_multiway_offsuit_folds_stay(self):
        for hole, call, pot, opponents in (
            # 16.11 03:46 fee3b8808e58:178 A7o with one caller (23%).
            (["Ac", "7d"], 1750, 5745, 2),
            # 15.11 05:46 0b4e47e1c047:314 A8o with one caller.
            (["Ah", "8s"], 2250, 6995, 2),
        ):
            with self.subTest(hole=hole):
                self.assertEqual(bb(hole, call, pot, 500, opponents)[0], "fold")

    def test_more_players_than_the_pot_shows_is_not_heads_up(self):
        # A pot read at its lower bound must not hide a caller the seat count proves.
        self.assertEqual(bb(["As", "5d"], 500, 750, 500, 2)[0], "fold")

    def test_regular_keeps_the_fold(self):
        self.assertEqual(bb(["As", "5d"], 500, 750, 500, 1, villain="reg")[0], "fold")


class TestHeadsUpRaise(unittest.TestCase):
    """D: heads-up against a 2.5-4bb raise more hands call than BB_VS_RAISE."""

    def test_real_heads_up_folds_become_calls(self):
        for hole, call, pot, big, low in (
            # 22.11 11:55 4c1a4deef068:3 76s against 4bb (33%).
            (["7h", "6h"], 1500, 2995, 500, 77551),
            # 21.11 16:04 a53c00f67df7:197 QTo against 3.75bb (26%).
            (["Qd", "Tc"], 550, 1545, 200, 13050),
            # 18.11 10:48 4f8e5c8141f9:92 QJo against 4005 at bb 1000 (K/M rounding).
            (["Qh", "Jc"], 3005, 5995, 1000, 81945),
        ):
            with self.subTest(hole=hole):
                action, why, _ = bb(hole, call, pot, big, 1, eff_low=low)
                self.assertEqual(action, "call")
                self.assertTrue(why.endswith(st.BB_WIDE_HU_RAISE), why)

    def test_bigger_raise_callers_and_regular_keep_the_fold(self):
        # 5bb raise heads-up.
        self.assertEqual(bb(["7h", "6h"], 2000, 3000, 500)[0], "fold")
        # A seat count above one is not heads-up.
        self.assertEqual(bb(["7h", "6h"], 1500, 2995, 500, 2)[0], "fold")
        self.assertEqual(bb(["7h", "6h"], 1500, 2995, 500, 1, villain="reg")[0], "fold")


class TestSmallPairSetMine(unittest.TestCase):
    """C: 22-66 in the BB set-mine a raise up to 4bb with 20 calls behind."""

    def test_real_small_pair_folds_become_calls(self):
        for hole, call, pot, big, opponents, depth in (
            # 13.11 08:26 cb167c1410ce:1 33, three callers.
            (["3h", "3c"], 400, 2595, 200, 4, dict(eff_low=20701)),
            # 17.11 04:00 aa04c39ee919:64 44, one caller.
            (["4s", "4d"], 870, 3245, 500, 2, dict(eff_low=29551)),
            # 18.11 14:17 47b4945f833e:94 66 heads-up, read eff.
            (["6c", "6d"], 500, 750, 500, 1, dict(eff=55150)),
            # 15.11 06:16 0b4e47e1c047:362 33 against a station.
            (["3s", "3d"], 1000, 3495, 500, 2, dict(eff_low=141251, villain="station")),
        ):
            with self.subTest(hole=hole):
                action, why, _ = bb(hole, call, pot, big, opponents, **depth)
                self.assertEqual(action, "call")
                self.assertTrue(why.endswith(st.BB_SET_MINE), why)

    def test_shallow_unknown_or_short_depth_folds(self):
        # 20.11 13:42 066a6164178c:106 22: 4236 behind is 7 calls of 600.
        self.assertEqual(bb(["2h", "2d"], 600, 1395, 200, 1, eff_low=4236)[0], "fold")
        self.assertEqual(bb(["2h", "2d"], 400, 1295, 200, 1)[0], "fold")
        # 12bb or less is push/fold, whatever the call.
        self.assertEqual(bb(["2h", "2d"], 100, 1200, 200, 3, eff=2400)[0], "fold")

    def test_big_raise_strong_villains_and_all_in_fold(self):
        hole = ["4s", "4d"]
        # 5bb raise.
        self.assertEqual(bb(hole, 2000, 3000, 500, 1, eff_low=90000)[0], "fold")
        for extra in (
            dict(villain="nit"),
            dict(villain="reg"),
            dict(villain_allin=True),
            dict(all_in_signal=True),
        ):
            with self.subTest(extra=extra):
                self.assertEqual(
                    bb(hole, 870, 3245, 500, 2, eff_low=29551, **extra)[0], "fold"
                )
        # After our own raise (an isolation from the BB) a re-raise is no set-mine.
        result = st.decide(
            hole, [], 870, 3245, 500, "BB", 5, True, 2, {"eff_low": 29551}
        )
        self.assertEqual(result[0], "fold")

    def test_other_seats_keep_the_exclusion(self):
        for pos in ("MP", "CO", "BTN", "SB"):
            with self.subTest(pos=pos):
                result = st.decide(
                    ["4s", "4d"], [], 870, 3245, 500, pos, 5, False, 2, {"eff": 90000}
                )
                self.assertEqual(result[0], "fold")

    def test_bb_small_pairs_are_playable(self):
        self.assertTrue(st.playable_preflop(["2h", "2d"], "BB", 5, 10000, 200))


class TestReviewGuards(unittest.TestCase):
    """Review xhigh 2026-12-02: every new BB call needs one proven raise and a deep, unconflicted,
    all-in-free spot without a nit or regular in the hand."""

    WIDE = (
        (["5h", "4h"], 1500, 2250, 500, 1),  # bb vs raise hu
        (["Kh", "2h"], 500, 1250, 500, 1),  # bb wide suited
        (["As", "5d"], 500, 750, 500, 1),  # bb wide offsuit hu
        (["4h", "4d"], 1000, 2250, 500, 1),  # bb set mine
    )

    def test_each_branch_calls_in_the_clean_spot(self):
        for hole, call, pot, big, opponents in self.WIDE:
            with self.subTest(hole=hole):
                self.assertEqual(
                    bb(hole, call, pot, big, opponents, eff=50000)[0], "call"
                )

    def test_any_failed_guard_keeps_the_fold(self):
        for extra in (
            dict(villain_allin=True, hero_covers=True),
            dict(all_in_signal=True),
            dict(allin_badge_max=True),
            dict(single_raise=False),
            dict(single_raise=None),
            dict(amount_conflict=True),
            dict(hero_stack_conflict=True),
            dict(table_read={"nit": True, "reg": False}),
            dict(table_read={"nit": False, "reg": True}),
        ):
            for hole, call, pot, big, opponents in self.WIDE:
                with self.subTest(extra=extra, hole=hole):
                    self.assertEqual(
                        bb(hole, call, pot, big, opponents, eff=50000, **extra)[0],
                        "fold",
                    )

    def test_short_or_unknown_depth_keeps_the_fold(self):
        for depth in (dict(eff_low=3000), dict()):
            for hole, call, pot, big, opponents in self.WIDE:
                with self.subTest(depth=depth, hole=hole):
                    self.assertEqual(
                        bb(hole, call, pot, big, opponents, **depth)[0], "fold"
                    )

    def test_a_caller_in_the_pot_is_not_heads_up_whatever_the_seat_count(self):
        # 2bb raise and a cold call (pot 2750) with the caller's cards missed: opponents == 1.
        self.assertEqual(bb(["As", "5d"], 500, 2750, 500, 1, eff=50000)[0], "fold")

    def test_set_mine_needs_a_read_pot(self):
        self.assertEqual(
            st.decide(
                ["4h", "4d"],
                [],
                1000,
                None,
                500,
                "BB",
                5,
                False,
                1,
                {"eff": 50000, "single_raise": True},
            )[0],
            "fold",
        )


class TestSessionReportReasons(unittest.TestCase):
    def test_each_new_reason_is_named_apart_in_the_session_report(self):
        labels = {
            session_report._decision_reason(
                {"street": "preflop", "why": "K2s BB" + reason}
            )
            for reason in (
                st.BB_WIDE_SUITED,
                st.BB_WIDE_OFFSUIT_HU,
                st.BB_WIDE_HU_RAISE,
                st.BB_SET_MINE,
            )
        }
        self.assertEqual(len(labels), 4)
        self.assertNotIn("префлоп-правило диапазона и позиции", labels)


class TestSetMinePostflopRuntime(unittest.TestCase):
    def setUp(self):
        for obj, name, value in (
            (loop.table, "table_layout", []),
            (loop.table, "dealer_seat", "ME"),
        ):
            patcher = mock.patch.object(obj, name, return_value=value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_delivered_set_mine_call_marks_the_no_set_guard_but_not_a_limp(self):
        captured = []

        def factory(*args, **kwargs):
            session = SessionState(*args, **kwargs)
            captured.append(session)
            return session

        with mock.patch.object(scenes, "SessionState", side_effect=factory):
            _, _, _, session = scenes.TestCbetRuntime().run_turn(
                ["4h", "4d"],
                board_cards=[],
                facing_bet=True,
                aggressor=False,
                baseline_decision=("call", "44 BB" + st.BB_SET_MINE, 0),
                bb=500,
                pot=3245,
            )
        self.assertTrue(session.hand.small_pair_limp)
        self.assertFalse(session.hand.preflop_limp)
        tracking.track_hand(session, ["Kh", "Qd"], [], observation=object())
        self.assertFalse(session.hand.small_pair_limp)

    def test_no_set_on_the_flop_checks_or_folds(self):
        ctx = {"small_pair_limp": True, "eff": 40000}
        board = ["Kh", "9s", "7c"]
        self.assertEqual(
            st.decide(["4h", "4d"], board, 0, 3000, 500, "BB", 5, False, 2, ctx)[0],
            "check",
        )
        self.assertEqual(
            st.decide(["4h", "4d"], board, 1000, 4000, 500, "BB", 5, False, 2, ctx)[0],
            "fold",
        )


if __name__ == "__main__":
    unittest.main()
