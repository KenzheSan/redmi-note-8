"""The 12.11 river overcall fold must see a bet and call through a folder's gap and a call's
animation (fix 2026-11-27).

25.11 23:54 Qc9c on 3h-Tc-Jc-Qd-4h (129ee0c91983:120): TL bet 9420, TR's cards vanished (his fold),
BR's chips counted up through 2350 and then called 9420. Every gap reset the proof, so the agreed
fold at a price above 10% did not fire and the bot paid 9420 more (TL showed Kd9s). Replay 13-26.11:
9 more river decisions get the proof, only this call changes (the other 8 already folded).
"""

import gzip
import json
import unittest
from copy import deepcopy
from pathlib import Path

from pokerbot.poker import history_events, strategy

FIXTURE = Path(__file__).parent / "fixtures" / "river-overcall-20261125.json.gz"
HOLE, BOARD = ["Qc", "9c"], ["3h", "Tc", "Jc", "Qd", "4h"]


def journal():
    rows = json.loads(gzip.decompress(FIXTURE.read_bytes()))
    decision = rows[-1]
    return [e for e in rows if e["seq"] < decision["seq"]], decision


def with_event(events, before_seq, event):
    events = deepcopy(events)
    index = next(i for i, e in enumerate(events) if e["seq"] == before_seq)
    events.insert(index, dict(event, seq=before_seq - 0.5))
    return events


def changed(events, seq, **fields):
    events = deepcopy(events)
    for e in events:
        if e["seq"] == seq:
            e.update(fields)
    return events


class TestBetCallThroughGaps(unittest.TestCase):
    def test_real_q9_line_proves_the_bet_and_call(self):
        events, _ = journal()
        self.assertEqual(
            history_events.bet_call_before_hero(events, "river"), ("TL", "BR")
        )

    def test_the_agreed_fold_fires_for_q9(self):
        events, decision = journal()
        result = strategy.river_overcall_one_pair_fold(
            HOLE,
            BOARD,
            decision["call"],
            decision["pot"],
            {"history_events": events, "villain": decision["villain"]},
        )
        self.assertIsNotNone(result)
        self.assertEqual(result[0], "fold")

    def test_the_bettor_losing_cards_resets_the_proof(self):
        events, _ = journal()
        events = changed(events, 116, seat="TL")
        self.assertIsNone(history_events.bet_call_before_hero(events, "river"))

    def test_a_contribution_above_the_price_is_a_raise(self):
        events, _ = journal()
        events = changed(events, 118, to=12000)
        events = changed(events, 119, to=12000, amount=12000)
        self.assertIsNone(history_events.bet_call_before_hero(events, "river"))

    def test_an_uncompleted_contribution_proves_nothing(self):
        # BR's chips stopped at 2350: no call is proven.
        events, _ = journal()
        events = [e for e in events if e["seq"] != 123]
        self.assertIsNone(history_events.bet_call_before_hero(events, "river"))

    def test_vanished_cards_without_an_observed_fold_prove_nothing(self):
        # Review 2026-11-27: a vanished card may be an OCR miss; the seat waits for its fold.
        events, _ = journal()
        events = [e for e in events if e["seq"] != 120]
        self.assertIsNone(history_events.bet_call_before_hero(events, "river"))

    def test_a_pending_seat_losing_its_cards_resets(self):
        # Review 2026-11-27: chips moving in and cards vanishing contradict each other.
        events, _ = journal()
        events = with_event(
            events,
            116,
            {
                "type": "gap",
                "reason": "unknown_action",
                "seat": "TR",
                "to": 2350,
                "street": "river",
            },
        )
        self.assertIsNone(history_events.bet_call_before_hero(events, "river"))

    def test_our_own_cards_vanishing_resets(self):
        events, _ = journal()
        events = changed(events, 116, seat="ME")
        self.assertIsNone(history_events.bet_call_before_hero(events, "river"))

    def test_a_pending_seat_folding_resets(self):
        # Review 2026-11-27: chips moved in cannot be explained by a fold; only a call of the price
        # closes a partial contribution. TR's 2350 then TR's fold badge: BR's later call proves nothing.
        events, _ = journal()
        events = changed(events, 118, seat="TR")
        events = changed(events, 119, seat="TR")
        events = [e for e in events if e["seq"] != 116]
        self.assertIsNone(history_events.bet_call_before_hero(events, "river"))

    def test_a_rounded_contribution_overlapping_the_price_resets(self):
        # Review 2026-11-27: the snapshot precision decides; 9.40K (step 100) overlaps TL's 9420.
        events, _ = journal()
        events = changed(events, 118, to=9400)
        events = changed(events, 119, to=9400, amount=9400)
        for e in events:
            if e["seq"] == 122:
                e["seats"]["BR"].update(bet=9400, bet_step=100, bet_exact=False)
        self.assertIsNone(history_events.bet_call_before_hero(events, "river"))

    def test_other_gaps_still_reset(self):
        events, _ = journal()
        for reason in ("player_changed", "unread_bet", "capture_error"):
            with self.subTest(reason=reason):
                gapped = with_event(
                    events,
                    123,
                    {"type": "gap", "reason": reason, "seat": "BR", "street": "river"},
                )
                self.assertIsNone(history_events.bet_call_before_hero(gapped, "river"))


if __name__ == "__main__":
    unittest.main()
