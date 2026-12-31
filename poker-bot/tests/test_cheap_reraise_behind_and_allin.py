"""A strong hand we opened calls a cheap re-raise with a player still behind, or a lone opponent's
all-in whose bet is unread (agreed 2026-12-29, backlog 85). The real spots come from the journal."""

import unittest

from pokerbot.poker import hand_story, preflop, rule_report


def action(seat, name, to):
    return dict(type="action", street="preflop", seat=seat, action=name, to=to)


def opened(to):
    return dict(type="input_sent", street="preflop", action="raise", requested_to=to)


def frame(**seats):
    records = {
        seat: dict(bet=bet, stack=stack, badge=badge, cards=True)
        for seat, (bet, stack, badge) in seats.items()
    }
    return dict(type="snapshot", street="preflop", seats=records)


def spot(hole, call, pot, bb, shown, kinds, events, **ctx):
    base = dict(
        aggressor=True,
        villain=None,
        opponents=len(kinds),
        shown_call=shown,
        live_behind=1,
        hero_stack_low=100 * bb,
        villain_allin=False,
        all_in_signal=False,
        raise_allin_kinds=kinds,
        history_events=events,
    )
    return hole.split(), call, pot, bb, dict(base, **ctx)


AQ = spot(
    "Ah Qc",
    2005,
    11950,
    1000,
    5000,
    {"TR": None, "BL": None},
    [
        opened(3000),
        action("ME", "raise", 3000),
        action("BL", "call", 3000),
        action("TL", "fold", None),
        action("TR", "raise", 5000),
        frame(TR=(5000, 33600, None), BL=(3000, 39600, None), ME=(3000, 116000, None)),
    ],
)
JJ = spot(
    "Jh Jc",
    8850,
    41250,
    2000,
    19600,
    {"TR": "station", "BR": "station"},
    [
        opened(10800),
        action("TR", "contribution", 1000),
        action("BR", "contribution", 2000),
        action("ME", "contribution", 10800),
        action("TR", "call", 10800),
        action("BR", "raise", 19600),
        frame(
            TR=(10800, 94200, None),
            BR=(19600, 388000, None),
            ME=(10800, 148000, None),
        ),
    ],
    villain="station",
)
AJ = spot(
    "Ad Jd",
    2005,
    15950,
    1000,
    5000,
    {"TL": None, "TR": None, "BR": None},
    [
        opened(3000),
        action("ME", "raise", 3000),
        action("TL", "call", 3000),
        action("TR", "raise", 5000),
        action("BR", "call", 5000),
        frame(
            TL=(3000, 72900, None),
            TR=(5000, 3250, None),
            BR=(5000, 95500, "check_call"),
            ME=(3000, 194000, None),
        ),
    ],
    live_behind=3,
)
ALLIN = spot(
    "Jd Jc",
    3365,
    13850,
    1000,
    8390,
    {"BR": "station"},
    [
        opened(5000),
        action("ME", "raise", 5030),
        frame(BR=(None, None, "allin"), ME=(5030, 101000, None)),
    ],
    villain="station",
    live_behind=0,
    all_in_signal=True,
)


def decide(hand, hole=None, call=None, pot=None, bb=None, **changes):
    cards, owed, money, blind, ctx = hand
    return preflop.preflop(
        hole.split() if hole else cards,
        call or owed,
        bb or blind,
        "MP",
        5,
        pot or money,
        dict(ctx, **changes),
    )


class TestCheapReraise(unittest.TestCase):
    def assert_folds(self, hand, **changes):
        self.assertEqual(decide(hand, **changes)[0], "fold")

    def test_real_hands_call_with_a_player_behind(self):
        for hand in (AQ, JJ, AJ):
            with self.subTest(hole=hand[0]):
                name, why, _ = decide(hand)
                self.assertEqual(name, "call")
                self.assertIn(preflop.RERAISE_BEHIND_CALL, why)

    def test_the_real_unread_all_in_is_called(self):
        name, why, _ = decide(ALLIN)
        self.assertEqual(name, "call")
        self.assertIn(preflop.UNREAD_ALLIN_CALL, why)

    def test_price_limits(self):
        self.assert_folds(AQ, pot=7900)
        self.assertEqual(decide(AQ, pot=8100)[0], "call")
        self.assertEqual(decide(ALLIN, pot=7900)[0], "call")
        self.assert_folds(ALLIN, pot=7800)

    def test_size_limit(self):
        for hand in (AQ, ALLIN):
            with self.subTest(hole=hand[0]):
                self.assertIsNone(self.reason(hand, bb=hand[1] / 10.1))

    def reason(self, hand, bb=None, **changes):
        cards, call, pot, blind, ctx = hand
        code = preflop.hand_codes.hand_code(*cards)
        return preflop.unproven_cheap_reraise_call(
            call, pot, bb or blind, dict(ctx, **changes), code
        )

    def test_a_weaker_hand_still_folds(self):
        for hand in (AQ, ALLIN):
            for hole in ("Kd Jc", "Ad 9d", "Jd Td"):
                with self.subTest(hole=hole, spot=hand[0]):
                    self.assert_folds(hand, hole=hole)

    def test_refusals_keep_the_fold(self):
        cases = {
            "nit": dict(villain="nit"),
            "regular": dict(villain="reg"),
            "kinds unread": dict(raise_allin_kinds=None),
            "a seat without a kind": dict(raise_allin_kinds={}),
            "our stack unread": dict(hero_stack_low=None),
            "our stack caps the call": dict(hero_stack_low=2000),
            "players behind unread": dict(live_behind=None),
            "a stale frame": dict(four_bet_current=False),
            "a money conflict": dict(pots={"reasons": ["pot_mismatch"]}),
        }
        for hand in (AQ, ALLIN):
            for kind in ("nit", "reg", "unconfirmed"):
                kinds = dict(hand[4]["raise_allin_kinds"])
                kinds[next(iter(kinds))] = kind
                with self.subTest(kind=kind, spot=hand[0]):
                    self.assert_folds(hand, raise_allin_kinds=kinds)
            for name, changes in cases.items():
                with self.subTest(case=name, spot=hand[0]):
                    self.assert_folds(hand, **changes)

    def test_an_all_in_with_other_players_still_folds(self):
        self.assert_folds(AQ, all_in_signal=True)
        self.assert_folds(ALLIN, live_behind=1)

    def test_a_second_raise_is_still_a_four_bet(self):
        events = AQ[4]["history_events"]
        for name in ("raise", "contribution"):
            with self.subTest(action=name):
                extra = events[:-1] + [action("BL", name, 5200), events[-1]]
                self.assert_folds(AQ, history_events=extra)

    def test_the_story_is_in_russian(self):
        for hand in (AQ, ALLIN):
            story = hand_story.reason(decide(hand)[1])
            self.assertNotRegex(story, r"cheap|reraise|behind|unread|allin")

    def test_both_calls_are_reported(self):
        markers = {row[2] for row in rule_report.RULES}
        self.assertLessEqual(
            {preflop.RERAISE_BEHIND_CALL, preflop.UNREAD_ALLIN_CALL}, markers
        )


if __name__ == "__main__":
    unittest.main()
