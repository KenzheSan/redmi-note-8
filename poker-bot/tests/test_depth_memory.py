"""A villain stack hidden by an action badge keeps a proven lower depth bound for one-pair caps."""

import unittest
from types import SimpleNamespace
from unittest import mock

from pokerbot.adapters.vision import layout, table
from pokerbot.engine import tracking
from pokerbot.engine.state import HandState, SessionState
from pokerbot.poker import pots, strategy


def seat(stack, step=1, bet=0, badge=None):
    """A read_seats record; step 0 is a stack hidden under an action badge."""
    return {
        "stack": stack if step else None,
        "stack_step": step,
        "stack_exact": step == 1,
        "bet": bet,
        "bet_step": 1,
        "bet_exact": True,
        "badge": badge,
    }


class TestDepthMemory(unittest.TestCase):
    def setUp(self):
        self.session = SessionState(hand=HandState(hole=("Ac", "Qd"), history_id=66))

    def context(self, raw, in_hand):
        with (
            mock.patch.object(table, "table_layout", return_value=layout.SEATS_5),
            mock.patch.object(table, "read_seats", return_value=raw),
            mock.patch.object(table, "in_hand_seats", return_value=in_hand),
        ):
            return tracking.table_context(self.session, SimpleNamespace(), [])

    def test_hand_66_turn_keeps_the_hidden_villain_depth(self):
        # 08:23:40 flop: TR '577K' and our '1.10M' are read before anyone acts.
        self.context(
            {
                "ME": seat(1100000, 10000),
                "TR": seat(577000, 1000),
                "BR": seat(2390000, 10000),
            },
            ["TR", "BR"],
        )
        # 08:23:57 turn: TR check-called 130K and its stack hides under the check badge.
        _, _, _, eff = self.context(
            {
                "ME": seat(973000, 1000),
                "TR": seat(447000, 0, badge="check_call"),
                "BR": seat(2390000, 0, badge="fold"),
            },
            ["TR"],
        )
        self.assertIsNone(eff)  # All-in rules still see an unknown depth
        low = self.session.hand.depth_low
        self.assertIsNotNone(low)
        self.assertLessEqual(low, 447000)  # never above TR's real 447K
        self.assertGreater(low, 430000)

    def test_a_villain_read_on_this_frame_needs_no_drop(self):
        self.context({"ME": seat(1100000, 10000), "TR": seat(577000, 1000)}, ["TR"])
        self.assertEqual(self.session.hand.depth_low, 576500)  # lowest value of '577K'

    def test_an_all_in_villain_has_no_remembered_depth(self):
        self.context({"ME": seat(100000), "TR": seat(50000)}, ["TR"])
        self.context({"ME": seat(100000), "TR": seat(0, 0, badge="allin")}, ["TR"])
        self.assertIsNone(self.session.hand.depth_low)

    def test_an_unread_own_stack_gives_no_bound(self):
        self.context({"ME": seat(100000), "TR": seat(50000)}, ["TR"])
        self.context({"ME": seat(0, 0), "TR": seat(0, 0, badge="check_call")}, ["TR"])
        self.assertIsNone(self.session.hand.depth_low)

    def test_a_new_hand_forgets_old_reads(self):
        self.context({"ME": seat(100000), "TR": seat(50000)}, ["TR"])
        tracking.track_hand(self.session, ["7h", "2c"], board=[])
        self.assertEqual(self.session.hand.depth_reads, {})
        self.assertIsNone(self.session.hand.depth_low)


class TestGapsClearTheMemoryOnce(unittest.TestCase):
    """14.11: 80 of 100 decisions without a depth had a good earlier read of the villain's stack. One
    missed street action made the ledger reason permanent, and the memory was cleared on every
    frame for the rest of the hand, so even later reads never stuck (replay 13-14 Nov: 177 of 740
    postflop decisions regain a depth). A gap now clears the memory once, when it appears."""

    def setUp(self):
        self.session = SessionState(hand=HandState(hole=("Ac", "Qd"), history_id=66))
        self.ledger = SimpleNamespace(permanent=set(), participant_resets=0)
        self.session.history = SimpleNamespace(
            key=66,
            hand=SimpleNamespace(pot_ledger=self.ledger),
            event=lambda *args, **fields: None,
        )

    def context(self, raw, in_hand):
        with (
            mock.patch.object(table, "table_layout", return_value=layout.SEATS_5),
            mock.patch.object(table, "read_seats", return_value=raw),
            mock.patch.object(table, "in_hand_seats", return_value=in_hand),
        ):
            return tracking.table_context(self.session, SimpleNamespace(), [])

    def gap(self, reason):
        """What PotLedger does on a seat change, player change or missed street action."""
        self.ledger.permanent.add(reason)
        self.ledger.participant_resets += 1

    def test_reads_after_a_missed_action_are_remembered(self):
        # Flop: both 5000 in front, so our 100000 total and TR's 60000 are read.
        self.context({"ME": seat(95000, bet=5000), "TR": seat(55000, bet=5000)}, ["TR"])
        # The turn arrives without TR's flop call on any frame: the gap clears the old read once.
        self.gap("missing_street_action")
        self.context({"ME": seat(95000), "TR": seat(55000)}, ["TR"])
        self.assertEqual(self.session.hand.depth_low, 55000)
        # River: TR's stack hides under a check badge; the read after the gap still bounds it.
        self.context({"ME": seat(95000), "TR": seat(0, 0, badge="check_call")}, ["TR"])
        self.assertEqual(self.session.hand.depth_low, 55000)

    def test_the_read_before_the_gap_is_still_forgotten(self):
        self.context({"ME": seat(95000, bet=5000), "TR": seat(55000, bet=5000)}, ["TR"])
        self.gap("missing_street_action")
        self.context({"ME": seat(95000), "TR": seat(0, 0, badge="check_call")}, ["TR"])
        self.assertIsNone(self.session.hand.depth_low)

    def test_a_later_player_change_clears_again(self):
        self.gap("missing_street_action")
        self.context({"ME": seat(100000), "TR": seat(60000)}, ["TR"])
        self.context({"ME": seat(100000), "TR": seat(60000)}, ["TR"])
        self.assertEqual(self.session.hand.depth_low, 60000)
        # Another player now sits there: nothing read before may bound the new one.
        self.gap("player_changed")
        self.context({"ME": seat(100000), "TR": seat(0, 0, badge="check_call")}, ["TR"])
        self.assertIsNone(self.session.hand.depth_low)

    def test_after_a_gap_the_exact_cache_never_overstates_eff(self):
        # Review: the exact stack+bet cache does not subtract later chips; after a gap it must not
        # come back as eff above the remembered lower bound (here 60000 vs the real 30000).
        self.gap("missing_street_action")
        self.context(
            {"ME": seat(70000, bet=30000), "TR": seat(30000, bet=30000)}, ["TR"]
        )
        _, _, _, eff = self.context(
            {"ME": seat(70000), "TR": seat(0, 0, badge="check_call")}, ["TR"]
        )
        self.assertIsNone(eff)
        self.assertEqual(self.session.hand.depth_low, 30000)

    def test_a_second_change_of_the_same_kind_clears_again(self):
        # The permanent set does not grow on a repeated reason; the reset counter does.
        self.gap("player_changed")
        self.context({"ME": seat(100000), "TR": seat(60000)}, ["TR"])
        self.context({"ME": seat(100000), "TR": seat(60000)}, ["TR"])
        self.assertEqual(self.session.hand.depth_low, 60000)
        self.gap("player_changed")
        self.context({"ME": seat(100000), "TR": seat(0, 0, badge="check_call")}, ["TR"])
        self.assertIsNone(self.session.hand.depth_low)

    def test_a_new_hand_starts_with_no_reset_seen(self):
        self.gap("missing_street_action")
        self.context({"ME": seat(100000), "TR": seat(60000)}, ["TR"])
        tracking.track_hand(self.session, ["7h", "2c"], board=[])
        self.assertEqual(self.session.hand.depth_resets_seen, 0)


class TestLedgerCountsParticipantResets(unittest.TestCase):
    def test_a_real_missed_closing_call_counts(self):
        # Review: the counter must come from the ledger's own street check, not only from tests.
        from tests.test_pots import snapshot

        ledger = pots.PotLedger()
        ledger.observe(snapshot({"ME": 50, "A": 100, "B": 100}))
        ledger.observe(
            snapshot(
                {"ME": 0, "A": 0, "B": 0}, {"B": 0}, board=["3c", "3h", "Kd"], pot=300
            )
        )
        self.assertIn("missing_street_action", ledger.permanent)
        self.assertEqual(ledger.participant_resets, 1)

    def test_every_permanent_reason_goes_through_one_place(self):
        # Review: only reasons in PARTICIPANT_RESET_REASONS count, wherever they are added.
        ledger = pots.PotLedger()
        for reason in ("late_start", "skipped_street", "missing_street_data"):
            ledger._mark(reason)
        self.assertEqual(ledger.participant_resets, 0)
        self.assertEqual(
            ledger.permanent, {"late_start", "skipped_street", "missing_street_data"}
        )

    def test_every_confirmed_participant_change_counts(self):
        ledger = pots.PotLedger()
        ledger.invalidate("player_changed")
        ledger.invalidate("player_changed")
        ledger.invalidate("seat_changed")
        self.assertEqual(ledger.participant_resets, 3)
        ledger.invalidate("money_conflict")  # not a participant change
        self.assertEqual(ledger.participant_resets, 3)


class TestResetsForgetOnlyTheirSeats(unittest.TestCase):
    """18.11: a missed call or a replaced player cleared every remembered opponent. Seats that
    matched the closing bet lost exactly our drop, so only the named seats are forgotten."""

    def test_a_missed_closing_call_names_the_short_seat(self):
        from tests.test_pots import snapshot

        ledger = pots.PotLedger()
        ledger.observe(snapshot({"ME": 100, "A": 100, "B": 50}))
        ledger.observe(
            snapshot({"ME": 0, "A": 0, "B": 0}, board=["3c", "3h", "Kd"], pot=300)
        )
        self.assertEqual(ledger.reset_seats, [frozenset({"B"})])

    def test_a_player_change_names_its_seat(self):
        ledger = pots.PotLedger()
        ledger.invalidate("player_changed", "TR")
        ledger.invalidate("seat_changed")
        self.assertEqual(ledger.reset_seats, [frozenset({"TR"}), None])

    def test_only_the_named_seat_is_forgotten(self):
        reads = {"TR": "tr", "BR": "br"}
        tracking.forget_reset_seats(reads, [frozenset({"TR"})], 0, 1)
        self.assertEqual(reads, {"BR": "br"})

    def test_a_reset_without_seats_clears_everything(self):
        reads = {"TR": "tr", "BR": "br"}
        tracking.forget_reset_seats(reads, [frozenset({"TR"}), None], 0, 2)
        self.assertEqual(reads, {})

    def test_a_reset_naming_us_clears_everything(self):
        reads = {"TR": "tr", "BR": "br"}
        tracking.forget_reset_seats(reads, [frozenset({"ME"})], 0, 1)
        self.assertEqual(reads, {})

    def test_a_ledger_without_seat_lists_clears_everything(self):
        # Test doubles and older ledgers only count resets.
        reads = {"TR": "tr"}
        tracking.forget_reset_seats(reads, None, 0, 1)
        self.assertEqual(reads, {})

    def test_already_applied_resets_are_skipped(self):
        reads = {"TR": "tr", "BR": "br"}
        tracking.forget_reset_seats(reads, [None, frozenset({"BR"})], 1, 2)
        self.assertEqual(reads, {"TR": "tr"})


class TestDepthFromEveryFrame(unittest.TestCase):
    """13-18.11 eff_low was unknown in 511 of 2799 postflop decisions: depth was read only on our
    turn, when the opponent who just acted hides under his badge. The journal reads the seats on
    every frame; a replay of those frames leaves 145."""

    def setUp(self):
        self.session = SessionState(hand=HandState(hole=("Ac", "Qd"), history_id=66))
        self.ledger = pots.PotLedger()
        self.session.history = SimpleNamespace(
            key=66,
            hand=SimpleNamespace(pot_ledger=self.ledger),
            event=lambda *args, **fields: None,
        )

    def frame(self, raw):
        """A frame the journal accepted: its resolved snapshot is what observe_depth reads."""
        self.ledger.resolved = {"seats": raw}
        frame = SimpleNamespace(
            _bot_amounts={
                "hand": self.session.history.hand,
                "history_id": 66,
                "snapshot": self.ledger.resolved,
            }
        )
        tracking.observe_depth(self.session, frame)

    def context(self, raw, in_hand):
        with (
            mock.patch.object(table, "table_layout", return_value=layout.SEATS_5),
            mock.patch.object(table, "read_seats", return_value=raw),
            mock.patch.object(table, "in_hand_seats", return_value=in_hand),
        ):
            return tracking.table_context(self.session, SimpleNamespace(), [])

    def test_a_read_between_our_turns_bounds_the_decision(self):
        # TR's stack is visible while others act, then hides under his call badge on our turn.
        self.frame({"ME": seat(95000), "TR": seat(55000)})
        self.context({"ME": seat(95000), "TR": seat(0, 0, badge="check_call")}, ["TR"])
        self.assertEqual(self.session.hand.depth_low, 55000)

    def test_our_drop_after_the_frame_is_subtracted(self):
        self.frame({"ME": seat(95000), "TR": seat(55000)})
        self.context({"ME": seat(90000), "TR": seat(0, 0, badge="check_call")}, ["TR"])
        self.assertEqual(self.session.hand.depth_low, 50000)

    def test_a_rounded_label_counts_at_its_lowest_value(self):
        self.frame({"ME": seat(1100000), "TR": seat(577000, 1000)})
        self.context(
            {"ME": seat(1100000), "TR": seat(0, 0, badge="check_call")}, ["TR"]
        )
        self.assertEqual(self.session.hand.depth_low, 576500)

    def test_an_all_in_frame_forgets_the_villain(self):
        self.frame({"ME": seat(95000), "TR": seat(55000)})
        self.frame({"ME": seat(95000), "TR": seat(0, 0, badge="allin")})
        self.context({"ME": seat(95000), "TR": seat(0, 0, badge="check_call")}, ["TR"])
        self.assertIsNone(self.session.hand.depth_low)

    def test_a_frame_without_our_total_reads_nothing(self):
        self.frame({"ME": seat(0, 0), "TR": seat(55000)})
        self.assertEqual(self.session.hand.depth_reads, {})

    def test_a_frame_of_another_hand_reads_nothing(self):
        self.session.history.key = 65
        self.frame({"ME": seat(95000), "TR": seat(55000)})
        self.assertEqual(self.session.hand.depth_reads, {})

    def test_a_frame_the_journal_skipped_reads_nothing(self):
        tracking.observe_depth(self.session, SimpleNamespace())
        self.assertEqual(self.session.hand.depth_reads, {})

    def test_a_deferred_frame_reads_nothing(self):
        # Review 2026-11-18: our 7000 bet still counting up (2620 shown) understates our total.
        self.ledger.resolved = None
        frame = SimpleNamespace(
            _bot_amounts={
                "hand": self.session.history.hand,
                "history_id": 66,
                "snapshot": {"seats": {"ME": seat(88000, bet=2620), "TR": seat(55000)}},
            }
        )
        tracking.observe_depth(self.session, frame)
        self.assertEqual(self.session.hand.depth_reads, {})

    def test_an_impossible_own_stack_reads_nothing(self):
        # 13.11 11:41: our 114K read as '4' would make every later drop zero.
        self.session.hand.hero_stack_floor = 114000
        self.frame({"ME": seat(4), "TR": seat(55000)})
        self.assertEqual(self.session.hand.depth_reads, {})
        self.frame({"ME": seat(114000), "TR": seat(55000)})
        self.assertIn("TR", self.session.hand.depth_reads)

    def test_a_reset_seen_on_a_frame_forgets_its_seat_first(self):
        self.frame({"ME": seat(95000), "TR": seat(55000), "BR": seat(70000)})
        self.ledger.invalidate("player_changed", "BR")
        self.frame({"ME": seat(95000), "TR": seat(0, 0), "BR": seat(0, 0)})
        self.assertEqual(set(self.session.hand.depth_reads), {"TR"})
        self.assertEqual(self.session.hand.depth_resets_seen, 1)


class TestOnePairCapsUseTheLowerBound(unittest.TestCase):
    board = ["Qc", "Th", "6s", "2d"]

    def test_hand_66_turn_bet_is_capped_by_the_remembered_depth(self):
        # Was: eff unknown, 3/4 pot (292125) into 389500 with top pair.
        ctx = {"eff": None, "eff_low": 440000}
        action, why, size = strategy.decide(
            ["Ac", "Qd"], self.board, 0, 389500, 20000, "BTN", 5, False, 1, ctx
        )
        self.assertEqual((action, size), ("raise", 220000))
        self.assertNotIn("allin", why)

    def test_unknown_depth_without_a_bound_keeps_the_old_size(self):
        action, _, size = strategy.decide(
            ["Ac", "Qd"],
            self.board,
            0,
            389500,
            20000,
            "BTN",
            5,
            False,
            1,
            {"eff": None},
        )
        self.assertEqual((action, size), ("raise", 292125))

    def test_one_pair_call_limit_uses_the_lower_bound(self):
        # A 160K river-sized bet is over a third of a remembered 440K depth.
        ctx = {"eff": None, "eff_low": 440000}
        action, _, _ = strategy.decide(
            ["Ac", "Qd"], self.board, 160000, 549500, 20000, "BTN", 5, False, 1, ctx
        )
        self.assertEqual(action, "fold")
        action, _, _ = strategy.decide(
            ["Ac", "Qd"], self.board, 160000, 549500, 20000, "BTN", 5, False, 1, {}
        )
        self.assertEqual(action, "call")


if __name__ == "__main__":
    unittest.main()
