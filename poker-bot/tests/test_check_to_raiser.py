"""After we called a preflop raise, a flop hit checks to the raiser acting after us (2026-11-17).

The user: when the bot entered by calling a raise and hit, it should not bet first but let the
raiser bet. 13 of 14 raisers 7-17 Nov bet the flop after our check; the usual answers follow (a
value raise with a strong hand, a call with a pair). Replay 13-17.11: 5 flop bets become checks."""

import unittest
from types import SimpleNamespace

from pokerbot.engine import turn_policies
from pokerbot.poker import session_report
from pokerbot.poker import strategy as st

BB = 500
ORDER = [
    "TL",
    "TR",
    "BR",
    "ME",
    "BL",
]  # clockwise; the dealer TR puts BR, then ME, first


def decide(hole, board, call, pot, opponents, **ctx):
    context = dict(eff=400000)  # deep: the SPR <= 1 All-in is tested separately
    context.update(ctx)
    return st.decide(hole, board, call, pot, BB, "BB", 5, False, opponents, context)


class TestStrategy(unittest.TestCase):
    def test_real_flop_hits_check_to_the_raiser(self):
        for hole, board, pot, opponents in (
            (["Kh", "Kc"], ["5h", "Tc", "Ts"], 81050, 3),  # 13.11 18:09, +127
            (["7s", "6s"], ["Kc", "7d", "7c"], 7500, 4),  # 13.11 16:00, +71
            (["9d", "8d"], ["4c", "8h", "2d"], 5250, 2),  # 15.11 23:00, +7.5
        ):
            with self.subTest(hole=hole):
                before = decide(hole, board, 0, pot, opponents)
                self.assertIn(before[0], ("raise", "allin"))
                action, why, size = decide(
                    hole, board, 0, pot, opponents, raiser_to_act=True
                )
                self.assertEqual((action, size), ("check", 0))
                self.assertIn("check to raiser", why)

    def test_the_raisers_bet_gets_the_usual_answers(self):
        # Trips raise for value, top pair calls.
        self.assertEqual(
            decide(["7s", "6s"], ["Kc", "7d", "7c"], 3000, 10500, 1)[0], "raise"
        )
        self.assertEqual(
            decide(["9d", "8d"], ["4c", "8h", "2d"], 2000, 7250, 1)[0], "call"
        )

    def test_spr_one_does_not_override_the_check_to_raiser_with_one_pair(self):
        # 17 Nov revision: a read 40000 into 81050 no longer forces the KK overpair in.
        hole, board = ["Kh", "Kc"], ["5h", "Tc", "Ts"]
        action, why, _ = decide(hole, board, 0, 81050, 1, eff=40000, raiser_to_act=True)
        self.assertEqual(action, "check")
        self.assertIn("check to raiser", why)
        # Multiway or against a regular varied_lines would not keep the shove: check instead
        # of a small donk bet.
        for opponents, villain in ((3, None), (1, "reg"), (1, "nit")):
            with self.subTest(opponents=opponents, villain=villain):
                action, why, _ = decide(
                    hole,
                    board,
                    0,
                    81050,
                    opponents,
                    eff=40000,
                    villain=villain,
                    raiser_to_act=True,
                )
                self.assertEqual(action, "check")
                self.assertIn("check to raiser", why)

    def test_review_a_capped_bet_at_low_spr_still_checks(self):
        # Review 2026-11-17: AdTs on Ah-9c-2d, pot 10000, eff 9000 against the raiser: the weak
        # kicker bets a third of the pot, not the shove, so the check to the raiser stays.
        action, why, _ = decide(
            ["Ad", "Ts"],
            ["Ah", "9c", "2d"],
            0,
            10000,
            1,
            eff=9000,
            villain_raised_preflop=True,
            raiser_to_act=True,
        )
        self.assertEqual(action, "check")
        self.assertIn("check to raiser", why)

    def test_a_usual_check_carries_no_label(self):
        # Live 2026-11-17: A7s on Kd-Tc-9s and KTo on 8s-2s-5h checked anyway; the label made
        # the audit count them as rule changes.
        for hole, board, pot in (
            (["Ad", "7d"], ["Kd", "Tc", "9s"], 5495),
            (["Kh", "Tc"], ["8s", "2s", "5h"], 4745),
        ):
            with self.subTest(hole=hole):
                action, why, _ = decide(hole, board, 0, pot, 2, raiser_to_act=True)
                self.assertEqual(action, "check")
                self.assertNotIn("check to raiser", why)

    def test_only_the_flop(self):
        action, why, _ = decide(
            ["Kh", "Kc"], ["5h", "Tc", "Ts", "2c"], 0, 81050, 1, raiser_to_act=True
        )
        self.assertNotEqual(action, "check")
        self.assertNotIn("check to raiser", why)

    def test_the_session_report_names_the_rule(self):
        event = dict(street="flop", why="strong flop dry vs4 check to raiser")
        self.assertEqual(
            session_report._decision_reason(event),
            "чек префлоп-рейзеру после нашего колла",
        )


def raise_by(seat, certainty="observed", to=1500):
    return dict(
        type="action",
        street="preflop",
        seat=seat,
        action="raise",
        certainty=certainty,
        to=to,
    )


class TestRaiserToAct(unittest.TestCase):
    def read(self, events, board=("Kc", "7d", "7c"), aggressor=False, **changes):
        args = dict(dealer="TR", in_hand=["BL", "BR"], order=ORDER)
        args.update(changes)
        session = SimpleNamespace(hand=SimpleNamespace(aggressor=aggressor))
        ledger = SimpleNamespace(all_in=set(args.get("all_in", ())))
        return turn_policies._raiser_to_act(
            session,
            SimpleNamespace(events=events, pot_ledger=ledger),
            list(board),
            args["order"],
            args["dealer"],
            args["in_hand"],
        )

    def test_the_raiser_after_us(self):
        self.assertTrue(self.read([raise_by("BL")]))

    def test_the_last_raiser_counts(self):
        # BR raised, BL re-raised and we called: BL is the raiser and acts after us.
        self.assertTrue(self.read([raise_by("BR"), raise_by("BL", to=4500)]))
        self.assertFalse(self.read([raise_by("BL"), raise_by("BR", to=4500)]))

    def test_no_check_when_unproven_or_not_ours_to_give(self):
        for events, changes in (
            ([raise_by("BR")], {}),  # the raiser acts before us
            ([raise_by("BL")], dict(aggressor=True)),  # we are the aggressor
            ([raise_by("BL")], dict(board=("Kc", "7d", "7c", "2s"))),  # turn
            ([raise_by("BL")], dict(in_hand=["BR"])),  # the raiser folded
            ([raise_by("BL")], dict(dealer=None)),  # unknown order
            ([raise_by("BL", "unknown")], {}),  # an unproven raise
            ([], {}),  # a limped pot
        ):
            with self.subTest(events=events, changes=changes):
                self.assertFalse(self.read(events, **changes))

    def test_review_unproven_last_raise(self):
        # Review 2026-11-17: an All-in raiser cannot bet, our own last raise is our line, and an
        # unclassified contribution or a raise-hiding gap after the raise may be a 3-bet.
        allin = dict(raise_by("BL"), allin=True)
        contribution = dict(
            type="action", street="preflop", seat="BR", action="contribution"
        )
        gap = dict(type="gap", street="preflop", reason="unknown_action")
        for events in (
            [allin],
            [raise_by("BL"), raise_by("ME", to=4500)],
            [raise_by("BL"), contribution],
            [raise_by("BL"), gap],
        ):
            with self.subTest(events=events):
                self.assertFalse(self.read(events))
        # A later proven raise is proven again; a call after it changes nothing.
        call = dict(type="action", street="preflop", seat="BR", action="call")
        self.assertTrue(self.read([raise_by("BR"), gap, raise_by("BL", to=4500), call]))

    def test_review_unobserved_preflop_end_and_later_all_in(self):
        # Review 2026-11-17: the unobserved end of preflop follows our last preflop action, and a
        # re-raise after it would have come back to us, so the raiser stays proven (otherwise
        # 1 of 55 replay hands would qualify). An All-in confirmed later by all_in_status does
        # leave the raiser unable to bet.
        end = dict(type="gap", street="flop", reason="street_end_unobserved")
        self.assertTrue(self.read([raise_by("BL"), end]))
        self.assertFalse(self.read([raise_by("BL")], all_in={"BL"}))
        self.assertTrue(self.read([raise_by("BL")], all_in={"BR"}))

    def test_review_an_unseen_reraise_shows_in_the_price(self):
        # Review 2026-11-17: BL opens to 3000, BR's 3-bet to 5000 is never recorded, we call.
        # Our call matched 5000, or a frame displays it: BL is no longer the proven raiser.
        opened = raise_by("BL", to=3000)
        shown = dict(
            type="snapshot",
            street="preflop",
            seats={"BL": dict(bet=3000), "BR": dict(bet=5000), "ME": dict(bet=500)},
        )
        self.assertFalse(self.read([opened, shown]))
        ours = dict(type="snapshot", street="preflop", seats={"ME": dict(bet=1000)})
        called = dict(type="decision", street="preflop", action="call", call=4000)
        self.assertFalse(self.read([opened, ours, called]))
        # Calling the open itself (1000 + 2000) keeps BL proven; K/M rounding is tolerated.
        fair = dict(called, call=2000)
        self.assertTrue(self.read([opened, ours, fair]))
        rounded = dict(shown, seats={"BL": dict(bet=3020)})
        self.assertTrue(self.read([opened, rounded]))

    def test_same_frame_raises_follow_the_proven_order(self):
        # After our action (actor ME) BL opens and BR 3-bets in one frame, but the journal lists
        # BR first: the proven order makes BR, who acts before us, the last raiser (review).
        snapshot = dict(
            type="snapshot", street="preflop", frame=7, seat_order=ORDER, actor="ME"
        )
        listed = [
            dict(raise_by(seat, to=to), frame=7, sequence=True)
            for seat, to in (("BR", 5000), ("BL", 3000))
        ]
        self.assertFalse(self.read([snapshot, *listed]))

    def snap(self, **bets):
        return dict(
            type="snapshot",
            street="preflop",
            seats={k: dict(bet=v) for k, v in bets.items()},
        )

    def contribution(self, seat, to, frame=None):
        event = dict(
            type="action", street="preflop", seat=seat, action="contribution", to=to
        )
        return event if frame is None else dict(event, frame=frame)

    def live_kts(self):
        # Live 2026-11-17 09:11, 500/1000: KcTc in the BB, BL opens to 3000, journaled only as
        # an unknown contribution, we call 2005 (09:01 KcQh had the same line).
        return [
            dict(type="hand_balance_start", street="preflop", bb=1000),
            self.contribution("ME", 1000),
            dict(type="gap", street="preflop", reason="unread_bet", seat="BL"),
            dict(
                type="gap",
                street="preflop",
                reason="unknown_action",
                seat="BL",
                to=3000,
            ),
            self.contribution("BL", 3000),
            dict(
                type="action",
                street="preflop",
                seat="BR",
                action="fold",
                certainty="observed",
            ),
            self.snap(BR=500, ME=1000, BL=3000),
            dict(type="decision", street="preflop", action="call", call=2005, bb=1000),
            dict(
                type="gap",
                street="preflop",
                reason="unknown_action",
                seat="ME",
                to=1750,
            ),
            self.contribution("ME", 1750),
        ]

    def test_live_contribution_open_is_the_raiser(self):
        self.assertTrue(self.read(self.live_kts(), in_hand=["BL"]))

    def test_contribution_raise_needs_proof(self):
        events = self.live_kts()
        # Our call matched less than the open, or no call was seen: unproven.
        short = [dict(e, call=1000) if e["type"] == "decision" else e for e in events]
        self.assertFalse(self.read(short, in_hand=["BL"]))
        no_call = [e for e in events if e["type"] != "decision"]
        self.assertFalse(self.read(no_call, in_hand=["BL"]))
        # Without the big blind a contribution is not known to raise.
        no_bb = [dict(e, bb=None) if "bb" in e else e for e in events]
        self.assertFalse(self.read(no_bb, in_hand=["BL"]))
        # A later contribution above it is a re-raise nobody proved.
        more = events + [self.contribution("BR", 9000)]
        self.assertFalse(self.read(more, in_hand=["BL"]))

    def test_two_seats_reaching_the_open_in_one_frame(self):
        events = [
            dict(type="hand_balance_start", street="preflop", bb=1000),
            self.contribution("BL", 3000, frame=4),
            self.contribution("TR", 3000, frame=4),
            self.snap(ME=1000, BL=3000, TR=3000),
            dict(type="decision", street="preflop", action="call", call=2000),
        ]
        self.assertFalse(self.read(events))

    def test_a_misread_raise_above_our_matched_call(self):
        # 14.11 13:48: TL raised to 2250, we called 1750 from the BB, then BL's call was read as a
        # raise to 159000 although the flop came. Our matched 2250 disproves it.
        events = [
            dict(
                type="action",
                street="preflop",
                seat="TL",
                action="raise",
                certainty="inferred",
                to=2250,
            ),
            self.snap(TL=2250, ME=500),
            dict(type="decision", street="preflop", action="call", call=1750),
            dict(
                type="action",
                street="preflop",
                seat="BL",
                action="raise",
                certainty="inferred",
                to=159000,
            ),
        ]
        self.assertFalse(self.read(events, in_hand=["BL", "TL"]))

    def test_without_history_nothing_is_proven(self):
        session = SimpleNamespace(hand=SimpleNamespace(aggressor=False))
        self.assertFalse(
            turn_policies._raiser_to_act(
                session, None, ["Kc", "7d", "7c"], ORDER, "TR", ["BL"]
            )
        )


if __name__ == "__main__":
    unittest.main()
