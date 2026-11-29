"""Regression tests for the second code review and the pasted findings (one test per finding)."""

import contextlib
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from pokerbot.adapters import android, storage
from pokerbot.adapters import logging as logger
from pokerbot.adapters.vision import cards as card_vision
from pokerbot.adapters.vision import image as screen_image
from pokerbot.adapters.vision import layout
from pokerbot.adapters.vision import table as table_vision
from pokerbot.cli import label
from pokerbot.engine import actions, loop, observations, tracking
from pokerbot.engine.state import SessionState  # noqa: E402
from pokerbot.poker import opponent_samples, players, strategy
from pokerbot.poker import strategy as st
from tests.raise_fixtures import patch_raise_frame
from tests.test_parsing import REAL_PANEL, TABLE_HEADER, settled_hand

ACTIVE_BUTTONS = {
    "buttons": [("Fold", 140, 2150), ("Call", 514, 2131), ("Raise", 835, 2150)]
}


class TestEffectiveStack(unittest.TestCase):
    def test_unread_opponent_stack_makes_depth_unknown(self):
        info = {
            "ME": {"stack": 1000, "bet": 0},
            "TL": {"stack": 100, "bet": 0},
            "TR": {"stack": None, "bet": 0},
        }
        self.assertIsNone(tracking.effective_stack(info, ["TL", "TR"]))
        # ...so a short-stack push is impossible: A4o UTG plays the normal (deep) strategy.
        self.assertEqual(
            st.preflop(["As", "4d"], 10, 10, "UTG", 5, 30, {"eff": None})[0], "fold"
        )

    def test_badge_covered_opponent_does_not_matter_behind_a_deeper_one(self):
        # 2026-10-22 16:25-16:38 K table: eff was known only when we acted first (no action badges yet).
        # A limper's stack under the badge does not matter while a deeper player is in: min(ours, deepest).
        info = {
            "ME": {"stack": 189500, "bet": 2000},
            "TL": {"stack": None, "bet": 2000},
            "TR": {"stack": 273500, "bet": 2000},
        }
        self.assertEqual(tracking.effective_stack(info, ["TL", "TR"]), 191500)
        # A covered stack still blocks the depth when every read one is shorter than us.
        info["TR"]["stack"] = 100000
        self.assertIsNone(tracking.effective_stack(info, ["TL", "TR"]))
        info["TR"]["stack"] = None
        self.assertIsNone(tracking.effective_stack(info, ["TL", "TR"]))

    def test_unread_own_stack(self):
        self.assertIsNone(
            tracking.effective_stack(
                {"ME": {"stack": None}, "TL": {"stack": 500, "bet": 0}}, ["TL"]
            )
        )

    def test_chips_in_front_count(self):
        # Opponent bet 900 and has 100 behind; we have 1000: 1000 chips are in play, not 100.
        info = {"ME": {"stack": 1000, "bet": 0}, "TL": {"stack": 100, "bet": 900}}
        self.assertEqual(tracking.effective_stack(info, ["TL"]), 1000)
        self.assertEqual(
            st.preflop(["Ah", "Qd"], 900, 10, "CO", 5, 915, {"eff": 1000})[0], "fold"
        )

    def test_deepest_opponent_and_our_blind(self):
        info = {
            "ME": {"stack": 590, "bet": 10},
            "TL": {"stack": 100, "bet": 0},
            "TR": {"stack": 3000, "bet": 20},
        }
        self.assertEqual(tracking.effective_stack(info, ["TL", "TR"]), 600)


class TestPreActionKeepsShortStackHands(unittest.TestCase):
    def test_push_hands_not_pre_folded(self):
        self.assertFalse(st.pre_check_fold(["As", "4d"], [], "CO", 5))
        self.assertFalse(st.pre_check_fold(["As", "5d"], [], "UTG", 5))
        self.assertFalse(st.pre_check_fold(["Ks", "5s"], [], "SB", 5))
        self.assertTrue(st.pre_check_fold(["7s", "2d"], [], "UTG", 5))

    def test_known_deep_stack_pre_folds_short_stack_hands(self):
        # K8s MP facing a limp with 100bb: not an open, so pre-select Check/Fold instead of waiting.
        self.assertTrue(
            st.pre_check_fold(["Kc", "8c"], [], "MP", 5, ctx={"eff": 50000, "bb": 500})
        )
        self.assertFalse(
            st.pre_check_fold(["Kc", "8c"], [], "MP", 5, ctx={"eff": 5000, "bb": 500})
        )  # 10bb
        self.assertFalse(
            st.pre_check_fold(["Kc", "8c"], [], "CO", 5, ctx={"eff": None, "bb": 500})
        )  # unknown


class TestExactOuts(unittest.TestCase):
    def test_counts(self):
        cases = [
            (["Ah", "Kd"], ["Qc", "Js", "5h"], 4),  # J-Q-K-A: only tens
            (["Ah", "Kd"], ["Qc", "Js", "2d"], 4),
            (["Jh", "9c"], ["8d", "7s", "5c"], 8),  # sixes and tens
            (
                ["6h", "Kd"],
                ["5c", "6s", "7h", "8d"],
                0,
            ),  # the straight would be on the board
            (["9h", "8h"], ["7h", "6h", "2c"], 15),
        ]
        for hole, board, want in cases:
            self.assertEqual(st.outs(hole, board), want, (hole, board))

    def test_board_only_draw_is_not_ours(self):
        self.assertEqual(st.classify(["6h", "Kd"], ["5c", "6s", "7h", "8d"]), "weak")
        self.assertEqual(
            st.decide(["6h", "Kd"], ["5c", "6s", "7h", "8d"], 20, 120, 10)[0], "fold"
        )

    def test_gutshot_to_broadway_is_priced_as_four_outs(self):
        # 90 into 400 (pot shows 490): fine for 8 outs, too much for 4 (no overcards: Q-J-A board).
        self.assertEqual(
            st.postflop(["Kh", "Td"], ["Ac", "Js", "2d"], 90, 490, False, 1)[0], "fold"
        )

    def test_gutshot_with_two_overcards_counts_eight_outs(self):
        # AK on Q-J-2: 4 straight outs + 2 per overcard = 8 outs, 16% >= 90 / 580.
        self.assertEqual(
            st.postflop(["Ah", "Kd"], ["Qc", "Js", "2d"], 90, 490, False, 1)[0], "call"
        )


class TestUnbeatableSplit(unittest.TestCase):
    def setUp(self):
        self.session = SessionState()

    def test_broadway_board_calls(self):
        self.assertEqual(
            st.postflop(
                ["7c", "2d"], ["Ah", "Kd", "Qc", "Js", "Th"], 10, 1010, False, 1
            )[0],
            "call",
        )

    def test_pre_action_does_not_fold_an_unbeatable_hand(self):
        self.assertFalse(
            st.pre_check_fold(["7c", "2d"], ["Ah", "Kd", "Qc", "Js", "Th"], "BTN", 5)
        )
        # And through pre_step: the river came before our turn, Check/Fold must not be pressed.
        self.session.pre_sig = None
        with (
            mock.patch.object(table_vision, "pre_buttons", return_value=True),
            mock.patch.object(
                card_vision,
                "read_cards",
                return_value=(["7c", "2d"], ["Ah", "Kd", "Qc", "Js", "Th"], []),
            ),
            mock.patch.object(table_vision, "position", return_value=("BTN", 5, 5)),
            mock.patch.object(table_vision, "opponents_in_hand", return_value=1),
            mock.patch.object(tracking, "track_hand", return_value=False),
            mock.patch.multiple(self.session.hand, start_pending=False),
            mock.patch.object(logger, "log"),
            mock.patch.object(actions, "tap") as tap,
        ):
            loop.pre_step(self.session, None, mock.Mock(dry_run=False), [])
        tap.assert_not_called()

    def test_beatable_board_still_folds(self):
        self.assertFalse(st.unbeatable(["7c", "2d"], ["Ah", "Kd", "Qc", "Js", "2h"]))


class TestVillainAndPfr(unittest.TestCase):
    def setUp(self):
        self.session = SessionState()

    def test_equal_bets_are_ambiguous(self):
        info = {
            "TL": {"name": "Station", "label": "station-note", "bet": 30},
            "TR": {"name": "Nit", "label": "nit-note", "bet": 30},
        }
        with mock.patch.object(
            players, "kind", side_effect=lambda db, name: name
        ) as kind:
            self.assertIsNone(
                tracking.villain_kind(self.session, [], info, ["TL", "TR"])
            )
            kind.assert_not_called()

    def test_unique_raiser_is_the_villain(self):
        info = {
            "TL": {"name": "Nit", "label": "nit-note", "bet": 30},
            "TR": {"name": "Other", "label": "other-note", "bet": 10},
        }
        with mock.patch.object(
            players, "kind", side_effect=lambda db, name: name
        ) as kind:
            self.assertEqual(
                tracking.villain_kind(self.session, [], info, ["TL", "TR"]),
                players.profile_id("nit-note"),
            )
            kind.assert_called_once_with(
                self.session.players, players.profile_id("nit-note")
            )

    def observe(self, info, in_hand, dealer="BL"):
        seen = []
        occ = ["TL", "TR", "BR", "ME", "BL"]
        with (
            mock.patch.object(table_vision, "occupied", return_value=occ),
            mock.patch.object(table_vision, "dealer_seat", return_value=dealer),
            mock.patch.object(
                players,
                "observe",
                side_effect=lambda db, n, vpip, pfr: seen.append((n, vpip, pfr)),
            ),
            mock.patch.object(storage, "save_players"),
        ):
            tracking.observe_opponents(
                self.session, None, layout.SEATS_5, info, in_hand, 10
            )
        return seen

    def test_caller_of_a_raise_gets_no_pfr(self):
        # Dealer BL -> SB TL (5), BB TR (10). BR raised to 30 and BL is proven to have folded.
        order = ["TL", "TR", "BR", "ME", "BL"]
        events = [
            {"type": "hand_start", "partial": False},
            {"type": "action", "seat": "BL", "action": "fold", "certainty": "observed"},
        ]
        info = {
            "TL": {"bet": 5},
            "TR": {"bet": 10},
            "BR": {"bet": 30},
            "ME": {"bet": 0},
            "BL": {"bet": 0},
        }
        in_hand = ["TL", "TR", "BR"]
        seen = opponent_samples.collect(info, order, "BL", in_hand, 10, events)
        self.assertEqual(seen["BR"], {"vpip": True, "pfr": True})
        # Raiser and caller both at 30: can't tell who raised -> PFR unknown, both get VPIP.
        info["TL"] = {"bet": 30}
        seen = opponent_samples.collect(info, order, "BL", in_hand, 10, events)
        self.assertEqual(seen["BR"], {"vpip": True, "pfr": None})
        self.assertEqual(seen["TL"], {"vpip": True, "pfr": None})

    def recorded_fold(self):
        """Real hand 7e3d6b0991b4:21 (16:01, dealer TR): first seen after the blinds, TR left and came
        back, TL was dealt in and folded before our first decision; every sample stayed unknown."""
        dealt = {n: {"cards": True, "badge": None, "bet": 0} for n in self.ORDER}
        folded = dict(dealt, TL={"cards": False, "badge": "fold", "bet": 0})
        folded["TR"] = {"cards": False, "badge": None, "bet": 0}
        events = [
            {"type": "hand_start", "partial": True, "players": dealt},
            {"type": "snapshot", "seats": dealt},
            {"type": "gap", "reason": "seat_left", "seat": "TR"},
            {"type": "gap", "reason": "seat_joined", "seat": "TR"},
            {"type": "gap", "reason": "cards_disappeared", "seat": "TL"},
            {"type": "action", "seat": "TL", "action": "fold", "certainty": "observed"},
            {"type": "snapshot", "seats": folded},
        ]
        info = {
            "TL": {"bet": 0},
            "TR": {"bet": 0},
            "BR": {"bet": 2000},
            "ME": {"bet": 1000},
            "BL": {"bet": 2000},
        }
        return events, info

    ORDER = ["TL", "TR", "BR", "ME", "BL"]

    def test_fold_before_our_decision_is_no_vpip(self):
        events, info = self.recorded_fold()
        seen = opponent_samples.collect(
            info, self.ORDER, "TR", ["BR", "BL"], 2000, events
        )
        self.assertEqual(seen["TL"], {"vpip": False, "pfr": False})
        # The seat change still leaves the blinds and the others unproven.
        self.assertEqual(seen["BR"], {"vpip": None, "pfr": None})
        self.assertEqual(seen["TR"], {"vpip": None, "pfr": None})

    def test_fold_badge_alone_is_not_a_fold(self):
        events, info = self.recorded_fold()
        # Never seen with cards (sitting out, or a badge left from the last hand): unknown.
        never_dealt = [e for e in events if e["type"] != "action"]
        for e in never_dealt:
            if "players" in e:
                e["players"] = dict(e["players"], TL={"cards": False, "badge": None})
            if e["type"] == "snapshot" and e["seats"]["TL"]["cards"] is True:
                e["seats"] = dict(
                    e["seats"], TL={"cards": False, "badge": None, "bet": 0}
                )
        seen = opponent_samples.collect(
            info, self.ORDER, "TR", ["BR", "BL"], 2000, never_dealt
        )
        self.assertEqual(seen["TL"], {"vpip": None, "pfr": None})
        # A new player on that seat may not be the one who folded.
        replaced = events + [{"type": "gap", "reason": "player_changed", "seat": "TL"}]
        seen = opponent_samples.collect(
            info, self.ORDER, "TR", ["BR", "BL"], 2000, replaced
        )
        self.assertEqual(seen["TL"], {"vpip": None, "pfr": None})

    def test_no_dealer_button_no_stats(self):
        info = {"TL": {"name": "a", "bet": 5}, "TR": {"name": "b", "bet": 10}}
        self.assertEqual(self.observe(info, ["TL", "TR"], dealer=None), [])


class TestHandFlags(unittest.TestCase):
    def setUp(self):
        self.session = SessionState()

    def test_new_hand_start_survives_unusable_frames(self):
        tracking.track_hand(self.session, ["Ah", "Kd"])
        self.assertTrue(self.session.hand.start_pending)
        tracking.track_hand(self.session, ["Ah", "Kd"])  # retry of the same hand
        self.assertTrue(self.session.hand.start_pending)
        with mock.patch.object(storage, "append_hand"):
            for _ in range(2):  # a start needs two agreeing frames
                tracking.record_hand_start(
                    self.session, {"ME": {"stack": 500, "bet": 0}}, 10, "BTN"
                )
        self.assertFalse(self.session.hand.start_pending)

    def turn(self, decision, board=()):
        info = {
            "bb": 10,
            "pot": 75,
            "call": 20,
            "items": TABLE_HEADER,
            "texts": [],
            "buttons": [
                ("Fold", 140, 2150),
                ("Call", 514, 2131),
                ("20", 519, 2160),
                ("Raise", 835, 2150),
            ],
        }
        args = mock.Mock(dry_run=False, bb=None)
        with (
            mock.patch.object(android, "grab"),
            mock.patch.object(table_vision, "our_turn", return_value=True),
            mock.patch.object(table_vision, "panel_open", return_value=False),
            mock.patch.object(
                card_vision, "read_cards", return_value=(["Ah", "Qd"], list(board), [])
            ),
            mock.patch.object(
                table_vision, "table_layout", return_value=layout.SEATS_5
            ),
            mock.patch.object(table_vision, "dealer_seat", return_value="BL"),
            mock.patch.object(table_vision, "position", return_value=("CO", 5, 5)),
            mock.patch.object(screen_image, "png_from"),
            mock.patch.object(table_vision, "read_table", return_value=info),
            mock.patch.object(
                tracking,
                "table_context",
                return_value=(
                    layout.SEATS_5,
                    {"ME": {"stack": 1000, "bet": 0}},
                    ["TL"],
                    None,
                ),
            ),
            mock.patch.object(tracking, "observe_opponents"),
            mock.patch.object(tracking, "record_hand_start"),
            mock.patch.object(strategy, "decide", return_value=decision),
            mock.patch.object(logger, "log"),
            mock.patch.object(actions, "tap"),
            mock.patch.object(loop.time, "sleep"),
        ):
            loop.turn_step(self.session, args, [])

    @mock.patch.object(table_vision, "read_balance_stack", return_value=(1000, 1))
    def test_calling_a_3bet_drops_the_aggressor_flag(self, _crop):
        settled_hand(self.session, ("Ah", "Qd"))
        self.session.hand.aggressor = True
        self.turn(("call", "AQo CO", 0))
        self.assertFalse(self.session.hand.aggressor)


class TestNotInHand(unittest.TestCase):
    """Live: our cards were already flying to the muck (green ring still on, buttons faded) and the bot
    pressed Fold again - that tap could land on the next hand's pre-action bar."""

    def setUp(self):
        self.session = SessionState()

    def test_no_hole_cards_no_tap(self):
        with (
            mock.patch.object(android, "grab"),
            mock.patch.object(table_vision, "panel_open", return_value=False),
            mock.patch.object(table_vision, "our_turn", return_value=True),
            mock.patch.object(card_vision, "read_cards", return_value=([], [], [])),
            mock.patch.object(
                observations,
                "read_frame_table",
                return_value={"items": TABLE_HEADER, **ACTIVE_BUTTONS},
            ),
            mock.patch.object(actions, "tap") as tap,
            mock.patch.object(actions, "do_raise") as do_raise,
        ):
            acted = loop.turn_step(self.session, mock.Mock(dry_run=False, bb=None), [])
        self.assertFalse(acted)
        tap.assert_not_called()
        do_raise.assert_not_called()


class TestPanelLeftOpen(unittest.TestCase):
    def setUp(self):
        self.session = SessionState()

    def test_unowned_panel_is_cancelled_on_next_frame(self):
        # Only the labelled Cancel of a confirmed panel is pressed, at its OCR coordinates.
        taps = []
        cancel = table_vision.panel_from_items(REAL_PANEL)["cancel"]
        with (
            mock.patch.object(
                observations,
                "read_frame_table",
                return_value={"items": TABLE_HEADER + REAL_PANEL, "buttons": []},
            ),
            mock.patch.object(card_vision, "read_cards", return_value=([], [], [])),
            mock.patch.object(android, "grab"),
            mock.patch.object(table_vision, "panel_open", return_value=True),
            mock.patch.object(table_vision, "our_turn", return_value=True),
            mock.patch.object(logger, "log"),
            mock.patch.object(
                android.subprocess,
                "run",
                side_effect=lambda cmd, **kw: taps.append(tuple(cmd[-2:])),
            ),
            mock.patch.object(loop.time, "sleep"),
        ):
            acted = loop.turn_step(self.session, mock.Mock(dry_run=False, bb=None), [])
        self.assertTrue(acted)
        self.assertEqual(taps, [(str(cancel.x), str(cancel.y))])

    def test_not_in_dry_run(self):
        with (
            mock.patch.object(android, "grab"),
            mock.patch.object(table_vision, "panel_open", return_value=True),
            mock.patch.object(table_vision, "our_turn", return_value=False),
            mock.patch.object(card_vision, "read_cards", return_value=([], [], [])),
            mock.patch.object(
                observations,
                "read_frame_table",
                return_value={"items": TABLE_HEADER + REAL_PANEL, "buttons": []},
            ),
            mock.patch.object(loop, "pre_step"),
            mock.patch.object(android.subprocess, "run") as run,
        ):
            loop.turn_step(self.session, mock.Mock(dry_run=True, bb=None), [])
        run.assert_not_called()


class TestPanelNotOpened(unittest.TestCase):
    def setUp(self):
        patch_raise_frame(self)
        self.session = SessionState()

    def test_no_blind_cancel_tap(self):
        taps = []
        with (
            mock.patch.object(actions, "tap", return_value=mock.Mock(returncode=0)),
            mock.patch.object(screen_image, "png_from"),
            mock.patch.object(android, "grab", return_value=mock.Mock()),
            mock.patch.object(table_vision, "read_panel", return_value={}),
            mock.patch.object(table_vision, "pre_button_selected", return_value=None),
            mock.patch.object(table_vision, "panel_open", return_value=False),
            mock.patch.object(table_vision, "our_turn", return_value=True),
            mock.patch.object(
                card_vision, "read_cards", return_value=(["As", "Ad"], [], [])
            ),
            mock.patch.object(
                android.subprocess,
                "run",
                side_effect=lambda cmd, **kw: taps.append(cmd),
            ),
            mock.patch.object(loop.time, "sleep"),
            mock.patch.object(actions.storage, "keep_debug", return_value="shot.png"),
        ):
            result = actions.do_raise(
                self.session, 50, expected_cards=(("As", "Ad"), ())
            )
        self.assertEqual(
            (result, taps),
            (
                "panel not confirmed (the tap may have acted: a call, an all-in or a"
                " pre-action); waiting without input; shot shot.png",
                [],
            ),
        )


class TestButtonsText(unittest.TestCase):
    def setUp(self):
        self.session = SessionState()

    def test_call_is_not_all_in(self):
        pre = {"buttons": [("Check/Fold", 132, 2132), ("Call 20", 509, 2140)]}
        self.assertEqual(
            table_vision.button_state(pre), "pre"
        )  # the "all" inside "Call" must not make it active
        self.assertEqual(
            table_vision.button_state(
                {"buttons": [("Fold", 140, 2150), ("All-in", 835, 2150)]}
            ),
            "active",
        )

    def test_fold_call_only_panel_is_active(self):
        # Facing an all-in there is no Raise button: Fold + Call must still be our decision.
        panel = {
            "buttons": [("Fold", 147, 2152), ("Call", 514, 2131), ("100", 519, 2160)]
        }
        self.assertEqual(table_vision.button_state(panel), "active")

    def test_real_pre_action_panel(self):
        # OCR of a real pre-action bar: "Check/Fold" is read as two lines on the left.
        pre = {
            "buttons": [
                ("/x", 115, 2037),
                ("Check", 132, 2132),
                ("Fold", 146, 2159),
                ("Call", 509, 2132),
                ("10", 516, 2159),
                ("Call Any", 835, 2152),
            ]
        }
        self.assertEqual(table_vision.button_state(pre), "pre")
        self.assertEqual(
            table_vision.button_state(
                {"buttons": [("Check", 132, 2132), ("Fold", 146, 2159)]}
            ),
            "pre",
        )

    @mock.patch.object(table_vision, "read_balance_stack", return_value=(1000, 1))
    def test_aa_calls_an_all_in_with_fold_call_panel(self, _crop):
        settled_hand(self.session, ("As", "Ad"))
        info = {
            "bb": 10,
            "pot": 1015,
            "call": 1000,
            "items": TABLE_HEADER,
            "texts": [],
            "buttons": [("Fold", 147, 2152), ("Call", 514, 2131), ("1K", 519, 2160)],
        }
        with (
            mock.patch.object(android, "grab"),
            mock.patch.object(table_vision, "our_turn", return_value=True),
            mock.patch.object(table_vision, "panel_open", return_value=False),
            mock.patch.object(
                card_vision, "read_cards", return_value=(["As", "Ad"], [], [])
            ),
            mock.patch.object(
                table_vision, "table_layout", return_value=layout.SEATS_5
            ),
            mock.patch.object(table_vision, "dealer_seat", return_value="BL"),
            mock.patch.object(table_vision, "position", return_value=("CO", 5, 5)),
            mock.patch.object(screen_image, "png_from"),
            mock.patch.object(table_vision, "read_table", return_value=info),
            mock.patch.object(
                tracking,
                "table_context",
                return_value=(
                    layout.SEATS_5,
                    {"ME": {"stack": 1000, "bet": 0}},
                    ["TL"],
                    None,
                ),
            ),
            mock.patch.object(tracking, "observe_opponents"),
            mock.patch.object(tracking, "record_hand_start"),
            mock.patch.object(logger, "log"),
            mock.patch.object(actions, "tap") as tap,
            mock.patch.object(actions, "do_raise") as do_raise,
            mock.patch.object(loop.time, "sleep"),
        ):
            acted = loop.turn_step(self.session, mock.Mock(dry_run=False, bb=None), [])
        self.assertTrue(acted)
        # AA wants to re-raise, but there is no Raise button: it calls straight away - never a timeout.
        do_raise.assert_not_called()
        self.assertEqual([c.args[1] for c in tap.call_args_list], ["mid"])

    def test_call_amount_read_together(self):
        with mock.patch.object(
            android,
            "ocr",
            return_value=[{"t": "Call 20", "x": 500, "y": 2140, "w": 90, "h": 30}],
        ):
            self.assertEqual(table_vision.read_table("x")["call"], 20)


class TestLabelValidation(unittest.TestCase):
    def run_set(self, labels):
        with (
            mock.patch.object(
                label, "load_unknown", return_value=[{"grid": [], "aspect": 1}] * 3
            ),
            mock.patch.object(storage, "atomic_json_dump") as dump,
            mock.patch.object(label.os, "remove"),
            mock.patch.object(card_vision, "load_templates", return_value=[]),
            mock.patch("builtins.print"),
        ):
            label.set_labels(labels)
        return dump

    def test_bad_labels_rejected(self):
        for bad in ("A,,K", "A,KA,K", "A,X,K"):
            with self.assertRaises(SystemExit, msg=bad):
                self.run_set(bad)

    def test_good_labels(self):
        dump = self.run_set("A,10,-")
        self.assertEqual([t["rank"] for t in dump.call_args.args[1][-2:]], ["A", "T"])


class TestPreStepBoardDealing(unittest.TestCase):
    def setUp(self):
        self.session = SessionState()

    def test_partial_flop_is_ignored(self):
        self.session.pre_sig = None
        with (
            mock.patch.object(table_vision, "pre_buttons", return_value=True),
            mock.patch.object(
                card_vision, "read_cards", return_value=(["7s", "2d"], ["Kc"], [])
            ),
            mock.patch.object(actions, "tap") as tap,
        ):
            loop.pre_step(self.session, None, mock.Mock(dry_run=False), [])
        tap.assert_not_called()
        self.assertIsNone(self.session.pre_sig)


class TestPreActionButtonSafety(unittest.TestCase):
    """Live TT free-turn fold: preliminary buttons must not send an input."""

    # OCR recorded from debug/check-fold-reported.png, including the separate middle Check.
    PRE_CHECK_BUTTONS = [
        ("/x", 118, 2037),
        ("Check", 132, 2132),
        ("Fold", 146, 2159),
        ("Check", 492, 2152),
        ("Call Any", 835, 2152),
    ]

    def setUp(self):
        self.session = SessionState()

    def run_pre(
        self,
        buttons,
        repeat=False,
        dry_run=False,
        patch_turn=True,
        hole=None,
        board=None,
        pos="BTN",
    ):
        frame, fresh = object(), object()
        hole = ["Jd", "2c"] if hole is None else hole
        board = ["5d", "2s", "6h"] if board is None else board
        with (
            mock.patch.object(self.session, "pre_sig", None),
            mock.patch.multiple(
                self.session.hand,
                hole=tuple(hole),
                aggressor=False,
                start_pending=False,
                between_hands=False,
                empty_frames=0,
            ),
            mock.patch.object(table_vision, "pre_buttons", return_value=True),
            mock.patch.object(table_vision, "our_turn", return_value=False)
            if patch_turn
            else contextlib.nullcontext(),
            mock.patch.object(
                card_vision, "read_cards", return_value=(hole, board, [])
            ),
            mock.patch.object(table_vision, "position", return_value=(pos, 2, 5)),
            mock.patch.object(table_vision, "opponents_in_hand", return_value=1),
            mock.patch.object(android, "grab", return_value=fresh),
            mock.patch.object(screen_image, "png_from", return_value="fresh.png"),
            mock.patch.object(
                table_vision, "read_table", return_value={"buttons": buttons}
            ),
            mock.patch.object(logger, "log"),
            mock.patch.object(actions, "tap") as tap,
        ):
            loop.pre_step(self.session, frame, mock.Mock(dry_run=dry_run), [])
            if repeat:
                loop.pre_step(self.session, frame, mock.Mock(dry_run=dry_run), [])
            return [c.args[1] for c in tap.call_args_list], self.session.pre_sig

    def test_free_check_is_not_pressed_as_pre_fold_when_timer_is_missed(self):
        buttons = [("Fold", 140, 2150), ("Check", 509, 2132), ("Raise", 835, 2150)]
        self.assertEqual(self.run_pre(buttons), ([], None))

    def test_active_call_bar_is_not_pressed_as_pre_fold(self):
        buttons = [
            ("Fold", 140, 2150),
            ("Call", 514, 2131),
            ("50", 519, 2160),
            ("Raise", 835, 2150),
        ]
        self.assertEqual(self.run_pre(buttons), ([], None))

    def test_unread_bar_is_not_pressed(self):
        self.assertEqual(self.run_pre([]), ([], None))

    def test_repeated_pre_action_frames_wait_without_sending_input(self):
        # Neither Check/Fold -> Fold nor Check -> Call can be made safe by a prior frame check.
        taps, sig = self.run_pre(self.PRE_CHECK_BUTTONS, repeat=True)
        self.assertEqual((taps, sig), ([], None))

    def test_recorded_tt_turn_does_not_press_a_pre_action(self):
        # 2026-10-23 11:03:45: the left pre-action was followed by a Fold at zero observed bets.
        self.assertEqual(
            self.run_pre(
                self.PRE_CHECK_BUTTONS,
                repeat=True,
                hole=["Ts", "Td"],
                board=["Qc", "Kh", "6c", "2c"],
            ),
            ([], None),
        )

    def test_free_preflop_bb_waits_for_our_turn_too(self):
        self.assertEqual(
            self.run_pre(
                self.PRE_CHECK_BUTTONS,
                hole=["8c", "7d"],
                board=[],
                pos="BB",
            ),
            ([], None),
        )

    def test_turn_arriving_during_ocr_cancels_the_pre_selection(self):
        # The left button is a real Fold once it's our turn: the last frame before the tap must agree.
        with mock.patch.object(table_vision, "our_turn", side_effect=[False, True]):
            taps, sig = self.run_pre(self.PRE_CHECK_BUTTONS, patch_turn=False)
        self.assertEqual((taps, sig), ([], None))

    def test_pre_action_call_bar_waits_for_our_turn(self):
        buttons = [
            ("Check", 132, 2132),
            ("Fold", 146, 2159),
            ("Call", 509, 2132),
            ("50", 516, 2159),
            ("Call Any", 835, 2152),
        ]
        self.assertEqual(self.run_pre(buttons), ([], None))

    def test_unread_middle_does_not_select_check_fold(self):
        buttons = [("Check", 132, 2132), ("Fold", 146, 2159), ("Call Any", 835, 2152)]
        self.assertEqual(self.run_pre(buttons), ([], None))

    def test_dry_run_never_presses_pre_action(self):
        self.assertEqual(self.run_pre(self.PRE_CHECK_BUTTONS, dry_run=True)[0], [])


class TestHiddenStackDigits(unittest.TestCase):
    """Live table: OCR read '.87K' (digit under the action badge) and '.8K' (avatar glow) as 87K / 8K."""

    def setUp(self):
        self.session = SessionState()

    def test_leading_dot_is_unknown(self):
        self.assertIsNone(table_vision.parse_amount(".87K"))
        self.assertIsNone(table_vision.parse_amount(".8K"))
        self.assertEqual(table_vision.parse_amount("5.78K"), 5780)

    def test_stack_under_badge_is_dropped(self):
        items = [{"t": "5.78K", "x": 961, "y": 238, "w": 95, "h": 30}]
        with mock.patch.object(
            table_vision, "badge", side_effect=lambda s, cx, cy: cx == 845 and cy == 290
        ):
            self.assertIsNone(
                table_vision.read_seats(items, layout.SEATS_5, s=object())["TR"][
                    "stack"
                ]
            )
        self.assertEqual(
            table_vision.read_seats(items, layout.SEATS_5)["TR"]["stack"], 5780
        )

    def test_cached_clean_stack_is_used(self):
        self.session.hand.stacks = {}
        clean = {"ME": {"stack": 1000, "bet": 0}, "TL": {"stack": 400, "bet": 100}}
        hidden = {"ME": {"stack": 1000, "bet": 0}, "TL": {"stack": None, "bet": 100}}
        with (
            mock.patch.object(
                table_vision, "table_layout", return_value=layout.SEATS_5
            ),
            mock.patch.object(table_vision, "in_hand_seats", return_value=["TL"]),
        ):
            with mock.patch.object(table_vision, "read_seats", return_value=clean):
                tracking.table_context(self.session, None, [])
            with mock.patch.object(table_vision, "read_seats", return_value=hidden):
                _, info, _, eff = tracking.table_context(self.session, None, [])
        self.assertEqual(
            (info["TL"]["stack"], info["TL"]["bet"], eff), (None, 100, 500)
        )

    def test_no_clean_reading_means_unknown(self):
        self.session.hand.stacks = {}
        hidden = {"ME": {"stack": 1000, "bet": 0}, "TL": {"stack": None, "bet": 100}}
        with (
            mock.patch.object(
                table_vision, "table_layout", return_value=layout.SEATS_5
            ),
            mock.patch.object(table_vision, "in_hand_seats", return_value=["TL"]),
            mock.patch.object(table_vision, "read_seats", return_value=hidden),
        ):
            self.assertIsNone(tracking.table_context(self.session, None, [])[3])


if __name__ == "__main__":
    unittest.main()
