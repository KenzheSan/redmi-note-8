"""A regular is recognised by statistics, never by the user's note (user, 2026-12-22)."""

import copy
import unittest
from types import SimpleNamespace
from unittest import mock

from pokerbot.engine import decision_context, tracking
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


class TestSplitLabel(unittest.TestCase):
    """OCR reads the note annia also as annıa; players.json of 22.12 holds both profiles."""

    DOTLESS = dict(vpip=46, vpip_hands=310, vpip_unknown=136, pfr=21, pfr_hands=290)

    def test_both_spellings_share_one_kind(self):
        db = {"label:annia": dict(ANNIA), "label:annıa": dict(self.DOTLESS)}
        before = copy.deepcopy(db)
        for name in db:
            with self.subTest(name=name):
                self.assertEqual(players.kind(db, name), "reg")
        self.assertEqual(db, before)

    def test_an_unseen_spelling_uses_the_known_profile(self):
        self.assertEqual(
            players.kind({"label:annia": dict(ANNIA)}, "label:annıa"), "reg"
        )

    def test_other_letters_stay_different_players(self):
        self.assertIsNone(players.kind({"label:annia": dict(ANNIA)}, "label:annla"))


class TestRarelyPlays(unittest.TestCase):
    """gucci: 10 of 85 known hands played, 35 unknown; the unknown ones keep the nit label away."""

    def test_the_gap_between_nit_and_regular(self):
        for vpip, known, expected in ((10, 85, True), (15, 100, False), (5, 49, False)):
            db = {"label:gucci": dict(vpip=vpip, vpip_hands=known, vpip_unknown=35)}
            with self.subTest(vpip=vpip, known=known):
                self.assertIsNone(players.kind(db, "label:gucci"))
                self.assertIs(players.rarely_plays(db, "label:gucci"), expected)
        self.assertFalse(players.rarely_plays({}, None))


class TestPassivePreflop(unittest.TestCase):
    """bot196 / zed0107 (one player) limps AA, KK and QQ: 6 raises in 695 known hands."""

    def passive(self, **profile):
        return players.passive_preflop({"label:x": dict(hands=0, **profile)}, "label:x")

    def test_real_profiles_and_edges(self):
        for vpip, known, pfr, expected in (
            (510, 695, 6, True),
            (85, 143, 0, True),
            (178, 891, 107, False),
            (60, 100, 3, True),
            (60, 100, 4, False),
            (60, 99, 0, False),
        ):
            with self.subTest(known=known, pfr=pfr):
                self.assertIs(
                    self.passive(vpip=vpip, vpip_hands=known, pfr=pfr), expected
                )

    def test_an_unknown_player_is_not_passive(self):
        self.assertFalse(players.passive_preflop({}, "label:x"))
        self.assertFalse(players.passive_preflop({}, None))

    def test_the_decision_context_carries_the_read(self):
        info = {"BR": {"label": "bot196", "bet": 0}}
        session = SessionState()
        session.players["label:bot196"] = dict(
            hands=695, vpip=510, vpip_hands=695, pfr=6, pfr_hands=392
        )
        with mock.patch.object(
            tracking, "current_identity", return_value="label:bot196"
        ):
            ctx, _, _ = decision_context.build(
                session,
                SimpleNamespace(),
                [],
                {"call": 1750, "pot": 2495, "bb": 500},
                history_hand=None,
                seat_info=info,
                in_hand=["BR"],
                eff=None,
                bb=500,
            )
        self.assertEqual(ctx["villain"], "station")
        self.assertIs(ctx["villain_passive_preflop"], True)
        self.assertEqual(ctx["preflop_kinds"], {"BR": "station"})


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
