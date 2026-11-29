"""Fewer auto-note cancels on a misread table nickname (29.11, backlog: cut the cancels).

24-29.11: 105 of 135 note cancels were 'profile_identity_changed' (~3.8 s each, the player stays
unlabelled). On the 15 saved shots the profile was the right player every time; the table name
misread it:
- the dealer chip 'Ⓓ' before the nickname read as a letter: 'DArslan®' for 'Arslan Turga...',
  'ДЕрдоС.' for 'Ердос Байбо...', 'DCepren' for 'Сергей' (44 of 105 cancels at the dealer seat,
  31 of them with a leading D/Д);
- diacritics: 'Renē' / 'Rene' for 'René Bauma...';
- a garbled nickname whose avatar is the profile's: 'Апека!' for 'Алексей Бог...' (correlation
  0.98, other seats <= 0.44), 'DoadTK®' for 'badTikhon' (0.97).
The leading letter is dropped only at the dealer seat; the avatar proof is the agreed 13.11 one
(correlation >= 0.85, a plain silhouette proves nothing), taken from the seat before the tap."""

import unittest
from types import SimpleNamespace

from pokerbot.adapters.vision import player_notes as note_vision
from pokerbot.engine import player_notes
from pokerbot.engine.state import HandState, SessionState
from pokerbot.poker import players
from pokerbot.poker.history import HandHistory
from tests.test_note_vision import recorded_note_frame

ALEKSEY = "notes-identity-aleksey-20261127.json.gz"  # 27.11 23:54 BR 'Апека!'
TIKHON = "notes-identity-tikhon-20261124.json.gz"  # 24.11 15:17 BR 'DoadTK®'
CLOSE = (184, 735)


def profile(name):
    return {"kind": "profile", "name": name, "close": CLOSE}


def attempt(table_name, *, dealer=False, seat_picture=None):
    return {
        "name": players.skeleton(table_name),
        "picture": None,
        "dealer": dealer,
        "seat_picture": seat_picture,
    }


class TestDealerChip(unittest.TestCase):
    def test_real_dealer_seat_names(self):
        screen = recorded_note_frame(ALEKSEY)
        for table_name, card in (
            ("DArslan®", "Arslan Turga..."),
            ("ДЕрдоС.", "Ердос Байбо..."),
            ("DCepren", "Сергей"),
        ):
            with self.subTest(table_name):
                view = profile(card)
                self.assertIs(
                    player_notes._identified_note(
                        attempt(table_name, dealer=True), view, screen
                    ),
                    view,
                )

    def test_not_the_dealer_keeps_the_letter(self):
        # A real 'D...' name on another seat: 'Dmitry' is not the profile 'Mitry...'.
        screen = recorded_note_frame(ALEKSEY)
        self.assertIs(
            player_notes._identified_note(
                attempt("DArslan®"), profile("Arslan Turga..."), screen
            ),
            False,
        )
        self.assertIs(
            player_notes._identified_note(
                attempt("Dmitry"), profile("Mitry Kozlo..."), screen
            ),
            False,
        )


class TestDiacritics(unittest.TestCase):
    def test_real_rene(self):
        screen = recorded_note_frame(ALEKSEY)
        for table_name in ("Renē", "Rene"):
            with self.subTest(table_name):
                view = profile("René Bauma...")
                self.assertIs(
                    player_notes._identified_note(attempt(table_name), view, screen),
                    view,
                )

    def test_skeleton_drops_marks(self):
        self.assertEqual(players.skeleton("René"), players.skeleton("Rene"))


class TestNamedSeatAvatar(unittest.TestCase):
    def test_real_garbled_names_match_by_avatar(self):
        for fixture, table_name, card in (
            (ALEKSEY, "Апека!", "Алексей Бог..."),
            (TIKHON, "DoadTK®", "badTikhon"),
        ):
            with self.subTest(table_name):
                screen = recorded_note_frame(fixture)
                view = profile(card)
                note = attempt(
                    table_name, seat_picture=note_vision.seat_avatar(screen, "BR")
                )
                self.assertIs(player_notes._identified_note(note, view, screen), view)

    def test_another_seat_or_no_picture_is_still_another_player(self):
        screen = recorded_note_frame(ALEKSEY)
        view = profile("Алексей Бог...")
        for seat_picture in (note_vision.seat_avatar(screen, "TL"), None):
            with self.subTest(picture=seat_picture is not None):
                note = attempt("Апека!", seat_picture=seat_picture)
                self.assertIs(player_notes._identified_note(note, view, screen), False)

    def test_loading_profile_waits(self):
        screen = recorded_note_frame(ALEKSEY)
        note = attempt("Апека!", seat_picture=note_vision.seat_avatar(screen, "BR"))
        loading = {"kind": "profile_loading", "close": CLOSE, "unnamed": {}}
        self.assertIsNone(player_notes._identified_note(note, loading, screen))


class TestCandidateKeepsTheSeatPicture(unittest.TestCase):
    def test_named_seat_records_its_picture_and_the_dealer(self):
        base = recorded_note_frame(ALEKSEY)
        frame = SimpleNamespace(w=1080, h=2340, _history_time="now", px=base.px)
        board = ["Qs", "8c", "3h"]
        hand = HandHistory("notes:1", ["Ah", "Kd"])
        seat = {"cards": True, "label": None, "stack": 2000, "stack_step": 1}
        hand.previous = {
            "time": "now",
            "board": board,
            "table_size": 5,
            "dealer": "BR",
            "seats": {
                "ME": {"cards": False, "badge": "fold"},
                "BR": dict(seat, name="Апека!"),
                "TL": dict(seat, name="other", label="regular"),
            },
        }
        hand.events = [{"type": "input_sent", "action": "fold"}]
        journal = SimpleNamespace(hand=hand, key=1, disabled=False)
        session = SessionState(history=journal, hand=HandState(history_id=1))
        target = player_notes._candidate(
            session, frame, board, {"buttons": [], "items": []}
        )
        self.assertEqual(target["seat"], "BR")
        self.assertIs(target["dealer"], True)
        self.assertTrue(
            note_vision.same_avatar(
                target["seat_picture"], note_vision.profile_avatar(base)
            )
        )
        # The name proof stays the first one: a named seat is not an avatar-only seat.
        self.assertIsNone(target["picture"])


if __name__ == "__main__":
    unittest.main()
