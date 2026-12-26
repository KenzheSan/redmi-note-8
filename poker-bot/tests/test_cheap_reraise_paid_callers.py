"""2026-12-26: 77-99 belong to the strong part of the cheap re-raise calls, and opponents who
already paid the re-raise are not players behind us (tracking `closing_raiser`)."""

import unittest
from types import SimpleNamespace

from pokerbot.engine import tracking
from pokerbot.engine.state import SessionState
from pokerbot.poker import hand_codes, preflop, ranges
from tests.test_preflop_5max import history

NINES_BB = 2000
NINES_CALL = 17750
NINES_POT = 70050
EIGHTS_BB = 1000
EIGHTS_CALL = 7310
EIGHTS_POT = 56650


def seat(bet, step=100, cards=True, badge=None, stack=60000, stack_step=100):
    return dict(
        bet=bet,
        bet_step=step,
        cards=cards,
        badge=badge,
        stack=stack,
        stack_step=stack_step,
    )


def nines_frame():
    """22.12 16:13: 9x9x on the BTN, SB re-raised to 29.2K and BB called it."""
    return {
        "TL": seat(0, 1, cards=False, stack=40000),
        "TR": seat(0, 1, cards=False, stack=69700),
        "BR": seat(29200, badge="check_call", stack=60800),
        "ME": seat(11500, stack=398000, stack_step=1000),
        "BL": seat(29200, stack=57100),
    }


def eights_frame():
    """18.12 12:18: 8x8x on the SB, MP re-raised to 15.7K, CO and BTN called, BB folded."""
    return {
        "TL": seat(15700, badge="check_call", stack=58800),
        "TR": seat(15700, badge="check_call", stack=6500),
        "BR": seat(1000, 10, cards=False, badge="fold", stack=5710),
        "ME": seat(8390, 10, stack=251000, stack_step=1000),
        "BL": seat(15700, stack=15600),
    }


def action(name, move, to):
    return dict(type="action", street="preflop", seat=name, action=move, to=to)


def gap(reason, name=None):
    return dict(type="gap", street="preflop", reason=reason, seat=name)


def journal(frame, *events):
    return [*events, dict(type="snapshot", street="preflop", seats=frame)]


def nines_events(frame):
    return journal(
        frame,
        gap("ambiguous_actions"),
        action("BR", "contribution", 2000),
        action("BL", "contribution", 1000),
        dict(type="input_sent", street="preflop", action="open_raise_panel"),
        dict(type="input_sent", street="preflop", action="raise", actual_to=11600),
        action("ME", "raise", 11500),
        action("BL", "raise", 29200),
        gap("bet_decreased", "BR"),
        gap("unknown_action", "BR"),
        action("BR", "contribution", 29200),
    )


def eights_events(frame):
    return journal(
        frame,
        gap("ambiguous_actions"),
        action("TL", "contribution", 1000),
        action("TR", "contribution", 1000),
        action("ME", "contribution", 500),
        action("BL", "contribution", 1000),
        gap("unknown_action", "BR"),
        action("BR", "contribution", 1000),
        dict(type="input_sent", street="preflop", action="open_raise_panel"),
        dict(type="input_sent", street="preflop", action="raise", actual_to=8400),
        action("ME", "raise", 8390),
        action("BL", "raise", 15700),
        action("TL", "call", 15700),
        action("TR", "call", 15700),
        action("BR", "fold", 1000),
    )


def context(frame, events, call, bb, **changes):
    values = tracking.allin_call_values(frame, call, bb, preflop=True)
    base = dict(
        aggressor=True,
        villain=None,
        villain_reason="ambiguous_opponent",
        eff=None,
        eff_low=80000,
        opponents=2,
        shown_call=call + frame["ME"]["bet"],
        history_events=events,
    )
    return {**values, **base, **changes}


def decide_nines(hole=("9s", "9c"), frame=None, call=NINES_CALL, **changes):
    frame = nines_frame() if frame is None else frame
    ctx = context(frame, nines_events(frame), call, NINES_BB, **changes)
    return preflop.preflop(list(hole), call, NINES_BB, "BTN", 5, NINES_POT, ctx)


def closed(frame, call=NINES_CALL, bb=NINES_BB):
    values = tracking.allin_call_values(frame, call, bb, preflop=True)
    return values["closing_raiser"] is not None


class PairRangeTest(unittest.TestCase):
    def test_sevens_to_nines_are_strong_against_a_cheap_reraise(self):
        self.assertLessEqual({"77", "88", "99"}, ranges.VS_CHEAP_RERAISE_STRONG)

    def test_a_reversed_pair_range_is_an_error(self):
        with self.assertRaises(ValueError):
            hand_codes.expand("77-99")
        self.assertEqual(hand_codes.expand("99-77"), {"77", "88", "99"})
        self.assertEqual(hand_codes.expand("88-88"), {"88"})

    def test_sevens_call_the_proven_reraise_of_24_december(self):
        ctx = dict(
            aggressor=True,
            eff=None,
            eff_low=1794,
            live_behind=0,
            opponents=1,
            shown_call=836,
            history_events=history(
                "MP", [("ME", 350), ("TL", 836)], stacks={"TL": 1160}
            ),
        )
        move, why, _ = preflop.preflop(["7s", "7c"], 486, 100, "MP", 5, 1325, ctx)
        self.assertEqual(move, "call", why)
        self.assertIn("vs cheap reraise price27%", why)
        weak = preflop.preflop(["Kc", "Jd"], 486, 100, "MP", 5, 1325, ctx)
        self.assertEqual(weak[0], "fold")


class PaidCallersTest(unittest.TestCase):
    def test_nines_close_the_action_and_call(self):
        move, why, _ = decide_nines()
        self.assertEqual(move, "call", why)
        self.assertIn("cheap unproven reraise price20%", why)

    def test_eights_close_the_action_against_three_payers(self):
        frame = eights_frame()
        ctx = context(frame, eights_events(frame), EIGHTS_CALL, EIGHTS_BB)
        move, why, _ = preflop.preflop(
            ["8s", "8c"], EIGHTS_CALL, EIGHTS_BB, "SB", 5, EIGHTS_POT, ctx
        )
        self.assertEqual(move, "call", why)
        self.assertIn("price11%", why)

    def test_a_weak_hand_still_folds_multiway(self):
        self.assertEqual(decide_nines(("Kc", "Jd"))[0], "fold")

    def test_the_other_refusals_stay(self):
        for change in (
            dict(all_in_signal=True),
            dict(four_bet_current=False),
            dict(pots=dict(reasons=["bet_conflict"])),
            dict(villain="nit"),
        ):
            with self.subTest(change=change):
                if "pots" in change:
                    reason = next(iter(preflop.four_bet.PREFLOP_CONFLICTS))
                    change = dict(pots=dict(reasons=[reason]))
                self.assertEqual(decide_nines(**change)[0], "fold")

    def test_a_nit_who_reraised_and_was_called_still_folds(self):
        """villain is None on equal bets, so the raiser's kind comes from his seat on the frame."""
        self.assertIsNone(
            tracking.villain_seat([], nines_frame(), ["BL", "BR"]),
        )
        self.assertEqual(
            decide_nines(preflop_kinds={"BL": "nit", "BR": None})[0], "fold"
        )
        for kinds in ({"BL": "station", "BR": "nit"}, {"BL": None}, {}, None):
            with self.subTest(kinds=kinds):
                self.assertEqual(decide_nines(preflop_kinds=kinds)[0], "call")

    def test_a_proven_reraise_by_a_called_nit_folds_too(self):
        ctx = dict(
            aggressor=True,
            eff_low=20000,
            live_behind=0,
            opponents=2,
            villain_reason="ambiguous_opponent",
            shown_call=500,
            history_events=history("MP", [("ME", 300), ("BL", 500)]),
            closing_raiser="BL",
        )
        call = preflop.preflop(["9s", "9c"], 200, 100, "MP", 5, 1700, ctx)
        self.assertEqual(call[0], "call", call[1])
        ctx["preflop_kinds"] = {"BL": "nit"}
        fold = preflop.preflop(["9s", "9c"], 200, 100, "MP", 5, 1700, ctx)
        self.assertEqual(fold[0], "fold", fold[1])

    def test_a_called_nit_is_not_paid_by_the_wider_three_bet_calls(self):
        ctx = dict(
            aggressor=True,
            eff_low=20000,
            live_behind=0,
            opponents=2,
            villain_reason="ambiguous_opponent",
            shown_call=900,
            closing_raiser="BL",
        )
        for hole in (("Js", "Jc"), ("Ts", "Tc"), ("As", "Qs")):
            with self.subTest(hole=hole):
                args = (list(hole), 600, 100, "BTN", 5, 2250)
                self.assertEqual(preflop.preflop(*args, ctx)[0], "call")
                nit = dict(ctx, preflop_kinds={"BL": "nit", "BR": None})
                move, why, _ = preflop.preflop(*args, nit)
                self.assertEqual(move, "fold", why)
                self.assertIn("vs nit", why)

    def test_a_raiser_seen_alone_on_top_keeps_the_villain_rules(self):
        """Heads-up a rarely playing raiser is no nit; a nit who only called the open raised nothing."""
        ctx = dict(aggressor=True, eff_low=80000, live_behind=0, shown_call=9000)
        rare = dict(
            opponents=1,
            closing_raiser="BL",
            villain_reason="unclassified_statistics",
            preflop_kinds={"BL": "nit"},
        )
        unread = dict(
            opponents=2,
            villain_reason="label_unread",
            preflop_kinds={"BL": "nit", "BR": None},
        )
        for name, change in (("rare", rare), ("unread label", unread)):
            with self.subTest(name=name):
                result = preflop.preflop(
                    ["Js", "Jc"], 6000, 1000, "BTN", 5, 14000, dict(ctx, **change)
                )
                self.assertEqual(result[0], "call", result[1])

    def test_a_nit_is_known_from_the_journal_or_feared_without_a_raiser(self):
        ctx = dict(
            aggressor=True,
            eff_low=20000,
            live_behind=0,
            opponents=2,
            villain_reason="ambiguous_opponent",
            shown_call=500,
            history_events=history("MP", [("ME", 300), ("BL", 500)]),
            closing_raiser=None,
        )
        args = (["9s", "9c"], 200, 100, "MP", 5, 1700)
        folds = (
            dict(matched_raiser=dict(kind="nit", passive=False)),
            dict(preflop_kinds={"BL": None, "BR": "nit"}),
        )
        calls = (
            dict(),
            dict(preflop_kinds={"BL": None, "BR": "station"}),
            dict(
                matched_raiser=dict(kind="station", passive=False),
                preflop_kinds={"BL": "station", "BR": "nit"},
            ),
            dict(
                villain="station",
                villain_reason="classified",
                preflop_kinds={"BL": "station", "BR": "nit"},
            ),
            dict(
                villain_reason="too_few_known_hands",
                preflop_kinds={"BL": None, "BR": "nit"},
            ),
        )
        for expected, changes in (("fold", folds), ("call", calls)):
            for change in changes:
                with self.subTest(expected=expected, change=change):
                    result = preflop.preflop(*args, dict(ctx, **change))
                    self.assertEqual(result[0], expected, result[1])

    def test_a_possible_four_bet_is_not_a_closed_reraise(self):
        """BR's 3-bet was unread; BL 4-bet and BR matched him: two raisers, not a caller."""
        frame = nines_frame()
        opened = dict(
            frame,
            BR=seat(2000, 10, stack=88100),
            BL=seat(1000, 10, stack=85400),
        )
        raised = dict(opened, BL=seat(29200, stack=57100))
        unread = seat(None, 0, stack=70000)
        hidden = dict(opened, BR=unread)

        def decide(*frames):
            shots = [
                dict(type="snapshot", street="preflop", seats=seats) for seats in frames
            ]
            events = shots + nines_events(frame)
            return decide_nines(history_events=events)

        self.assertEqual(decide(opened, raised)[0], "call")
        self.assertEqual(decide(opened, hidden, raised)[0], "call")
        four_bet = dict(raised, BR=unread)
        self.assertEqual(decide(opened, hidden, four_bet)[0], "fold")

    def test_a_raiser_without_proven_chips_behind_may_be_all_in(self):
        frame = nines_frame()
        before = dict(
            type="snapshot",
            street="preflop",
            seats=dict(frame, BL=seat(1000, 10, stack=28200)),
        )
        deep = dict(
            before, seats=dict(frame, BL=seat(1000, 10, stack=85400, stack_step=100))
        )
        unread = dict(frame, BL=seat(29200, stack=None, stack_step=0))
        broke = dict(frame, BL=seat(29200, stack=0, stack_step=1))
        for name, seats, earlier, expected in (
            ("whole stack", unread, before, "fold"),
            ("never read", unread, None, "fold"),
            ("zero", broke, deep, "fold"),
            ("chips behind", unread, deep, "call"),
        ):
            with self.subTest(name=name):
                events = ([earlier] if earlier else []) + nines_events(seats)
                result = decide_nines(frame=seats, history_events=events)
                self.assertEqual(result[0], expected, result[1])

    def test_live_behind_keeps_its_count_for_the_other_rules(self):
        values = tracking.allin_call_values(
            nines_frame(), NINES_CALL, NINES_BB, preflop=True
        )
        self.assertEqual(values["live_behind"], 2)

    def test_action_is_closed_only_when_every_live_seat_paid(self):
        self.assertIs(closed(nines_frame()), True)
        self.assertIs(closed(eights_frame(), EIGHTS_CALL, EIGHTS_BB), True)
        doubts = dict(
            owes=dict(TL=seat(11500, badge="check_call")),
            waits=dict(TL=seat(0, 1)),
            unread_bet=dict(TL=seat(None, 0, badge="check_call")),
            unread_cards=dict(TL=seat(0, 1, cards=None)),
            unread_seat=dict(
                TL=seat(None, 0, cards=None), BL=seat(29200, badge="check_call")
            ),
            no_badge=dict(BR=seat(29200)),
            other_label=dict(BR=seat(29100, badge="check_call")),
            other_step=dict(BR=seat(29200, 1, badge="check_call")),
            conflict=dict(BR=dict(seat(29200, badge="check_call"), bet_conflict=True)),
            all_in=dict(BL=seat(29200, badge="allin", stack=0)),
            only_callers=dict(BL=seat(29200, badge="check_call")),
        )
        for name, change in doubts.items():
            with self.subTest(name=name):
                self.assertIs(closed(dict(nines_frame(), **change)), False)

    def test_a_call_capped_by_our_stack_is_not_closed(self):
        self.assertIs(closed(nines_frame(), call=9000), False)

    def test_only_preflop_and_never_with_a_bet_conflict(self):
        self.assertIsNone(
            tracking.allin_call_values(nines_frame(), NINES_CALL, NINES_BB)[
                "closing_raiser"
            ]
        )
        frame = SimpleNamespace(
            _bot_call_seats=nines_frame(), _bot_call_conflicts=["BR:bet"]
        )
        ctx = tracking.allin_call_context(
            SessionState(), frame, NINES_CALL, NINES_BB, preflop=True
        )
        self.assertIsNone(ctx["closing_raiser"])


if __name__ == "__main__":
    unittest.main()
