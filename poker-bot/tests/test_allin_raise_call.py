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
from tests.test_history import frame, seat

FIXTURE = Path(__file__).parent / "fixtures" / "allin-raise-20261125.json.gz"
KJ, KQ, A8, AA, RIVER = (
    "677b619a65de:197",
    "677b619a65de:323",
    "6ea7c6ee6872:100",
    "129ee0c91983:134",
    "eee76aa0dbb3:312",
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


def coverage(hand):
    """Our stack's lower bound and the uncapped debt's upper bound on the decision frame."""
    seats = hand.previous["seats"]

    def bounds(rec, field):
        step = rec.get(field + "_step", 1)
        return rec[field], rec[field] + max(step, 1) - 1

    me = seats["ME"]
    top = max(bounds(r, "bet")[1] for r in seats.values() if r.get("cards"))
    return {
        "hero_stack_low": bounds(me, "stack")[0],
        "owed_high": top - bounds(me, "bet")[0],
    }


def all_kinds(hand, villain):
    return {
        seat: villain
        for seat, rec in hand.previous["seats"].items()
        if seat != "ME" and rec.get("cards") and rec.get("badge") != "fold"
    }


def decide(hand_id, **ctx_changes):
    hand, decision = recorded(hand_id)
    ctx = {
        **coverage(hand),
        "raise_allin_kinds": all_kinds(hand, decision["villain"]),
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

    def test_tiny_stack_read_cannot_override_earlier_reads(self):
        # Review 2 (P2): 15500 street total read twice, current bet 6000 -> about 9500 behind; a
        # badge-less stack read of '4' must not prove an all-in.
        events = rows(KJ)
        hand, _ = recorded(KJ, events)
        current = hand.previous["seq"]
        for e in events:
            if e["seq"] == current:
                e["seats"]["BL"].update(
                    stack=4, stack_step=1, stack_exact=True, bet=6000
                )
        self.assertIsNone(proof(KJ, events))

    def test_reads_after_a_restored_observation_still_count(self):
        # Review 2 (P3): only reads older than the restoration are excluded.
        events = rows(KJ)
        hand, _ = recorded(KJ, events)
        reads = [
            e["seq"]
            for e in hand.events
            if e["type"] == "snapshot"
            and e["street"] == "flop"
            and e["seats"]["BL"].get("stack") is not None
            and e["seq"] != hand.previous["seq"]
        ]
        self.assertGreaterEqual(len(reads), 2)
        flop = next(
            i
            for i, e in enumerate(events)
            if e["type"] == "street" and e["street"] == "flop"
        )
        events.insert(
            flop + 1,
            {"type": "observation_restored", "seq": events[flop]["seq"] + 0.5},
        )
        self.assertIsNotNone(proof(KJ, events))
        # A restoration between the two reads leaves one: no proof.
        index = next(i for i, e in enumerate(events) if e["seq"] == reads[-1])
        events.insert(index, {"type": "observation_restored", "seq": reads[-1] - 0.5})
        self.assertIsNone(proof(KJ, events))

    def test_badge_seat_needs_a_confirmed_identity(self):
        # Review 3: every proven seat carries a confirmed label, the badge path included.
        events = rows(A8)
        hand, _ = recorded(A8, events)
        current = hand.previous["seq"]
        for e in events:
            if e["seq"] == current:
                e["seats"]["TR"].pop("label", None)
        hand, _ = recorded(A8, events)
        hand.profile_ids["TR"] = "label:bot560"
        opponents = ["BL", "TR"]
        self.assertIsNone(
            call_bounds.raise_allin_proof(
                hand,
                hand.hole,
                hand.previous["board"],
                opponents,
                hand.previous["time"],
                500,
            )
        )

    def _current_changed(self, hand_id, change):
        events = rows(hand_id)
        hand, _ = recorded(hand_id, events)
        current = hand.previous["seq"]
        for e in events:
            if e["seq"] == current:
                change(e)
        return proof(hand_id, events)

    def test_pot_conflict_on_the_decision_frame_proves_nothing(self):
        # Review 4: PotLedger flags a pot that disagrees with exact contributions separately.
        self.assertIsNone(
            self._current_changed(KJ, lambda e: e.update(pot_conflict=True))
        )

    def test_an_all_in_seat_outside_the_opponents_rejects_the_proof(self):
        # Review 4: an all-in player whose card backs OCR lost stays in snapshot.all_in.
        self.assertIsNone(self._current_changed(KJ, lambda e: e.update(all_in=["TL"])))

    def test_inexact_positive_stack_is_counter_evidence(self):
        # Review 4: a positive stack under a badge with stack_step 0 (table._seat_precision) is not a
        # hidden stack: KJ with 5000 read behind keeps the old fold.
        def change(e):
            e["seats"]["BL"].update(stack=5000, stack_step=0, stack_exact=False)

        self.assertIsNone(self._current_changed(KJ, change))

    def test_every_opponent_must_be_proven(self):
        hand, _ = recorded(KJ)
        self.assertIsNone(proof(KJ, opponents=["BL", "TL"]))


class TestRaiseAllinProofLive(unittest.TestCase):
    """Review 2 (P1): the real observer keeps no `seq` in hand.previous; the proof must bind to the
    journal snapshot of the decision frame."""

    def test_kj_line_through_the_real_observer(self):
        hand = history.HandHistory("s:1", ["Kc", "Jd"])
        board = ["Kd", "8s", "3d"]

        def seats(me_stack, me_bet, bl_stack, bl_bet):
            bl = seat(bl_stack, bl_bet)
            bl["label"] = "bot1430"
            return {"ME": seat(me_stack, me_bet), "BL": bl}

        times = iter(f"2026-11-25T12:21:{n:02d}.000" for n in range(50, 60))
        hand.observe(
            frame(seats(106000, 0, 15500, 0), board, pot=6290, bb=500, time=next(times))
        )
        hand.observe(
            frame(
                seats(101310, 4690, 15500, 0),
                board,
                pot=10980,
                bb=500,
                actor="BL",
                time=next(times),
            )
        )
        hand.observe(
            frame(
                seats(101310, 4690, 15500, 0),
                board,
                pot=10980,
                bb=500,
                actor="BL",
                time=next(times),
            )
        )
        last = next(times)
        hand.observe(
            frame(seats(101310, 4690, None, 15500), board, pot=26480, bb=500, time=last)
        )
        self.assertNotIn("seq", hand.previous)
        result = call_bounds.raise_allin_proof(
            hand, ["Kc", "Jd"], board, ["BL"], last, 500
        )
        self.assertIsNotNone(result)
        self.assertEqual(result["opponents"], ["BL"])


class TestEquityCallUnchanged(unittest.TestCase):
    def test_the_13_11_equity_call_is_left_as_on_main(self):
        # Review 3 (xhigh): widening _closes_betting let rounded/cached eff and capped calls through the
        # 2026-11-13 equity rule. It is back as on main; AsAd is now called by allin_raise_pair_call,
        # and the own-street-bet case of the equity rule is a separate backlog item.
        hand, decision = recorded(AA)
        ctx = {
            **coverage(hand),
            "eff": None,
            "eff_low": None,
            "stack_bound": decision["stack_bound"],
            "shown_call": decision["shown_call"],
            "raise_allin_proof": proof(AA),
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
        self.assertIsNone(result)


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
            **coverage(hand),
            "raise_allin_kinds": all_kinds(hand, "station"),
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

    def test_disputed_amounts_keep_the_fold(self):
        # Review 2 (P2): a misread posted bet can make a 35% call look like 14%.
        self.assertEqual(decide(KJ, amount_conflict=True)[0], "fold")

    def test_coverage_of_the_uncapped_debt_is_required(self):
        # Review 2 (P2): hero_covers compares with a possibly capped increment.
        self.assertEqual(decide(KJ, hero_stack_low=800)[0], "fold")
        self.assertEqual(decide(KJ, owed_high=None)[0], "fold")

    def test_missing_profiles_keep_the_fold(self):
        # Review 2 (P2): the loop passes every in-hand seat's profile; a missing dict keeps the fold.
        # A confirmed player without a statistics kind (None) may still be called.
        self.assertEqual(decide(KJ, raise_allin_kinds=None)[0], "fold")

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
            **coverage(hand),
            "raise_allin_kinds": all_kinds(hand, None),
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
        # 24.11 11:34 the only river top pair raised over our bet in 13-26.11: the shove range has no
        # draws left, so the new call is flop and turn only even with a proof.
        hand, decision = recorded(RIVER)
        board = decision["board"]
        ctx = {
            **coverage(hand),
            "raise_allin_kinds": all_kinds(hand, decision["villain"]),
            "bet_delivered_this_street": True,
            "hero_covers": True,
            "raise_allin_proof": {
                "known": True,
                "hole": hand.hole,
                "board": board,
                "opponents": sorted(all_kinds(hand, None)),
                "hero_bet": [1, 1],
                "top_bet": [2, 2],
            },
        }
        self.assertIsNone(
            strategy.allin_raise_pair_call(
                hand.hole,
                board,
                decision["call"],
                decision["pot"],
                "pair_top",
                decision["villain"],
                1,
                ctx,
            )
        )
        self.assertEqual(decide(RIVER)[0], "fold")

    def test_eff_closure_or_badge_alone_does_not_authorize(self):
        # Review 3: a cached or rounded eff and a lone badge are no per-seat proof.
        for changes in ({"eff": 15600}, {"villain_allin": True}):
            with self.subTest(changes):
                self.assertEqual(
                    decide(KJ, raise_allin_proof=None, **changes)[0], "fold"
                )

    def test_price_uses_the_debt_read_from_the_seats(self):
        # Review 3: a misread Call label can price 35% as 19%; the seats' bets bound the debt.
        self.assertEqual(decide(KJ, owed_high=15000)[0], "fold")

    def test_our_bet_must_be_on_the_table(self):
        # Review 3: the delivery flag is also set after an unconfirmed input.
        events = rows(KJ)
        hand, _ = recorded(KJ, events)
        current = hand.previous["seq"]
        for e in events:
            if e["seq"] == current:
                e["seats"]["ME"]["bet"] = 0
        self.assertEqual(decide(KJ, raise_allin_proof=proof(KJ, events))[0], "fold")

    def test_unconfirmed_profile_keeps_the_fold(self):
        # Review 3: an unread or blocked identity is not a confirmed player without a kind.
        self.assertEqual(decide(KJ, raise_allin_kinds={"BL": "unconfirmed"})[0], "fold")

    def test_known_money_model_below_price_keeps_the_fold(self):
        # Review 4: with known money the model carries stderr_return in chips, not stderr_equity.
        hand, decision = recorded(KJ)
        model = {
            "known": True,
            "hole": hand.hole,
            "board": decision["board"],
            "equity": 0.30,
            "stderr_return": 100,
            "eligible_pot_after_call": 37000,
            "assumptions": {"BL": {"actions": [{"street": "flop"}]}},
        }
        self.assertEqual(decide(KJ, equity=model)[0], "fold")

    def test_range_model_below_price_keeps_the_fold(self):
        # Review 3: a known range model that does not beat the price plus its margin vetoes the call.
        hand, decision = recorded(KJ)
        model = {
            "known": True,
            "hole": hand.hole,
            "board": decision["board"],
            "equity": 0.30,
            "stderr_equity": 0.01,
            "assumptions": {"BL": {"actions": [{"street": "flop"}]}},
        }
        self.assertEqual(decide(KJ, equity=model)[0], "fold")


if __name__ == "__main__":
    unittest.main()
