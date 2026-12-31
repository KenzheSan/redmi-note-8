"""A second pair bets a calm flop as the preflop raiser (agreed 2026-12-30). Before it checked every
such flop into two opponents, and heads-up on two cards of a suit. HEADS_UP hands are from the journal."""

import unittest

from pokerbot.poker import facing_bet, hand_story, rule_report, strategy, value_fallback

HEADS_UP = (
    ("Ah Jd", "3c Jc Qs", "station"),
    ("Qs Qc", "3s 4s Kc", "station"),
    ("Qs Ts", "Ac Tc 8h", "station"),
    ("Th Td", "7s Ks 9h", None),
    ("Qs Qd", "9s Kh 8s", "maniac"),
)
MULTIWAY = (
    ("Js Th", "Td Kh 4s"),
    ("9d 8d", "Qs 8h 4d"),
    ("Qc Tc", "Ks Ts 2c"),
    ("Js Jc", "2d 4c Qh"),
)


def free(hole, board, kinds, pot=20000, aggressor=True, **changes):
    ctx = dict(
        bb=1000,
        eff=None,
        eff_low=100000,
        hero_stack_low=100000,
        villain=kinds[0] if len(kinds) == 1 else None,
        live_opponents=dict(zip(("BR", "BL", "TL"), kinds)),
    )
    ctx.update(changes)
    return strategy.postflop(
        hole.split(), board.split(), 0, pot, aggressor, len(kinds), ctx
    )


class TestSecondPairBet(unittest.TestCase):
    def assert_checks(self, *args, **changes):
        self.assertEqual(free(*args, **changes)[0], "check")

    def test_two_opponents_face_half_the_pot(self):
        for hole, board in MULTIWAY:
            for kinds in ((None, None), ("station", None), ("maniac", "station")):
                with self.subTest(hole=hole, board=board, kinds=kinds):
                    action, why, size = free(hole, board, kinds)
                    self.assertEqual((action, size), ("raise", 10000))
                    self.assertIn(strategy.SECOND_PAIR_BET, why)

    def test_one_opponent_faces_it_on_two_cards_of_a_suit(self):
        for hole, board, kind in HEADS_UP:
            with self.subTest(hole=hole, board=board):
                action, why, size = free(hole, board, (kind,))
                self.assertEqual((action, size), ("raise", 10000))
                self.assertIn(strategy.SECOND_PAIR_BET, why)

    def test_a_dry_flop_heads_up_keeps_its_third_of_the_pot(self):
        action, why, size = free("Ah 9h", "Kh 9s 3d", (None,))
        self.assertEqual((action, size), ("raise", 6666))
        self.assertNotIn(strategy.SECOND_PAIR_BET, why)

    def test_dangerous_flops_are_checked(self):
        for hole, board in (
            ("As Jc", "Qd Jd Tc"),
            ("Ad 9c", "Js 9s 8d"),
            ("Ad Js", "Qc Jc 2c"),
        ):
            for kinds in ((None,), (None, None)):
                with self.subTest(board=board, kinds=kinds):
                    self.assert_checks(hole, board, kinds)

    def test_refusals_keep_the_check(self):
        hole, board = MULTIWAY[0]
        for kind in ("reg", "nit", "unconfirmed"):
            with self.subTest(kind=kind):
                self.assert_checks(hole, board, (None, kind))
        self.assert_checks(hole, board, (None, None, None))
        self.assert_checks(hole, board, (None, None), aggressor=False)
        for changes in (
            dict(live_opponents=None),
            dict(live_opponents={"BR": None}),
            dict(pots={"all_in": ["BR"]}),
            dict(all_in_signal=True),
            dict(raised_this_street=True),
        ):
            with self.subTest(changes=changes):
                self.assert_checks(hole, board, (None, None), **changes)

    def test_a_third_pair_and_the_turn_are_not_bet(self):
        self.assert_checks("Ah 4c", "Kd Ts 4s", (None, None))
        self.assert_checks("Js Th", "Td Kh 4s 2c", (None, None))

    def test_the_size_fits_half_of_a_short_stack(self):
        action, _, size = free(*MULTIWAY[0], (None, None), eff=15000)
        self.assertEqual((action, size), ("raise", 7500))

    def raised(self, mark, call=12000, **changes):
        ctx = dict(
            bb=1000,
            eff_low=100000,
            hero_stack_low=90000,
            hero_bet_low=10000,
            shown_call=10000 + call,
            owed_low=call - 50,
            owed_high=call + 99,
            bettors=["BR"],
            bet_delivered_this_street=True,
            second_pair_bet=mark,
            live_opponents={"BR": None},
            raise_allin_kinds={"BR": None},
        )
        ctx.update(changes)
        hole, board = "Js Th".split(), "Td Kh 4s".split()
        return strategy.postflop(hole, board, call, 52000, True, 1, ctx)

    def test_a_raise_of_the_bet_is_folded(self):
        self.assertEqual(self.raised(False)[0], "call")
        self.assertEqual(self.raised(True)[0], "fold")

    def test_a_cheap_raise_of_the_bet_is_called(self):
        badge = dict(villain_allin=True, allin_badge_max=True, all_in_signal=True)
        for changes in ({}, badge):
            with self.subTest(changes=changes):
                action, why, _ = self.raised(True, 3000, **changes)
                self.assertEqual(action, "call")
                self.assertIn(facing_bet.CHEAP_RAISE_CALL, why)
                self.assertEqual(self.raised(True, 7000, **changes)[0], "fold")

    def test_a_cheap_raise_keeps_the_fold_without_a_proof(self):
        for changes in (
            dict(raise_allin_kinds={"BR": "nit"}),
            dict(raise_allin_kinds={"BR": "reg"}),
            dict(raise_allin_kinds={}),
            dict(owed_high=None),
            dict(hero_bet_low=None),
            dict(amount_conflict=True),
        ):
            with self.subTest(changes=changes):
                self.assertEqual(self.raised(True, 3000, **changes)[0], "fold")

    def test_the_refused_window_still_bets_a_second_pair(self):
        rule = free("Ah 9h", "Kh 9s 3d", (None,))
        options = dict(
            call=0,
            opponents=1,
            pot_low=20000,
            depths=(None, None),
            bb=1000,
            attempted=False,
            checked=False,
            all_in=False,
            second_pair=True,
        )
        result = value_fallback.evaluate(rule, board="Kh 9s 3d".split(), **options)
        self.assertEqual((result["action"], result["amount"]), ("raise", 6666))
        for changes in (dict(second_pair=False), dict(all_in=True), dict(checked=True)):
            with self.subTest(changes=changes):
                refused = value_fallback.evaluate(
                    rule, board="Kh 9s 3d".split(), **dict(options, **changes)
                )
                self.assertEqual(refused["action"], "check")
        turn = ("raise", "pair_mid turn dry vs1 delayed c-bet", 10000)
        board = "Kh 9s 3d 2c".split()
        self.assertEqual(
            value_fallback.evaluate(turn, board=board, **options)["action"], "check"
        )

    def test_the_bet_is_reported_in_russian(self):
        self.assertIn(strategy.SECOND_PAIR_BET, {r[2] for r in rule_report.RULES})
        why = free(*MULTIWAY[0], (None, None))[1]
        self.assertIn("ставка второй парой", hand_story.reason(why))


if __name__ == "__main__":
    unittest.main()
