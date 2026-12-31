"""A 4-bet over an unread, then folded 3-bet is not a cheap re-raise (agreed 2026-12-29, backlog 76).
The journal has no such hand: these spots are composed."""

import unittest

from pokerbot.poker import four_bet, preflop, strategy
from tests.test_cheap_reraise_behind_and_allin import action, frame, opened

BB = 1000
HERO = (3000, 77000, None)


def events(small_blind, folded_bet=None):
    """We open to 3 BB, the small blind's bet reads as `small_blind`, the big blind makes it 7 BB."""
    return [
        opened(3000),
        frame(SB=(500, 80000, None), BB=(1000, 79000, None), ME=HERO),
        action("ME", "raise", 3000),
        frame(SB=(small_blind, None, None), BB=(1000, 79000, None), ME=HERO),
        action("BB", "raise", 7000),
        action("SB", "fold", None),
        frame(SB=(folded_bet, None, "fold"), BB=(7000, 73000, None), ME=HERO),
    ]


def decide(hole, history, pot=15500, **changes):
    ctx = dict(
        villain=None,
        shown_call=7000,
        live_behind=0,
        hero_stack_low=77000,
        eff_low=73000,
        villain_allin=False,
        all_in_signal=False,
        raise_allin_kinds={"BB": None},
        history_events=history,
    )
    ctx.update(changes)
    return strategy.decide(
        hole.split(),
        [],
        4000,
        pot,
        BB,
        pos="BTN",
        size=5,
        aggressor=True,
        opponents=len(ctx["raise_allin_kinds"]),
        ctx=ctx,
    )


class TestHiddenThreeBet(unittest.TestCase):
    def test_a_possible_second_raiser_refuses_the_cheap_call(self):
        history = events(None)
        snapshots = [e for e in history if e["type"] == "snapshot"]
        self.assertTrue(four_bet.several_raisers(snapshots, BB))
        for hole in ("7s 7h", "9s 9h", "Ks Js", "As Jh"):
            with self.subTest(hole=hole):
                action_name, why, _ = decide(hole, history)
                self.assertEqual(action_name, "fold", why)

    def test_a_player_behind_does_not_reopen_the_call(self):
        action_name, why, _ = decide(
            "As Qh",
            events(None),
            pot=18000,
            live_behind=1,
            raise_allin_kinds={"BB": None, "CO": None},
        )
        self.assertEqual(action_name, "fold", why)

    def test_the_usual_rules_still_play_the_strong_hands(self):
        for hole, expected in (("Js Jh", "call"), ("Qs Qh", "raise")):
            with self.subTest(hole=hole):
                action_name, why, _ = decide(hole, events(None))
                self.assertEqual(action_name, expected, why)
                self.assertNotIn("unproven reraise", why)

    def test_a_read_small_blind_keeps_the_cheap_call(self):
        action_name, why, _ = decide("9s 9h", events(500, 500))
        self.assertEqual(action_name, "call", why)
        self.assertIn("cheap unproven reraise", why)

    def our_unread_bet(self, *, after_our_raise=True):
        """The button calls our 3 BB on a frame where our own bet is unread, then the BB makes it 7 BB."""
        unread = frame(
            BTN=(3000, 80000, None), BB=(1000, 79000, None), ME=(None, 77000, None)
        )
        first = frame(BTN=(0, 83000, None), BB=(1000, 79000, None), ME=(0, 80000, None))
        start = [first, opened(3000), action("ME", "raise", 3000)]
        start = start + [unread] if after_our_raise else [first, unread] + start[1:]
        return start + [
            action("BTN", "call", 3000),
            action("BB", "raise", 7000),
            frame(BTN=(3000, 80000, None), BB=(7000, 73000, None), ME=HERO),
        ]

    def test_our_unread_bet_does_not_make_the_caller_a_raiser(self):
        kinds = {"BB": None, "BTN": None}
        for hole in ("As Qh", "9s 9h"):
            with self.subTest(hole=hole):
                action_name, why, _ = decide(
                    hole, self.our_unread_bet(), pot=18000, raise_allin_kinds=kinds
                )
                self.assertEqual(action_name, "call", why)
                self.assertIn("cheap unproven reraise", why)

    def test_a_raise_seen_before_ours_still_counts(self):
        ctx = dict(
            shown_call=7000,
            live_behind=0,
            eff_low=73000,
            history_events=self.our_unread_bet(after_our_raise=False),
        )
        self.assertEqual(
            preflop._unproven_cheap_reraise(4000, 18000, BB, ctx, "AQo"),
            (None, "several_raisers"),
        )

    def test_the_refusing_gate_is_named(self):
        ctx = dict(
            shown_call=7000, live_behind=0, eff_low=73000, history_events=events(None)
        )
        self.assertEqual(
            preflop._unproven_cheap_reraise(4000, 15500, BB, ctx, "99"),
            (None, "several_raisers"),
        )


if __name__ == "__main__":
    unittest.main()
