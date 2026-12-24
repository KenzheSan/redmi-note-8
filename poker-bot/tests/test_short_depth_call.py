"""A short stack must not make a top pair or a draw fold a cheap call (agreed 2026-12-24).

With eff unread the one-pair cap was a third of eff_low even when the chips left were below the pot:
our own 9 BB (9d8d 23.12) or the rest of a third player next to a badge All-in (AsKc 24.12)."""

import unittest

from pokerbot.poker import facing_bet, hand_story, strategy

OWN, ALLIN = facing_bet.SHORT_DEPTH_OWN, facing_bet.SHORT_DEPTH_ALLIN


def spot(hole, board, call, pot, bb, opponents, shown=None, prev="check", **ctx):
    ctx = dict(
        dict(
            eff=None,
            owed_high=call + 99,
            shown_call=shown or call,
            hero_covers=True,
            amount_conflict=False,
            hero_stack_conflict=False,
            villain_allin=False,
            all_in_signal=False,
            allin_badge_max=False,
            prev_street_action=prev,
        ),
        **ctx,
    )
    return dict(
        hole=hole.split(),
        board=board.split(),
        call=call,
        pot=pot,
        bb=bb,
        opponents=opponents,
        ctx=ctx,
    )


BADGE = dict(villain_allin=True, all_in_signal=True, allin_badge_max=True)
D98 = spot(
    "9d 8d",
    "7d 5d 4s Th",
    11400,
    60850,
    2000,
    2,
    eff_low=18450,
    hero_stack_low=18450,
)
KQ = spot(
    "Ks Qs",
    "Js 2h Kd Jc",
    21450,
    141500,
    500,
    2,
    shown=40800,
    eff_low=100100,
    hero_stack_low=80750,
    bet_delivered_this_street=True,
    villain_allin=True,
    all_in_signal=True,
)
AK = spot(
    "As Kc",
    "Ad Jc 7d 5h",
    9650,
    30550,
    500,
    2,
    prev="call",
    eff_low=4835,
    hero_stack_low=107500,
    **BADGE,
)
A2 = spot(
    "Ac 2c",
    "Ah 4d Kd",
    13895,
    35550,
    500,
    2,
    shown=18500,
    eff_low=2665,
    hero_stack_low=119500,
    bet_delivered_this_street=True,
    **BADGE,
)
AT = spot(
    "Ad Td",
    "8d Ac Ks",
    10800,
    21150,
    500,
    2,
    eff_low=18350,
    hero_stack_low=191550,
    **BADGE,
)
Q5 = spot(
    "Qc 5d",
    "Qs 9d 9c 2h",
    6430,
    26850,
    500,
    2,
    prev="call",
    eff_low=3746,
    hero_stack_low=142500,
    **BADGE,
)
JT = spot(
    "Jh Td",
    "Kd 7d 9c 6s",
    16800,
    105500,
    1000,
    3,
    prev="call",
    eff_low=40350,
    hero_stack_low=126500,
    villain="station",
    **BADGE,
)

NO_BET = dict(bet_delivered_this_street=False)


def decide(case, ctx=None, **changes):
    case = dict(case, **changes)
    return strategy.decide(
        case["hole"],
        case["board"],
        case["call"],
        case["pot"],
        case["bb"],
        "BB",
        5,
        True,
        case["opponents"],
        dict(case["ctx"], **(ctx or {})),
    )


class ShortDepthCallTest(unittest.TestCase):
    def assert_folds(self, case, ctx=None, **changes):
        action, why, _ = decide(case, ctx, **changes)
        self.assertEqual(action, "fold", why)
        self.assertNotIn("short depth", why)

    def test_own_stack_below_the_pot_calls(self):
        for case in (D98, dict(KQ, ctx=dict(KQ["ctx"], **NO_BET))):
            action, why, _ = decide(case)
            self.assertEqual(action, "call", why)
            self.assertIn(OWN, why)

    def test_a_raise_of_our_bet_keeps_the_cap_for_a_top_pair(self):
        for case in (KQ, A2):
            self.assert_folds(case)

    def test_a_raise_after_our_call_keeps_the_cap_for_a_top_pair(self):
        """As9c on AdJc7d5h: we had paid 3000 on the turn, then an All-in to 12650."""
        paid = dict(shown_call=12650, hero_bet_low=3000, called_this_street=True)
        self.assert_folds(AK, paid, hole=["As", "9c"])
        action, why, _ = decide(D98, dict(called_this_street=True))
        self.assertEqual(action, "call", why)

    def test_chips_in_front_keep_the_cap_without_the_session_flags(self):
        """AsKc on AdJc7d5h, 3000 in front, All-in to 12650: a restart or a raise that became a Call
        leaves both flags empty."""
        front = dict(shown_call=12650, hero_bet_low=3000)
        self.assert_folds(AK, front)
        self.assertEqual(decide(AK, dict(front, hero_bet_low=0))[0], "call")
        action, why, _ = decide(D98, dict(hero_bet_low=3000))
        self.assertEqual(action, "call", why)

    def test_a_raise_of_our_bet_lifts_the_cap_for_a_draw(self):
        action, why, _ = decide(D98, dict(bet_delivered_this_street=True))
        self.assertEqual(action, "call", why)
        self.assertIn(OWN, why)

    def test_a_badge_all_in_ignores_the_third_players_rest(self):
        for case in (AK, AT, Q5, JT):
            action, why, _ = decide(case)
            self.assertEqual(action, "call", why)
            self.assertIn(ALLIN, why)

    def test_river_keeps_the_old_cap(self):
        self.assert_folds(AK, board="Ad Jc 7d 5h 2s".split())
        self.assert_folds(D98, board="7d 5d 4s Th Ks".split())

    def test_a_label_below_the_proven_debt_folds(self):
        for case in (D98, AK):
            low = case["call"] + 1
            self.assert_folds(case, dict(owed_low=low))
            self.assertEqual(decide(case, dict(owed_low=low - 1))[0], "call")

    def test_a_deeper_own_stack_keeps_the_cap(self):
        deep = dict(eff_low=30000, hero_stack_low=30000)
        self.assert_folds(D98, deep, pot=40000)
        self.assertEqual(decide(D98, deep, pot=42000)[0], "call")

    def test_a_debt_above_our_stack_or_the_40_bb_cap_folds(self):
        self.assert_folds(D98, dict(owed_high=18451))
        self.assert_folds(AK, dict(owed_high=20001))

    def test_doubtful_money_folds(self):
        for case in (D98, AK):
            for ctx in (
                dict(amount_conflict=True),
                dict(hero_stack_conflict=True),
                dict(pot_conflict=True),
                dict(hero_stack_low=None),
                dict(owed_high=None),
                dict(owed_high=case["call"] - 1),
            ):
                self.assert_folds(case, ctx)

    def test_all_in_needs_the_badge_on_the_top_bet_and_our_cover(self):
        for ctx in (
            dict(allin_badge_max=False),
            dict(villain_allin=False),
            dict(hero_covers=False),
        ):
            self.assert_folds(AK, ctx)

    def test_price_limits_still_hold(self):
        self.assert_folds(D98, board="7d 5c 4s Kh".split())
        self.assert_folds(AK, dict(villain="nit"))
        self.assert_folds(AK, pot=18000)

    def test_middle_pair_is_not_covered(self):
        self.assert_folds(AK, hole=["Js", "Tc"], ctx=dict(prev_street_action="check"))

    def test_a_call_that_already_fitted_keeps_its_reason(self):
        action, why, _ = decide(AK, dict(eff_low=60000))
        self.assertEqual(action, "call", why)
        self.assertNotIn("short depth", why)

    def test_russian_reason(self):
        for case, text in ((D98, "наш стек меньше банка"), (AK, "колл олл-ина")):
            self.assertIn(text, hand_story.reason(decide(case)[1]))


if __name__ == "__main__":
    unittest.main()
