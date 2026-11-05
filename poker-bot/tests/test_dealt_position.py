"""A seated player without cards in this deal takes no position (live 2026-10-26, 01:46:26)."""

import unittest
from types import SimpleNamespace
from unittest import mock

from pokerbot.adapters.vision import layout, table
from pokerbot.engine import tracking
from pokerbot.engine.state import HandState, SessionState

ORDER = ["TL", "TR", "BR", "ME", "BL"]


def frame(**seats):
    return {"type": "snapshot", "seats": seats}


class TestPositionSkipsUndealtSeats(unittest.TestCase):
    def position(self, dealt):
        with (
            mock.patch.object(table, "table_layout", return_value=layout.SEATS_5),
            mock.patch.object(table, "occupied", return_value=ORDER),
            mock.patch.object(table, "dealer_seat", return_value="TL"),
        ):
            return table.position(SimpleNamespace(), dealt=dealt)

    def test_sitting_out_player_is_skipped(self):
        # Dealer TL; TR sits out, so BR posts the SB and we post the BB.
        self.assertEqual(self.position({"TL", "BR", "ME", "BL"}), ("BB", 4, 5))
        self.assertEqual(self.position(None), ("MP", 5, 5))  # unknown deal: as before

    def test_proven_dealt_seat_survives_a_missing_avatar(self):
        # 2026-11-05, hand :4: BL is BTN, TL posted SB 500, TR posted BB 1000.
        # TL disappears in a later frame; ME still has the cutoff, not the BB.
        with (
            mock.patch.object(table, "table_layout", return_value=layout.SEATS_5),
            mock.patch.object(table, "occupied", return_value=["TR", "ME", "BL"]),
            mock.patch.object(table, "dealer_seat", return_value="BL"),
        ):
            self.assertEqual(
                table.position(SimpleNamespace(), dealt={"TL", "TR", "ME", "BL"}),
                ("CO", 4, 5),
            )
            self.assertEqual(table.position(SimpleNamespace()), ("BB", 3, 5))

    def test_dealt_roster_uses_only_layout_seats_and_keeps_hero_and_button(self):
        with (
            mock.patch.object(table, "table_layout", return_value=layout.SEATS_5),
            mock.patch.object(table, "occupied", return_value=["TR", "BR"]),
            mock.patch.object(table, "dealer_seat", return_value="BL"),
        ):
            self.assertEqual(
                table.position(SimpleNamespace(), dealt={"TL", "TR", "T2"}),
                ("CO", 4, 5),
            )


class TestDealtSeats(unittest.TestCase):
    def session(self, events):
        hand = SimpleNamespace(events=events)
        return SessionState(
            hand=HandState(history_id=7),
            history=SimpleNamespace(hand=hand, key=7),
        )

    def test_cards_badges_and_bets_prove_a_dealt_seat(self):
        events = [
            {
                "type": "hand_start",
                "players": {"TL": {"cards": True}, "TR": {"cards": False}},
            },
            frame(
                TL={
                    "cards": False,
                    "badge": None,
                    "bet": 0,
                },  # folding, badge not shown yet
                TR={"cards": False, "badge": None, "bet": 0},
                BR={"cards": False, "badge": "fold", "bet": 0},
                BL={"cards": False, "badge": None, "bet": 5000},
            ),
        ]
        self.assertEqual(
            tracking.dealt_seats(self.session(events)), {"TL", "BR", "BL", "ME"}
        )

    def test_no_journal_for_this_hand_gives_no_filter(self):
        session = self.session([])
        session.history.key = 6
        self.assertIsNone(tracking.dealt_seats(session))
        self.assertIsNone(tracking.dealt_seats(SessionState()))

    def test_hand_position_uses_the_dealt_seats(self):
        session = self.session(
            [
                frame(
                    TL={"cards": True},
                    TR={"cards": False},
                    BR={"bet": 2500},
                    BL={"cards": True},
                )
            ]
        )
        with mock.patch.object(
            table, "position", return_value=("BB", 4, 5)
        ) as position:
            tracking.hand_position(session, SimpleNamespace(), ["2c", "7d", "9h"])
        self.assertEqual(position.call_args.kwargs["dealt"], {"TL", "BR", "BL", "ME"})


if __name__ == "__main__":
    unittest.main()
