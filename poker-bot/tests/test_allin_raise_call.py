"""Top pair and overpairs call an all-in raise of our bet by price (agreed with the user 2026-11-26).

Four real folds 25-26.11 (fixture from history.jsonl): every raiser had shoved his last chips, but the
bot folded as "raised by station" / "too big". The price was 11-29%; against the pool's postflop all-in
raises (416 showdowns 13-26.11) these hands hold 43-48%.
"""

import gzip
import json
import unittest
from copy import deepcopy
from pathlib import Path

from pokerbot.poker import call_bounds, history, players, strategy

FIXTURE = Path(__file__).parent / "fixtures" / "allin-raise-20261125.json.gz"
KJ, KQ, A8, AA = (
    "677b619a65de:197",
    "677b619a65de:323",
    "6ea7c6ee6872:100",
    "129ee0c91983:134",
)


def rows(hand_id):
    return deepcopy(json.loads(gzip.decompress(FIXTURE.read_bytes()))[hand_id])


def recorded(hand_id, events=None):
    """The journal of the hand up to our fold decision, as the loop sees it on that frame."""
    events = rows(hand_id) if events is None else events
    decision = events[-1]
    start = next(e for e in events if e["type"] == "hand_start")
    hand = history.HandHistory(hand_id, start["hole"])
    hand.events = [e for e in events if e["seq"] < decision["seq"]]
    current = next(e for e in reversed(hand.events) if e["type"] == "snapshot")
    hand.frame, hand.street = current["frame"], current["street"]
    hand.previous = deepcopy(current)
    hand.profile_ids = players.identities(current["seats"])
    return hand, decision


def proof(hand_id, events=None, **changes):
    hand, decision = recorded(hand_id, events)
    current = hand.previous
    opponents = [
        seat
        for seat, rec in current["seats"].items()
        if seat != "ME" and rec.get("cards") and rec.get("badge") != "fold"
    ]
    args = dict(
        hole=hand.hole,
        board=current["board"],
        opponents=opponents,
        observed_at=current["time"],
        bb=decision["bb"],
    )
    args.update(changes)
    return call_bounds.raise_allin_proof(hand, **args)


def decide(hand_id, **ctx_changes):
    hand, decision = recorded(hand_id)
    ctx = {
        "eff": decision["eff"],
        "eff_low": decision["eff_low"],
        "villain": decision["villain"],
        "shown_call": decision["shown_call"],
        "stack_bound": decision["stack_bound"],
        "bet_delivered_this_street": True,
        "hero_covers": True,
        "equity": {"known": False},
        "raise_allin_proof": proof(hand_id),
    }
    ctx.update(ctx_changes)
    return strategy.decide(
        hand.hole,
        decision["board"],
        decision["call"],
        decision["pot"],
        decision["bb"],
        opponents=decision["opponents"],
        ctx=ctx,
    )


def without_snapshot(events, seq):
    return [e for e in events if not (e["type"] == "snapshot" and e["seq"] == seq)]


class TestRaiseAllinProof(unittest.TestCase):
    def test_kj_raiser_shoved_his_whole_flop_total(self):
        # BL read 15500 before the raise on two flop frames; the raise is 15500 (K step 100).
        result = proof(KJ)
        self.assertIsNotNone(result)
        self.assertEqual(result["opponents"], ["BL"])
        self.assertLess(result["behind"]["BL"], 500)

    def test_kq_and_a8_raisers_are_proven_all_in(self):
        self.assertEqual(proof(KQ)["opponents"], ["BL"])
        # A8: TR called all-in (stack 0 on the frame), BL raised all-in without a badge.
        self.assertEqual(proof(A8)["opponents"], ["BL", "TR"])

    def test_aa_badge_raiser_is_proven_by_earlier_reads(self):
        self.assertEqual(proof(AA)["opponents"], ["TL"])

    def test_one_earlier_read_is_not_enough(self):
        # 13-26.11: with a single read two "all-in" seats bet again later (OCR noise); two agree.
        events = rows(KJ)
        hand, _ = recorded(KJ, events)
        sources = [
            e["seq"]
            for e in hand.events
            if e["type"] == "snapshot"
            and e["street"] == "flop"
            and e["seats"]["BL"].get("stack") is not None
            and e is not hand.events[-1]
        ]
        self.assertGreaterEqual(len(sources), 2)
        for seq in sources[1:]:
            events = without_snapshot(events, seq)
        self.assertIsNone(proof(KJ, events))

    def test_disagreeing_reads_prove_nothing(self):
        # A stack-first animation frame reads a smaller total than the settled one.
        events = rows(KJ)
        hand, _ = recorded(KJ, events)
        source = next(
            e
            for e in hand.events
            if e["type"] == "snapshot"
            and e["street"] == "flop"
            and e["seats"]["BL"].get("stack") is not None
        )
        for e in events:
            if e["seq"] == source["seq"]:
                e["seats"]["BL"]["stack"] = 9000
        self.assertIsNone(proof(KJ, events))

    def test_player_change_between_read_and_decision_proves_nothing(self):
        # The journal records a new player at the seat as a gap of that seat (802 on 24-26.11).
        for reason in ("player_changed", "seat_left", "seat_joined"):
            with self.subTest(reason):
                events = rows(KJ)
                hand, _ = recorded(KJ, events)
                current = hand.previous["seq"]
                index = next(i for i, e in enumerate(events) if e["seq"] == current)
                events.insert(
                    index,
                    {
                        "type": "gap",
                        "reason": reason,
                        "seat": "BL",
                        "seq": current - 0.5,
                        "street": "flop",
                    },
                )
                self.assertIsNone(proof(KJ, events))

    def test_gap_of_another_seat_keeps_the_proof(self):
        events = rows(KJ)
        hand, _ = recorded(KJ, events)
        current = hand.previous["seq"]
        index = next(i for i, e in enumerate(events) if e["seq"] == current)
        events.insert(
            index,
            {
                "type": "gap",
                "reason": "player_changed",
                "seat": "TR",
                "seq": current - 0.5,
                "street": "flop",
            },
        )
        self.assertIsNotNone(proof(KJ, events))

    def test_visible_chips_behind_cancel_the_proof(self):
        events = rows(KJ)
        hand, _ = recorded(KJ, events)
        current = hand.previous["seq"]
        for e in events:
            if e["seq"] == current:
                e["seats"]["BL"]["stack"] = 5000
                e["seats"]["BL"]["stack_step"] = 100
                e["seats"]["BL"]["stack_exact"] = False
        self.assertIsNone(proof(KJ, events))

    def test_other_board_or_stale_frame_is_rejected(self):
        self.assertIsNone(proof(KJ, board=["Kd", "8s", "3d", "2c"]))
        self.assertIsNone(proof(KJ, observed_at="later"))

    def test_bet_above_every_earlier_total_is_a_misread(self):
        # Review 2026-11-26: a bet larger than the player's whole street total cannot be read right.
        events = rows(KJ)
        hand, _ = recorded(KJ, events)
        current = hand.previous["seq"]
        for e in events:
            if e["seq"] == current:
                e["seats"]["BL"]["bet"] = 155000
        self.assertIsNone(proof(KJ, events))

    def test_visible_short_stack_needs_a_badge_or_earlier_reads(self):
        # Review 2026-11-26: one OCR read of '4' for a deep stack must not prove an all-in.
        events = rows(KJ)
        hand, _ = recorded(KJ, events)
        current = hand.previous["seq"]
        for e in events:
            if e["seq"] == current:
                e["seats"]["BL"].update(stack=4, stack_step=1, stack_exact=True)
        sources = [
            e["seq"]
            for e in hand.events
            if e["type"] == "snapshot"
            and e["street"] == "flop"
            and e["seats"]["BL"].get("stack") is not None
            and e["seq"] != current
        ]
        for seq in sources[1:]:
            events = without_snapshot(events, seq)
        self.assertIsNone(proof(KJ, events))
        for e in events:
            if e["seq"] == current:
                e["seats"]["BL"]["badge"] = "allin"
        self.assertIsNotNone(proof(KJ, events))

    def test_a_live_seat_outside_the_opponents_rejects_the_proof(self):
        # Review 2026-11-26: the frame's seats with cards must be exactly us and the opponents.
        events = rows(KJ)
        hand, _ = recorded(KJ, events)
        current = hand.previous["seq"]
        for e in events:
            if e["seq"] == current:
                e["seats"]["TL"].update(cards=True, badge=None)
        self.assertIsNone(proof(KJ, events, opponents=["BL"]))

    def test_every_opponent_must_be_proven(self):
        hand, _ = recorded(KJ)
        self.assertIsNone(proof(KJ, opponents=["BL", "TL"]))


class TestClosesBetting(unittest.TestCase):
    def test_aa_equity_call_counts_our_own_street_bet(self):
        # 26.11 00:08 AsAd: TL's street total 19999 against our call to 19900 (12225 more on top of our
        # 7680 bet). The old check subtracted only 12225 and left the 2026-11-13 equity call off.
        hand, decision = recorded(AA)
        ctx = {
            "eff": None,
            "eff_low": None,
            "stack_bound": decision["stack_bound"],
            "shown_call": decision["shown_call"],
            "equity": {
                "known": True,
                "hole": hand.hole,
                "board": decision["board"],
                "equity": 0.675,
            },
        }
        result = strategy.allin_equity_call(
            hand.hole,
            decision["board"],
            decision["call"],
            decision["pot"],
            decision["bb"],
            1,
            ctx,
        )
        self.assertIsNotNone(result)
        self.assertEqual(result[0], "call")


class TestAllinRaisePairCall(unittest.TestCase):
    def test_the_four_real_folds_call(self):
        for hand_id in (KJ, KQ, A8, AA):
            with self.subTest(hand_id):
                action, why, _ = decide(hand_id)
                self.assertEqual(action, "call", why)
                self.assertIn("allin raise call", why)

    def test_price_above_a_third_keeps_the_fold(self):
        hand, decision = recorded(KJ)
        # Same spot, our call 40% of the final pot.
        call = decision["call"]
        pot = int(call * 1.5)
        ctx = {
            "eff": None,
            "eff_low": decision["eff_low"],
            "villain": "station",
            "shown_call": decision["shown_call"],
            "bet_delivered_this_street": True,
            "hero_covers": True,
            "equity": {"known": False},
            "raise_allin_proof": proof(KJ),
        }
        action, _, _ = strategy.decide(
            hand.hole, decision["board"], call, pot, 500, opponents=1, ctx=ctx
        )
        self.assertEqual(action, "fold")

    def test_nit_and_regular_keep_the_fold(self):
        for villain in ("nit", "reg"):
            with self.subTest(villain):
                self.assertEqual(decide(KJ, villain=villain)[0], "fold")

    def test_a_shove_we_do_not_cover_keeps_the_old_rules(self):
        # Review 2026-11-26: the displayed pot holds chips we cannot win, so its price is too cheap.
        self.assertEqual(decide(KJ, hero_covers=False)[0], "fold")

    def test_a_regular_or_nit_among_several_all_ins_keeps_the_fold(self):
        # Review 2026-11-26: multiway the selected villain is only the bet leader.
        for kind in ("reg", "nit"):
            with self.subTest(kind):
                kinds = {"BL": None, "TR": kind}
                self.assertEqual(decide(A8, raise_allin_kinds=kinds)[0], "fold")
        self.assertEqual(
            decide(A8, raise_allin_kinds={"BL": None, "TR": "station"})[0], "call"
        )

    def test_without_an_all_in_proof_the_old_fold_stays(self):
        self.assertEqual(decide(KJ, raise_allin_proof=None)[0], "fold")

    def test_multiway_needs_twenty_percent(self):
        # A8 against two all-ins paid 11%; at 25% the multiway call is off.
        hand, decision = recorded(A8)
        call = decision["call"]
        ctx = {
            "eff": None,
            "eff_low": decision["eff_low"],
            "villain": None,
            "shown_call": decision["shown_call"],
            "bet_delivered_this_street": True,
            "hero_covers": True,
            "equity": {"known": False},
            "raise_allin_proof": proof(A8),
        }
        action, _, _ = strategy.decide(
            hand.hole, decision["board"], call, call * 3, 500, opponents=2, ctx=ctx
        )
        self.assertEqual(action, "fold")

    def test_river_is_unchanged(self):
        # The river shove range has no draws left: the new call is flop and turn only.
        self.assertIsNone(
            strategy.allin_raise_pair_call(
                ["Kc", "Jd"],
                ["Kd", "8s", "3d", "2c", "5h"],
                10815,
                26450,
                "pair_top",
                "station",
                1,
                {
                    "bet_delivered_this_street": True,
                    "raise_allin_proof": {
                        "known": True,
                        "hole": ["Kc", "Jd"],
                        "board": ["Kd", "8s", "3d", "2c", "5h"],
                        "opponents": ["BL"],
                    },
                },
            )
        )


if __name__ == "__main__":
    unittest.main()
