"""A hand captured before its blinds are posted starts complete once the blinds are proven.

Journal 18-21.11: 2923 of 2937 hands started partial because the first frame came before the
blinds (bets 0, or 125/62 mid-animation), then SB and BB appeared together as ambiguous_actions.
The journal still starts on the first frame (awaiting_blinds); blinds_posted completes it.
"""

import unittest
from copy import deepcopy
from unittest import mock

from pokerbot.cli import history as history_cli
from pokerbot.poker import history, history_events, range_lines

ORDER = ["TL", "TR", "BR", "ME", "BL"]


def seats(**bets):
    stacks = dict(TL=22700, TR=321000, BR=29700, ME=358000, BL=72900)
    return {
        name: {
            "stack": stacks[name] - bets.get(name, 0),
            "bet": bets.get(name, 0),
            "bet_step": 1,
            "stack_step": 1,
            "cards": True,
            "name": None,
            "badge": None,
        }
        for name in ORDER
    }


def frame(time, pot, pot_step, at_start, **bets):
    # The real 2960df39872b:1 frames of 18.11 23:30:56-57 (dealer TL: SB TR, BB BR).
    return {
        "time": time,
        "board": [],
        "pot": pot,
        "pot_step": pot_step,
        "bb": 1000,
        "dealer": "TL",
        "table_size": 5,
        "seat_order": list(ORDER),
        "actor": None,
        "seats": seats(**bets),
        "at_start": at_start,
    }


PRE_BLIND = frame("2026-11-18T23:30:56.039", None, 0, False)
BLINDS = frame("2026-11-18T23:30:57.327", 1500, 1, True, TR=500, BR=1000)


def kinds(hand, kind):
    return [e for e in hand.events if e["type"] == kind]


def gap_reasons(hand):
    return [e.get("reason") for e in kinds(hand, "gap")]


def observe(*frames):
    hand = history.HandHistory("2960df39872b:1", ["Kd", "6d"])
    for f in frames:
        hand.observe(deepcopy(f))
    return hand


class PreBlindStartTests(unittest.TestCase):
    def test_real_hand_starts_complete_once_the_blinds_are_posted(self):
        hand = observe(PRE_BLIND, BLINDS)
        start = hand.events[0]
        self.assertEqual(start["type"], "hand_start")
        self.assertTrue(start["awaiting_blinds"])
        posted = kinds(hand, "blinds_posted")
        self.assertEqual(len(posted), 1)
        self.assertEqual((posted[0]["small"], posted[0]["big"]), ("TR", "BR"))
        self.assertIs(hand.partial, False)
        self.assertTrue(history_events.start_complete(hand.events))
        self.assertEqual(gap_reasons(hand), [])
        self.assertEqual(kinds(hand, "action"), [])

    def test_posting_animation_frames_wait_without_records(self):
        hand = observe(PRE_BLIND, frame("t2", None, 0, False, TR=125, BR=62), BLINDS)
        self.assertTrue(history_events.start_complete(hand.events))
        self.assertEqual(gap_reasons(hand), [])

    def test_an_open_seen_with_the_blinds_stays_an_action(self):
        # Review: the open must keep its contribution event (last_preflop_raiser needs it).
        opened = frame("t2", 4500, 1, False, TR=500, BR=1000, BL=3000)
        hand = observe(PRE_BLIND, opened)
        self.assertEqual(kinds(hand, "blinds_posted"), [])
        self.assertIn("BL", {e["seat"] for e in kinds(hand, "action")})
        self.assertIn("ambiguous_actions", gap_reasons(hand))
        self.assertFalse(history_events.start_complete(hand.events))
        self.assertIs(hand.partial, True)

    def test_badge_or_pot_contradiction_keeps_the_start_partial(self):
        # Review: 5c6d8dd1a1c5:13 showed the blind sum with a check_call badge and pot 1250.
        badged = deepcopy(BLINDS)
        badged["seats"]["BL"]["badge"] = "check_call"
        wrong_pot = frame("t2", 2500, 1, True, TR=500, BR=1000)
        for second in (badged, wrong_pot):
            with self.subTest(second=second["time"]):
                hand = observe(PRE_BLIND, second)
                self.assertEqual(kinds(hand, "blinds_posted"), [])
                self.assertFalse(history_events.start_complete(hand.events))

    def test_label_change_between_frames_ends_the_wait(self):
        # Review: a different full label on the zero frame and on the blinds frame.
        first, second = deepcopy(PRE_BLIND), deepcopy(BLINDS)
        first["seats"]["BL"].update(name="Alpha Player", label="bot101")
        second["seats"]["BL"].update(name="Omega Gamer", label="bot202")
        hand = observe(first, second)
        self.assertEqual(kinds(hand, "blinds_posted"), [])
        self.assertFalse(history_events.start_complete(hand.events))

    def test_first_frame_with_an_action_or_badge_does_not_wait(self):
        limp = frame("t1", 2500, 1, False, TR=500, BR=1000, BL=1000)
        cases = [limp]
        # A seat without cards and with nothing in front of it sits out (test_sit_out_blinds).
        for change in ({"cards": None}, {"badge": "fold"}, {"badge": "allin"}):
            first = deepcopy(PRE_BLIND)
            first["seats"]["BL"].update(change)
            cases.append(first)
        no_dealer = deepcopy(PRE_BLIND)
        no_dealer["dealer"] = None
        cases.append(no_dealer)
        for first in cases:
            with self.subTest(first=first["seats"]["BL"]):
                hand = observe(first)
                self.assertNotIn("awaiting_blinds", hand.events[0])
                self.assertFalse(history_events.start_complete(hand.events))

    def test_journal_starts_on_the_first_frame(self):
        # Review: nothing is skipped, so service events never precede hand_start.
        hand = observe(PRE_BLIND)
        self.assertEqual(hand.events[0]["type"], "hand_start")
        self.assertEqual(hand.events[0]["frame"], 1)

    def test_a_clean_first_frame_is_complete_as_before(self):
        hand = observe(BLINDS)
        self.assertIs(hand.events[0]["partial"], False)
        self.assertNotIn("awaiting_blinds", hand.events[0])
        self.assertTrue(history_events.start_complete(hand.events))

    def test_a_short_blind_that_never_completes_stays_partial(self):
        hand = observe(
            PRE_BLIND,
            frame("t2", None, 0, False, BR=300),
            frame("t3", None, 0, False, BR=300, TR=500),
        )
        self.assertFalse(history_events.start_complete(hand.events))


class ReviewTests(unittest.TestCase):
    def test_moved_dealer_ends_the_wait(self):
        # Review: the button still on BL in the zero frame, on TL once the blinds are up.
        first = deepcopy(PRE_BLIND)
        first["dealer"] = "BL"
        hand = observe(first, BLINDS)
        self.assertEqual(kinds(hand, "blinds_posted"), [])
        self.assertFalse(history_events.start_complete(hand.events))

    def test_lagging_pot_keeps_waiting(self):
        # Review: both blinds visible but the pot still unread, then the proof.
        unpriced = frame("t2", None, 0, False, TR=500, BR=1000)
        hand = observe(PRE_BLIND, unpriced, BLINDS)
        self.assertEqual(len(kinds(hand, "blinds_posted")), 1)
        self.assertTrue(history_events.start_complete(hand.events))
        self.assertEqual(gap_reasons(hand), [])

    def test_raise_levels_known_after_blinds_posted(self):
        # Review: range_lines labelled the open and the 3-bet raise_order_unknown.
        opened = frame("t3", 4500, 1, False, TR=500, BR=1000, BL=3000)
        opened["actor"] = "TL"
        threebet = frame("t4", 13500, 1, False, TR=500, BR=1000, BL=3000, TL=9000)
        threebet["actor"] = "TR"
        hand = observe(PRE_BLIND, BLINDS, opened, threebet)
        labels = [
            (event.get("seat"), label)
            for event, label, _ in range_lines._lines(hand.events, "preflop")
            if label
        ]
        self.assertEqual(labels, [("BL", "open"), ("TL", "3bet")])

    def test_readable_pot_above_the_blinds_ends_the_wait(self):
        # Review: a 4500 pot with SB/BB visible and a stack unread is no blind animation.
        unpriced = frame("t2", 4500, 1, False, TR=500, BR=1000)
        unpriced["seats"]["ME"]["stack"] = None
        counting = frame("t2", 4500, 1, False, TR=125, BR=62)
        for second in (unpriced, counting):
            with self.subTest(pot=second["seats"]["TR"]["bet"]):
                hand = observe(PRE_BLIND, second, BLINDS)
                self.assertEqual(kinds(hand, "blinds_posted"), [])
                self.assertFalse(history_events.start_complete(hand.events))
        # A pot leading the counters within the blinds keeps waiting.
        leading = frame("t2", 1500, 1, False, TR=125, BR=62)
        hand = observe(PRE_BLIND, leading, BLINDS)
        self.assertTrue(history_events.start_complete(hand.events))

    def test_ledger_conflict_blocks_blinds_posted(self):
        hand = history.HandHistory("s:7", ["Kd", "6d"])
        hand.observe(deepcopy(PRE_BLIND))
        second = deepcopy(BLINDS)
        original = hand.pot_ledger.observe

        def conflicting(snapshot):
            result = original(snapshot)
            result["amount_recovery"] = {"conflicts": ["TR:stack:display_mismatch"]}
            return result

        hand.pot_ledger.observe = conflicting
        hand.observe(second)
        self.assertEqual(kinds(hand, "blinds_posted"), [])
        self.assertFalse(history_events.start_complete(hand.events))

    def test_deferred_frame_with_another_dealer_ends_the_wait(self):
        hand = history.HandHistory("s:8", ["Kd", "6d"])
        hand.observe(deepcopy(PRE_BLIND))
        moved = frame("t2", None, 0, False, TR=125, BR=62)
        moved["dealer"] = "BL"
        hand._counting_up = lambda snapshot: True
        hand.observe(moved)
        del hand._counting_up
        hand.observe(deepcopy(BLINDS))
        self.assertEqual(kinds(hand, "blinds_posted"), [])

    def test_cli_shows_a_completed_start(self):
        hand = observe(PRE_BLIND, BLINDS)
        text = history_cli.render(hand.events)
        self.assertNotIn("начало неполное", text)
        self.assertIn("блайнды выставлены: SB TR, BB BR", text)
        self.assertIn("начало неполное", history_cli.render(observe(PRE_BLIND).events))


class ReviewThreeTests(unittest.TestCase):
    def test_deferred_frame_with_a_contradicting_pot_ends_the_wait(self):
        hand = history.HandHistory("s:9", ["Kd", "6d"])
        hand.observe(deepcopy(PRE_BLIND))
        held = frame("t2", 4500, 1, False, TR=500, BR=1000)
        held["seats"]["TR"]["stack"] = None
        hand._counting_up = lambda snapshot: True
        hand.observe(held)
        del hand._counting_up
        hand.observe(deepcopy(BLINDS))
        self.assertEqual(kinds(hand, "blinds_posted"), [])

    def test_reconciled_amount_off_the_blind_blocks_the_proof(self):
        hand = history.HandHistory("s:10", ["Kd", "6d"])
        hand.observe(deepcopy(PRE_BLIND))
        original = hand.pot_ledger.observe

        def recovered(snapshot):
            result = original(snapshot)
            result["seats"]["TR"]["bet"] = 505
            return result

        hand.pot_ledger.observe = recovered
        hand.observe(deepcopy(BLINDS))
        self.assertEqual(kinds(hand, "blinds_posted"), [])
        self.assertFalse(history_events.start_complete(hand.events))

    def test_recovered_amount_above_the_blind_reaches_classification(self):
        # Review 4: a 1K label recovered as 1,005 (pot 1,505): the wait ends and _changes
        # records the contribution instead of moving the baseline silently.
        hand = history.HandHistory("s:11", ["Kd", "6d"])
        hand.observe(deepcopy(PRE_BLIND))
        original = hand.pot_ledger.observe

        def recovered(snapshot):
            result = original(snapshot)
            result["seats"]["BR"]["bet"] = 1005
            result["pot"] = 1505
            return result

        hand.pot_ledger.observe = recovered
        second = frame("t2", None, 0, False, TR=500)
        second["seats"]["BR"].update(bet=1000, bet_step=10, stack=None)
        hand.observe(second)
        self.assertFalse(hand.awaiting_blinds)
        self.assertEqual(kinds(hand, "blinds_posted"), [])
        self.assertIn("BR", {e["seat"] for e in kinds(hand, "action")})

    def test_confirmed_short_all_in_ends_the_wait(self):
        # Review 5: the BB posts its last 300 chips; the ledger confirms the all-in.
        hand = history.HandHistory("s:12", ["Kd", "6d"])
        hand.observe(deepcopy(PRE_BLIND))
        second = frame("t2", None, 0, False, TR=500, BR=300)
        second["seats"]["BR"]["stack"] = 0
        ledger = type(hand.pot_ledger)
        with mock.patch.object(
            ledger, "all_in", new_callable=mock.PropertyMock, return_value={"BR"}
        ):
            hand.observe(second)
        self.assertFalse(hand.awaiting_blinds)
        self.assertIn("BR", {e["seat"] for e in kinds(hand, "action")})
        hand.observe(deepcopy(BLINDS))
        self.assertEqual(kinds(hand, "blinds_posted"), [])
        self.assertFalse(history_events.start_complete(hand.events))

    def test_recovered_overpayment_with_raw_label_ends_the_wait(self):
        # Review 6: the ledger reports SB 1,005 recovered but keeps the raw 1K label.
        hand = history.HandHistory("s:13", ["Kd", "6d"])
        hand.observe(deepcopy(PRE_BLIND))
        original = hand.pot_ledger.observe

        def reported(snapshot):
            result = original(snapshot)
            result["amount_recovery"] = {
                "recoveries": [{"seat": "BR", "field": "bet", "value": 1005}],
                "conflicts": [],
            }
            return result

        hand.pot_ledger.observe = reported
        second = frame("t2", None, 0, False, TR=500)
        second["seats"]["BR"].update(bet=1000, bet_step=10)
        hand.observe(second)
        hand.pot_ledger.observe = original
        self.assertFalse(hand.awaiting_blinds)
        hand.observe(deepcopy(BLINDS))
        self.assertEqual(kinds(hand, "blinds_posted"), [])

    def test_pending_short_blind_wager_is_kept(self):
        # Review 6: BB posts its last 300 with the pot unread; the all-in is confirmed later.
        hand = history.HandHistory("s:14", ["Kd", "6d"])
        hand.observe(deepcopy(PRE_BLIND))
        hand.observe(frame("t2", None, 0, False, TR=500, BR=300))
        self.assertTrue(hand.awaiting_blinds)
        later = frame("t3", 800, 1, False, TR=500, BR=300)
        later["seats"]["BR"]["stack"] = 0
        ledger = type(hand.pot_ledger)
        with mock.patch.object(
            ledger, "all_in", new_callable=mock.PropertyMock, return_value={"BR"}
        ):
            hand.observe(later)
        self.assertIn(
            ("BR", 300), {(e["seat"], e.get("to")) for e in kinds(hand, "action")}
        )
        self.assertFalse(history_events.start_complete(hand.events))

    def test_exact_zero_pot_with_full_blinds_ends_the_wait(self):
        zero = frame("t2", 0, 1, False, TR=500, BR=1000)
        zero["seats"]["ME"]["stack"] = None
        hand = observe(PRE_BLIND, zero, BLINDS)
        self.assertEqual(kinds(hand, "blinds_posted"), [])

    def test_rounded_or_imprecise_reads_keep_waiting(self):
        rounded = frame("t2", None, 0, False, TR=500)
        rounded["seats"]["BR"].update(bet=1000, bet_step=100, stack=None)
        stepless = frame("t2", None, 0, False, TR=500, BR=1000)
        stepless["seats"]["ME"]["stack_step"] = 0
        for second in (rounded, stepless):
            with self.subTest(second=second["seats"]["BR"]):
                hand = observe(PRE_BLIND, second, BLINDS)
                self.assertEqual(len(kinds(hand, "blinds_posted")), 1)
                self.assertTrue(history_events.start_complete(hand.events))

    def test_stepless_bet_never_opens_the_wait(self):
        first = deepcopy(PRE_BLIND)
        first["seats"]["BR"].update(bet=900, bet_step=0)
        hand = observe(first, BLINDS)
        self.assertNotIn("awaiting_blinds", hand.events[0])
        self.assertFalse(history_events.start_complete(hand.events))


class StartCompleteTests(unittest.TestCase):
    def test_gap_before_blinds_posted_keeps_it_partial(self):
        events = [
            {"type": "hand_start", "partial": True, "awaiting_blinds": True},
            {"type": "gap", "reason": "unread_bet"},
            {"type": "blinds_posted"},
        ]
        self.assertFalse(history_events.start_complete(events))
        self.assertTrue(history_events.start_complete([events[0], events[2]]))
        self.assertFalse(history_events.start_complete([{"type": "snapshot"}]))


if __name__ == "__main__":
    unittest.main()
