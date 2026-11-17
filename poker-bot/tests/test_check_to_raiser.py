"""After we called a preflop raise, a flop hit checks to the raiser acting after us (2026-11-17).

The user: when the bot entered by calling a raise and hit, it should not bet first but let the
raiser bet. 13 of 14 raisers 7-17 Nov bet the flop after our check; the usual answers follow (a
value raise with a strong hand, a call with a pair). Replay 13-17.11: 5 flop bets become checks."""

import unittest
from types import SimpleNamespace

from pokerbot.engine import loop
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

    def test_spr_one_keeps_the_agreed_all_in(self):
        # Review 2026-11-17: KK 13.11 18:09 with a read 40000 into the 81050 pot shoves.
        action, why, _ = decide(
            ["Kh", "Kc"], ["5h", "Tc", "Ts"], 0, 81050, 3, eff=40000, raiser_to_act=True
        )
        self.assertEqual(action, "allin")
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


def raise_by(seat, certainty="observed"):
    return dict(
        type="action",
        street="preflop",
        seat=seat,
        action="raise",
        certainty=certainty,
    )


class TestRaiserToAct(unittest.TestCase):
    def read(self, events, board=("Kc", "7d", "7c"), aggressor=False, **changes):
        args = dict(dealer="TR", in_hand=["BL", "BR"], order=ORDER)
        args.update(changes)
        session = SimpleNamespace(hand=SimpleNamespace(aggressor=aggressor))
        return loop._raiser_to_act(
            session,
            SimpleNamespace(events=events),
            list(board),
            args["order"],
            args["dealer"],
            args["in_hand"],
        )

    def test_the_raiser_after_us(self):
        self.assertTrue(self.read([raise_by("BL")]))

    def test_the_last_raiser_counts(self):
        # BR raised, BL re-raised and we called: BL is the raiser and acts after us.
        self.assertTrue(self.read([raise_by("BR"), raise_by("BL")]))
        self.assertFalse(self.read([raise_by("BL"), raise_by("BR")]))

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
            [raise_by("BL"), raise_by("ME")],
            [raise_by("BL"), contribution],
            [raise_by("BL"), gap],
        ):
            with self.subTest(events=events):
                self.assertFalse(self.read(events))
        # A later proven raise is proven again; a call after it changes nothing.
        call = dict(type="action", street="preflop", seat="BR", action="call")
        self.assertTrue(self.read([raise_by("BR"), gap, raise_by("BL"), call]))

    def test_same_frame_raises_follow_the_proven_order(self):
        # After our action (actor ME) BL opens and BR 3-bets in one frame, but the journal lists
        # BR first: the proven order makes BR, who acts before us, the last raiser (review).
        snapshot = dict(
            type="snapshot", street="preflop", frame=7, seat_order=ORDER, actor="ME"
        )
        listed = [dict(raise_by(seat), frame=7, sequence=True) for seat in ("BR", "BL")]
        self.assertFalse(self.read([snapshot, *listed]))

    def test_without_history_nothing_is_proven(self):
        session = SimpleNamespace(hand=SimpleNamespace(aggressor=False))
        self.assertFalse(
            loop._raiser_to_act(session, None, ["Kc", "7d", "7c"], ORDER, "TR", ["BL"])
        )


if __name__ == "__main__":
    unittest.main()
