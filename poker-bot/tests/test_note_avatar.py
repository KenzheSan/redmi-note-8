"""Players without letters in their nickname are identified by the avatar (13.11, '.' players)."""

import unittest
from types import SimpleNamespace

from pokerbot.adapters.vision import layout
from pokerbot.adapters.vision import player_notes as note_vision
from pokerbot.engine import player_notes
from pokerbot.engine.state import SessionState
from pokerbot.poker import players
from tests.test_note_vision import (
    profile_items,
    profile_screen,
    recorded_note_frame,
)

MUHAMMAD = "notes-avatar-muhammad-20261113.json.gz"
VALERY = "notes-avatar-valery-20261113.json.gz"


def dimmed(screen, felt=(0, 110, 70), keep=0.45):
    """A folded seat blends its picture with the felt; the profile keeps full colour."""
    return SimpleNamespace(
        w=screen.w,
        h=screen.h,
        px=lambda x, y: tuple(
            round(keep * v + (1 - keep) * f) for v, f in zip(screen.px(x, y), felt)
        ),
    )


class TestAvatarVision(unittest.TestCase):
    def test_profile_matches_only_the_seat_it_was_opened_from(self):
        screen = recorded_note_frame(MUHAMMAD)
        profile = note_vision.profile_avatar(screen)
        self.assertTrue(
            note_vision.same_avatar(
                note_vision.seat_avatar(screen, "TL", layout.SEATS_5), profile
            )
        )
        for seat in ("TR", "BR", "BL"):
            with self.subTest(seat=seat):
                self.assertFalse(
                    note_vision.same_avatar(
                        note_vision.seat_avatar(screen, seat, layout.SEATS_5), profile
                    )
                )

    def test_bottom_seat_under_the_turn_timer_still_matches(self):
        screen = recorded_note_frame(VALERY)
        self.assertTrue(
            note_vision.same_avatar(
                note_vision.seat_avatar(screen, "BL", layout.SEATS_5),
                note_vision.profile_avatar(screen),
            )
        )

    def test_dimmed_folded_seat_matches_its_profile(self):
        screen = recorded_note_frame(MUHAMMAD)
        self.assertTrue(
            note_vision.same_avatar(
                note_vision.seat_avatar(dimmed(screen), "TL", layout.SEATS_5),
                note_vision.profile_avatar(screen),
            )
        )

    def test_default_silhouette_proves_nothing(self):
        screen = recorded_note_frame(VALERY)
        self.assertIsNone(note_vision.seat_avatar(screen, "BR", layout.SEATS_5))
        self.assertFalse(note_vision.same_avatar(None, None))

    def test_another_seat_picture_is_a_different_avatar(self):
        screen = recorded_note_frame(MUHAMMAD)
        profile = note_vision.profile_avatar(screen)
        own = note_vision.seat_avatar(screen, "TL", layout.SEATS_5)
        self.assertFalse(note_vision.different_avatar(own, profile))
        folded = note_vision.seat_avatar(dimmed(screen), "TL", layout.SEATS_5)
        self.assertFalse(note_vision.different_avatar(folded, profile))
        other = note_vision.seat_avatar(screen, "TR", layout.SEATS_5)
        self.assertIsNotNone(other)
        self.assertTrue(note_vision.different_avatar(other, profile))

    def test_unmeasurable_pictures_prove_no_difference(self):
        screen = recorded_note_frame(MUHAMMAD)
        own = note_vision.seat_avatar(screen, "TL", layout.SEATS_5)
        flat = tuple((120.0, 120.0, 120.0) for _ in own)
        self.assertFalse(note_vision.different_avatar(own, None))
        self.assertFalse(note_vision.different_avatar(None, own))
        self.assertFalse(note_vision.different_avatar(own, own[:-1]))
        self.assertFalse(note_vision.different_avatar(own, flat))
        self.assertFalse(note_vision.same_avatar(own, flat))

    def test_symbol_name_profile_keeps_note_state_apart(self):
        view = note_vision.read(profile_items(name="..."), profile_screen(), 5)
        self.assertEqual(view["kind"], "profile_loading")
        self.assertNotIn("add", view)
        self.assertTrue(view["unnamed"]["empty"])
        self.assertIn("add", view["unnamed"])


class TestPending(unittest.TestCase):
    def test_seat_without_a_readable_name_is_queued_with_no_letters(self):
        session = SessionState()
        snapshot = {
            "seats": {
                "TL": {"name": None, "stack": 10000, "stack_step": 1},
                "TR": {"name": "...", "stack": 5000, "stack_step": 1},
                "BR": {"name": None, "stack": None, "stack_step": 0},
                "BL": {"name": "Rom", "stack": 4000, "stack_step": 1},
            }
        }
        self.assertEqual(
            player_notes._pending(session, snapshot),
            {"TL": "", "TR": "", "BL": players.skeleton("Rom")},
        )


class TestVisitedPicture(unittest.TestCase):
    def test_letterless_seat_stays_queued_after_a_visit(self):
        session = SessionState()
        session.player_notes = {"visits": {"TL": ""}, "visited_pictures": {"TL": (1,)}}
        snapshot = {"seats": {"TL": {"name": None, "stack": 10000, "stack_step": 1}}}
        self.assertEqual(player_notes._pending(session, snapshot), {"TL": ""})
        self.assertEqual(session.player_notes["visited_pictures"], {"TL": (1,)})

    def test_a_named_player_in_the_seat_drops_the_visited_picture(self):
        session = SessionState()
        session.player_notes = {"visits": {"TL": ""}, "visited_pictures": {"TL": (1,)}}
        snapshot = {"seats": {"TL": {"name": "Rom", "stack": 10000, "stack_step": 1}}}
        player_notes._pending(session, snapshot)
        self.assertEqual(session.player_notes["visited_pictures"], {})


class TestIdentifiedNote(unittest.TestCase):
    def setUp(self):
        self.screen = recorded_note_frame(MUHAMMAD)
        self.attempt = {
            "name": "",
            "picture": note_vision.seat_avatar(self.screen, "TL", layout.SEATS_5),
        }
        self.loading = {
            "kind": "profile_loading",
            "close": (184, 735),
            "unnamed": {"empty": True, "add": (330, 1200)},
        }

    def test_matching_avatar_allows_the_add_control(self):
        note = player_notes._identified_note(self.attempt, self.loading, self.screen)
        self.assertEqual(note, {"empty": True, "add": (330, 1200), "close": (184, 735)})

    def test_another_seat_picture_is_a_changed_identity(self):
        self.attempt["picture"] = note_vision.seat_avatar(
            self.screen, "TR", layout.SEATS_5
        )
        self.assertIs(
            player_notes._identified_note(self.attempt, self.loading, self.screen),
            False,
        )

    def test_unloaded_profile_waits(self):
        self.loading["unnamed"] = {}
        self.attempt["picture"] = note_vision.seat_avatar(
            self.screen, "TR", layout.SEATS_5
        )
        self.assertIsNone(
            player_notes._identified_note(self.attempt, self.loading, self.screen)
        )
        self.attempt["picture"] = note_vision.seat_avatar(
            self.screen, "TL", layout.SEATS_5
        )
        self.assertIsNone(
            player_notes._identified_note(self.attempt, self.loading, self.screen)
        )

    def test_placeholder_picture_waits_instead_of_failing(self):
        base = self.screen
        placeholder = SimpleNamespace(
            w=base.w,
            h=base.h,
            px=lambda x, y: (
                (153, 153, 153) if 185 <= x < 488 and 850 <= y < 1153 else base.px(x, y)
            ),
        )
        self.assertIsNone(
            player_notes._identified_note(self.attempt, self.loading, placeholder)
        )

    def test_named_attempt_still_compares_names_only(self):
        attempt = {"name": players.skeleton("Muha..."), "picture": None}
        named = {"kind": "profile", "name": "Muhammad ...", "close": (184, 735)}
        self.assertIs(player_notes._identified_note(attempt, named, self.screen), named)
        self.assertIsNone(
            player_notes._identified_note(attempt, self.loading, self.screen)
        )
        other = dict(named, name="Газопровод")
        self.assertIs(player_notes._identified_note(attempt, other, self.screen), False)


if __name__ == "__main__":
    unittest.main()
