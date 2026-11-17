"""One raise attempt per street: a repeat never escalates or retries a failed panel."""

import unittest

from pokerbot.poker import strategy as st

# Real shapes from the journal: fd797616b5e4:1 and cfbb375f8d8d:23.
SET_HOLE, SET_FLOP = ["4s", "4h"], ["3h", "6c", "4c"]
TWO_PAIR_HOLE, TWO_PAIR_TURN = ["5s", "4h"], ["4d", "6s", "2s", "5h"]
BB = 5000


def strong(hole, board, call, pot, **ctx):
    return st.postflop(hole, board, call, pot, False, 1, dict(ctx, bb=BB))


class TestRepeatRaise(unittest.TestCase):
    def test_first_response_to_a_small_bet_has_a_pot_based_floor(self):
        action, _, size = strong(SET_HOLE, SET_FLOP, 10000, 40000, eff=500000)
        self.assertEqual((action, size), ("raise", 47500))

    def test_flop_after_our_attempt_only_calls(self):
        action, why, size = strong(
            SET_HOLE, SET_FLOP, 30000, 90000, eff=500000, raised_this_street=True
        )
        self.assertEqual((action, size), ("call", 0))
        self.assertIn("no repeat raise", why)

    def test_turn_after_our_attempt_only_calls(self):
        action, _, _ = strong(
            TWO_PAIR_HOLE,
            TWO_PAIR_TURN,
            30000,
            90000,
            eff=500000,
            raised_this_street=True,
        )
        self.assertEqual(action, "call")

    def test_repeat_raise_never_becomes_all_in(self):
        # 3 x 30000 is above half of this stack: without the attempt it goes All-in.
        self.assertEqual(
            strong(SET_HOLE, SET_FLOP, 30000, 90000, eff=150000)[0], "allin"
        )
        self.assertEqual(
            strong(
                SET_HOLE, SET_FLOP, 30000, 90000, eff=150000, raised_this_street=True
            )[0],
            "call",
        )

    def test_value_bet_on_a_free_street_is_unaffected(self):
        action, _, size = strong(
            SET_HOLE, SET_FLOP, 0, 40000, eff=500000, raised_this_street=True
        )
        self.assertEqual(
            (action, size), ("raise", 30000)
        )  # HU draw-board value: 3/4 pot


class TestRaisedByOpponent(unittest.TestCase):
    """Only a bet that left our hand can be raised; a cancelled panel proves nothing."""

    hole, board = ["Ah", "7h"], ["2s", "9c", "Ad"]

    def decide(self, **ctx):
        return st.postflop(
            self.hole, self.board, 10000, 40000, False, 1, dict(ctx, bb=BB)
        )[0]

    def test_station_bet_after_a_cancelled_panel_is_a_plain_bet(self):
        self.assertEqual(
            self.decide(villain="station", raised_this_street=True), "call"
        )

    def test_regular_bet_after_a_cancelled_panel_is_a_plain_bet(self):
        self.assertEqual(self.decide(villain="reg", raised_this_street=True), "call")

    def test_station_raising_our_delivered_bet_still_gets_a_fold(self):
        self.assertEqual(
            self.decide(
                villain="station",
                raised_this_street=True,
                bet_delivered_this_street=True,
            ),
            "fold",
        )


if __name__ == "__main__":
    unittest.main()
