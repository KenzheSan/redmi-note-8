"""Current-frame input regressions from the 12 November journal; no device access."""

import json
import unittest
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from pokerbot.adapters.vision import table
from pokerbot.engine import tracking
from pokerbot.engine.state import HandState, SessionState
from pokerbot.poker import players, strategy


class TestEffOpponentReads(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        path = Path(__file__).with_name("fixtures") / "eff-opponent-reads-20261112.json"
        cls.events = json.loads(path.read_text())["events"]

    def snapshot(self, hand_id):
        return deepcopy(next(e for e in self.events if e["hand_id"] == hand_id))

    def context(self, snapshot):
        session = SessionState(hand=HandState(history_id=1))
        raw = deepcopy(snapshot["seats"])
        opponents = [s for s, r in raw.items() if s != "ME" and r["cards"]]
        with (
            mock.patch.object(table, "table_layout", return_value=list(raw)),
            mock.patch.object(table, "read_seats", return_value=raw),
            mock.patch.object(table, "in_hand_seats", return_value=opponents),
        ):
            _, info, opponents, eff = tracking.table_context(
                session, SimpleNamespace(), []
            )
        return session, info, opponents, eff

    def test_glebak_3000_rounded_above_200_selects_current_label(self):
        snapshot = self.snapshot("d54eacecaa2d:83")
        session, info, opponents, _ = self.context(snapshot)
        self.assertIsNone(info["TL"]["bet"])
        self.assertEqual(tracking.villain_seat([], info, opponents), "TL")
        detail = tracking.villain_diagnostics(session, [], info, opponents, None)
        self.assertEqual(detail["profile_id"], "label:глебак")
        self.assertEqual(detail["reason"], "too_few_known_hands")

    def test_jj_two_rounded_bets_have_one_proven_leader(self):
        _, info, opponents, _ = self.context(self.snapshot("d54eacecaa2d:125"))
        self.assertEqual(tracking.villain_seat([], info, opponents), "TL")

    def test_lesik_fine_rounded_bet_never_becomes_exact_money(self):
        _, info, opponents, _ = self.context(self.snapshot("2051eb16752a:17"))
        original = deepcopy(info)
        self.assertEqual(tracking.villain_seat([], info, opponents), "TL")
        self.assertEqual(info, original)
        self.assertIsNone(info["TL"]["bet"])

    def test_overlapping_or_unread_other_bet_stays_ambiguous(self):
        _, info, opponents, _ = self.context(self.snapshot("d54eacecaa2d:83"))
        for value, step in ((3000, 10), (None, 0)):
            with self.subTest(value=value):
                info["BL"].update(
                    bet=None, shown_bet=value, bet_step=step, bet_exact=False
                )
                self.assertIsNone(tracking.villain_seat([], info, opponents))

    def test_coarse_rounding_does_not_select_a_profile(self):
        _, info, opponents, _ = self.context(self.snapshot("d54eacecaa2d:83"))
        info["TL"]["bet_step"] = 1000
        self.assertIsNone(tracking.villain_seat([], info, opponents))

    def test_conflicting_rounding_metadata_does_not_select_a_profile(self):
        for exact, step in ((False, 1), (True, 10), (None, 10), (False, True)):
            with self.subTest(exact=exact, step=step):
                _, info, opponents, _ = self.context(self.snapshot("d54eacecaa2d:83"))
                info["TL"].update(bet=None, bet_exact=exact, bet_step=step)
                self.assertIsNone(tracking.villain_seat([], info, opponents))

    def test_postflop_multiway_and_missing_label_keep_their_guards(self):
        session, info, opponents, _ = self.context(self.snapshot("d54eacecaa2d:83"))
        flop = ["Kd", "Qc", "7h"]
        # Since 2026-11-16 the unique bettor of the street is the villain postflop too.
        self.assertEqual(tracking.villain_seat(flop, info, opponents), "TL")
        # A bet another opponent already matched, or no bet at all, names nobody.
        for amount in (info["TL"]["bet"], 0):
            with self.subTest(amount=amount):
                for seat in opponents:
                    info[seat].update(bet=amount, bet_exact=True, bet_step=1)
                self.assertIsNone(tracking.villain_seat(flop, info, opponents))
        session, info, opponents, _ = self.context(self.snapshot("d54eacecaa2d:83"))
        info["TL"].pop("label")
        detail = tracking.villain_diagnostics(session, [], info, opponents, None)
        self.assertEqual(detail["reason"], "label_unread")

    def test_duplicate_and_unconfirmed_identity_never_uses_another_profile(self):
        session, info, opponents, _ = self.context(self.snapshot("d54eacecaa2d:83"))
        session.players["label:глебак"] = dict(hands=20, vpip=20, pfr=0)
        info["BL"]["label"] = info["TL"]["label"]
        self.assertIsNone(tracking.villain_kind(session, [], info, opponents))
        info["BL"]["label"] = "иневит"
        session.history = SimpleNamespace(key=1, hand=SimpleNamespace(profile_ids={}))
        self.assertIsNone(tracking.villain_kind(session, [], info, opponents))

    def test_hidden_deeper_opponent_still_cannot_open_allin(self):
        _, info, opponents, eff = self.context(self.snapshot("d54eacecaa2d:6"))
        self.assertEqual(tracking._depth_amount(info["ME"], "stack"), 33450)
        self.assertEqual(tracking._depth_amount(info["TL"], "stack") + 200, 24650)
        self.assertIsNone(info["TR"]["stack"])
        self.assertIsNone(eff)
        self.assertIsNone(tracking.effective_stack(info, opponents))
        result = strategy.decide(
            ["As", "Ah"],
            ["Kd", "Qc", "7h"],
            0,
            4025,
            200,
            "BTN",
            5,
            False,
            len(opponents),
            {"eff": eff},
        )
        self.assertNotEqual(result[0], "allin")
        self.assertEqual(players.identities(info)["TL"], "label:панда")


if __name__ == "__main__":
    unittest.main()
