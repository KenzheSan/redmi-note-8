"""Agreed 2026-11-22 (backlog 16): a raise of our river bet vs two pair / set / trips."""

import random
import unittest

from pokerbot.poker import strategy

# Our river bet as the journal sees it once the chips are on the table (any certainty).
HERO_BET = dict(
    type="action",
    street="river",
    seat="ME",
    action="bet",
    to=4280,
    certainty="inferred",
)
# At runtime our delivered bet always sets both flags (loop: raised_board before delivery).
RAISED = {
    "bet_delivered_this_street": True,
    "raised_this_street": True,
    "eff_low": 100000,
    "history_events": [HERO_BET],
}


def decide(hole, board, call, pot, opponents=1, **ctx):
    return strategy.decide(
        hole.split(),
        board.split(),
        call,
        pot,
        1000,
        "BTN",
        5,
        False,
        opponents,
        dict(RAISED, **ctx),
    )


def veto(hole, board, call, pot, **ctx):
    return strategy.river_raise_made_fold(
        hole.split(), board.split(), call, pot, dict(RAISED, **ctx)
    )


class RiverRaiseMadeFoldTest(unittest.TestCase):
    def test_real_lost_calls_now_fold(self):
        # 13-22.11 calls after our river bet was raised, all lost.
        for hole, board, call, pot, villain, reason in (
            ("Jh Jd", "Qc 3d 5c Jc 2h", 27795, 55650, None, "flush_board"),  # -81.6
            ("6s 2h", "4h 6d Qc 2d 7d", 4295, 18750, "station", "flush_board"),  # -21.1
            ("8s 2c", "4h 5c 3c 8c 8d", 3765, 19950, None, "paired_board"),  # -16.5
        ):
            with self.subTest(hole=hole, board=board):
                action, why, _ = decide(hole, board, call, pot, villain=villain)
                self.assertEqual(action, "fold")
                self.assertIn("river raise made fold", why)
                self.assertIn(reason, why)

    def test_our_unseen_chips_keep_call(self):
        # 15.11 21:48 JJ: our chips were journaled as an unknown contribution - still a proof.
        contribution = dict(
            HERO_BET, action="contribution", certainty="unknown", to=3750
        )
        self.assertEqual(
            decide(
                "Jh Jd", "Qc 3d 5c Jc 2h", 27795, 55650, history_events=[contribution]
            )[0],
            "fold",
        )
        # Review 2026-11-22: --dry-run and "raise input unconfirmed" set bet_delivered without chips.
        for events in ([], [dict(type="input_sent", street="river", action="raise")]):
            with self.subTest(events=events):
                self.assertIsNone(
                    veto("Jh Jd", "Qc 3d 5c Jc 2h", 27795, 55650, history_events=events)
                )
                self.assertEqual(
                    decide(
                        "Jh Jd", "Qc 3d 5c Jc 2h", 27795, 55650, history_events=events
                    )[0],
                    "call",
                )
        # Chips of another street or another seat prove nothing.
        for event in (dict(HERO_BET, street="turn"), dict(HERO_BET, seat="TR")):
            self.assertIsNone(
                veto("Jh Jd", "Qc 3d 5c Jc 2h", 27795, 55650, history_events=[event])
            )

    def test_reraise_of_our_value_raise_keeps_call(self):
        # Review 2026-11-22: a full house raises a river bet for value; its re-raise is not folded.
        hole, board = "7h 4s", "7s Ac As Ad Jc"
        action, why, _ = strategy.decide(
            hole.split(),
            board.split(),
            5000,
            15000,
            1000,
            "BTN",
            5,
            False,
            1,
            {"eff": 200000},
        )
        self.assertEqual(action, "raise")
        self.assertIn("river raise for value", why)
        ours = dict(HERO_BET, action="raise", to=12500)
        self.assertIsNone(veto(hole, board, 17500, 52500, history_events=[ours]))
        self.assertEqual(
            decide(hole, board, 17500, 52500, history_events=[ours])[0], "call"
        )
        # A set on a board that is not scary also raises for value and is never folded.
        self.assertIsNone(veto("7s 7c", "Ac 3d 9h 6s 7d", 32505, 64950))

    def test_more_worse_value_hands_keep_call(self):
        # Lost too, kept to avoid folding value: 20.11 20:01 4s-full vs Q6 (full houses are out).
        self.assertIsNone(veto("4s 4h", "6s 6h Jd 4c Qh", 4805, 23250))
        self.assertEqual(decide("4s 4h", "6s 6h Jd 4c Qh", 4805, 23250)[0], "call")
        # A set on a flush board with more worse strong hands than better ones: (16 better / 78 worse).
        better, worse = strategy.river_raise_combos(
            "Ah Ac".split(), "As Kd 7c 2h 3s".split()
        )
        self.assertLess(better, worse)

    def test_strong_sets_and_full_houses_keep_call(self):
        # Review 2026-11-22: top set, top full house on a trips board (beaten by quads only) and a
        # full house where a weaker flush would call at 15%.
        for hole, board, call, pot in (
            ("Ah Ac", "As Kd 7c 2h 3s", 30000, 100000),
            ("Kh Kd", "Ks Qd Jc 2h 3s", 30000, 100000),
            ("3h 3d", "3c Kd Ks 7h 2c", 30000, 100000),
            ("Ah Ad", "Jc Js Jd 2h 3c", 1500, 10000),
            ("Ah Kd", "7c 7s 7d Kh Ac", 1500, 10000),
            ("3h 3c", "Kh 7h 7c 2h 3d", 1500, 8500),
        ):
            with self.subTest(hole=hole, board=board):
                self.assertIsNone(veto(hole, board, call, pot))
                self.assertEqual(decide(hole, board, call, pot)[0], "call")

    def test_only_a_raise_of_our_delivered_bet(self):
        # A bet and a raise by others (history proof) or no bet of ours: the old rules decide.
        self.assertIsNone(
            veto(
                "Jh Jd", "Qc 3d 5c Jc 2h", 27795, 55650, bet_delivered_this_street=False
            )
        )
        self.assertIsNone(
            veto("Jh Jd", "Qc 3d 5c Jc 2h", 27795, 55650, raised_this_street=False)
        )
        events = [
            dict(
                type="action",
                street="river",
                seat="TR",
                action="bet",
                certainty="observed",
            ),
            dict(
                type="action",
                street="river",
                seat="BL",
                action="raise",
                certainty="inferred",
            ),
        ]
        self.assertIsNone(
            veto(
                "Jh Jd",
                "Qc 3d 5c Jc 2h",
                27795,
                55650,
                bet_delivered_this_street=False,
                raised_this_street=False,
                history_events=events,
            )
        )

    def test_maniac_keeps_call(self):
        action, why, _ = decide(
            "Jh Jd", "Qc 3d 5c Jc 2h", 27795, 55650, villain="maniac"
        )
        self.assertEqual(action, "call")
        self.assertNotIn("river raise made fold", why)

    def test_price_boundary(self):
        # 10% is still paid, above it folds; the log shows one decimal.
        self.assertEqual(decide("Jh Jd", "Qc 3d 5c Jc 2h", 1000, 9000)[0], "call")
        action, why, _ = decide("Jh Jd", "Qc 3d 5c Jc 2h", 1001, 9000)
        self.assertEqual(action, "fold")
        self.assertIn("price10.0%", why)

    def test_dry_board_and_other_hands_unchanged(self):
        self.assertIsNone(veto("Ks Jd", "Kh Jc 8d 3s 2c", 30000, 60000))
        # Straights and flushes stay with the 11.11 rule (18.11 18:50 QdJs won its call).
        self.assertIsNone(veto("Qd Js", "Ah Kd 5s Ks Td", 1505, 6495))
        self.assertIsNone(veto("Jh Jd", "Qc 3d 5c Jc", 27795, 55650))
        self.assertIsNone(veto("Jh Jd", "Qc 3d 5c Jc 2h", 0, 55650))

    def test_postflop_runs_the_veto_unless_decide_did(self):
        args = (["Jh", "Jd"], "Qc 3d 5c Jc 2h".split(), 27795, 55650, False, 1)
        action, why, _ = strategy.postflop(*args, dict(RAISED))
        self.assertEqual(action, "fold")
        self.assertIn("river raise made fold", why)
        action, why, _ = strategy.postflop(
            *args, dict(RAISED, river_raise_made_checked=True)
        )
        self.assertEqual(action, "call")

    def test_our_river_value_bet_unchanged(self):
        action, _, _ = strategy.decide(
            ["Jh", "Jd"], "Qc 3d 5c Jc 2h".split(), 0, 11150, 1000, "BTN", 5, False, 1
        )
        self.assertEqual(action, "raise")

    def test_combos_skip_quads_and_match_classify(self):
        self.assertEqual(
            strategy.river_raise_combos("Ah Ad".split(), "Jc Js Jd 2h 3c".split())[0], 0
        )
        rng = random.Random(7)
        for _ in range(500):
            cards = rng.sample(strategy.DECK, 7)
            hole, board = cards[:2], cards[2:]
            board_best = strategy.best(board)
            self.assertEqual(
                strategy.made_strong(
                    hole, board, strategy.best(hole + board), board_best[0], board_best
                ),
                strategy.classify(hole, board) == "strong",
            )


if __name__ == "__main__":
    unittest.main()
