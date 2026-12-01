"""Multiway flop draws call a cheap bet by two-card equity when the draw is good (agreed 2026-12-02).

13.11-02.12 the bot folded 37 flop bets it faced against two or more opponents with 8+ outs at a price
up to the heads-up limits (26%, 30% with 12+ outs): multiway only the rule of two (one card) applied.
The guides call draws multiway rather than raise and prefer nut draws: a low flush draw loses to a
higher flush. So the flush draw must be the nut or second nut (at most one unseen higher card of its
suit), a straight draw must not face a monotone flop, and 12+ outs call as a combo draw; a lower flush
draw keeps the old fold. Not against a raise of our bet, a nit in the hand, an all-in or a money conflict.
"""

import unittest

from pokerbot.poker import session_report
from pokerbot.poker import strategy as st


def flop(hole, board, call, pot, bb, opponents, **ctx):
    context = dict(eff=None, eff_low=None, villain=None, live_behind=0, bb=bb)
    context.update(ctx)
    return st.postflop(hole, board, call, pot, False, opponents, context)


# Real folds 13.11-02.12 that the rule turns into calls: (hole, board, call, pot, bb, opponents).
CALLS = (
    (
        ["Ac", "6c"],
        ["Kc", "Jd", "4c"],
        1000,
        3495,
        500,
        4,
    ),  # 17.11 11:16 nut flush draw, 22%
    (
        ["Kd", "7c"],
        ["Ad", "4d", "Td"],
        400,
        1195,
        200,
        3,
    ),  # 21.11 00:34 nut (ace on board), 25%
    (
        ["Ad", "4d"],
        ["Td", "7c", "5d"],
        2110,
        8435,
        200,
        2,
    ),  # 22.11 15:56 nut flush draw, 20%
    (
        ["Kh", "6h"],
        ["Th", "5c", "7h"],
        2000,
        6995,
        1000,
        2,
    ),  # 29.11 17:06 second nut, 22%
    (
        ["Kc", "Qc"],
        ["5c", "9h", "6c"],
        3890,
        11550,
        500,
        2,
    ),  # 01.12 03:37 second nut, 25%
    (
        ["Qc", "Th"],
        ["Ks", "8h", "Js"],
        1000,
        2995,
        500,
        3,
    ),  # 28.11 22:14 straight draw, 25%
    (
        ["9h", "8s"],
        ["Tc", "7s", "4d"],
        400,
        1195,
        200,
        3,
    ),  # 22.11 15:47 straight draw, 25%
    (
        ["Js", "8s"],
        ["8c", "Th", "9c"],
        4000,
        15950,
        1000,
        3,
    ),  # 29.11 16:43 straight draw, 20%
    (["Jd", "Td"], ["Kd", "5h", "9d"], 1350, 4045, 200, 3),  # 15.11 18:35 12 outs, 25%
)
# Real folds with a lower flush draw: two or more unseen higher cards of the suit keep folding.
LOW_FLUSH_DRAWS = (
    (["7h", "2h"], ["4h", "9h", "8c"], 1250, 3745, 500, 4),  # 22.11 01:46, 25%
    (["6d", "4d"], ["Td", "As", "Ad"], 1000, 3995, 500, 2),  # 17.11 05:11, 20%
    (["Th", "7h"], ["2s", "8h", "4h"], 2500, 7495, 500, 4),  # 24.11 10:41, 25%
)


class TestMultiwayFlopDrawCall(unittest.TestCase):
    def test_real_good_draws_now_call(self):
        for hole, board, call, pot, bb, opponents in CALLS:
            with self.subTest(hole=hole, board=board):
                action, why, _ = flop(hole, board, call, pot, bb, opponents)
                self.assertEqual(action, "call")
                self.assertIn(st.MULTIWAY_FLOP_DRAW, why)

    def test_real_low_flush_draws_keep_folding(self):
        for hole, board, call, pot, bb, opponents in LOW_FLUSH_DRAWS:
            with self.subTest(hole=hole, board=board):
                action, why, _ = flop(hole, board, call, pot, bb, opponents)
                self.assertEqual(action, "fold")
                self.assertNotIn("flop draw", why)

    def test_guards_keep_the_fold(self):
        hole, board, call, pot, bb, opponents = CALLS[0]
        nit_model = dict(known=False, assumptions={"TR": {"profile": "nit"}})
        for extra in (
            dict(villain="nit"),
            dict(equity=nit_model),
            # Review xhigh 2026-12-02: without a range model a calling nit shows only in the
            # per-seat kinds (tracking.seat_kinds), 21 of 86 such journal decisions had no model.
            dict(raise_allin_kinds={"TL": "station", "TR": "nit", "BR": None}),
            dict(villain_allin=True),
            dict(all_in_signal=True),
            dict(bet_delivered_this_street=True),
            # A raise behind after our own call this street shows strength multiway (review xhigh).
            dict(called_this_street=True),
            dict(amount_conflict=True),
        ):
            with self.subTest(**{k: str(v) for k, v in extra.items()}):
                action, why, _ = flop(hole, board, call, pot, bb, opponents, **extra)
                self.assertEqual(action, "fold")
                self.assertNotIn(st.MULTIWAY_FLOP_DRAW, why)

    def test_players_behind_and_other_kinds_still_call(self):
        # Agreed 2026-12-02: a player left to act does not block the call; only a nit does.
        hole, board, call, pot, bb, opponents = CALLS[0]
        for extra in (
            dict(live_behind=2),
            dict(raise_allin_kinds={"TL": "station", "TR": "unconfirmed", "BR": None}),
        ):
            with self.subTest(**{k: str(v) for k, v in extra.items()}):
                action, why, _ = flop(hole, board, call, pot, bb, opponents, **extra)
                self.assertEqual(action, "call")
                self.assertIn(st.MULTIWAY_FLOP_DRAW, why)

    def test_price_boundary_from_the_read_numbers(self):
        # K/M: the caller passes the pot's lower bound, so the price is its upper bound; the limit
        # compares that price (17.11 11:16: 1000 into "3.50K" read as 3495).
        hole, board, _, _, bb, opponents = CALLS[0]
        self.assertEqual(flop(hole, board, 1000, 2850, bb, opponents)[0], "call")
        self.assertEqual(flop(hole, board, 1000, 2840, bb, opponents)[0], "fold")

    def test_paired_flop_keeps_folding(self):
        # Review xhigh 2026-12-02: a made flush or straight loses to trips filling up, and multiway
        # trips are likelier. 25.11 12:36 8c6d on 7c-5c-7d (20%), 20.11 19:07 Qc8c on Tc-Td-Jc (25%).
        for hole, board, call, pot, bb, opponents in (
            (["8c", "6d"], ["7c", "5c", "7d"], 2000, 7995, 500, 3),
            (["Qc", "8c"], ["Tc", "Td", "Jc"], 500, 1495, 200, 4),
        ):
            with self.subTest(hole=hole, board=board):
                action, why, _ = flop(hole, board, call, pot, bb, opponents)
                self.assertEqual(action, "fold")
                self.assertNotIn(st.MULTIWAY_FLOP_DRAW, why)

    def test_monotone_flop_needs_the_nut_flush_draw(self):
        # Review xhigh 2026-12-02: on a monotone flop a made higher flush kills the outs. 21.11
        # 00:34 Kd7c on Ad-4d-Td (nut) still calls; Qd with Kd unseen folds, and so does the 12-out
        # combo with a low flush (5c5h on 2c-Ac-3c, the 15.11 hand three-way).
        self.assertEqual(flop(*CALLS[1])[0], "call")
        for hole, board, call, pot, bb, opponents in (
            (["Qd", "7c"], ["Ad", "4d", "Td"], 400, 1195, 200, 3),
            (["5c", "5h"], ["2c", "Ac", "3c"], 1000, 2995, 500, 3),
        ):
            with self.subTest(hole=hole, board=board):
                action, why, _ = flop(hole, board, call, pot, bb, opponents)
                self.assertEqual(action, "fold")
                self.assertNotIn(st.MULTIWAY_FLOP_DRAW, why)

    def test_price_limits(self):
        # A pot-sized bet (33%) folds the nut flush draw; 12 outs pay up to 3/4 pot (30%).
        self.assertEqual(
            flop(["Ac", "6c"], ["Kc", "Jd", "4c"], 2000, 4000, 500, 4)[0], "fold"
        )
        self.assertEqual(
            flop(["Jd", "Td"], ["Kd", "5h", "9d"], 1650, 4000, 200, 3)[0], "call"
        )
        self.assertEqual(
            flop(["Jd", "Td"], ["Kd", "5h", "9d"], 2000, 4000, 200, 3)[0], "fold"
        )

    def test_straight_draw_on_a_monotone_flop_keeps_folding(self):
        # Guard case (no such real fold yet): a flush may already be made against our straight draw.
        action, why, _ = flop(["Qh", "Tc"], ["Ks", "8s", "Js"], 1000, 2995, 500, 3)
        self.assertEqual(action, "fold")
        self.assertNotIn("flop draw", why)

    def test_turn_and_heads_up_unchanged(self):
        hole, board, call, pot, bb, opponents = CALLS[0]
        self.assertNotIn(
            st.MULTIWAY_FLOP_DRAW,
            flop(hole, board + ["2s"], call, pot, bb, opponents)[1],
        )
        heads_up = flop(hole, board, call, pot, bb, 1)[1]
        self.assertIn("flop draw", heads_up)
        self.assertNotIn(st.MULTIWAY_FLOP_DRAW, heads_up)

    def test_the_session_report_names_the_rule_apart(self):
        why = flop(*CALLS[0])[1]
        self.assertEqual(
            session_report._decision_reason(dict(street="flop", why=why)),
            "колл хорошего дро на флопе против двоих и более",
        )


if __name__ == "__main__":
    unittest.main()
