"""AK all-in over a big raise with chips behind, and AK against a regular's deep all-in (agreed 2026-12-22).

Seven times 13.11-22.12 AK called 15-40 BB with chips behind and folded after the flop: 0 won, -241 BB.
The pool folds to 1 of 77 clear re-raises above 15 BB, so the shove is for value only."""

import copy
import unittest
from types import SimpleNamespace
from unittest import mock

from pokerbot.engine import decision_context, tracking
from pokerbot.engine.state import SessionState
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

    def test_an_unread_first_raise_still_makes_it_a_four_bet(self):
        """The journal writes an unread bet as None (539 of 542 unread bets)."""
        unknown = dict(villain=None, villain_reason="unclassified_statistics")
        frames = station_hand()[9]["history_events"]
        frames[2]["seats"]["BR"].update(bet=None, bet_step=0)
        result = decide(station_hand(), history_events=frames, **unknown)
        self.assertEqual(result[0], "call")
        result = decide(station_hand(), history_events=frames)
        self.assertEqual(result[0], "allin")

    def test_a_journal_that_starts_after_our_raise_keeps_the_call(self):
        """Restarted after our 3-bet: the first frame already shows 7 540 against 18 800."""
        unknown = dict(villain=None, villain_reason="unclassified_statistics")
        seats = copy.deepcopy(station_hand()[9]["history_events"][-1]["seats"])
        seats["BR"]["stack_step"] = 100
        for aggressor in (True, False):
            with self.subTest(aggressor=aggressor):
                hand = list(station_hand())
                hand[7] = aggressor
                result = decide(hand, history_events=journal(seats), **unknown)
                self.assertEqual(result[0], "call")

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
        self.changes.update(
            villain=None,
            villain_reason="ambiguous_opponent",
            matched_raiser=dict(kind="station", passive=False),
        )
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

    START = dict(ME=seat(95000, 1000), TL=seat(90000, 500), TR=seat(90000))

    def matched_reraise(self, *frames, call=27000, shown_call=30000):
        """The last frame shows TL and TR on one bet, or TR's re-raise; stations, 1 000 big blind."""
        return decide(
            limper_hand(),
            call=call,
            pot=63000,
            opponents=2,
            eff_low=90000,
            shown_call=shown_call,
            villain=None,
            villain_reason="ambiguous_opponent",
            matched_raiser=dict(kind="station", passive=False),
            preflop_kinds=dict(TL="station", TR="station"),
            history_events=journal(self.START, *frames),
        )[0]

    def reraised_and_called(self, first_raiser, first_bet=10000):
        """We open to 3 000, one player makes it 10 000, TL 30 000, and TR matches the 30 000."""
        opened = dict(self.START, ME=seat(93000, 3000))
        first = dict(opened, **{first_raiser: seat(80000, first_bet)})
        second = dict(first, TL=seat(60000, 30000))
        matched = dict(second, TR=seat(60000, 30000))
        return self.matched_reraise(opened, first, second, matched)

    def test_a_first_raiser_who_matched_the_reraise_is_a_second_raiser(self):
        self.assertEqual(self.reraised_and_called("TR"), "call")

    def test_an_unread_first_raise_is_a_possible_second_raiser(self):
        self.assertEqual(self.reraised_and_called("TR", None), "call")

    def test_one_player_raising_twice_is_a_single_raiser(self):
        for first_bet in (10000, None):
            with self.subTest(first_bet=first_bet):
                self.assertEqual(self.reraised_and_called("TL", first_bet), "allin")

    def test_an_unread_call_is_not_a_raise(self):
        opened = dict(self.START, ME=seat(93000, 3000))
        raised = dict(opened, TL=seat(60000, 30000))
        calling = dict(raised, TR=seat(60000, None))
        matched = dict(raised, TR=seat(60000, 30000))
        self.assertEqual(
            self.matched_reraise(opened, raised, calling, matched), "allin"
        )

    def test_an_opener_first_seen_with_his_caller_is_not_forgotten(self):
        opened = dict(self.START, TL=seat(87000, 3000), TR=seat(87000, 3000))
        squeezed = dict(opened, ME=seat(82000, 14000))
        called = dict(squeezed, TL=seat(76000, 14000))
        reraised = dict(called, TR=seat(55000, 35000))
        frames = (opened, squeezed, called, reraised)
        self.assertEqual(
            self.matched_reraise(*frames, call=21000, shown_call=35000), "call"
        )

    def test_an_unread_bet_keeps_the_call(self):
        self.changes["history_events"][-1]["seats"]["BL"]["bet_step"] = 0
        result = decide(station_hand(), **self.changes)
        self.assertEqual(result[0], "call")

    def test_a_seat_missing_from_the_frame_keeps_the_call(self):
        self.changes["opponents"] = 4
        result = decide(station_hand(), single_raise=True, **self.changes)
        self.assertEqual(result[0], "call")


class TestMatchedRaise(unittest.TestCase):
    """10aaded22ffd:36, 22.12 10:04: BL raised to 19 500, TR called; our cards are changed to AK."""

    STATION = dict(hands=100, vpip=80, vpip_hands=100, pfr=10, pfr_hands=100)
    UNKNOWN = dict(hands=5, vpip=2, vpip_hands=5, pfr=0, pfr_hands=5)
    REGULAR = dict(hands=200, vpip=50, vpip_hands=200, pfr=30, pfr_hands=200)
    PASSIVE = dict(hands=100, vpip=80, vpip_hands=100, pfr=1, pfr_hands=100)

    def play(self, raiser, caller, raise_certainty="inferred"):
        start = dict(
            TR=dict(seat(54800), label="dev497"),
            ME=seat(178000, 1000, step=1000, bet_step=10),
            BL=dict(seat(19500 + 30000), label="dev637"),
        )
        raised = dict(
            start, BL=dict(seat(None, 19500, step=0, bet_step=100), label="dev637")
        )
        called = dict(
            raised, TR=dict(seat(35300, 19500, step=0, bet_step=100), label="dev497")
        )
        frames = journal(start, raised, called)
        action = dict(type="action", street="preflop")
        events = [
            *frames[:2],
            dict(type="hand_balance_start", street="preflop", bb=1000),
            dict(
                action, seat="BL", action="raise", to=19500, certainty=raise_certainty
            ),
            frames[2],
            dict(action, seat="TR", action="call", to=19500, certainty="inferred"),
            frames[3],
        ]
        session = SessionState()
        session.players.update(
            {"label:dev637": dict(raiser), "label:dev497": dict(caller)}
        )
        ctx, _, call = decision_context.build(
            session,
            SimpleNamespace(),
            [],
            {"call": 18505, "pot": 40500, "bb": 1000},
            history_hand=SimpleNamespace(
                events=events,
                previous=frames[3],
                profile_ids={},
                pot_ledger=SimpleNamespace(all_in=set()),
            ),
            seat_info=called,
            in_hand=["TR", "BL"],
            eff=None,
            bb=1000,
        )
        self.assertEqual(ctx["villain_reason"], "ambiguous_opponent")
        ctx.update(eff_low=49000, four_bet_current=True)
        return st.decide(["Ah", "Kd"], [], call, 40500, 1000, "BB", 5, False, 2, ctx)[0]

    def test_the_raiser_is_taken_from_the_journal(self):
        self.assertEqual(self.play(self.STATION, self.STATION), "allin")
        self.assertEqual(self.play(self.UNKNOWN, self.STATION), "allin")

    def test_a_regular_or_a_passive_raiser_keeps_the_call(self):
        self.assertEqual(self.play(self.REGULAR, self.STATION), "call")
        self.assertEqual(self.play(self.STATION, self.REGULAR), "call")
        self.assertEqual(self.play(self.PASSIVE, self.STATION), "call")

    def test_a_passive_caller_is_not_the_raiser(self):
        self.assertEqual(self.play(self.STATION, self.PASSIVE), "allin")

    def test_an_unproven_raiser_keeps_the_call(self):
        self.assertEqual(self.play(self.STATION, self.STATION, "unknown"), "call")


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
        ctx["opponents"] = 1
        result = preflop.preflop(["Ah", "Kd"], 101000, 1000, "BTN", 5, 104000, ctx)
        self.assertEqual(result[0], "fold")

    def test_others_and_bigger_pairs_still_call(self):
        for villain in ("station", "maniac", None):
            self.assertEqual(self.play(["Ah", "Kd"], villain, 101000), "call")
        for hole in (["Qh", "Qd"], ["Kh", "Kd"], ["Ah", "Ad"]):
            self.assertEqual(self.play(hole, "reg", 101000), "call")


class TestTightAllinFromTheFrame(unittest.TestCase):
    """3b503ec0168f:35, 07.12 17:01: annia made it 240 000 at 1 000 with 36 400 behind; we had 168 500."""

    PROFILES = {
        "label:annia": dict(hands=266, vpip=50, vpip_hands=266, pfr=29),
        "label:annıa": dict(hands=310, vpip=46, vpip_hands=310, pfr=21),
        "label:bot1": dict(hands=100, vpip=70, vpip_hands=100, pfr=5),
        "label:gucci": dict(
            hands=85, vpip=10, vpip_hands=85, vpip_unknown=35, pfr=2, pfr_hands=78
        ),
    }

    def context(self, villains, *, hero=168500, call=168500, confirmed=True):
        info = dict(villains, ME=dict(seat(hero, step=1), label=None))
        session = SessionState()
        session.players.update(copy.deepcopy(self.PROFILES))
        identity = {n: "label:" + r["label"] for n, r in villains.items()}
        with mock.patch.object(
            tracking,
            "current_identity",
            side_effect=lambda _s, _i, n: identity.get(n) if confirmed else None,
        ):
            ctx, _, owed = decision_context.build(
                session,
                SimpleNamespace(),
                [],
                {"call": call, "pot": call + 3500, "bb": 1000},
                history_hand=None,
                seat_info=info,
                in_hand=list(villains),
                eff=None,
                bb=1000,
            )
        ctx.update(opponents=len(villains))
        return ctx, owed

    def play(self, villains, hole=("Ah", "Kd"), **changes):
        ctx, owed = self.context(villains, **changes)
        return preflop.preflop(list(hole), owed, 1000, "BB", 5, owed + 3500, ctx)[0]

    @staticmethod
    def rival(label, stack, bet, badge=None):
        return dict(seat(stack, bet, step=1), label=label, badge=badge)

    def test_a_deeper_regular_who_puts_us_all_in_is_folded(self):
        for label in ("annia", "annıa"):
            rivals = dict(TR=self.rival(label, 36400, 240000))
            with self.subTest(label=label):
                self.assertEqual(self.play(rivals), "fold")
                self.assertEqual(self.play(rivals, confirmed=False), "fold")
                self.assertEqual(self.play(rivals, ("Qh", "Qd")), "call")

    def test_an_unread_bet_leads_only_heads_up(self):
        rivals = dict(TR=self.rival("annia", 36400, None))
        self.assertEqual(self.play(rivals), "fold")
        rivals["BL"] = self.rival("bot1", 90000, 240000)
        self.assertEqual(self.play(rivals), "call")

    def test_a_matched_regular_all_in_is_folded(self):
        rivals = dict(
            TR=self.rival("annia", 0, 149000, "allin"),
            BL=self.rival("bot1", 90000, 149000),
        )
        self.assertEqual(self.play(rivals, hero=300000, call=149000), "fold")

    def test_another_players_all_in_is_not_the_regulars(self):
        rivals = dict(
            TR=self.rival("annia", 300000, 104000),
            BL=self.rival("bot1", 0, 20000, "allin"),
        )
        self.assertEqual(self.play(rivals, hero=400000, call=104000), "call")

    def test_a_station_and_a_price_up_to_100bb_are_called(self):
        station = dict(TR=self.rival("bot1", 36400, 240000))
        self.assertEqual(self.play(station), "call")
        regular = dict(TR=self.rival("annia", 36400, 240000))
        self.assertEqual(self.play(regular, hero=100000, call=100000), "call")

    def test_a_rarely_playing_raiser_is_not_shoved(self):
        ctx, _ = self.context(
            dict(TR=self.rival("gucci", 60000, 20000)), hero=90000, call=20000
        )
        self.assertIsNone(ctx["villain"])
        self.assertIsNone(preflop._ak_shove_limit(ctx, False))


class TestReports(unittest.TestCase):
    def test_the_rules_have_their_own_rows_and_words(self):
        markers = {row[2] for row in rule_report.RULES}
        self.assertIn(SHOVE, markers)
        self.assertIn(preflop.AK_REG_FOLD, markers)
        self.assertIn("AK", hand_story.reason("AKo BB" + SHOVE))


if __name__ == "__main__":
    unittest.main()
