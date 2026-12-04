"""A two-decimal Call label without K/M is a fractional chip amount when the pot proves it.

A♣9♣ 04.12 13:59 (history.jsonl, hand 0e73af0090c3:51, frames 24 and 25; screenshot
debug/135926-unsure.png): BR moved all-in for his last 52.9 chips on the river. The button read
'Call' / '52.90', amount_step gave the fraction step 0, the label became unknown and the bot folded
by UNSURE a hand that split the 62.1K pot with A♥Q♥ (both AA66 with the king). The pot proves the
label: 'Pot: 62.0K' with every bet at zero, then 'Pot: 62.1K', so this street's bets are under 251
chips and the label cannot be a 52.9K that lost its K; BR's chips read the same fraction.

9♥8♣ 23.11 12:44 (archive history 18-24.11, hand e6669b5f06f6:168, frames 10 and 11): TR shoved
his last chips on the flop, pot 800 then 802, and the bot folded by UNSURE. The label text of that
frame was not kept, so only its pot and chips are real: the tests stand in a two-decimal amount that
rounds to TR's bet of 2.

The review of 2026-12-04 (xhigh) found frames where the Pot label already counts a bet whose chips
are still in flight, every bet reading zero (2f9258a62523:68 03.12 19:38, pot 8 320 with TR's 822
unseen). The next review showed that the first frame of a street can be such a frame too, so the pot
before the bets is the last Pot read on the previous street: the turn's 'Pot: 62.0K' of 04.12 (frame
23) and the preflop's 800 of 23.11 (frame 9).
"""

import math
import os
import tempfile
import unittest
from copy import deepcopy
from types import SimpleNamespace
from unittest import mock

from pokerbot.adapters import android, journal
from pokerbot.adapters.vision import layout, table
from pokerbot.engine import observations
from pokerbot.engine.state import HandState, SessionState
from pokerbot.poker import call_bounds, history, strategy


def seat(stack, bet, step, cards=True, badge=None, stack_step=0, name=None):
    return {
        "stack": stack,
        "stack_step": stack_step,
        "stack_exact": stack_step == 1,
        "bet": bet,
        "bet_step": step,
        "bet_exact": step == 1,
        "bet_conflict": False,
        "cards": cards,
        "badge": badge,
        "name": name,
    }


RIVER = ["Kd", "Ad", "6h", "6s", "2d"]
TURN_0412 = {
    "time": "2026-12-04T13:59:24.322",
    "board": RIVER[:4],
    "pot": 62000,
    "pot_step": 100,
    "bb": 500,
    "dealer": "ME",
    "actor": None,
    "table_size": 5,
    "seats": {
        "TL": seat(None, 0, 1, cards=False, badge="fold", name="DEFL.."),
        "TR": seat(None, 0, 1, cards=False, badge="fold", name="ggwp"),
        "BR": seat(53, 0, 1, badge="check_call", name="banned"),
        "ME": seat(14200, 0, 1, stack_step=100),
        "BL": seat(None, 0, 1, name="Игорь"),
    },
}
UNBET_0412 = {
    "time": "2026-12-04T13:59:25.402",
    "board": RIVER,
    "pot": 62000,
    "pot_step": 100,
    "bb": 500,
    "dealer": "ME",
    "actor": "BR",
    "table_size": 5,
    "seats": {
        "TL": seat(None, 0, 1, cards=False, badge="fold", name="DEFL.."),
        "TR": seat(None, 0, 1, cards=False, badge="fold", name="ggwp"),
        "BR": seat(53, 0, 1, name="banned"),
        "ME": seat(14200, 0, 1, stack_step=100),
        "BL": seat(None, 0, 1, name="Игорь"),
    },
}
DECISION_0412 = dict(
    deepcopy(UNBET_0412),
    time="2026-12-04T13:59:26.542",
    pot=62100,
    actor="ME",
)
DECISION_0412["seats"]["BR"] = seat(50, 53, 0, badge="allin", name="banned")

FLOP = ["Kh", "Ah", "8h"]
UNBET_2311 = {
    "time": "2026-11-23T12:44:34.479",
    "board": FLOP,
    "pot": 800,
    "pot_step": 1,
    "bb": 200,
    "dealer": "TL",
    "actor": "TR",
    "table_size": 5,
    "seats": {
        "TL": seat(39200, 0, 1, stack_step=100, name="DSerega"),
        "TR": seat(2, 0, 1, name="Danyl."),
        "BR": seat(5460, 0, 1, cards=False, stack_step=10, name="дег В ..."),
        "ME": seat(74600, 0, 1, stack_step=100),
        "BL": seat(82900, 0, 1, stack_step=100, name="палаич"),
    },
}
PREFLOP_2311 = dict(
    deepcopy(UNBET_2311), time="2026-11-23T12:44:33.434", board=[], actor=None
)
PREFLOP_2311["seats"]["TL"]["badge"] = "check_call"
PREFLOP_2311["seats"]["TR"]["badge"] = "check_call"
PREFLOP_2311["seats"]["BL"]["badge"] = "check_call"
DECISION_2311 = dict(
    deepcopy(UNBET_2311), time="2026-11-23T12:44:36.656", pot=802, actor="ME"
)
DECISION_2311["seats"]["TR"] = seat(None, 2, 0, badge="allin", name="Danyl")


def river_frames(start, now, step, label_chips, first=None, later=None):
    """The 04.12 turn close at `start`, the first river frame at `first` (else `start`), an optional
    later all-zero river frame at `later` and the decision at `now`, BR's chips reading `label_chips`
    at step 0."""
    turn = dict(deepcopy(TURN_0412), pot=start, pot_step=step)
    unbet = dict(
        deepcopy(UNBET_0412), pot=start if first is None else first, pot_step=step
    )
    decision = dict(deepcopy(DECISION_0412), pot=now, pot_step=step)
    decision["seats"]["BR"].update(bet=label_chips)
    frames = [turn, unbet, decision]
    if later is not None:
        frames.insert(
            2,
            dict(
                deepcopy(UNBET_0412),
                time="2026-12-04T13:59:25.900",
                pot=later,
                pot_step=step,
            ),
        )
    return frames


def observed(*frames, hole=("Ac", "9c")):
    hand = history.HandHistory("s:51", list(hole))
    for frame in frames:
        hand.observe(deepcopy(frame))
    return hand


def proof(hand, label="52.90", pot=62100, pot_step=100):
    observed_at = hand.previous["time"] if hand.previous else None
    return call_bounds.fractional_call(hand, label, pot, pot_step, observed_at)


def button(*labels):
    items = [
        {"t": label, "x": 509, "y": 2132 + i * 27} for i, label in enumerate(labels)
    ]
    with mock.patch.object(android, "ocr", return_value=items):
        return table.read_table("unused")


class TestFractionalLabel(unittest.TestCase):
    def test_the_real_two_decimal_label_is_kept_as_a_fraction(self):
        info = button("Call", "52.90")
        self.assertFalse(info["call_known"])
        self.assertEqual(info.get("call_fraction"), "52.90")

    def test_the_merged_token_and_a_letter_zero_are_the_same_fraction(self):
        self.assertEqual(button("Call 52.90").get("call_fraction"), "52.90")
        self.assertEqual(button("Call", "52.9O").get("call_fraction"), "52.90")

    def test_k_like_or_whole_labels_are_no_fraction(self):
        for labels, call, step in (
            (("Call", "52.9"), 0, 0),
            (("Call", "5.29K"), 5290, 10),
            (("Call", "53.00"), 53, 1),
            (("Call", "52,90"), 0, 0),
        ):
            with self.subTest(labels=labels):
                info = button(*labels)
                self.assertIsNone(info.get("call_fraction"))
                self.assertEqual((info["call"], info["call_step"]), (call, step))

    def test_disagreeing_fractions_or_a_check_give_no_fraction(self):
        self.assertIsNone(button("Call", "52.90", "52.80").get("call_fraction"))
        self.assertIsNone(button("Check", "52.90").get("call_fraction"))

    def test_a_fraction_needs_the_call_caption_alone(self):
        for labels in (("52.90",), ("All-in", "52.90"), ("Call", "All-in", "52.90")):
            with self.subTest(labels=labels):
                info = button(*labels)
                self.assertFalse(info["call_known"])
                self.assertIsNone(info.get("call_fraction"))


class TestFractionalProof(unittest.TestCase):
    def test_the_real_river_all_in_proves_the_label(self):
        result = proof(observed(TURN_0412, UNBET_0412, DECISION_0412))
        self.assertEqual(result, {"call": 53, "bound": 251})

    def test_the_real_flop_frames_prove_an_assumed_label(self):
        hand = observed(PREFLOP_2311, UNBET_2311, DECISION_2311, hole=("9h", "8c"))
        self.assertEqual(proof(hand, "2.10", 802, 1), {"call": 3, "bound": 4})

    def test_a_pot_that_allows_a_lost_k_proves_nothing(self):
        for label, chips, start, now in (
            ("1.23", 1, 62000, 63100),
            ("5.29", 5, 62000, 67300),
        ):
            with self.subTest(label=label):
                hand = observed(*river_frames(start, now, 100, chips))
                self.assertIsNone(proof(hand, label, now, 100))

    def test_a_growth_inside_the_rounding_of_a_lost_k_proves_nothing(self):
        hand = observed(*river_frames(62000, 64095, 1, 2))
        self.assertIsNone(proof(hand, "2.10", 64095, 1))
        hand = observed(*river_frames(62000, 64092, 1, 2))
        self.assertEqual(proof(hand, "2.10", 64092, 1), {"call": 3, "bound": 2094})

    def test_a_large_pot_proves_a_label_its_growth_cannot_reach_in_thousands(self):
        for label, chips, start, now, step, bound in (
            ("52.90", 53, 512000, 512000, 1000, 1501),
            ("52.90", 53, 512000, 513000, 1000, 2501),
            ("5.29", 5, 512000, 512000, 1000, 1501),
            ("52.90", 53, 1510000, 1510000, 10000, 15001),
        ):
            with self.subTest(label=label, pot=now):
                hand = observed(*river_frames(start, now, step, chips))
                result = proof(hand, label, now, step)
                self.assertEqual(
                    result, {"call": math.ceil(float(label)), "bound": bound}
                )

    def test_a_large_pot_keeps_a_small_label_unknown(self):
        for label, chips, pot, step in (
            ("1.23", 1, 512000, 1000),
            ("5.29", 5, 1510000, 10000),
        ):
            with self.subTest(label=label, pot=pot):
                hand = observed(*river_frames(pot, pot, step, chips))
                self.assertIsNone(proof(hand, label, pot, step))

    def test_a_first_river_frame_that_already_counts_the_shove_is_no_reference(self):
        frames = river_frames(1800, 7090, 10, 5, first=7090)
        self.assertIsNone(proof(observed(*frames), "5.29", 7090, 10))

    def test_a_later_zero_frame_that_counts_flying_chips_is_no_reference(self):
        frames = river_frames(62000, 67300, 100, 5, later=67300)
        self.assertIsNone(proof(observed(*frames), "5.29", 67300, 100))

    def test_the_first_river_frame_is_not_needed(self):
        result = proof(observed(TURN_0412, DECISION_0412))
        self.assertEqual(result, {"call": 53, "bound": 251})

    def test_without_a_frame_of_the_previous_street_nothing_is_proven(self):
        self.assertIsNone(proof(observed(UNBET_0412, DECISION_0412)))
        self.assertIsNone(proof(observed(DECISION_0412)))

    def test_the_last_previous_street_pot_read_without_conflict_is_the_reference(self):
        early = dict(deepcopy(TURN_0412), time="2026-12-04T13:59:21.134", pot=61000)
        unread = dict(deepcopy(TURN_0412), pot=None, pot_step=0)
        hand = observed(early, unread, UNBET_0412, DECISION_0412)
        self.assertEqual(proof(hand), {"call": 53, "bound": 1251})
        hand = observed(early, TURN_0412, UNBET_0412, DECISION_0412)
        turn = [e for e in hand.events if e["type"] == "snapshot"][1]
        turn["pot_conflict"] = True
        self.assertEqual(proof(hand), {"call": 53, "bound": 1251})

    def test_a_money_conflict_on_the_decision_frame_proves_nothing(self):
        for name, change in (
            (
                "recovery",
                {
                    "amount_recovery": {
                        "recoveries": [],
                        "conflicts": ["BR:bet:stack_bet_total_mismatch"],
                    }
                },
            ),
            ("pot", {"pot_conflict": True}),
        ):
            with self.subTest(name):
                hand = observed(TURN_0412, UNBET_0412, DECISION_0412)
                latest = [e for e in hand.events if e["type"] == "snapshot"][-1]
                latest.update(change)
                self.assertIsNone(proof(hand))

    def test_only_the_snapshot_of_this_screen_proves(self):
        hand = observed(TURN_0412, UNBET_0412, DECISION_0412)
        self.assertIsNone(
            call_bounds.fractional_call(
                hand, "52.90", 62100, 100, "2026-12-04T13:59:27.300"
            )
        )

    def test_a_label_above_the_pot_growth_proves_nothing(self):
        hand = observed(PREFLOP_2311, UNBET_2311, DECISION_2311, hole=("9h", "8c"))
        self.assertIsNone(proof(hand, "5.10", 802, 1))

    def test_an_unread_or_disputed_pot_proves_nothing(self):
        hand = observed(TURN_0412, UNBET_0412, DECISION_0412)
        self.assertIsNone(proof(hand, pot=None, pot_step=0))
        self.assertIsNone(proof(hand, pot=62100, pot_step=0))

    def test_an_observation_break_ends_the_search(self):
        hand = observed(TURN_0412, UNBET_0412)
        hand.record("observation_restored", "2026-12-04T13:59:26.000")
        hand.observe(deepcopy(DECISION_0412))
        self.assertIsNone(proof(hand))

    def test_the_opponents_chips_must_read_the_same_fraction(self):
        for name, change in (
            ("exact", dict(bet=5290, bet_step=10, bet_exact=False)),
            ("unread", dict(bet=None, bet_step=0)),
            ("other", dict(bet=52, bet_step=0)),
            ("conflict", dict(bet_conflict=True)),
        ):
            with self.subTest(name):
                decision = deepcopy(DECISION_0412)
                decision["seats"]["BR"].update(change)
                self.assertIsNone(proof(observed(TURN_0412, UNBET_0412, decision)))

    def test_a_conflicting_bet_read_at_any_seat_proves_nothing(self):
        decision = deepcopy(DECISION_0412)
        decision["seats"]["BL"].update(
            bet=None, bet_step=0, bet_exact=False, bet_conflict=True
        )
        self.assertIsNone(proof(observed(TURN_0412, UNBET_0412, decision)))

    def test_our_own_chips_do_not_prove_the_label(self):
        decision = deepcopy(DECISION_0412)
        decision["seats"]["BR"].update(bet=0, bet_step=1, bet_exact=True)
        decision["seats"]["ME"].update(bet=53, bet_step=0, bet_exact=False)
        self.assertIsNone(proof(observed(TURN_0412, UNBET_0412, decision)))

    def test_a_read_bet_above_the_label_contradicts_it(self):
        decision = deepcopy(DECISION_0412)
        decision["seats"]["BL"].update(bet=200, bet_step=1, bet_exact=True)
        self.assertIsNone(proof(observed(TURN_0412, UNBET_0412, decision)))

    def test_a_malformed_label_proves_nothing(self):
        hand = observed(TURN_0412, UNBET_0412, DECISION_0412)
        for label in (None, "", "52.9", "52.9K", "abc", "0.00", "53.00", 52.9):
            with self.subTest(label=label):
                self.assertIsNone(proof(hand, label))

    def test_the_proven_price_calls_in_both_real_hands(self):
        ctx = dict(eff=None, eff_low=0, amount_conflict=False, equity={"known": False})
        river = strategy.decide(
            ["Ac", "9c"], RIVER, 53, 62050, 500, opponents=2, ctx=dict(ctx)
        )
        flop = strategy.decide(
            ["9h", "8c"], FLOP, 3, 802, 200, opponents=3, ctx=dict(ctx)
        )
        self.assertEqual((river[0], flop[0]), ("call", "call"))


class TestFractionalDecision(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.journal = journal.Journal(
            os.path.join(temporary.name, "history.jsonl"), session_id="s"
        )
        self.session = SessionState(
            hand=HandState(hole=("Ac", "9c"), history_id=1), history=self.journal
        )

    def observe(self, frame, **label):
        screen = SimpleNamespace(_history_time=frame["time"])
        info = dict(
            items=[],
            bb=frame["bb"],
            pot=frame["pot"],
            pot_step=frame["pot_step"],
            call=0,
            call_step=0,
            call_known=False,
            buttons=[],
            **label,
        )
        with (
            mock.patch.object(table, "table_layout", return_value=layout.SEATS_5),
            mock.patch.object(
                table, "read_history_seats", return_value=deepcopy(frame["seats"])
            ),
            mock.patch.object(table, "acting_seat", return_value=frame["actor"]),
            mock.patch.object(table, "dealer_seat", return_value=frame["dealer"]),
        ):
            observations.observe_history(
                self.session,
                screen,
                SimpleNamespace(bb=None),
                ["Ac", "9c"],
                frame["board"],
                info=info,
                force=True,
            )
        return screen, info

    def test_the_decision_frame_pays_the_proven_fraction(self):
        self.observe(TURN_0412)
        self.observe(UNBET_0412)
        screen, info = self.observe(DECISION_0412, call_fraction="52.90")
        view = observations.decision_table(self.session, screen, info)
        self.assertTrue(view["call_known"])
        self.assertEqual((view["call"], view["call_step"]), (53, 1))
        rows = journal.load(self.journal.path)
        report = next(e for e in rows if e["type"] == "amount_resolution")
        self.assertEqual(
            report["recoveries"],
            [
                {
                    "seat": None,
                    "field": "call",
                    "before": "52.90",
                    "value": 53,
                    "step": 0,
                    "reason": "fractional_call_pot_growth",
                    "bound": 251,
                }
            ],
        )

    def test_a_frame_the_journal_did_not_capture_stays_unknown(self):
        self.observe(TURN_0412)
        self.observe(UNBET_0412)
        _, info = self.observe(DECISION_0412, call_fraction="52.90")
        view = observations.decision_table(self.session, SimpleNamespace(), info)
        self.assertFalse(view["call_known"])

    def test_a_repeat_of_the_journaled_frame_does_not_prove_the_label(self):
        self.observe(TURN_0412)
        self.observe(UNBET_0412)
        self.observe(DECISION_0412)
        repeat = dict(DECISION_0412, time="2026-12-04T13:59:27.300")
        screen, info = self.observe(repeat, call_fraction="52.90")
        view = observations.decision_table(self.session, screen, info)
        self.assertFalse(view["call_known"])

    def test_without_a_fraction_the_label_stays_unknown(self):
        self.observe(TURN_0412)
        self.observe(UNBET_0412)
        screen, info = self.observe(DECISION_0412)
        self.assertFalse(
            observations.decision_table(self.session, screen, info)["call_known"]
        )


if __name__ == "__main__":
    unittest.main()
