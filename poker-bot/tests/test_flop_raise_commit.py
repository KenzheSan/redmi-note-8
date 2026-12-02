"""Top pair with a good kicker or an overpair shoves after a raise of our flop bet when the chips left
after a call fit into the pot (agreed with the user 2026-12-02, backlog 28).

Five real flop decisions 15.11-02.12 (fixture from the journal, events up to that decision): K♠J♥ 02.12
folded (raised by station), A♠K♦, A♠Q♠, T♥T♣ and A♦K♥ called; at most 0.31-0.71 of the pot after the call
was left behind. The depth comes only from per-seat reads of this street (call_bounds.street_depth_upper),
one of them on our turn before anyone bet: the raiser's stack hides behind his bet, so the current frame
alone proves nothing. Deeper spots, a weak kicker, an all-in raise (rule 26.11) and a call that may
already put us all-in (Q♦Q♣ 24.11, Q♥Q♦ 13.11) keep their old answer (review 2026-12-02).
"""

import gzip
import json
import unittest
from copy import deepcopy
from pathlib import Path

from pokerbot.poker import call_bounds, facing_bet, strategy
from tests.test_allin_raise_call import recorded, without_snapshot

FIXTURE = Path(__file__).parent / "fixtures" / "flop-raise-commit-20261202.json.gz"
KJ, QQ, AK, AQ, TT, AK_PAIRED = (
    "f416abb61a3e:10",
    "17f378fbb815:170",
    "0b4e47e1c047:394",
    "6fa45838859a:181",
    "fee3b8808e58:24",
    "d39a14450d2a:168",
)
KQ_DEEP, JJ_DEEP, AJ_WEAK, KQ_ALLIN, QQ_CALL_ALLIN = (
    "698db5b983a4:136",
    "698db5b983a4:272",
    "6ea7c6ee6872:212",
    "677b619a65de:323",
    "cb167c1410ce:124",
)
SHOVES = {
    KJ: ("fold", 33999),
    AK: ("call", 15199),
    AQ: ("call", 7219),
    TT: ("call", 78199),
    AK_PAIRED: ("call", 10699),
}


def rows(hand_id):
    return deepcopy(json.loads(gzip.decompress(FIXTURE.read_bytes()))[hand_id])


def live_opponents(snapshot):
    return [
        seat
        for seat, rec in snapshot["seats"].items()
        if seat != "ME" and rec.get("cards") and rec.get("badge") != "fold"
    ]


def depth(hand_id, events=None, **changes):
    hand, _ = recorded(hand_id, rows(hand_id) if events is None else events)
    current = hand.previous
    args = dict(
        hole=hand.hole,
        board=current["board"],
        opponents=live_opponents(current),
        observed_at=current["time"],
    )
    args.update(changes)
    return call_bounds.street_depth_upper(hand, **args)


def context(hand_id, events=None, **changes):
    events = rows(hand_id) if events is None else events
    hand, decision = recorded(hand_id, events)
    current = hand.previous
    opponents = live_opponents(current)
    ctx = {
        "eff": decision["eff"],
        "eff_low": decision["eff_low"],
        "villain": decision["villain"],
        "shown_call": decision.get("shown_call"),
        "stack_bound": decision["stack_bound"],
        "hero_stack_low": decision.get("hero_stack_low"),
        "owed_high": decision.get("owed_high"),
        "hero_covers": decision.get("hero_covers"),
        "raise_allin_kinds": {seat: decision["villain"] for seat in opponents},
        "bet_delivered_this_street": True,
        "raised_this_street": True,
        "amount_conflict": False,
        "hero_stack_conflict": False,
        "villain_allin": False,
        "all_in_signal": False,
        "equity": {"known": False},
        "raise_allin_proof": call_bounds.raise_allin_proof(
            hand,
            hand.hole,
            current["board"],
            opponents,
            current["time"],
            decision["bb"],
        ),
        "depth_upper": call_bounds.street_depth_upper(
            hand, hand.hole, current["board"], opponents, current["time"]
        ),
    }
    ctx.update(changes)
    return hand, decision, opponents, ctx


def decide(hand_id, events=None, opponents=None, **changes):
    hand, decision, seats, ctx = context(hand_id, events, **changes)
    return strategy.decide(
        hand.hole,
        decision["board"],
        decision["call"],
        decision["pot"],
        decision["bb"],
        opponents=len(seats) if opponents is None else opponents,
        ctx=ctx,
    )


def unchanged(test, hand_id, **changes):
    """The rule leaves this spot to the old answer: the same decision without the depth proof."""
    action = decide(hand_id, **changes)
    test.assertNotIn(facing_bet.COMMITTED_RAISE_ALLIN, action[1])
    test.assertEqual(action, decide(hand_id, **dict(changes, depth_upper=None)))
    return action


def current_changed(hand_id, change):
    events = rows(hand_id)
    hand, _ = recorded(hand_id, events)
    for event in events:
        if event["seq"] == hand.previous["seq"]:
            change(event)
    return events


class TestStreetDepthUpper(unittest.TestCase):
    def test_kj_raiser_total_comes_from_two_earlier_reads(self):
        proof = depth(KJ)
        self.assertEqual(proof["known"], True)
        self.assertEqual(proof["opponents"], ["TR"])
        self.assertEqual(proof["upper"], 33999)
        self.assertEqual(proof["villain_upper"], 33999)
        self.assertEqual(proof["hero_upper"], 101838)
        self.assertEqual(proof["top_bet"][1], 13399)
        self.assertGreater(proof["top_bet"][0], proof["hero_bet"][1])
        self.assertEqual(proof["hole"], ["Ks", "Jh"])
        self.assertEqual(proof["board"], ["Jc", "7s", "Tc"])

    def test_kj_lower_bound_and_pot_come_from_our_turn_before_the_bets(self):
        proof = depth(KJ)
        self.assertEqual(proof["lower"], 33850)
        self.assertEqual(proof["pot_low"], 7005 + 5225 + 13250)

    def test_stack_first_animation_reads_without_our_turn_frame_prove_nothing(self):
        events = rows(KJ)
        hand, _ = recorded(KJ, events)
        current = hand.previous["seq"]
        reads = [
            e
            for e in events
            if e.get("type") == "snapshot"
            and e["street"] == "flop"
            and e["seq"] < current
            and e["seats"]["TR"].get("stack_step")
        ]
        for event in reads:
            event["seats"]["TR"].update(stack=None, stack_step=0)
        index = next(i for i, e in enumerate(events) if e["seq"] == current)
        for offset in (0.4, 0.3):
            frame = deepcopy(reads[-1])
            frame.update(seq=current - offset, actor=None)
            frame["seats"]["TR"].update(stack=20600, stack_step=100, bet=0, bet_step=1)
            events.insert(index, frame)
            index += 1
        for event in events:
            if event["seq"] == current:
                event["seats"]["TR"].update(stack=None, stack_step=0)
        proof = depth(KJ, events)
        self.assertIsNone(proof["villain_upper"])
        self.assertIsNone(proof["lower"])

    def test_the_five_shoves_have_their_bound(self):
        for hand_id, (_, upper) in SHOVES.items():
            with self.subTest(hand_id):
                self.assertEqual(depth(hand_id)["upper"], upper)

    def test_one_raiser_read_leaves_only_our_own_total(self):
        events = rows(KJ)
        hand, _ = recorded(KJ, events)
        reads = [
            e["seq"]
            for e in hand.events
            if e["type"] == "snapshot"
            and e["street"] == "flop"
            and e["seats"]["TR"].get("stack_step")
            and e["seq"] != hand.previous["seq"]
        ]
        self.assertEqual(len(reads), 2)
        proof = depth(KJ, without_snapshot(events, reads[-1]))
        self.assertIsNone(proof["villain_upper"])
        self.assertEqual(proof["upper"], 101838)

    def test_disagreeing_raiser_reads_prove_nothing_about_him(self):
        events = rows(KJ)
        hand, _ = recorded(KJ, events)
        first = next(
            e["seq"]
            for e in hand.events
            if e["type"] == "snapshot"
            and e["street"] == "flop"
            and e["seats"]["TR"].get("stack_step")
        )
        for event in events:
            if event["seq"] == first:
                event["seats"]["TR"]["stack"] = 25000
        self.assertIsNone(depth(KJ, events)["villain_upper"])

    def test_an_unread_current_stack_must_fit_the_earlier_reads(self):
        events = current_changed(KJ, lambda e: e["seats"]["TR"].update(stack=30600))
        self.assertIsNone(depth(KJ, events))

    def test_a_bet_above_the_earlier_total_is_a_misread(self):
        events = current_changed(KJ, lambda e: e["seats"]["TR"].update(bet=35000))
        self.assertIsNone(depth(KJ, events))

    def test_player_change_of_the_raiser_drops_the_proof(self):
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
        self.assertIsNone(depth(KJ, events))

    def test_conflicts_all_ins_and_folds_on_the_decision_frame_prove_nothing(self):
        for name, change in (
            ("pot", lambda e: e.update(pot_conflict=True)),
            (
                "amount",
                lambda e: e.setdefault("amount_recovery", {}).update(
                    conflicts=[{"seat": "TR"}]
                ),
            ),
            ("all_in", lambda e: e.update(all_in=["TR"])),
            ("badge", lambda e: e["seats"]["TR"].update(badge="allin")),
            ("fold", lambda e: e["seats"]["TR"].update(badge="fold")),
        ):
            with self.subTest(name):
                self.assertIsNone(depth(KJ, current_changed(KJ, change)))

    def test_other_board_stale_frame_or_seat_set_is_rejected(self):
        self.assertIsNone(depth(KJ, board=["Jc", "7s", "Tc", "2d"]))
        self.assertIsNone(depth(KJ, observed_at="later"))
        self.assertIsNone(depth(KJ, opponents=["TR", "BL"]))
        self.assertIsNone(depth(KJ, opponents=[]))


class TestCommittedRaiseAllin(unittest.TestCase):
    def test_real_spots_shove_the_proven_depth(self):
        for hand_id, (logged, upper) in SHOVES.items():
            with self.subTest(hand_id):
                _, decision, _, _ = context(hand_id)
                self.assertEqual(decision["action"], logged)
                action, why, target = decide(hand_id)
                self.assertEqual(action, "allin")
                self.assertIn(facing_bet.COMMITTED_RAISE_ALLIN, why)
                self.assertEqual(target, upper)

    def test_kj_against_the_station_names_its_spr(self):
        action, why, target = decide(KJ)
        self.assertEqual((action, target), ("allin", 33999))
        self.assertTrue(why.endswith(facing_bet.COMMITTED_RAISE_ALLIN + " spr0.62"))

    def test_deeper_spots_keep_their_answer(self):
        self.assertEqual(unchanged(self, KQ_DEEP)[0], "fold")
        self.assertEqual(unchanged(self, JJ_DEEP)[0], "call")

    def test_weak_kicker_keeps_its_fold(self):
        self.assertEqual(unchanged(self, AJ_WEAK)[0], "fold")

    def test_an_all_in_raise_is_left_to_the_26_11_rule(self):
        unchanged(self, KQ_ALLIN)

    def test_qq_whose_call_may_put_us_all_in_keeps_its_fold(self):
        proof = context(QQ)[3]["depth_upper"]
        self.assertGreater(proof["upper"] - proof["top_bet"][0], 500)
        self.assertLess(proof["lower"] - proof["top_bet"][1], 500)
        self.assertEqual(unchanged(self, QQ)[0], "fold")

    def test_a_failed_attempt_calls_instead_of_the_old_fold(self):
        self.assertEqual(decide(KJ, depth_upper=None)[0], "fold")
        action, why, amount = decide(KJ, allin_attempted_this_street=True)
        self.assertEqual((action, amount), ("call", 0))
        self.assertIn(facing_bet.COMMITTED_RAISE_CALL, why)
        self.assertNotIn(facing_bet.COMMITTED_RAISE_ALLIN, why)

    def test_inflated_pot_or_call_labels_do_not_make_a_deep_spot_shallow(self):
        events = rows(KJ)
        hand, _ = recorded(KJ, events)
        for event in events:
            if (
                event.get("type") == "snapshot"
                and event["seq"] < hand.previous["seq"]
                and event["seats"]["TR"].get("stack") == 33900
            ):
                event["seats"]["TR"]["stack"] = 60000
        _, decision, _, ctx = context(KJ, events)
        ctx = dict(ctx, bb=decision["bb"])
        self.assertEqual(ctx["depth_upper"]["upper"], 60099)
        board, call, pot = decision["board"], decision["call"], decision["pot"]
        for name, (label_call, label_pot) in (
            ("labels", (call, pot)),
            ("pot misread", (call, pot * 10)),
            ("call misread", (call * 10, pot)),
        ):
            with self.subTest(name):
                self.assertIsNone(
                    facing_bet.committed_raise_allin(
                        ["Ks", "Jh"],
                        board,
                        label_call,
                        label_pot,
                        "pair_top",
                        "station",
                        1,
                        ctx,
                    )
                )

    def test_a_call_that_leaves_less_than_a_big_blind_stays_a_call(self):
        proof = context(QQ_CALL_ALLIN)[3]["depth_upper"]
        self.assertIsNone(proof["villain_upper"])
        self.assertLess(proof["upper"] - proof["top_bet"][0], 500)
        self.assertEqual(unchanged(self, QQ_CALL_ALLIN)[0], "call")

    def test_careful_opponents_money_doubts_and_all_in_signs_stop_it(self):
        _, _, _, ctx = context(KJ)
        for name, change in (
            ("nit", {"villain": "nit"}),
            ("reg", {"villain": "reg"}),
            ("amount_conflict", {"amount_conflict": True}),
            ("hero_stack_conflict", {"hero_stack_conflict": True}),
            ("villain_allin", {"villain_allin": True}),
            ("all_in_signal", {"all_in_signal": True}),
            ("raise_allin_proof", {"raise_allin_proof": {"known": True}}),
            ("no delivered bet", {"bet_delivered_this_street": False}),
            ("unconfirmed raiser", {"raise_allin_kinds": {"TR": "unconfirmed"}}),
            ("raiser noted as reg", {"raise_allin_kinds": {"TR": "reg"}}),
            ("unknown seat kinds", {"raise_allin_kinds": None}),
            ("eff above the bound", {"eff": 40000}),
            ("eff_low above the bound", {"eff_low": 34100}),
            (
                "proof of other cards",
                {"depth_upper": dict(ctx["depth_upper"], hole=["Ks", "Jd"])},
            ),
            (
                "proof of another board",
                {"depth_upper": dict(ctx["depth_upper"], board=["Jc", "7s", "9c"])},
            ),
            (
                "raise not above our bet",
                {"depth_upper": dict(ctx["depth_upper"], top_bet=[5000, 5300])},
            ),
            (
                "less than a big blind behind",
                {"depth_upper": dict(ctx["depth_upper"], top_bet=[33600, 33999])},
            ),
        ):
            with self.subTest(name):
                unchanged(self, KJ, **change)

    def test_a_known_model_must_cover_the_shove_with_a_margin(self):
        def model(equity, street="flop"):
            return {
                "known": True,
                "hole": ["Ks", "Jh"],
                "board": ["Jc", "7s", "Tc"],
                "equity": equity,
                "stderr_equity": 0.005,
                "assumptions": {
                    "TR": {
                        "actions": [
                            {"street": "preflop", "action": "call"},
                            {"street": street, "action": "raise"},
                        ],
                        "skipped": [],
                    }
                },
            }

        need = (8011 + 20749) / (25450 + 8011 + 2 * 20749)
        self.assertAlmostEqual(need, 0.3837, places=4)
        self.assertEqual(decide(KJ, equity=model(0.60))[0], "allin")
        for name, equity in (("below need + 10", 0.48), ("far below", 0.30)):
            with self.subTest(name):
                unchanged(self, KJ, equity=model(equity))
        self.assertEqual(decide(KJ, equity=model(0.30, street="preflop"))[0], "allin")

    def test_the_logged_kj_model_saw_no_flop_raise_and_does_not_decide(self):
        logged = [e for e in rows(KJ) if e.get("type") == "equity_context"][-1]
        self.assertEqual(logged["equity"], 0.74560546875)
        self.assertEqual(decide(KJ, equity=logged)[0], "allin")

    def test_a_read_eff_inside_the_bound_keeps_the_shove(self):
        action, _, target = decide(KJ, eff=33500)
        self.assertEqual((action, target), ("allin", 33999))

    def test_multiway_is_unchanged(self):
        action = decide(KJ, opponents=2)
        self.assertNotIn(facing_bet.COMMITTED_RAISE_ALLIN, action[1])

    def test_only_heads_up_flop_top_pair_qualifies(self):
        _, decision, _, ctx = context(KJ)
        ctx = dict(ctx, bb=decision["bb"])
        args = (["Ks", "Jh"], decision["board"], decision["call"], decision["pot"])
        self.assertIsNotNone(
            facing_bet.committed_raise_allin(*args, "pair_top", "station", 1, ctx)
        )
        for kind in ("pair_scary", "pair_mid", "weak", "draw", "strong"):
            with self.subTest(kind):
                self.assertIsNone(
                    facing_bet.committed_raise_allin(*args, kind, "station", 1, ctx)
                )
        self.assertIsNone(
            facing_bet.committed_raise_allin(*args, "pair_top", "station", 2, ctx)
        )
        turn = decision["board"] + ["2d"]
        turn_ctx = dict(ctx, depth_upper=dict(ctx["depth_upper"], board=turn))
        self.assertIsNone(
            facing_bet.committed_raise_allin(
                ["Ks", "Jh"],
                turn,
                decision["call"],
                decision["pot"],
                "pair_top",
                "station",
                1,
                turn_ctx,
            )
        )

    def test_the_pot_after_our_call_bounds_what_may_be_left(self):
        _, decision, _, ctx = context(KJ)
        ctx = dict(ctx, bb=decision["bb"])
        args = (["Ks", "Jh"], decision["board"], decision["call"])
        self.assertIsNotNone(
            facing_bet.committed_raise_allin(*args, 25450, "pair_top", None, 1, ctx)
        )
        self.assertIsNone(
            facing_bet.committed_raise_allin(*args, 12000, "pair_top", None, 1, ctx)
        )


if __name__ == "__main__":
    unittest.main()
