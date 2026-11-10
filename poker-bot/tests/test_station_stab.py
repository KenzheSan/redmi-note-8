"""Station labels require their own proven after-check observations."""

import unittest

from pokerbot.engine import tracking
from pokerbot.engine.state import SessionState
from tests.test_check_trap_stab import evaluate


def profile(kind="station", bet=6, check=1, confirmed=True):
    return dict(
        kind=kind, after_check=dict(bet=bet, check=check), identity_confirmed=confirmed
    )


class TestStationStab(unittest.TestCase):
    def test_hu_station_both_halves(self):
        results = [
            evaluate(
                hand_id=f"station:{i}",
                villain="station",
                after_check={"bet": 6, "check": 1},
                opponent_kinds={"TR": profile()},
            )
            for i in range(30)
        ]
        self.assertEqual({r["action"] for r in results}, {"raise", "check"})
        for r in results:
            self.assertEqual(r["line"], "check_trap_stab")
            self.assertEqual(r["action"] == "check", r["mix"]["sample"] < 0.5)
            self.assertIn("station_stab_override stab=6/7", r["reasons"])

    def test_hu_insufficient_unconfirmed_and_nit(self):
        for p in (
            profile(bet=2, check=1),
            profile(bet=4, check=3),
            profile(confirmed=False),
            profile("nit", 7, 0),
        ):
            with self.subTest(p=p):
                self.assertEqual(
                    evaluate(
                        villain=p["kind"],
                        after_check=p["after_check"],
                        opponent_kinds={"TR": p},
                    )["action"],
                    "raise",
                )

    def test_multiway_requires_each_stations_own_sample(self):
        for station, other, allowed in (
            (profile(), profile(None, 0, 0, False), True),
            (profile(bet=1, check=0), profile(None), False),
            (profile(), profile("nit", 7, 0), False),
            (profile(), profile("station", 1, 0), False),
            (profile(confirmed=False), profile(None), False),
        ):
            r = evaluate(
                opponents=["TR", "BR"], opponent_kinds={"TR": station, "BR": other}
            )
            self.assertEqual(r["line"] == "check_trap_stab", allowed)

    def test_tracking_binds_own_counts_to_confirmed_identity(self):
        session = SessionState()
        session.players = {
            "label:oleg": {
                "after_hero_check": {"bet": 6, "check": 1},
                "hands": 20,
                "vpip": 20,
                "pfr": 0,
            }
        }
        info = {"TR": {"label": "oleg"}, "BR": {"label": None}}
        result = tracking.trap_opponents(session, info, ["TR", "BR"])
        self.assertEqual(result["TR"]["kind"], "station")
        self.assertEqual(result["TR"]["after_check"], {"bet": 6, "check": 1})
        self.assertTrue(result["TR"]["identity_confirmed"])
        self.assertFalse(result["BR"]["identity_confirmed"])
        self.assertIsNone(result["BR"]["after_check"])
