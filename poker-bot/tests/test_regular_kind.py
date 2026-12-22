"""A regular is recognised by statistics, never by the user's note (user, 2026-12-22)."""

import unittest

from pokerbot.engine import tracking
from pokerbot.engine.state import SessionState
from pokerbot.poker import players

FATIFS = dict(vpip=178, vpip_hands=891, vpip_unknown=485, pfr=107, pfr_hands=860)
ANNIA = dict(vpip=51, vpip_hands=266, vpip_unknown=197, pfr=29, pfr_hands=250)


def kind(**profile):
    return players.kind({"label:x": dict(hands=0, **profile)}, "label:x")


class TestRegularKind(unittest.TestCase):
    def test_the_two_regulars_the_user_confirmed(self):
        self.assertEqual(kind(**FATIFS), "reg")
        self.assertEqual(kind(**ANNIA), "reg")

    def test_a_short_history_stays_unknown(self):
        self.assertIsNone(kind(vpip=20, vpip_hands=99, pfr=12, pfr_hands=99))

    def test_a_tight_caller_is_not_a_regular(self):
        self.assertIsNone(kind(vpip=50, vpip_hands=200, pfr=24, pfr_hands=200))

    def test_the_range_edges(self):
        self.assertEqual(kind(vpip=32, vpip_hands=100, pfr=16, pfr_hands=100), "reg")
        self.assertIsNone(kind(vpip=33, vpip_hands=100, pfr=17, pfr_hands=100))

    def test_the_other_kinds_keep_their_priority(self):
        self.assertEqual(kind(vpip=32, vpip_hands=100, pfr=31, pfr_hands=100), "maniac")
        self.assertEqual(kind(vpip=70, vpip_hands=100, pfr=5, pfr_hands=100), "station")
        self.assertEqual(kind(vpip=10, vpip_hands=100, pfr=8, pfr_hands=100), "nit")


class TestNotesCarryNoKind(unittest.TestCase):
    def test_a_note_without_statistics_says_nothing(self):
        for label in ("ufl", "tochka", "fiolet", "vasya", "jit"):
            with self.subTest(label=label):
                info = {"TL": {"name": None, "label": label, "bet": 0}}
                session = SessionState()
                self.assertIsNone(tracking.villain_kind(session, ["Tc"], info, ["TL"]))
                self.assertFalse(tracking.regular_seated(session, info))

    def test_the_seated_regular_comes_from_the_profile(self):
        session = SessionState()
        session.players["label:fatifs"] = dict(hands=891, **FATIFS)
        info = {"TL": {"label": "fatifs"}, "ME": {"stack": 5000}, "TR": None}
        self.assertTrue(tracking.regular_seated(session, info))
        self.assertEqual(
            tracking.villain_kind(session, ["Tc"], {"TL": info["TL"]}, ["TL"]), "reg"
        )


if __name__ == "__main__":
    unittest.main()
