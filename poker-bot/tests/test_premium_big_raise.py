"""AK all-in over a big raise with chips behind, and AK against a regular's deep all-in (agreed 2026-12-22).

Seven times 13.11-22.12 AK called 15-40 BB with chips behind and folded after the flop: 0 won, -241 BB.
The pool folds to 1 of 77 clear re-raises above 15 BB, so the shove is for value only."""

import unittest

from pokerbot.poker import hand_story, preflop, rule_report
from pokerbot.poker import strategy as st

SHOVE = preflop.AK_SHOVE


def seat(stack, bet=0, cards=True, step=100, bet_step=1):
    return dict(stack=stack, bet=bet, cards=cards, stack_step=step, bet_step=bet_step)


def journal(seats, *later):
    """hand_start and the preflop snapshots of one hand."""
    events = [dict(type="hand_start", street="preflop", players=seats)]
    return events + [
        dict(type="snapshot", street="preflop", board=[], seats=frame)
        for frame in (seats, *later)
    ]


def station_hand():
    """d39a14450d2a:76, 29.11 02:42: BB 500, BR re-raised our 7 540 to 18 800 with 30 700 behind."""
    start = dict(BR=seat(49600), ME=seat(127000, step=1000), TL=seat(59800))
    opened = dict(start, BR=seat(48100, 1500), ME=seat(127000, 500, step=1000))
    raised = dict(
        BR=seat(30700, 18800, step=0),
        ME=seat(120000, 7540, step=1000),
        TL=seat(None, 500, cards=False, step=0),
    )
    ctx = dict(
        eff_low=48036,
        villain="station",
        villain_reason="classified",
        villain_allin=False,
        all_in_signal=False,
        hero_stack_low=119500,
        shown_call=18800,
        live_behind=0,
        history_events=journal(start, opened, raised),
    )
    return (["Ah", "Kd"], [], 11265, 27850, 500, "BB", 5, True, 1, ctx)


def limper_hand():
    """a06a96a7e253:157, 16.12 12:03: BB 1000, TL limp-raised our 8 730 to 29 200 with 111 000 behind."""
    start = dict(TL=seat(140000, step=1000), ME=seat(308000, step=1000))
    raised = dict(
        TL=seat(111000, 29200, step=0, bet_step=100),
        ME=seat(299000, 8730, step=1000, bet_step=10),
    )
    ctx = dict(
        eff_low=137592,
        villain="station",
        villain_reason="classified",
        villain_allin=False,
        all_in_signal=False,
        hero_stack_low=298500,
        shown_call=29200,
        live_behind=0,
        history_events=journal(start, raised),
    )
    return (["As", "Kh"], [], 20475, 40850, 1000, "BB", 5, True, 1, ctx)


def decide(hand, *, opponents=None, hole=None, call=None, pot=None, **changes):
    values = list(hand)
    values[0] = hole or values[0]
    values[2] = values[2] if call is None else call
    values[3] = values[3] if pot is None else pot
    values[8] = values[8] if opponents is None else opponents
    values[9] = dict(values[9], **changes)
    return st.decide(*values)


class TestAkShove(unittest.TestCase):
    def test_real_hands_go_all_in(self):
        for hand, depth in ((station_hand(), 48036), (limper_hand(), 137592)):
            with self.subTest(depth=depth):
                action, why, amount = decide(hand)
                self.assertEqual((action, amount), ("allin", depth))
                self.assertIn(SHOVE, why)

    def test_a_maniac_is_shoved_like_a_station(self):
        self.assertEqual(decide(station_hand(), villain="maniac")[0], "allin")

    def test_other_premium_hands_keep_their_line(self):
        for hole in (["Qh", "Qd"], ["Ah", "Qd"], ["Jh", "Jd"]):
            with self.subTest(hole=hole):
                self.assertNotIn(SHOVE, decide(station_hand(), hole=hole)[1])

    def test_an_unknown_player_is_shoved_only_up_to_100bb(self):
        unknown = dict(villain=None, villain_reason="unclassified_statistics")
        frames = station_hand()[9]["history_events"]
        limped = journal(frames[1]["seats"], frames[-1]["seats"])
        result = decide(station_hand(), history_events=limped, **unknown)
        self.assertEqual(result[0], "allin")
        self.assertEqual(decide(limper_hand(), **unknown)[0], "call")

    def test_an_unknown_players_four_bet_is_only_called(self):
        """The real d39a14450d2a:76 line: 1 500, our 7 540, 18 800; a station's is still shoved."""
        unknown = dict(villain=None, villain_reason="unclassified_statistics")
        self.assertEqual(decide(station_hand(), **unknown)[0], "call")
        frames = station_hand()[9]["history_events"]
        frames[2]["seats"]["BR"]["bet_step"] = 0
        result = decide(station_hand(), history_events=frames, **unknown)
        self.assertEqual(result[0], "call")
        self.assertEqual(decide(station_hand())[0], "allin")

    def test_a_nine_max_table_keeps_the_call(self):
        hand = list(station_hand())
        hand[6] = 9
        self.assertEqual(st.decide(*hand)[0], "call")

    def test_an_unidentified_player_is_not_an_unknown_player(self):
        for reason in (
            "ambiguous_opponent",
            "label_unread",
            "identity_unconfirmed",
            None,
        ):
            with self.subTest(reason=reason):
                result = decide(station_hand(), villain=None, villain_reason=reason)
                self.assertEqual(result[0], "call")

    def test_regular_and_nit_keep_the_call(self):
        for villain in ("reg", "nit"):
            with self.subTest(villain=villain):
                self.assertEqual(decide(station_hand(), villain=villain)[0], "call")

    def test_a_player_who_never_raises_is_only_called(self):
        for villain in ("station", None):
            with self.subTest(villain=villain):
                result = decide(
                    station_hand(),
                    villain=villain,
                    villain_reason="unclassified_statistics",
                    villain_passive_preflop=True,
                )
                self.assertEqual(result[0], "call")

    def test_money_doubts_keep_the_call(self):
        for name, changes in (
            ("already all-in", dict(villain_allin=True)),
            ("all-in signal", dict(all_in_signal=True)),
            ("unread depth", dict(eff_low=None)),
            ("stale frame", dict(four_bet_current=False)),
            ("pot conflict", dict(pots=dict(reasons=["pot_mismatch"]))),
            ("no journal", dict(history_events=())),
            ("depth below the raise", dict(eff_low=18000)),
        ):
            with self.subTest(name=name):
                self.assertEqual(decide(station_hand(), **changes)[0], "call")


class TestDepthCeiling(unittest.TestCase):
    def test_a_remembered_lower_bound_never_hides_a_deeper_stack(self):
        start = dict(BR=seat(90000), ME=seat(127000, step=1000))
        raised = dict(BR=seat(71000, 18800, step=0), ME=seat(120000, 7540, step=1000))
        result = decide(station_hand(), history_events=journal(start, raised))
        self.assertEqual(result[0], "call")

    def test_our_own_short_stack_bounds_the_depth(self):
        start = dict(BR=seat(190000), ME=seat(49000))
        raised = dict(BR=seat(171000, 18800, step=0), ME=seat(41400, 7540))
        result = decide(station_hand(), history_events=journal(start, raised))
        self.assertEqual(result[0], "allin")

    def test_an_opponent_never_read_exactly_keeps_the_call(self):
        start = dict(BR=seat(49600, step=0), ME=seat(127000, step=1000))
        result = decide(station_hand(), history_events=journal(start, start))
        self.assertEqual(result[0], "call")

    def test_a_low_misread_does_not_lower_the_ceiling(self):
        start = dict(BR=seat(90000), ME=seat(127000, step=1000))
        misread = dict(BR=seat(9000, 18800), ME=seat(120000, 7540, step=1000))
        result = decide(station_hand(), history_events=journal(start, misread))
        self.assertEqual(result[0], "call")


class TestMultiway(unittest.TestCase):
    def setUp(self):
        start = dict(
            TR=seat(48000), BR=seat(49600), BL=seat(45000), ME=seat(127000, step=1000)
        )
        raised = dict(
            TR=seat(28000, 20000, step=0),
            BR=seat(29600, 20000, step=0),
            BL=seat(45000, 0),
            ME=seat(127000, 0, step=1000),
        )
        self.changes = dict(
            opponents=3,
            call=20000,
            pot=40750,
            shown_call=20000,
            live_behind=1,
            history_events=journal(start, raised),
            preflop_kinds=dict(TR="station", BR="maniac", BL="station"),
        )

    def test_the_strictest_player_in_the_hand_sets_the_limit(self):
        deep = dict(self.changes, eff_low=60000)
        start = dict(
            TR=seat(68000), BR=seat(49600), BL=seat(45000), ME=seat(127000, step=1000)
        )
        raised = dict(
            TR=seat(48000, 20000, step=0),
            BR=seat(29600, 20000, step=0),
            BL=seat(45000, 0),
            ME=seat(127000, 0, step=1000),
        )
        deep["history_events"] = journal(start, raised)
        for kind, shallow_action, deep_action in (
            ("station", "allin", "allin"),
            (None, "allin", "call"),
            ("reg", "call", "call"),
            ("nit", "call", "call"),
            ("unconfirmed", "call", "call"),
        ):
            with self.subTest(kind=kind):
                kinds = dict(TR=kind, BR="station", BL="station")
                for changes, expected in (
                    (self.changes, shallow_action),
                    (deep, deep_action),
                ):
                    changes = dict(changes, preflop_kinds=kinds)
                    self.assertEqual(decide(station_hand(), **changes)[0], expected)

    def test_unread_kinds_keep_the_call(self):
        for kinds in (None, {}, dict(TR="station")):
            with self.subTest(kinds=kinds):
                changes = dict(self.changes, preflop_kinds=kinds)
                self.assertEqual(decide(station_hand(), **changes)[0], "call")

    def test_one_raise_and_a_caller_is_shoved(self):
        result = decide(station_hand(), single_raise=True, **self.changes)
        self.assertEqual(result[0], "allin")

    def test_two_raisers_keep_the_call(self):
        """4c1a4deef068:11, 22.11 12:00: TR made it 1 370, BR 18 500; also with TR already folded."""
        for cards in (True, False):
            with self.subTest(cards=cards):
                start = dict(TR=seat(66000), BR=seat(49000), ME=seat(112000, step=1000))
                raised = dict(
                    TR=seat(64900, 1370, cards=cards, bet_step=10),
                    BR=seat(30500, 18500, step=0, bet_step=100),
                    ME=seat(112000, step=1000),
                )
                result = decide(
                    station_hand(),
                    call=18500,
                    pot=21000,
                    shown_call=18500,
                    aggressor=False,
                    opponents=1 + cards,
                    history_events=journal(start, raised),
                )
                self.assertEqual(result[0], "call")

    def test_a_caller_of_our_raise_is_not_a_second_raiser(self):
        start = dict(TR=seat(48000), BR=seat(49600), ME=seat(127000, step=1000))
        raised = dict(
            TR=seat(40460, 7540, bet_step=10),
            BR=seat(30700, 18800, step=0, bet_step=100),
            ME=seat(120000, 7540, step=1000, bet_step=10),
        )
        result = decide(
            station_hand(),
            opponents=2,
            history_events=journal(start, raised),
            preflop_kinds=dict(TR="station", BR="station"),
        )
        self.assertEqual(result[0], "allin")

    def test_an_unread_bet_keeps_the_call(self):
        self.changes["history_events"][-1]["seats"]["BL"]["bet_step"] = 0
        result = decide(station_hand(), **self.changes)
        self.assertEqual(result[0], "call")

    def test_a_seat_missing_from_the_frame_keeps_the_call(self):
        self.changes["opponents"] = 4
        result = decide(station_hand(), single_raise=True, **self.changes)
        self.assertEqual(result[0], "call")


class TestRaiseSizeLimits(unittest.TestCase):
    def test_above_40bb_ak_only_calls(self):
        result = decide(station_hand(), call=21000, pot=40000, shown_call=28540)
        self.assertEqual(result[0], "call")


class TestDeepRegularAllin(unittest.TestCase):
    def play(self, hole, villain, call):
        ctx = dict(
            villain=villain, villain_allin=True, all_in_signal=True, shown_call=call
        )
        ctx.update(hero_covers=True, live_behind=0, eff_low=call)
        return st.decide(hole, [], call, call + 3000, 1000, "BTN", 5, False, 1, ctx)[0]

    def test_ak_folds_to_a_regular_or_nit_above_100bb(self):
        for villain in ("reg", "nit"):
            with self.subTest(villain=villain):
                self.assertEqual(self.play(["Ah", "Kd"], villain, 101000), "fold")
                self.assertEqual(self.play(["Ah", "Kd"], villain, 100000), "call")

    def test_the_engine_hides_a_regulars_badge_from_villain_allin(self):
        ctx = dict(villain="reg", villain_allin=False, all_in_signal=True, eff_low=1)
        result = preflop.preflop(["Ah", "Kd"], 101000, 1000, "BTN", 5, 104000, ctx)
        self.assertEqual(result[0], "fold")

    def test_others_and_bigger_pairs_still_call(self):
        for villain in ("station", "maniac", None):
            self.assertEqual(self.play(["Ah", "Kd"], villain, 101000), "call")
        for hole in (["Qh", "Qd"], ["Kh", "Kd"], ["Ah", "Ad"]):
            self.assertEqual(self.play(hole, "reg", 101000), "call")


class TestReports(unittest.TestCase):
    def test_the_rules_have_their_own_rows_and_words(self):
        markers = {row[2] for row in rule_report.RULES}
        self.assertIn(SHOVE, markers)
        self.assertIn(preflop.AK_REG_FOLD, markers)
        self.assertIn("AK", hand_story.reason("AKo BB" + SHOVE))


if __name__ == "__main__":
    unittest.main()
