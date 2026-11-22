"""Blind positions follow the seats dealt in, not every seated player.

Journal 18-22.11: 448 hands had a seated player without cards (sitting out or waiting for the BB) on
the first frame. The blind proof counted that seat as a position, so the start never completed, and
the occupied order put the blinds on the wrong seats (opponent samples took a posted BB for an entry).
Real hand 2960df39872b:17 (18.11 23:40): dealer TL, SB TR, BR sits out, BB is ME.
"""

import unittest
from copy import deepcopy
from types import SimpleNamespace
from unittest import mock

from pokerbot.adapters import storage
from pokerbot.adapters.vision import layout
from pokerbot.adapters.vision import table as table_vision
from pokerbot.engine import tracking
from pokerbot.engine.state import SessionState
from pokerbot.poker import (
    analysis,
    forced_bets,
    history,
    history_events,
    opponent_responses,
    opponent_samples,
    players,
)

ORDER = ["TL", "TR", "BR", "ME", "BL"]


def seat(stack, bet, cards=True, bet_step=1, stack_step=100, badge=None):
    return {
        "stack": stack,
        "bet": bet,
        "name": None,
        "cards": cards,
        "badge": badge,
        "bet_step": bet_step,
        "bet_exact": bet_step == 1,
        "stack_step": stack_step,
        "stack_exact": stack_step == 1,
    }


def frame(time, pot, pot_step, seats, dealer="TL"):
    return {
        "time": time,
        "board": [],
        "pot": pot,
        "pot_step": pot_step,
        "bb": 1000,
        "at_start": False,
        "dealer": dealer,
        "actor": None,
        "table_size": 5,
        "seat_order": list(ORDER),
        "seats": seats,
    }


# 23:40:47.338: TR's small blind is still counting up (375), BR shows no cards and no stack.
COUNTING = frame(
    "2026-11-18T23:40:47.338",
    500,
    1,
    {
        "TL": seat(20000, 0),
        "TR": seat(None, 375, stack_step=0),
        "BR": seat(None, 0, cards=False, stack_step=0),
        "ME": seat(383000, 0, stack_step=1000),
        "BL": seat(107000, 0, stack_step=1000),
    },
)
# The same table a moment before any chip (as in 109 of 128 sit-out proofs of 18-22.11): only a
# frame with no chip at all proves the sit-out (review 2026-11-22).
FIRST = deepcopy(COUNTING)
FIRST.update(time="2026-11-18T23:40:46.500", pot=None, pot_step=0)
FIRST["seats"]["TR"]["bet"] = 0
# 23:40:48.669: the blinds are posted (ME's 1K label is rounded), pot 1.5K.
BLINDS = frame(
    "2026-11-18T23:40:48.669",
    1500,
    10,
    {
        "TL": seat(20000, 0),
        "TR": seat(318000, 500, stack_step=1000),
        "BR": seat(None, 0, cards=False, stack_step=0),
        "ME": seat(382000, 1000, bet_step=10, stack_step=1000),
        "BL": seat(107000, 0, stack_step=1000),
    },
)


def observe(*frames):
    hand = history.HandHistory("2960df39872b:17", ["Kd", "5s"])
    for f in frames:
        hand.observe(deepcopy(f))
    return hand


def kinds(hand, kind):
    return [e for e in hand.events if e["type"] == kind]


class SitOutBlindTests(unittest.TestCase):
    def test_blind_seats_skip_a_seat_proven_to_sit_out(self):
        self.assertEqual(forced_bets.blind_seats(BLINDS, {"BR"}), ("TR", "ME"))
        self.assertTrue(forced_bets.proves_blinds(BLINDS, {"BR"}))

    def test_first_frame_before_the_blinds_proves_the_sit_out(self):
        # TR's blind is still counting up (375): nobody can have acted, so no fold hides at BR.
        self.assertEqual(history.sat_out_before_blinds(FIRST), {"BR"})
        # With both blinds shown, a seat without cards may be a fresh fold before its badge.
        self.assertEqual(history.sat_out_before_blinds(BLINDS), set())

    def test_single_frame_with_both_blinds_stays_strict(self):
        # Review 2026-11-22: a single frame cannot tell a sit-out from UTG's fold before its badge.
        self.assertIsNone(forced_bets.blind_seats(BLINDS))
        self.assertFalse(forced_bets.proves_blinds(BLINDS))
        normalized, _ = forced_bets.recover(BLINDS)
        self.assertFalse(normalized["at_start"])
        hand = observe(BLINDS)
        self.assertFalse(history_events.start_complete(hand.events))

    def test_real_hand_with_a_sitting_out_seat_starts_complete(self):
        hand = observe(FIRST, BLINDS)
        self.assertTrue(hand.events[0]["awaiting_blinds"])
        posted = kinds(hand, "blinds_posted")
        self.assertEqual([(e["small"], e["big"]) for e in posted], [("TR", "ME")])
        self.assertEqual(posted[0]["sitting_out"], ["BR"])
        self.assertTrue(history_events.start_complete(hand.events))
        self.assertEqual(kinds(hand, "gap"), [])
        self.assertEqual(kinds(hand, "action"), [])

    def test_seat_without_cards_must_show_nothing(self):
        # A bet or a badge in front of a seat without cards is an action, not a sitting-out player.
        for change in ({"bet": 1000}, {"badge": "fold"}, {"cards": None}):
            with self.subTest(change=change):
                shown = deepcopy(BLINDS)
                shown["seats"]["BR"].update(change)
                self.assertFalse(forced_bets.proves_blinds(shown, {"BR"}))
                self.assertFalse(history.blind_wait_frame(shown, {"BR"}))
                self.assertEqual(history.sat_out_before_blinds(shown), set())

    def test_button_on_a_seat_without_cards_proves_nothing(self):
        # 32 first frames of 18-22.11 read the button on a leaving seat; the next frame moved it.
        dead = deepcopy(BLINDS)
        dead["dealer"] = "BR"
        self.assertIsNone(forced_bets.blind_seats(dead, {"BR"}))
        self.assertFalse(forced_bets.proves_blinds(dead, {"BR"}))
        self.assertFalse(history.blind_wait_frame(dead, {"BR"}))

    def test_cards_leaving_a_dealt_seat_end_the_wait(self):
        # BL held cards on the first frame: losing them before the blinds is a fold, not a sit-out.
        folded = deepcopy(BLINDS)
        folded["seats"]["BL"]["cards"] = False
        hand = observe(FIRST, folded)
        self.assertEqual(kinds(hand, "blinds_posted"), [])
        self.assertFalse(history_events.start_complete(hand.events))

    def test_cards_dealt_late_to_a_seat_keep_the_proof(self):
        # Not seen within a deal in 18-22.11 (the 11 seats that got cards later held the next
        # deal's cards, 15-30 s on); if it happens, the proof frame decides.
        first = deepcopy(FIRST)
        first["seats"]["BL"]["cards"] = False
        hand = observe(first, BLINDS)
        self.assertTrue(history_events.start_complete(hand.events))

    def test_fold_seen_only_after_the_blinds_is_no_sit_out(self):
        # Review 2026-11-22: BL had no cards yet on the zero frame, got them while the blinds
        # counted up (a held-back frame) and shows none on the blinds frame: that is a fold.
        first = deepcopy(FIRST)
        first["seats"]["BL"]["cards"] = False
        counting = deepcopy(FIRST)
        counting["time"] = "2026-11-18T23:40:48.000"
        counting["seats"]["TR"]["bet"] = 450
        folded = deepcopy(BLINDS)
        folded["seats"]["BL"]["cards"] = False
        hand = history.HandHistory("2960df39872b:17", ["Kd", "5s"])
        hand.observe(deepcopy(first))
        self.assertTrue(hand.awaiting_blinds)
        hand._counting_up = lambda snapshot: True  # the next frame is held back
        hand.observe(deepcopy(counting))
        del hand._counting_up
        hand.observe(deepcopy(folded))
        self.assertEqual(kinds(hand, "blinds_posted"), [])
        self.assertFalse(history_events.start_complete(hand.events))

    def test_seat_without_cards_on_the_blinds_frame_alone_proves_nothing(self):
        # The first frame already shows both blinds: BR may have folded before its badge.
        hand = observe(BLINDS)
        self.assertNotIn("awaiting_blinds", hand.events[0])


# Real hand 2960df39872b:21 (18.11 23:43): dealer BL, TL sits out, SB TR, BB BR. The occupied order
# put the blinds on TL and TR, so BR's posted 1K was saved as a voluntary entry (VPIP).
SAMPLE_FIRST = frame(
    "2026-11-18T23:43:11.923",
    None,
    0,
    {
        "TL": seat(None, 0, cards=False, stack_step=0),
        "TR": seat(316000, 0, stack_step=1000),
        "BR": seat(26400, 0),
        "ME": seat(381000, 0, stack_step=1000),
        "BL": seat(138000, 0, stack_step=1000),
    },
    dealer="BL",
)
SAMPLE_BLINDS = frame(
    "2026-11-18T23:43:13.263",
    1500,
    10,
    {
        "TL": seat(20000, 0, cards=False),
        "TR": seat(315000, 500, stack_step=1000),
        "BR": seat(25400, 1000, bet_step=10),
        "ME": seat(381000, 0, stack_step=1000),
        "BL": seat(138000, 0, stack_step=1000),
    },
    dealer="BL",
)
for _seat, _label in (
    ("TL", "bot681"),
    ("TR", "audale"),
    ("BR", "bot628"),
    ("BL", "bot266"),
):
    for _frame in (SAMPLE_FIRST, SAMPLE_BLINDS):
        _frame["seats"][_seat]["label"] = _label


class SitOutSampleTests(unittest.TestCase):
    def observe_opponents(self):
        session = SessionState()
        hand = history.HandHistory("2960df39872b:21", ["Jc", "9h"])
        for f in (SAMPLE_FIRST, SAMPLE_BLINDS):
            hand.observe(deepcopy(f))
        session.history = SimpleNamespace(hand=hand, key="21", event=mock.Mock())
        session.hand.history_id = "21"
        info = deepcopy(SAMPLE_BLINDS["seats"])
        seen = {}
        with (
            mock.patch.object(
                table_vision, "occupied", return_value=["TL", "TR", "BR", "ME", "BL"]
            ),
            mock.patch.object(table_vision, "dealer_seat", return_value="BL"),
            mock.patch.object(
                players,
                "observe",
                side_effect=lambda db, n, vpip, pfr: seen.update({n: (vpip, pfr)}),
            ),
            mock.patch.object(storage, "save_players"),
        ):
            tracking.observe_opponents(
                session, None, layout.SEATS_5, info, ["TR", "BR", "BL"], 1000
            )
        return seen, session

    def test_posted_big_blind_is_no_entry(self):
        seen, session = self.observe_opponents()
        # BR's rounded 1K label keeps the sample unknown; the old order made it an entry.
        self.assertEqual(seen["label:bot628"], (None, None))
        # TR waits for the end of the hand as the small blind (the old order made it the BB).
        pending = (session.pending_samples or {}).get("seats", {})
        self.assertEqual(pending["TR"]["posted"], 500)

    def test_sitting_out_player_gets_no_sample(self):
        seen, session = self.observe_opponents()
        self.assertNotIn("label:bot681", seen)
        self.assertNotIn("TL", (session.pending_samples or {}).get("seats", {}))


class SitOutPositionTests(unittest.TestCase):
    def test_range_positions_skip_a_seat_without_cards(self):
        # Hand 2960df39872b:21: the occupied order made TR the BB and BR a middle position.
        hand = history.HandHistory("2960df39872b:21", ["Jc", "9h"])
        for f in (SAMPLE_FIRST, SAMPLE_BLINDS):
            hand.observe(deepcopy(f))
        self.assertEqual(
            analysis._positions(hand, ORDER),
            {"BL": "BTN", "TR": "SB", "BR": "BB", "ME": "CO"},
        )


class SitOutStatisticsTests(unittest.TestCase):
    def finished_hand(self):
        hand = history.HandHistory("2960df39872b:21", ["Jc", "9h"])
        for f in (SAMPLE_FIRST, SAMPLE_BLINDS):
            hand.observe(deepcopy(f))
        hand.finish("new_hand", "2026-11-18T23:43:20")
        return hand

    def test_sitting_out_player_gets_no_hand_seen(self):
        # Review 2026-11-22: once the start completed, TL (bot681, no cards) got seen=1, which
        # dilutes the pusher rate pushes/seen.
        hand = self.finished_hand()
        self.assertTrue(opponent_responses.complete(hand.events))
        db = {}
        players.observe_hand(
            db,
            hand.events,
            opponent_responses.dealt_identities(hand.events, hand.profile_ids),
        )
        self.assertNotIn("label:bot681", db)
        self.assertEqual(db["label:audale"]["seen"], 1)
        profiles = opponent_responses.collect(hand.events)["profiles"]
        self.assertNotIn("label:bot681", profiles)
        self.assertEqual(profiles["label:bot628"]["hands"], 1)

    def test_heads_up_blinds_stay_unproven(self):
        # Heads-up the app posts the BB from the button (6 of 6 hands, 18-22.11): ME posted the
        # SB at 2960df39872b:64 while the button BR posted the BB.
        # posted_blinds keeps its old heads-up answer: strategy._opened_unlimped reads it and
        # its behaviour is not changed here (review 2026-11-22).
        self.assertEqual(
            opponent_samples.posted_blinds(["BR", "ME"], "BR", 1000),
            {"BR": 500, "ME": 1000},
        )
        info = {"BR": {"bet": 1000}, "ME": {"bet": 500}}
        seen = opponent_samples.collect(info, ["BR", "ME"], "BR", ["BR"], 1000)
        self.assertEqual(seen["BR"], {"vpip": None, "pfr": None})


def labelled(f):
    f = deepcopy(f)
    for seat_name, label in (
        ("TL", "bot681"),
        ("TR", "audale"),
        ("BR", "bot628"),
        ("BL", "bot266"),
    ):
        f["seats"][seat_name]["label"] = label
    return f


def step(previous, time, pot, **changes):
    f = deepcopy(previous)
    f.update(time=time, pot=pot)
    for seat_name, (bet, stack) in changes.items():
        f["seats"][seat_name].update(bet=bet, stack=stack, bet_step=1, bet_exact=True)
    return f


class SitOutReviewTwoTests(unittest.TestCase):
    """Second review 2026-11-22 of the sit-out proof."""

    def test_unlabelled_sitting_out_player_keeps_the_others_responses(self):
        # 68 of 126 hands with a proven sit-out lost every response: the absent player had no label.
        hand = history.HandHistory("2960df39872b:21", ["Jc", "9h"])
        for f in (SAMPLE_FIRST, SAMPLE_BLINDS):
            f = deepcopy(f)
            f["seats"]["TL"]["label"] = None
            hand.observe(f)
        hand.finish("new_hand", "2026-11-18T23:43:20")
        profiles = opponent_responses.collect(hand.events)["profiles"]
        self.assertEqual(
            set(profiles), {"label:audale", "label:bot628", "label:bot266"}
        )

    def test_shared_label_with_a_sitting_out_player_stays_ambiguous(self):
        hand = history.HandHistory("2960df39872b:21", ["Jc", "9h"])
        for f in (SAMPLE_FIRST, SAMPLE_BLINDS):
            f = deepcopy(f)
            f["seats"]["TL"]["label"] = "audale"
            hand.observe(f)
        hand.finish("new_hand", "2026-11-18T23:43:20")
        self.assertEqual(
            opponent_responses.collect(hand.events)["skipped"], "ambiguous_identity"
        )

    def test_activity_at_a_sitting_out_seat_withdraws_the_exclusion(self):
        # Cards and chips at BR after blinds_posted contradict the sit-out.
        later = deepcopy(BLINDS)
        later["time"] = "2026-11-18T23:40:50.000"
        later["seats"]["BR"].update(cards=True, bet=1000, stack=32400)
        later["pot"] = 2500
        hand = observe(FIRST, BLINDS)
        self.assertEqual(history_events.sitting_out_seats(hand.events), {"BR"})
        hand.observe(deepcopy(later))
        gaps = [
            e for e in kinds(hand, "gap") if e["reason"] == "sitting_out_contradicted"
        ]
        self.assertEqual([e["seats"] for e in gaps], [["BR"]])
        self.assertEqual(history_events.sitting_out_seats(hand.events), set())
        self.assertIn("BR", analysis._positions(hand, ORDER))

    def test_cards_dealt_after_the_first_frame_join_the_responses(self):
        # BL (first to act) shows no cards on the zero frame and holds them on the blinds frame;
        # TL's raise must offer BL a response (active came only from hand_start).
        first = labelled(FIRST)
        first["seats"]["BL"]["cards"] = False
        blinds = labelled(BLINDS)
        limp = step(blinds, "2026-11-18T23:40:50", 2500, BL=(1000, 106000))
        raised = step(limp, "2026-11-18T23:40:52", 5500, TL=(3000, 17000))
        called = step(raised, "2026-11-18T23:40:54", 7500, BL=(3000, 104000))
        hand = history.HandHistory("2960df39872b:17", ["Kd", "5s"])
        for f in (first, blinds, limp, raised, called):
            hand.observe(deepcopy(f))
        hand.finish("new_hand", "2026-11-18T23:41:00")
        posted = kinds(hand, "blinds_posted")[0]
        self.assertEqual(posted["dealt"], ["BL", "ME", "TL", "TR"])
        responses = opponent_responses.collect(hand.events)["profiles"]["label:bot266"]
        self.assertEqual(
            responses["responses"]["preflop|unknown_size|multiway"]["opportunities"], 1
        )

    def test_heads_up_chips_above_the_big_blind_stay_an_entry(self):
        # Whoever posted which blind, 3000 against a 1000 BB is voluntary; nothing is deferred.
        info = {"BR": {"bet": 3000}, "ME": {"bet": 500}}
        seen = opponent_samples.collect(info, ["BR", "ME"], "BR", ["BR"], 1000)
        self.assertIs(seen["BR"]["vpip"], True)


class SitOutReviewThreeTests(unittest.TestCase):
    """Third review 2026-11-22."""

    def test_fold_badge_on_a_held_back_frame_withdraws_the_exclusion(self):
        # BR shows a fold badge while another bet counts up; the next accepted frame lost it.
        badge = deepcopy(BLINDS)
        badge["time"] = "2026-11-18T23:40:49.500"
        badge["seats"]["BR"]["badge"] = "fold"
        clean = deepcopy(BLINDS)
        clean["time"] = "2026-11-18T23:40:50.500"
        clean["seats"]["BL"].update(bet=1000, stack=106000)
        clean["pot"] = 2500
        hand = observe(FIRST, BLINDS)
        hand._counting_up = lambda snapshot: True  # the badge frame is held back
        hand.observe(deepcopy(badge))
        del hand._counting_up
        hand.observe(deepcopy(clean))
        self.assertIn(
            "sitting_out_contradicted", [e.get("reason") for e in kinds(hand, "gap")]
        )
        self.assertEqual(history_events.sitting_out_seats(hand.events), set())
        self.assertIn("BR", analysis._positions(hand, ORDER))

    def test_entry_survives_a_disputed_raiser(self):
        # Both orders prove BR's entry; only one names it the raiser: VPIP stays, PFR unknown.
        session = SessionState()
        hand = history.HandHistory("2960df39872b:21", ["Jc", "9h"])
        unproven = labelled(
            SAMPLE_BLINDS
        )  # no pre-blind frame: TL is not proven to sit out
        hand.observe(deepcopy(unproven))
        session.history = SimpleNamespace(hand=hand, key="21", event=mock.Mock())
        session.hand.history_id = "21"
        answers = {
            5: {"BR": {"vpip": True, "pfr": True}, "TR": {"vpip": None, "pfr": None}},
            4: {"BR": {"vpip": True, "pfr": None}, "TR": {"vpip": None, "pfr": None}},
        }
        seen = {}
        with (
            mock.patch.object(
                table_vision, "occupied", return_value=["TL", "TR", "BR", "ME", "BL"]
            ),
            mock.patch.object(table_vision, "dealer_seat", return_value="BL"),
            mock.patch.object(
                opponent_samples,
                "collect",
                side_effect=lambda info, order, *a, **k: deepcopy(answers[len(order)]),
            ),
            mock.patch.object(
                players,
                "observe",
                side_effect=lambda db, n, vpip, pfr: seen.update({n: (vpip, pfr)}),
            ),
            mock.patch.object(storage, "save_players"),
        ):
            tracking.observe_opponents(
                session,
                None,
                layout.SEATS_5,
                deepcopy(unproven["seats"]),
                ["TR", "BR", "BL"],
                1000,
            )
        self.assertEqual(seen["label:bot628"], (True, None))


class SitOutReviewFourTests(unittest.TestCase):
    """Fourth review 2026-11-22."""

    def test_lagging_blind_after_the_turn_passed_proves_no_sit_out(self):
        for change in ({"actor": "BL"}, {"pot": 1500, "pot_step": 1}):
            with self.subTest(change=change):
                late = deepcopy(FIRST)
                late.update(change)
                self.assertEqual(history.sat_out_before_blinds(late), set())

    def test_any_gap_during_the_wait_ends_it(self):
        unread = deepcopy(FIRST)
        unread.update(time="2026-11-18T23:40:48.000", board=["?s", "?s", "?s"])
        hand = observe(FIRST, unread, BLINDS)
        self.assertIn("unread_board", [e.get("reason") for e in kinds(hand, "gap")])
        self.assertEqual(kinds(hand, "blinds_posted"), [])
        self.assertEqual(history_events.sitting_out_seats(hand.events), set())

    def test_next_deal_cards_withdraw_the_exclusion_safely(self):
        # 08c8cfe48072:120: the next deal's cards came under the old hand id. No event proves the
        # deal is over (review 2026-11-22), so the exclusion is withdrawn: data lost, none wrong.
        ended = deepcopy(BLINDS)
        ended["time"] = "2026-11-18T23:40:52.000"
        for name in ("TR", "ME"):
            ended["seats"][name].update(bet=0, bet_step=1, bet_exact=True)
        next_deal = deepcopy(ended)
        next_deal["time"] = "2026-11-18T23:40:58.000"
        next_deal["seats"]["BR"]["cards"] = True
        hand = observe(FIRST, BLINDS, ended, next_deal)
        reasons = [e.get("reason") for e in kinds(hand, "gap")]
        self.assertIn("sitting_out_contradicted", reasons)
        self.assertEqual(history_events.sitting_out_seats(hand.events), set())
        self.assertIsNone(history_events.proven_button(hand.events))

    def test_cards_first_seen_on_the_decision_frame_keep_the_entry(self):
        # BR's cards are visible now but not yet journaled (held-back frame); 1750 over a 1000 BB
        # is an entry in both orders.
        session = SessionState()
        hand = history.HandHistory("2960df39872b:21", ["Jc", "9h"])
        hand.observe(deepcopy(SAMPLE_BLINDS))
        session.history = SimpleNamespace(hand=hand, key="21", event=mock.Mock())
        session.hand.history_id = "21"
        info = deepcopy(SAMPLE_BLINDS["seats"])
        info["BR"].update(bet=1750, bet_step=1, bet_exact=True)
        seen = {}
        with (
            mock.patch.object(
                table_vision, "occupied", return_value=["TL", "TR", "BR", "ME", "BL"]
            ),
            mock.patch.object(table_vision, "dealer_seat", return_value="BL"),
            mock.patch.object(tracking, "dealt_seats", return_value={"TR", "ME", "BL"}),
            mock.patch.object(
                players,
                "observe",
                side_effect=lambda db, n, vpip, pfr: seen.update({n: (vpip, pfr)}),
            ),
            mock.patch.object(storage, "save_players"),
        ):
            tracking.observe_opponents(
                session, None, layout.SEATS_5, info, ["TR", "BR", "BL"], 1000
            )
        self.assertIs(seen["label:bot628"][0], True)


class UnreadActorTests(unittest.TestCase):
    def test_turn_at_an_unread_seat_blocks_the_blind_proof(self):
        # f77ce6f55bca:147 (19:52): TR is missing from the frame (unread) yet has the turn as the
        # first player after the BB; the journal proved the blinds without it.
        order = ["TL", "TR", "BR", "ME", "BL"]

        def table_frame(time, pot, pot_step, actor, tl, bl):
            f = frame(
                time,
                pot,
                pot_step,
                {
                    "TL": seat(30000, tl),
                    "BR": seat(None, 0, cards=False, stack_step=0),
                    "ME": seat(40000, 0, stack_step=1000),
                    "BL": seat(20000, bl),
                },
                dealer="ME",
            )
            f.update(bb=200, actor=actor, seat_order=order)
            return f

        frames = [
            table_frame("2026-11-22T19:52:37", None, 0, None, 0, 0),
            table_frame("2026-11-22T19:52:38", 300, 1, None, 175, 100),
            table_frame("2026-11-22T19:52:40", 300, 1, "TR", 200, 100),
            table_frame("2026-11-22T19:52:43", 300, 1, None, 200, 100),
        ]
        hand = history.HandHistory("f77ce6f55bca:147", ["As", "Kd"])
        for f in frames:
            hand.observe(deepcopy(f))
        self.assertEqual(kinds(hand, "blinds_posted"), [])
        self.assertFalse(history_events.start_complete(hand.events))


class SitOutReviewEightTests(unittest.TestCase):
    """Review of the whole branch 2026-11-22."""

    def test_unread_board_frame_still_withdraws_a_sit_out(self):
        joined = deepcopy(BLINDS)
        joined.update(time="2026-11-18T23:40:50.000", board=["?s", "?s", "?s"])
        joined["seats"]["BR"].update(cards=True, bet=1000)
        hand = observe(FIRST, BLINDS, joined)
        reasons = [e.get("reason") for e in kinds(hand, "gap")]
        self.assertIn("unread_board", reasons)
        self.assertIn("sitting_out_contradicted", reasons)

    def test_result_attribution_needs_no_label_at_a_sit_out(self):
        hand = history.HandHistory("2960df39872b:21", ["Jc", "9h"])
        for f in (SAMPLE_FIRST, SAMPLE_BLINDS):
            f = deepcopy(f)
            f["seats"]["TL"]["label"] = None
            hand.observe(f)
        out = history_events.sitting_out_seats(hand.events)
        self.assertIsNone(players.history_identities(hand.events))
        self.assertIsNotNone(players.history_identities(hand.events, outside=out))

    def test_unproven_button_on_a_seat_without_cards_leaves_samples_unknown(self):
        session = SessionState()
        hand = history.HandHistory("x:1", ["Jc", "9h"])
        session.history = SimpleNamespace(hand=hand, key="1", event=mock.Mock())
        session.hand.history_id = "1"
        seen = {}
        with (
            mock.patch.object(
                table_vision, "occupied", return_value=["TL", "TR", "BR", "ME", "BL"]
            ),
            mock.patch.object(table_vision, "dealer_seat", return_value="TL"),
            mock.patch.object(
                tracking, "dealt_seats", return_value={"TR", "BR", "ME", "BL"}
            ),
            mock.patch.object(
                opponent_samples,
                "collect",
                return_value={"TR": {"vpip": True, "pfr": None}},
            ),
            mock.patch.object(tracking, "current_identity", return_value="label:x"),
            mock.patch.object(
                players,
                "observe",
                side_effect=lambda db, n, vpip, pfr: seen.update({n: (vpip, pfr)}),
            ),
            mock.patch.object(storage, "save_players"),
        ):
            tracking.observe_opponents(session, None, layout.SEATS_5, {}, ["TR"], 1000)
        self.assertEqual(seen["label:x"], (None, None))
        self.assertIsNone(session.pending_samples)


class SitOutReviewSevenTests(unittest.TestCase):
    """Seventh review 2026-11-22: any doubt about the deal leaves samples unknown."""

    def test_complete_first_frame_proves_no_button(self):
        # The engine sets at_start from the 1.5 BB sum alone, whatever the dealer read.
        events = [{"type": "hand_start", "partial": False, "dealer": "TR"}]
        self.assertIsNone(history_events.proven_button(events))

    def test_contradiction_counts_after_collected_bets_and_new_streets(self):
        # ab21088ca96e:51: contributions went on after bet_decreased; a new street ends nothing.
        collected = deepcopy(BLINDS)
        collected["time"] = "2026-11-18T23:40:50.000"
        collected["seats"]["TR"].update(bet=0, bet_step=1, bet_exact=True)
        joined = deepcopy(collected)
        joined["time"] = "2026-11-18T23:40:51.000"
        joined["actor"] = "BR"
        hand = observe(FIRST, BLINDS, collected, joined)
        reasons = [e.get("reason") for e in kinds(hand, "gap")]
        self.assertIn("bet_decreased", reasons)
        self.assertIn("sitting_out_contradicted", reasons)
        self.assertEqual(history_events.sitting_out_seats(hand.events), set())

    def test_withdrawn_sit_out_leaves_deferred_samples_unknown(self):
        session = SessionState()
        session.pending_samples = {
            "hand_id": "x:1",
            "after_seq": 1,
            "seats": {
                "TR": dict(identity="label:audale", pfr=None, clean=True, posted=500)
            },
        }
        finished = SimpleNamespace(
            hand_id="x:1",
            events=[
                {"type": "hand_start", "seq": 1},
                {
                    "type": "action",
                    "seq": 2,
                    "seat": "TR",
                    "action": "call",
                    "to": 1000,
                    "certainty": "observed",
                    "street": "preflop",
                },
                {
                    "type": "gap",
                    "seq": 3,
                    "reason": "sitting_out_contradicted",
                    "seats": ["TL"],
                    "street": "preflop",
                },
            ],
        )
        seen = {}
        with (
            mock.patch.object(
                players,
                "observe",
                side_effect=lambda db, n, vpip, pfr: seen.update({n: (vpip, pfr)}),
            ),
            mock.patch.object(tracking.observations.events, "emit_history"),
        ):
            tracking.observations.observe_deferred(session, finished)
        self.assertEqual(seen, {"label:audale": (None, None)})


class SitOutReviewSixTests(unittest.TestCase):
    """Sixth review 2026-11-22."""

    def test_lagging_blind_label_proves_no_sit_out(self):
        # Unread pot and turn indicator, SB label 375: a round may already have started.
        unread = deepcopy(COUNTING)
        unread.update(pot=None, pot_step=0)
        for frame_ in (COUNTING, unread):
            self.assertEqual(history.sat_out_before_blinds(frame_), set())
        hand = observe(unread, BLINDS)
        self.assertEqual(history_events.sitting_out_seats(hand.events), set())

    def test_local_gap_keeps_the_contradiction_check(self):
        # unread_bet at BL, then BR shows cards and chips in the same round.
        unread = deepcopy(BLINDS)
        unread["time"] = "2026-11-18T23:40:50.000"
        unread["seats"]["BL"].update(bet=None, bet_step=0)
        joined = deepcopy(BLINDS)
        joined["time"] = "2026-11-18T23:40:51.000"
        joined["seats"]["BL"].update(bet=1000, stack=106000)
        joined["seats"]["BR"].update(cards=True, bet=1000, stack=32400)
        joined["pot"] = 3500
        hand = observe(FIRST, BLINDS, unread, joined)
        reasons = [e.get("reason") for e in kinds(hand, "gap")]
        self.assertIn("unread_bet", reasons)
        self.assertIn("sitting_out_contradicted", reasons)

    def test_turn_indicator_after_the_blinds_contradicts(self):
        turn = deepcopy(BLINDS)
        turn.update(time="2026-11-18T23:40:50.000", actor="BR")
        hand = observe(FIRST, BLINDS, turn)
        self.assertEqual(history_events.sitting_out_seats(hand.events), set())

    def test_late_dealt_seat_may_get_the_first_turn(self):
        first = deepcopy(FIRST)
        first["seats"]["BL"]["cards"] = False
        acting = deepcopy(BLINDS)
        acting["actor"] = "BL"
        hand = observe(first, acting)
        self.assertTrue(history_events.start_complete(hand.events))
        self.assertEqual(kinds(hand, "blinds_posted")[0]["sitting_out"], ["BR"])

    def test_vpip_button_ignores_a_short_all_in_that_looks_like_a_blind(self):
        # No blinds_posted: the chip read stays the button (blind_button could take a half-BB
        # all-in call for the SB).
        self.assertIsNone(history_events.proven_button([{"type": "hand_start"}]))
        hand = observe(FIRST, BLINDS)
        self.assertEqual(history_events.proven_button(hand.events), "TL")

    def test_every_choice_of_unclear_seats_must_agree(self):
        # Two unclear seats: dealt to just one of them makes the third seat the BB.
        session = SessionState()
        hand = history.HandHistory("x:1", ["Jc", "9h"])
        session.history = SimpleNamespace(hand=hand, key="1", event=mock.Mock())
        session.hand.history_id = "1"
        calls = []

        def collect(info, order, *a, **k):
            calls.append(list(order))
            vpip = None if order == ["TR", "BR", "ME", "BL"] else True
            return {"BR": {"vpip": vpip, "pfr": None}}

        seen = {}
        with (
            mock.patch.object(
                table_vision, "occupied", return_value=["TL", "TR", "BR", "ME", "BL"]
            ),
            mock.patch.object(table_vision, "dealer_seat", return_value="BL"),
            mock.patch.object(tracking, "dealt_seats", return_value={"BR", "ME", "BL"}),
            mock.patch.object(opponent_samples, "collect", side_effect=collect),
            mock.patch.object(tracking, "current_identity", return_value="label:x"),
            mock.patch.object(
                players,
                "observe",
                side_effect=lambda db, n, vpip, pfr: seen.update({n: (vpip, pfr)}),
            ),
            mock.patch.object(storage, "save_players"),
        ):
            tracking.observe_opponents(session, None, layout.SEATS_5, {}, ["BR"], 1000)
        self.assertEqual(len(calls), 4)  # all, without TL, without TR, without both
        self.assertEqual(seen["label:x"], (None, None))


class SitOutReviewFiveTests(unittest.TestCase):
    """Fifth review 2026-11-22."""

    def test_vpip_uses_the_button_proven_by_the_blinds(self):
        # The decision frame reads the button chip on TR (the real SB): with TL out, BR's posted
        # BB would become an entry over a 500 SB.
        session = SessionState()
        hand = history.HandHistory("2960df39872b:21", ["Jc", "9h"])
        for f in (SAMPLE_FIRST, SAMPLE_BLINDS):
            hand.observe(deepcopy(f))
        session.history = SimpleNamespace(hand=hand, key="21", event=mock.Mock())
        session.hand.history_id = "21"
        info = deepcopy(SAMPLE_BLINDS["seats"])
        info["BR"].update(bet_step=1, bet_exact=True)
        seen = {}
        with (
            mock.patch.object(
                table_vision, "occupied", return_value=["TL", "TR", "BR", "ME", "BL"]
            ),
            mock.patch.object(table_vision, "dealer_seat", return_value="TR"),
            mock.patch.object(
                players,
                "observe",
                side_effect=lambda db, n, vpip, pfr: seen.update({n: (vpip, pfr)}),
            ),
            mock.patch.object(storage, "save_players"),
        ):
            tracking.observe_opponents(
                session, None, layout.SEATS_5, info, ["TR", "BR", "BL"], 1000
            )
        self.assertIsNot(seen.get("label:bot628", (None, None))[0], True)
        # TR waits as the SB of 500, not as a button with no blind.
        pending = (session.pending_samples or {}).get("seats", {})
        self.assertEqual(pending["TR"]["posted"], 500)

    def test_actor_on_a_sitting_out_seat_blocks_the_proof(self):
        acting = deepcopy(BLINDS)
        acting["actor"] = "BR"
        hand = observe(FIRST, acting)
        self.assertEqual(kinds(hand, "blinds_posted"), [])
        self.assertFalse(history_events.start_complete(hand.events))

    def test_sit_out_seat_betting_with_another_player_withdraws_the_exclusion(self):
        # BR shows cards and 1000 on the same frame as BL's call: ambiguous_actions comes too.
        both = deepcopy(BLINDS)
        both["time"] = "2026-11-18T23:40:50.000"
        both["seats"]["BR"].update(cards=True, bet=1000, stack=32400)
        both["seats"]["BL"].update(bet=1000, stack=106000)
        both["pot"] = 3500
        hand = observe(FIRST, BLINDS, both)
        reasons = [e.get("reason") for e in kinds(hand, "gap")]
        self.assertIn("sitting_out_contradicted", reasons)
        self.assertEqual(history_events.sitting_out_seats(hand.events), set())


if __name__ == "__main__":
    unittest.main()
