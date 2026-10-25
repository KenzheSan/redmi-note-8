"""The posted blinds prove the button when the dealer chip is misread (live 2026-10-26, 01:49:41)."""

import unittest
from types import SimpleNamespace
from unittest import mock

from pokerbot.adapters.vision import table
from pokerbot.engine import tracking
from pokerbot.engine.state import HandState, SessionState
from pokerbot.poker import forced_bets

ORDER = ["TL", "TR", "BR", "ME", "BL"]


def seat(bet=0, cards=True, badge=None, step=1):
    return {
        "bet": bet,
        "bet_step": step,
        "bet_exact": step == 1,
        "cards": cards,
        "badge": badge,
    }


def snap(seats, bb=5000):
    return {"type": "snapshot", "seat_order": ORDER, "seats": seats, "bb": bb}


# 01:49:40: TL limped, TR folded, BR posted the SB, we posted the BB; BL is an empty seat.
LIVE = snap(
    {
        "TL": seat(5000, badge="check_call"),
        "TR": seat(0, cards=False),
        "BR": seat(2500),
        "ME": seat(5000),
    }
)


class TestButtonFromBlinds(unittest.TestCase):
    def test_live_hand_points_to_the_seat_before_the_small_blind(self):
        # TR folded (no cards now) but was dealt: the deal's seats come from the caller.
        dealt = {"TL", "TR", "BR", "ME"}
        self.assertEqual(forced_bets.button_from_blinds(LIVE, dealt), "TR")

    def test_a_dealt_seat_missing_from_the_frame_proves_nothing(self):
        # 2026-10-24 07:42:57: TR (dealt, the real button) was not read; TL looked like the button.
        frame = snap({"TL": seat(0), "BR": seat(2500), "ME": seat(5000), "BL": seat(0)})
        dealt = {"TL", "TR", "BR", "ME", "BL"}
        self.assertIsNone(forced_bets.button_from_blinds(frame, dealt))

    def test_heads_up_button_posts_the_small_blind(self):
        hu = snap({"TL": seat(2500), "ME": seat(5000)})
        self.assertEqual(forced_bets.button_from_blinds(hu, {"TL", "ME"}), "TL")

    def test_no_proof_without_one_clear_small_blind_and_big_blind_after_it(self):
        dealt = {"TL", "TR", "BR", "ME"}
        cases = {
            "no small blind": {
                "TL": seat(5000),
                "TR": seat(0),
                "BR": seat(0),
                "ME": seat(5000),
            },
            "two small blinds": {
                "TL": seat(2500),
                "TR": seat(0),
                "BR": seat(2500),
                "ME": seat(5000),
            },
            "no big blind after it": {
                "TL": seat(0),
                "TR": seat(0),
                "BR": seat(2500),
                "ME": seat(0),
            },
            "unread bet": {
                "TL": seat(0),
                "TR": seat(None, step=0),
                "BR": seat(2500),
                "ME": seat(5000),
            },
        }
        for name, seats in cases.items():
            with self.subTest(name):
                self.assertIsNone(forced_bets.button_from_blinds(snap(seats), dealt))
        self.assertIsNone(
            forced_bets.button_from_blinds(snap(LIVE["seats"], bb=None), dealt)
        )


class TestHandPositionTrustsTheBlinds(unittest.TestCase):
    def session(self, events):
        return SessionState(
            hand=HandState(history_id=9, dealer="BR", dealer_confirmed=True),
            history=SimpleNamespace(hand=SimpleNamespace(events=events), key=9),
        )

    def test_blinds_override_a_misread_chip(self):
        events = [
            {
                "type": "hand_start",
                "players": {s: seat() for s in ("TL", "TR", "BR", "ME")},
            },
            LIVE,
        ]
        session = self.session(events)
        with (
            mock.patch.object(table, "table_layout", return_value=[]),
            mock.patch.object(table, "dealer_seat", return_value="BR"),
            mock.patch.object(table, "position", return_value=("BB", 4, 5)) as position,
        ):
            self.assertEqual(
                tracking.hand_position(session, SimpleNamespace(), []), ("BB", 4, 5)
            )
        self.assertEqual(position.call_args.kwargs["dealer"], "TR")

    def test_without_blind_proof_the_chip_decides_as_before(self):
        session = self.session([{"type": "hand_start", "players": {"ME": seat()}}])
        self.assertIsNone(tracking.blind_button(session))


class TestTablePositionDealerOverride(unittest.TestCase):
    def test_given_dealer_replaces_the_chip(self):
        with (
            mock.patch.object(table, "table_layout", return_value=[None] * 5),
            mock.patch.object(table, "occupied", return_value=["TL", "TR", "BR", "ME"]),
            mock.patch.object(table, "dealer_seat", return_value="BR"),
        ):
            self.assertEqual(
                table.position(SimpleNamespace(), dealer="TR"), ("BB", 4, 5)
            )
            self.assertEqual(table.position(SimpleNamespace()), ("SB", 4, 5))


if __name__ == "__main__":
    unittest.main()
