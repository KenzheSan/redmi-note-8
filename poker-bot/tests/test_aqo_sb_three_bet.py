"""AQo in the small blind 3-bets a late open or isolation; nits and regulars' preflop all-ins are
folded by price (agreed with the user 29.11).

Backlog item 12. Since 18.11 the bot folded AQo in the SB to opens up to ~5 BB (only AQs 3-bets an
unknown raiser). Regulars and solver guides play the SB 3-bet-or-fold and 3-bet AQo for value
against a CO/BTN open, sized up out of position; against a wide isolation over limpers the same
3-bet adds one raise per limper (squeeze sizing). Journal 18-29.11: two CO opens (27.11 16:38;
28.11 00:06 four-handed, the empty seat sits out, so the first opener is the CO) and three BTN
isolations over limpers (25.11 09:21, 27.11 19:34 and 22:35) were folded; an open with a caller
(28.11 22:25) keeps the fold. Answers after our
3-bet do not change (a 4-bet folds, a loose all-in is called by the 14.11 price chart), except
that a nit's or a regular's preflop all-in no longer gets the price call (the user's choice;
none in the journal yet - regulars come only from the user's notes). Real hands from history.jsonl."""

import gzip
import json
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from pokerbot.engine import decision_context, tracking
from pokerbot.engine.state import SessionState
from pokerbot.poker import strategy

with gzip.open(
    Path(__file__).parent / "fixtures" / "aqo-sb-openers-20261125.json.gz", "rt"
) as source:
    HANDS = json.load(source)["hands"]

BB = 500


def decide(hole, call, pot, **ctx):
    # The frame shows our SB and one raise; bets_at_blind counts the BB and every limp, the
    # journal maps us to the SB, every bet is read and the Call label fits the debt.
    top = call + BB // 2
    base = dict(
        aggressor=False,
        eff=None,
        villain=None,
        single_raise=True,
        bets_above_blind=1,
        bets_below_blind=0,
        journal_position="SB",
        top_bet_high=top,
        owed_low=call,
        owed_high=call,
        hero_stack_low=200 * BB,
    )
    base.update(ctx)
    return strategy.preflop(hole, call, BB, "SB", 5, pot, base)


# hole, call, pot, ctx, 3-bet size.
NOW_THREE_BET = {
    # 27.11 16:38 CO opens to 1500, everybody else folded: 4 x 1500.
    "CO open 27.11": (
        ["As", "Qd"],
        1250,
        2245,
        dict(opener_position="CO", bets_at_blind=1, eff_low=47950),
        6000,
    ),
    # 28.11 00:06 four-handed, TL opens first to 1750 (analysis._positions: CO): 4 x 1750.
    "CO open four-handed 28.11": (
        ["Ad", "Qc"],
        1500,
        2495,
        dict(opener_position="CO", bets_at_blind=1, eff_low=63001),
        7000,
    ),
    # 27.11 19:34 two limps, BTN isolates to 2750: 6 x 2750.
    "BTN iso 2 limpers 27.11 19:34": (
        ["As", "Qc"],
        2500,
        4495,
        dict(opener_position="BTN", bets_at_blind=3, eff_low=36850),
        16500,
    ),
    # 27.11 22:35 two limps, BTN isolates to 2050: 6 x 2050.
    "BTN iso 2 limpers 27.11 22:35": (
        ["As", "Qd"],
        1800,
        3795,
        dict(opener_position="BTN", bets_at_blind=3, eff_low=57101),
        12300,
    ),
}


class TestAqoSmallBlindThreeBet(unittest.TestCase):
    def test_real_folds_now_three_bet(self):
        for name, (hole, call, pot, ctx, size) in NOW_THREE_BET.items():
            with self.subTest(name):
                action, why, amount = decide(hole, call, pot, **ctx)
                self.assertEqual((action, amount), ("raise", size), why)

    def test_these_keep_the_fold(self):
        hole, call, pot, ctx, _ = NOW_THREE_BET["CO open 27.11"]
        cases = {
            "MP open": (["Ad", "Qc"], 1500, 2495, dict(ctx, opener_position="MP")),
            # 28.11 22:25 CO opens to 1750 and BTN calls: two bets at the raise level.
            "open and a caller 28.11": (
                ["Ah", "Qd"],
                1500,
                4245,
                dict(ctx, opener_position="CO", bets_above_blind=2),
            ),
            # Review 2026-11-29: a caller whose sum looks like whole-blind limps (BB 100: CO 300,
            # BTN calls 300, BB 100 sums to 400) is still a second bet at the raise level.
            "caller summing to limps": (
                hole,
                call,
                pot,
                dict(ctx, bets_above_blind=2, bets_at_blind=1),
            ),
            "a bet between the blinds": (
                hole,
                call,
                pot,
                dict(ctx, bets_below_blind=1),
            ),
            "opener unproven": (hole, call, pot, dict(ctx, opener_position=None)),
            "two raise levels": (hole, call, pot, dict(ctx, single_raise=False)),
            "bets unread": (hole, call, pot, dict(ctx, bets_at_blind=None)),
            # Above 6 BB the open is a big raise, as before; the frame's top bet decides.
            "open to 7 BB": (hole, 3250, 4000, dict(ctx, top_bet_high=3500)),
            "label above the debt": (hole, call, pot, dict(ctx, owed_high=call - 100)),
            "label below the debt": (hole, call, pot, dict(ctx, owed_low=call + 100)),
            "journal maps us elsewhere": (
                hole,
                call,
                pot,
                dict(ctx, journal_position="BB"),
            ),
            "nit": (hole, call, pot, dict(ctx, villain="nit")),
            # 25.11 09:21 BTN isolates TL's limp to 2250 with 2020 behind, eff unread, bound
            # 10650: 4 x 2250 + one raise is 11250, above half the bound - the old fold, not a
            # new all-in path (review 2026-11-29).
            "25.11 iso above half the bound": (
                ["As", "Qh"],
                2000,
                3495,
                dict(ctx, opener_position="BTN", bets_at_blind=2, eff_low=10650),
            ),
            # A read eff of 20 BB: 4 x 6 BB does not fit half of it (review 2026-11-29).
            "read eff 20 BB": (
                hole,
                2750,
                3750,
                dict(ctx, eff=10000, top_bet_high=3000),
            ),
            "no known depth": (hole, call, pot, dict(ctx, eff_low=None)),
            "our stack short": (hole, call, pot, dict(ctx, hero_stack_low=10000)),
        }
        for name, (h, c, p, x) in cases.items():
            with self.subTest(name):
                action, why, _ = decide(h, c, p, **x)
                self.assertEqual(action, "fold", why)

    def test_a_regular_late_open_is_three_bet_too(self):
        hole, call, pot, ctx, size = NOW_THREE_BET["CO open 27.11"]
        action, why, amount = decide(hole, call, pot, **dict(ctx, villain="reg"))
        self.assertEqual((action, amount), ("raise", size), why)

    def test_big_blind_of_1000_reads_as_k(self):
        # Review 2026-11-29: at BB 1000 the bets read "1K"/"3K" with a 10 step; counting bets by
        # interval keeps the rule working there.
        action, why, amount = strategy.preflop(
            ["As", "Qd"],
            2500,
            1000,
            "SB",
            5,
            4500,
            dict(
                aggressor=False,
                villain=None,
                single_raise=True,
                bets_above_blind=1,
                bets_at_blind=1,
                bets_below_blind=0,
                opener_position="BTN",
                journal_position="SB",
                top_bet_high=3004,
                owed_low=2495,
                owed_high=2504,
                eff_low=60000,
                hero_stack_low=100000,
            ),
        )
        self.assertEqual((action, amount), ("raise", 12000), why)

    def test_station_and_maniac_keep_their_old_three_bet(self):
        # Review 2026-11-29: the 26.10 3-bet against a station or maniac keeps its own sizing.
        hole, call, pot, ctx, _ = NOW_THREE_BET["CO open 27.11"]
        for villain in ("station", "maniac"):
            with self.subTest(villain):
                action, why, _ = decide(hole, call, pot, **dict(ctx, villain=villain))
                self.assertEqual(action, "raise", why)
                self.assertIn(f"3bet vs {villain}", why)

    def test_only_aqo_changes(self):
        hole, call, pot, ctx, _ = NOW_THREE_BET["CO open 27.11"]
        self.assertEqual(decide(["Ks", "Qd"], call, pot, **ctx)[0], "fold")


class TestAnswersAfterOurThreeBet(unittest.TestCase):
    def shove(self, villain, hole=("Ah", "Qd")):
        # Our 3-bet to 18 BB, a 100 BB shove heads-up: price 41%.
        call, pot = 82 * BB, 119 * BB
        ctx = dict(
            aggressor=True,
            villain_allin=True,
            hero_covers=True,
            live_behind=0,
            opponents=1,
            eff=100 * BB,
            shown_call=100 * BB,
            hero_stack_low=200 * BB,
            villain=villain,
        )
        return strategy.preflop(list(hole), call, BB, "SB", 5, pot, ctx)

    def test_loose_shove_is_still_called(self):
        self.assertEqual(self.shove(None)[0], "call")

    def test_nit_and_regular_shoves_are_folded(self):
        for villain in ("nit", "reg"):
            with self.subTest(villain):
                action, why, _ = self.shove(villain)
                self.assertEqual(action, "fold", why)

    def test_aces_never_fold_to_a_regular(self):
        self.assertNotEqual(self.shove("reg", ("Ah", "Ad"))[0], "fold")

    def test_short_and_cheap_all_ins_of_a_regular_are_folded(self):
        # Review 2026-11-29: the 21.11 rescue calls (short all-in, cheap price) skip a nit or a
        # regular's all-in too, as the user asked: their preflop all-ins are folded.
        short = dict(
            aggressor=False,
            allin_badge_max=True,
            villain_allin=True,
            owed_high=3500,
            eff=30000,
            hero_stack_low=30000,
            live_behind=0,
            opponents=1,
        )
        for villain in ("nit", "reg"):
            with self.subTest(villain):
                action, why, _ = strategy.preflop(
                    ["Kc", "Qc"], 3500, BB, "BB", 5, 8000, dict(short, villain=villain)
                )
                self.assertEqual(action, "fold", why)
        cheap = dict(short, owed_high=600)
        action, why, _ = strategy.preflop(
            ["7c", "2d"], 600, BB, "CO", 5, 9000, dict(cheap, villain="reg")
        )
        self.assertEqual(action, "fold", why)


class TestRegularAllInPerSeat(unittest.TestCase):
    def test_a_regular_tied_at_the_top_vetoes_the_price_call(self):
        # Review 2026-11-29: a regular's all-in tied with another bet leaves no single villain;
        # the per-seat check removes villain_allin as for a nit.
        raw = {
            "ME": dict(stack=100000, stack_step=1, bet=500, bet_step=1),
            "TR": dict(cards=True, badge="allin", stack=0, bet=15000, bet_step=1),
            "BL": dict(cards=True, badge=None, stack=40000, bet=15000, bet_step=1),
        }
        frame = SimpleNamespace(_bot_call_seats=raw)
        kinds = {"TR": "reg", "BL": "station"}
        with mock.patch.object(
            tracking,
            "villain_kind",
            side_effect=lambda session, board, info, seats: kinds.get(seats[0]),
        ):
            ctx = tracking.allin_call_context(SessionState(), frame, 14500, BB)
        self.assertFalse(ctx["villain_allin"])
        self.assertFalse(ctx["allin_badge_max"])


class TestFrameBetCounts(unittest.TestCase):
    def test_counts_by_interval(self):
        # BB 1000, BTN isolates to 3000 over a limp: "1K" bets hold the blind by interval.
        raw = {
            "ME": dict(stack=100000, stack_step=1000, bet=500, bet_step=1),
            "TL": dict(cards=True, stack=40000, stack_step=1000, bet=1000, bet_step=10),
            "BR": dict(cards=True, stack=40000, stack_step=1000, bet=3000, bet_step=10),
            "BL": dict(cards=True, stack=40000, stack_step=1000, bet=1000, bet_step=10),
        }
        result = tracking.allin_call_values(raw, 2500, 1000)
        self.assertEqual(
            (
                result["bets_at_blind"],
                result["bets_above_blind"],
                result["bets_below_blind"],
            ),
            (2, 1, 0),
        )

    def test_a_caller_is_a_second_raise_level_bet(self):
        raw = {
            "ME": dict(stack=10000, stack_step=1, bet=50, bet_step=1),
            "CO": dict(cards=True, stack=9000, stack_step=1, bet=300, bet_step=1),
            "BTN": dict(cards=True, stack=9000, stack_step=1, bet=300, bet_step=1),
            "BB": dict(cards=True, stack=9000, stack_step=1, bet=100, bet_step=1),
        }
        result = tracking.allin_call_values(raw, 250, 100)
        self.assertEqual((result["bets_at_blind"], result["bets_above_blind"]), (1, 2))


class TestOpenerPosition(unittest.TestCase):
    def hand(self, key):
        events = HANDS[key]["events"]
        snapshots = [e for e in events if e["type"] == "snapshot"]
        return SimpleNamespace(events=events, previous=snapshots[-1])

    def test_journal_maps_us(self):
        hand = self.hand("a5fa7d940f03:41")
        order = hand.previous.get("seat_order")
        from pokerbot.poker import analysis

        self.assertEqual(analysis._positions(hand, order).get("ME"), "SB")
        self.assertEqual(decision_context.journal_position(hand, []), "SB")

    def test_real_openers(self):
        cases = {
            "a5fa7d940f03:41": "CO",  # 27.11 16:38 TR
            "418dd840f198:72": "BTN",  # 25.11 09:21 BR isolates TL's limp
            # 28.11 00:06 TL opens first four-handed: TR sits out, so TL is the CO.
            "cd2cea4114f7:127": "CO",
        }
        for key, position in cases.items():
            with self.subTest(key):
                self.assertEqual(
                    decision_context.opener_position(self.hand(key), []), position
                )

    def test_postflop_or_no_journal_is_none(self):
        self.assertIsNone(decision_context.opener_position(None, []))
        self.assertIsNone(
            decision_context.opener_position(
                self.hand("a5fa7d940f03:41"), ["As", "Kd", "2c"]
            )
        )


if __name__ == "__main__":
    unittest.main()
