"""A stack that grows past the whole pot after our cards left is a top-up, not a hand result.

16.11 night: after the internet dropped the user re-seated, and the game later topped the stack up to
100000. hands.csv recorded two of these top-ups as wins (+139.9 BB on 9s7h, +93.3 BB on a folded 6c2h)
because the old fold proof stops at the `cards_disappeared` gap that precedes our fold badge. No hand
pays a player more than the pot, so a rise past every pot read since our last stack read is external."""

import os
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

from pokerbot.adapters import storage
from pokerbot.engine import tracking
from pokerbot.engine.state import HandState, SessionState


def snap(frame, pot, pot_step, stack, stack_step, cards, bet=0):
    me = dict(stack=stack, stack_step=stack_step, bet=bet, cards=cards)
    return dict(
        type="snapshot", frame=frame, pot=pot, pot_step=pot_step, seats={"ME": me}
    )


# fee3b8808e58:41, 02:18:40: 6c2h folded in MP, then the stack read 100000 on the next frame while the
# pot held 2500 (journal snapshots, ME only; the gap before the fold badge kept the old proof off).
TOPUP_AFTER_FOLD = [
    snap(1, None, 1, 53300, 100, True),
    snap(2, 750, 1, 53300, 100, True),
    snap(3, 750, 1, 53300, 100, True),
    dict(type="gap", frame=4, seat="ME", reason="cards_disappeared"),
    snap(4, 750, 1, 53300, 100, False),
    dict(
        type="action",
        frame=5,
        seat="ME",
        street="preflop",
        action="fold",
        amount=0,
        certainty="observed",
    ),
    snap(5, 750, 1, 53300, 0, False),
    snap(6, 2500, 1, 100000, 1000, False),
    snap(7, 4250, 1, 100000, 1000, False),
]

# fee3b8808e58:10, 01:55:46: 9s7h checked to the turn of a 2000 pot, our cards left, and three frames
# later the stack read 100000 while the hand went on to the river.
TOPUP_ON_TURN = [
    snap(13, 2000, 1, 29500, 100, True),
    snap(14, 2000, 1, 29500, 0, True),
    snap(15, 2000, 1, 29500, 100, True),
    dict(type="gap", frame=16, seat="ME", reason="cards_disappeared"),
    snap(16, 2000, 1, None, 0, False),
    snap(17, 2000, 1, None, 0, False),
    snap(18, 2000, 1, None, 0, False),
    snap(19, 2000, 1, 100000, 1000, False),
]


class TestStackRoseWhileOut(unittest.TestCase):
    def test_real_topups_are_external(self):
        self.assertTrue(tracking._stack_rose_while_out(TOPUP_AFTER_FOLD, 500))
        self.assertTrue(tracking._stack_rose_while_out(TOPUP_ON_TURN, 500))

    def test_a_win_up_to_the_pot_is_a_result(self):
        # 15.11 04:29 QsQh: 141000 -> 197500 out of a pot of at least 56500 stays a CSV row.
        events = [
            snap(1, 60000, 1, 141000, 1000, True),
            snap(2, 60000, 1, 197500, 100, False),
        ]
        self.assertFalse(tracking._stack_rose_while_out(events, 500))

    def test_our_cards_still_shown_is_no_proof(self):
        events = TOPUP_AFTER_FOLD[:2] + [snap(3, 2500, 1, 100000, 1000, True)]
        self.assertFalse(tracking._stack_rose_while_out(events, 500))

    def test_an_unread_pot_or_a_missing_frame_breaks_the_chain(self):
        unread = TOPUP_ON_TURN[:-2] + [
            snap(18, None, 1, None, 0, False),
            TOPUP_ON_TURN[-1],
        ]
        self.assertFalse(tracking._stack_rose_while_out(unread, 500))
        skipped = TOPUP_ON_TURN[:3] + [TOPUP_ON_TURN[-1]]
        self.assertFalse(tracking._stack_rose_while_out(skipped, 500))

    def test_a_pot_cleared_before_the_payout_is_still_a_win(self):
        # Review 2026-11-16: the pot read 0 while chips flew to the winner, then the stack grew.
        events = [
            snap(1, 60000, 1, 141000, 1000, True),
            snap(2, 0, 1, 141000, 1000, False),
            snap(3, 0, 1, 197500, 100, False),
        ]
        self.assertFalse(tracking._stack_rose_while_out(events, 500))

    def test_a_stack_cut_by_a_badge_is_no_rise(self):
        # Review 2026-11-16: one frame read 14100 instead of 141000 before an ordinary 60000 pot.
        events = [
            snap(1, 60000, 1, 141000, 1, True),
            snap(2, 60000, 1, 14100, 1, False),
            snap(3, 60000, 1, 141000, 1, False),
        ]
        self.assertFalse(tracking._stack_rose_while_out(events, 500))

    def test_any_all_in_may_hide_side_pots(self):
        badge = [dict(e) for e in TOPUP_AFTER_FOLD]
        badge[1] = dict(badge[1], seats=dict(badge[1]["seats"], TR={"badge": "allin"}))
        self.assertFalse(tracking._stack_rose_while_out(badge, 500))
        proven = [dict(e) for e in TOPUP_AFTER_FOLD]
        proven[2] = dict(proven[2], all_in=["TR"])
        self.assertFalse(tracking._stack_rose_while_out(proven, 500))

    def test_a_drop_is_left_to_the_fold_proof(self):
        events = [snap(1, 750, 1, 98200, 100, True), snap(2, 750, 1, 30000, 100, False)]
        self.assertFalse(tracking._stack_rose_while_out(events, 500))


class TestTopupLeavesHandsCsv(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.mkdtemp()
        patch = mock.patch.object(storage, "HANDS", os.path.join(tmp, "hands.csv"))
        patch.start()
        self.addCleanup(patch.stop)

    def _commit(self, events, start, start_bounds, now, bounds):
        session = SessionState(
            hand=HandState(
                start=start,
                start_bounds=start_bounds,
                start_history_id=41,
                bb=500,
                pos="MP",
                prev_hole=("6c", "2h"),
            )
        )
        session.history = SimpleNamespace(session_id="fee3b8808e58")
        session.finished_history = SimpleNamespace(
            hand_id="fee3b8808e58:41", events=events, profile_ids={}, pot_ledger=None
        )
        with mock.patch.object(tracking.events, "emit_history") as emit:
            tracking._commit_start(session, now, 500, "SB", True, bounds)
        return emit

    def test_topup_after_fold_is_a_balance_break(self):
        emit = self._commit(
            TOPUP_AFTER_FOLD, 53300, (53250, 53399), 99950, (99900, 100049)
        )
        self.assertEqual(storage.load_hands(), [])
        kinds = [call[0][1] for call in emit.call_args_list]
        self.assertIn("balance_break", kinds)

    def test_an_ordinary_blind_loss_stays_in_csv(self):
        emit = self._commit(
            TOPUP_AFTER_FOLD[:5], 53300, (53250, 53399), 53300, (53250, 53399)
        )
        self.assertEqual(len(storage.load_hands()), 1)
        kinds = [call[0][1] for call in emit.call_args_list]
        self.assertNotIn("balance_break", kinds)


if __name__ == "__main__":
    unittest.main()
