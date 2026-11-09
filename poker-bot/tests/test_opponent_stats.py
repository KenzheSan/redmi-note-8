"""Opponent statistics from finished journal hands: c-bet folds, preflop pushes, postflop aggression."""

import os
import tempfile
import unittest
from copy import deepcopy
from types import SimpleNamespace
from unittest import mock

from pokerbot.adapters import journal, storage
from pokerbot.adapters.vision import layout, table
from pokerbot.engine import observations, tracking
from pokerbot.engine.state import SessionState
from pokerbot.poker import players
from pokerbot.poker import strategy as st


def action(seq, street, seat, act, allin=False):
    return {
        "seq": seq,
        "street": street,
        "type": "action",
        "seat": seat,
        "action": act,
        "allin": allin,
    }


class TestObserveHand(unittest.TestCase):
    def test_real_hand_fold_to_our_cbet(self):
        # ecbf3f69eeaf:14: we c-bet the flop on the BTN, BL (Даша) folds; TR had already left the hand.
        events = [
            action(14, "preflop", "BL", "contribution"),
            action(16, "preflop", "BL", "call"),
            {
                "seq": 25,
                "street": "flop",
                "type": "decision",
                "action": "raise",
                "why": "weak flop dry vs1 c-bet",
            },
            action(29, "flop", "ME", "bet"),
            action(37, "flop", "BL", "fold"),
        ]
        db = {}
        players.observe_hand(db, events, {"TR": "Топ ода", "ME": None, "BL": "Даша"})
        dasha, top = db["даша"], db["топ ода"]
        self.assertEqual(
            (dasha["seen"], dasha["cbet_faced"], dasha["cbet_folded"]), (1, 1, 1)
        )
        self.assertEqual((top["seen"], top["cbet_faced"]), (1, 0))
        self.assertNotIn("", db)  # our seat and unread names are not counted

    def test_call_after_cbet_and_actions_before_it(self):
        events = [
            action(3, "flop", "TL", "check"),  # before our c-bet: not a response to it
            {
                "seq": 4,
                "street": "flop",
                "type": "decision",
                "action": "raise",
                "why": "x c-bet",
            },
            action(5, "flop", "TL", "call"),
            action(6, "turn", "TL", "bet"),
            action(7, "river", "TL", "raise"),
        ]
        db = {}
        players.observe_hand(db, events, {"TL": "Bob"})
        bob = db["bob"]
        self.assertEqual((bob["cbet_faced"], bob["cbet_folded"]), (1, 0))
        self.assertEqual((bob["post_aggr"], bob["post_calls"]), (2, 1))

    def test_pusher_needs_enough_hands_and_rate(self):
        db = {}
        names = {"TL": "Shover"}
        for i in range(19):
            players.observe_hand(
                db, [action(1, "preflop", "TL", "raise", allin=i < 2)], names
            )
        self.assertFalse(players.pusher(db, "Shover"))  # 19 hands: too few
        players.observe_hand(db, [], names)
        self.assertTrue(players.pusher(db, "Shover"))  # 2 of 20 = 10%
        self.assertFalse(players.pusher(db, "Nobody"))

    def test_old_players_json_keeps_working(self):
        db = {"bob": {"hands": 25, "vpip": 15, "pfr": 2}}
        self.assertEqual(players.kind(db, "Bob"), "station")
        self.assertIn("seen=   0", players.summary(db))
        players.observe(db, "Bob", vpip=True, pfr=False)
        self.assertEqual(db["bob"]["hands"], 26)
        players.observe_hand(db, [], {"TL": "New"})
        self.assertIn(
            "VPIP=    -", players.summary(db)
        )  # seen-only entry, no division by zero


class TestRuntimeCounting(unittest.TestCase):
    def run_switch(self, dry_run, partial=False):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        history = journal.Journal(
            os.path.join(temporary.name, "history.jsonl"),
            dry_run=dry_run,
            session_id="s",
        )
        history.observe(
            1,
            ["As", "Kd"],
            {
                "time": "t1",
                "board": [],
                "pot": 15,
                "bb": 10,
                "dealer": "ME",
                "at_start": True,
                "seats": {
                    "ME": {"stack": 990, "bet": 10, "cards": True},
                    "TL": {
                        "stack": 995,
                        "bet": 5,
                        "cards": True,
                        "name": "Bob",
                        "label": "bob-note",
                    },
                },
            },
        )
        history.event("action", "t2", seat="TL", action="raise", allin=True)
        if partial:
            history.event("gap", "t2", reason="late_start")
            snapshot = deepcopy(history.hand.previous)
            snapshot.update(time="t3", board=["7s", "5h", "Td"])
            for record in snapshot["seats"].values():
                record["bet"] = 0
            history.observe(1, ["As", "Kd"], snapshot)
            snapshot = deepcopy(snapshot)
            snapshot.update(time="t4", pot=35)
            snapshot["seats"]["TL"].update(stack=975, bet=20)
            history.observe(1, ["As", "Kd"], snapshot)
        session = SessionState(history=history)
        session.hand.hole, session.hand.history_id = ("As", "Kd"), 2
        info = {"items": [], "bb": 10, "pot": 15}
        with (
            mock.patch.object(table, "table_layout", return_value=layout.SEATS_5),
            mock.patch.object(table, "read_history_seats", return_value={}),
            mock.patch.object(table, "dealer_seat", return_value=None),
            mock.patch.object(table, "acting_seat", return_value=None),
            mock.patch.object(storage, "save_players") as save,
        ):
            for _ in range(2):
                observations.observe_history(
                    session,
                    SimpleNamespace(),
                    SimpleNamespace(dry_run=dry_run, bb=None),
                    ["As", "Kd"],
                    [],
                    info=info,
                    force=True,
                )
        return session, save

    def test_finished_hand_is_counted_once_and_saved(self):
        session, save = self.run_switch(dry_run=False)
        self.assertEqual(session.players[players.profile_id("bob-note")]["pushes"], 1)
        self.assertNotIn("bob", session.players)
        save.assert_called_once_with(session.players)

    def test_dry_run_does_not_touch_statistics(self):
        session, save = self.run_switch(dry_run=True)
        self.assertEqual(session.players, {})
        save.assert_not_called()

    def test_partial_hand_saves_observed_actions_once_without_inventing_full_hand_rates(
        self,
    ):
        session, save = self.run_switch(dry_run=False, partial=True)
        record = session.players[players.profile_id("bob-note")]
        self.assertEqual(record["observed_actions"]["streets"]["flop"]["bet"], 1)
        self.assertEqual(record["observed_actions"]["hands"], 1)
        self.assertEqual(
            (record["seen"], record["pushes"], record["cbet_faced"]), (0, 0, 0)
        )
        save.assert_called_once_with(session.players)

    def test_partial_dry_run_does_not_save_action_profiles(self):
        session, save = self.run_switch(dry_run=True, partial=True)
        self.assertEqual(session.players, {})
        save.assert_not_called()


class TestNameMatching(unittest.TestCase):
    # OCR variants of one player as they appear in history.jsonl.
    TOP = [
        "Топ од",
        "Ton од",
        "Тоn oд",
        "Топ ода",
        "Топ од»",
        "Тоn од-",
        "оп од...",
        "Топ оf",
    ]

    def test_real_ocr_variants_share_one_record(self):
        db = {}
        for name in self.TOP:
            players.observe(db, name, vpip=True, pfr=False)
        self.assertEqual(list(db), ["топ од"])
        self.assertEqual(db["топ од"]["hands"], len(self.TOP))
        for a, b in (
            ("Даша", "«Даша"),
            ("Даша", "Д Даша"),
            ("police", "Lpolice"),
            ("Андрі", "Андрі..."),
        ):
            with self.subTest(a=a, b=b):
                db = {}
                players.observe(db, a, vpip=True, pfr=False)
                self.assertEqual(players.resolve(db, b), players.key(a))

    def test_different_names_and_junk_stay_apart(self):
        db = {}
        players.observe(db, "Даша", vpip=True, pfr=False)
        for name in ("Денис", "Тихон", "nrm", "Даня"):
            with self.subTest(name=name):
                self.assertEqual(players.resolve(db, name), players.key(name))
        for junk in ("25K)", "25h 1", "", None, "!"):
            with self.subTest(junk=junk):
                self.assertEqual(players.resolve(db, junk), "")
                players.observe(db, junk, vpip=True, pfr=False)
        self.assertEqual(list(db), ["даша"])

    def test_old_split_records_resolve_to_the_most_observed(self):
        db = {
            "оп од": {"hands": 1, "vpip": 1, "pfr": 0},
            "топ од": {"hands": 30, "vpip": 20, "pfr": 1},
        }
        self.assertEqual(players.resolve(db, "оп од"), "топ од")
        self.assertEqual(players.kind(db, "Ton од"), "station")


class TestStatsInStrategy(unittest.TestCase):
    def test_one_pair_folds_when_a_station_raises_our_bet(self):
        hole, board = ["Ah", "7h"], ["2s", "9c", "Ad"]
        cases = (
            ({"villain": "station", "bet_delivered_this_street": True}, "fold"),
            ({"villain": "station"}, "call"),  # a plain bet into us: unchanged
            (
                {"bet_delivered_this_street": True},
                "call",
            ),  # unknown opponent: unchanged
        )
        for ctx, expected in cases:
            with self.subTest(ctx=ctx):
                self.assertEqual(
                    st.decide(
                        hole,
                        board,
                        10000,
                        40000,
                        2000,
                        "SB",
                        5,
                        True,
                        1,
                        dict(ctx, eff=100000),
                    )[0],
                    expected,
                )

    def test_short_stack_reshove_wider_vs_pusher(self):
        # 10bb facing a raise: 88 and AJo re-shove only against a frequent pusher; 77 never.
        for hole, pusher, expected in (
            (["8c", "8d"], True, "allin"),
            (["Ah", "Jd"], True, "allin"),
            (["7c", "7d"], True, "fold"),
            (["8c", "8d"], False, "fold"),
            (["Ah", "Jd"], False, "fold"),
            (["Tc", "Td"], False, "allin"),
        ):
            with self.subTest(hole=hole, pusher=pusher):
                self.assertEqual(
                    st.preflop(
                        hole, 60, 10, "CO", 5, 85, {"eff": 100, "pusher": pusher}
                    )[0],
                    expected,
                )

    def test_villain_pusher_uses_the_single_raiser(self):
        identity = players.profile_id("bob-note")
        db = {identity: {"hands": 0, "vpip": 0, "pfr": 0, "seen": 20, "pushes": 2}}
        session = SessionState(players=db)
        info = {
            "TL": {"name": "Bob", "label": "bob-note", "bet": 100},
            "TR": {"name": "Ann", "label": "ann-note", "bet": 0},
        }
        self.assertTrue(tracking.villain_pusher(session, [], info, ["TL", "TR"]))
        tied = dict(info, TR=dict(info["TR"], bet=100))
        self.assertFalse(tracking.villain_pusher(session, [], tied, ["TL", "TR"]))


if __name__ == "__main__":
    unittest.main()
