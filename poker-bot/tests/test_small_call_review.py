"""Review of the 2026-12-29 calls: maniac, an unproven roster, a read re-raise, full house outs, a low
one-card flush draw and the float line."""

import unittest

from pokerbot.poker import facing_bet, flop_float, preflop
from tests import test_cheap_reraise_behind_and_allin as reraise
from tests import test_pair_draw_call as pair_draw
from tests import test_small_bet_calls as small_bet

UNKNOWN_ROSTER = dict(known=False, reasons=["participants_unknown"])


def seat(cards, badge=None):
    return dict(cards=cards, badge=badge, bet=0, stack=20000)


def roster(*extra, **seats):
    """Preflop everyone holds cards; `seats` is the snapshot of the decision."""
    dealt = {name: seat(True) for name in ("ME", "TR", *seats)}
    now = dict(ME=seat(True), TR=seat(True), **seats)
    return [
        dict(type="snapshot", street="preflop", seats=dealt),
        *extra,
        dict(type="snapshot", street="flop", seats=now),
    ]


class TestReviewOfSmallCalls(unittest.TestCase):
    def test_a_maniac_gets_no_small_bet_call(self):
        middle = small_bet.MIDDLE_PAIRS[0]
        for hand in (small_bet.AJ, middle):
            with self.subTest(hole=hand["hole"]):
                self.assertEqual(small_bet.decide(hand)[0], "call")
                for changes in (
                    dict(villain="maniac"),
                    dict(raise_allin_kinds={"TR": "maniac"}),
                ):
                    self.assertEqual(small_bet.decide(hand, **changes)[0], "fold")

    def test_an_unexplained_seat_in_an_unknown_roster_refuses(self):
        cases = {
            "no journal": (),
            "no cards and no fold": roster(BR=seat(False)),
            "a held seat is missing": roster(BL=seat(False, "fold"))
            + [dict(type="snapshot", street="flop", seats=dict(ME=seat(True)))],
        }
        for name, events in cases.items():
            for module, hand in ((small_bet, small_bet.AJ), (pair_draw, pair_draw.KK)):
                with self.subTest(case=name, hole=hand["hole"]):
                    result = module.decide(
                        hand, equity=UNKNOWN_ROSTER, history_events=events
                    )
                    self.assertEqual(result[0], "fold", result[1])

    def test_explained_seats_keep_the_call(self):
        """The seats of KsKh 2026-12-08: two folds and a player replaced during the hand."""
        left = dict(type="gap", reason="seat_left", seat="BL")
        folded = dict(type="action", action="fold", seat="TL")
        events = roster(
            left, folded, TL=seat(False), BR=seat(False, "fold"), BL=seat(False)
        )
        result = pair_draw.decide(
            pair_draw.KK, equity=UNKNOWN_ROSTER, history_events=events
        )
        self.assertEqual(result[0], "call", result[1])

    def test_a_player_who_joined_after_the_deal_is_explained(self):
        events = roster(
            dict(type="gap", reason="seat_joined", seat="BL"), BL=seat(False)
        )
        events[0]["seats"]["BL"] = seat(False)
        result = pair_draw.decide(
            pair_draw.KK, equity=UNKNOWN_ROSTER, history_events=events
        )
        self.assertEqual(result[0], "call", result[1])

    def test_a_read_reraise_is_not_an_unread_all_in(self):
        self.assertEqual(reraise.decide(reraise.ALLIN)[0], "call")
        for record in ((8390, 90000, None), (8390, None, "allin"), (None, None, None)):
            events = reraise.ALLIN[4]["history_events"][:-1] + [
                reraise.frame(BR=record, ME=(5030, 101000, None))
            ]
            with self.subTest(record=record):
                _, why, _ = reraise.decide(reraise.ALLIN, history_events=events)
                self.assertNotIn(preflop.UNREAD_ALLIN_CALL, why)

    def test_full_house_outs_do_not_make_a_draw(self):
        hand = pair_draw.spot("7c 5c", "3d 5h 6d 6c", 11000, 33000, 1000, "raise")
        self.assertEqual(facing_bet.hand_eval.outs(hand["hole"], hand["board"]), 8)
        self.assertEqual(pair_draw.decide(hand)[0], "fold")

    def test_a_low_one_card_flush_draw_folds(self):
        """Qd3s 2026-12-26 called with the three of spades; Jh with two higher hearts still calls."""
        low = pair_draw.spot(
            "Qd 3s", "9s Tc Qs Js", 3000, 8995, 1000, "call", "station", owed_high=3009
        )
        self.assertEqual(pair_draw.decide(low)[0], "fold")
        self.assertEqual(pair_draw.decide(pair_draw.JJ)[0], "call")

    def test_the_float_owns_its_call(self):
        hand = small_bet.spot("Ah Qh", "7h 2c 4d", 1000, 7000, 1000, "station")
        self.assertIn(facing_bet.SMALL_BET_CALL, small_bet.decide(hand)[1])
        proposal = dict(
            {key: hand[key] for key in ("hole", "board", "call", "pot", "bb")},
            version=flop_float.VERSION,
            line="entry",
            action="call",
            pattern="overcards_backdoor",
        )
        action, why, _ = small_bet.decide(hand, flop_float=proposal)
        self.assertEqual(action, "call")
        self.assertTrue(why.startswith(flop_float.VERSION), why)
        refused = small_bet.decide(hand, flop_float=dict(proposal, action=None))
        self.assertIn(facing_bet.SMALL_BET_CALL, refused[1])


if __name__ == "__main__":
    unittest.main()
