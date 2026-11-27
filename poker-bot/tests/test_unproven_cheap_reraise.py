"""A cheap re-raise of our raise that the journal cannot prove is still called (agreed 2026-11-18)."""

import unittest

from pokerbot.poker import four_bet, strategy


def journal(*actions):
    """Preflop actions with a gap, as in 18.11 15:03 (ambiguous_actions before our raise)."""
    events = [{"type": "gap", "street": "preflop", "reason": "ambiguous_actions"}]
    for seat, action, to in actions:
        events.append(
            {
                "type": "action",
                "street": "preflop",
                "seat": seat,
                "action": action,
                "to": to,
            }
        )
    return events


KJ_EVENTS = journal(
    ("ME", "contribution", 250),
    ("BL", "contribution", 500),
    ("TL", "contribution", 500),
    ("TR", "call", 500),
    ("BR", "call", 500),
    ("ME", "raise", 4010),
    ("BL", "contribution", 2180),
    ("BL", "raise", 7250),
)
KJ_EVENTS.append(
    {
        "type": "snapshot",
        "street": "preflop",
        "seats": {
            "TL": {"bet": 500, "cards": False, "badge": "fold"},
            "ME": {"bet": 4010, "cards": True, "badge": None},
            "BL": {"bet": 7250, "cards": True, "badge": None},
        },
    }
)


def snapshot(**bets):
    """A last frame: seat -> bet of a player still holding cards."""
    return {
        "type": "snapshot",
        "street": "preflop",
        "seats": {
            seat: {"bet": bet, "cards": True, "badge": None}
            for seat, bet in bets.items()
        },
    }


KJ = dict(
    aggressor=True,
    villain="station",
    shown_call=7250,
    live_behind=0,
    history_events=KJ_EVENTS,
)


class UnprovenCheapReraiseTest(unittest.TestCase):
    def test_ksjs_calls_a_station_reraise_at_twenty_percent(self):
        # 18.11 15:03: our 4000 from the SB was re-raised to 7250; we folded 3245 into 12650.
        action, why, _ = strategy.preflop(["Ks", "Js"], 3245, 500, "SB", 5, 12650, KJ)
        self.assertEqual(action, "call", why)
        self.assertIn("cheap unproven reraise price20%", why)

    def test_tt_calls_at_nine_percent(self):
        # 14.11 13:09 TT in the SB folded 2.5 BB at 9% with gaps in the journal.
        ctx = dict(KJ, villain=None, shown_call=4000)
        action, _, _ = strategy.preflop(["Ts", "Tc"], 1250, 500, "SB", 5, 12650, ctx)
        self.assertEqual(action, "call")

    def test_a_dearer_or_bigger_reraise_still_folds(self):
        dear = strategy.preflop(["Ks", "Js"], 4000, 500, "SB", 5, 12000, KJ)
        self.assertEqual(dear[0], "fold")  # 25%
        big = strategy.preflop(["Ks", "Js"], 5500, 500, "SB", 5, 30000, KJ)
        self.assertEqual(big[0], "fold")  # 15%, but 11 BB

    def test_read_shallow_depth_and_all_in_keep_their_rules(self):
        shallow = strategy.preflop(
            ["Ks", "Js"], 3245, 500, "SB", 5, 12650, dict(KJ, eff=30000)
        )
        self.assertEqual(shallow[0], "fold")
        self.assertIsNone(
            strategy.unproven_cheap_reraise_call(
                3245, 12650, 500, dict(KJ, villain_allin=True)
            )
        )

    def test_an_unread_all_in_badge_folds(self):
        # Review 2026-11-18: a badge with an unread bet leaves villain_allin False.
        action, _, _ = strategy.preflop(
            ["Ks", "Js"], 3245, 500, "SB", 5, 12650, dict(KJ, all_in_signal=True)
        )
        self.assertEqual(action, "fold")

    def test_the_engine_passes_a_badge_with_an_unread_bet(self):
        from pokerbot.engine import decision_context, tracking

        raw = {
            "ME": {"stack": 100000, "stack_step": 1, "bet": 4000, "cards": True},
            "BL": {"stack": None, "bet": None, "cards": True, "badge": "allin"},
        }
        self.assertFalse(tracking.allin_call_values(raw, 3245, 500)["villain_allin"])
        self.assertEqual(tracking.allin_call_values(raw, 3245, 500)["live_behind"], 0)
        self.assertTrue(decision_context.all_in_signal(None, raw, ["BL"]))

    def test_a_four_bet_of_our_three_bet_is_not_this_rule(self):
        # Review 2026-11-18: an opponent raised before us, so our raise was a 3-bet.
        events = journal(
            ("TR", "raise", 1500), ("ME", "raise", 4500), ("TR", "raise", 9000)
        )
        action, _, _ = strategy.preflop(
            ["As", "Qs"], 4500, 500, "BTN", 5, 24000, dict(KJ, history_events=events)
        )
        self.assertEqual(action, "fold")
        twice = KJ_EVENTS + journal(("ME", "raise", 20000))[1:]
        self.assertIsNone(
            strategy.unproven_cheap_reraise_call(
                3245, 12650, 500, dict(KJ, history_events=twice)
            )
        )

    def test_a_call_above_the_big_blind_before_us_proves_a_raise(self):
        # Review 2026-11-18: the journal missed the open but saw its call at 1500.
        events = journal(
            ("TL", "call", 1500), ("ME", "raise", 4500), ("TL", "raise", 9000)
        )
        self.assertIsNone(
            strategy.unproven_cheap_reraise_call(
                3245, 12650, 500, dict(KJ, history_events=events)
            )
        )

    def test_a_missed_four_bet_is_bounded_by_the_shown_size(self):
        # Review 2026-11-18: our 1500, a 3-bet to 4500 and a cold 4-bet to 9000 the journal
        # missed; the Call button shows 9000 over our 1500 (6x), so the rule stays off.
        events = journal(("ME", "raise", 1500), ("TL", "raise", 4500))
        ctx = dict(KJ, history_events=events, shown_call=9000)
        self.assertIsNone(strategy.unproven_cheap_reraise_call(7500, 40000, 500, ctx))
        # The same journal facing just the 3-bet (4500 over 1500, 3x) is called.
        events = events + [snapshot(ME=1500, TL=4500)]
        ctx = dict(KJ, history_events=events, shown_call=4500)
        self.assertIsNotNone(
            strategy.unproven_cheap_reraise_call(3000, 15000, 500, ctx)
        )

    def test_a_recorded_second_raise_or_a_caller_refuses(self):
        # Review 2026-11-18: 1500 -> 3000 -> 4500 passes 3.5x but is a recorded 4-bet.
        four = journal(
            ("ME", "raise", 1500), ("TL", "raise", 3000), ("TR", "raise", 4500)
        )
        ctx = dict(KJ, history_events=four, shown_call=4500)
        self.assertIsNone(strategy.unproven_cheap_reraise_call(3000, 15000, 500, ctx))

    def test_a_caller_in_the_pot_leaves_only_strong_hands(self):
        # Agreed 2026-11-18 (variant B): 17.11 20:21 KQo, BL called our 3020 and TL re-raised.
        events = journal(
            ("ME", "raise", 3020), ("BL", "call", 3020), ("TL", "raise", 5540)
        )
        ctx = dict(KJ, history_events=events, shown_call=5545)
        self.assertIsNone(
            strategy.unproven_cheap_reraise_call(2525, 12500, 500, ctx, "KQo")
        )
        self.assertIsNotNone(
            strategy.unproven_cheap_reraise_call(2525, 12500, 500, ctx, "JJ")
        )
        # 17.11 05:20 JJ: the callers show only as contributions reaching our bet.
        events = journal(
            ("ME", "raise", 3010),
            ("BL", "contribution", 4850),
            ("BL", "contribution", 5540),
            ("TL", "contribution", 5540),
        )
        ctx = dict(KJ, history_events=events, shown_call=5545)
        for code, expected in (("JJ", True), ("KJs", False)):
            with self.subTest(code=code):
                result = strategy.unproven_cheap_reraise_call(
                    2535, 20000, 500, ctx, code
                )
                self.assertEqual(result is not None, expected)

    def test_a_lone_re_raise_shown_as_contribution_stays_heads_up(self):
        events = journal(("ME", "raise", 1500), ("TL", "contribution", 2570))
        events.append(snapshot(ME=1500, TL=2570))
        ctx = dict(KJ, history_events=events, shown_call=2575)
        self.assertIsNotNone(
            strategy.unproven_cheap_reraise_call(1075, 7000, 500, ctx, "KJs")
        )

    def test_our_unclassified_call_after_the_raise_refuses(self):
        # Review 2026-11-18: our 1500, our contribution to 3000 (a missed call of a 3-bet),
        # then a raise to 4500.
        events = journal(
            ("ME", "raise", 1500), ("ME", "contribution", 3000), ("TL", "raise", 4500)
        )
        ctx = dict(KJ, history_events=events, shown_call=4500)
        self.assertIsNone(strategy.unproven_cheap_reraise_call(1500, 12000, 500, ctx))
        # No contribution recorded, but our bet on the frame (3000) is above our raise.
        events = journal(("ME", "raise", 1500), ("TL", "raise", 4500))
        ctx = dict(KJ, history_events=events, shown_call=4500)
        self.assertIsNone(strategy.unproven_cheap_reraise_call(1500, 12000, 500, ctx))
        # Before our raise only the blind: a contribution of ours above it is a call.
        events = journal(
            ("ME", "contribution", 1500), ("ME", "raise", 4500), ("TL", "raise", 9000)
        )
        ctx = dict(KJ, history_events=events, shown_call=9000)
        self.assertIsNone(strategy.unproven_cheap_reraise_call(4500, 30000, 500, ctx))

    def test_a_caller_missing_from_the_journal_shows_on_the_frame(self):
        # Review 2026-11-18: 1500 -> 3000, a second opponent also shows 3000 on the frame.
        events = journal(("ME", "raise", 1500), ("TL", "raise", 3000))
        hu = events + [snapshot(ME=1500, TL=3000, BL=500)]
        multi = events + [snapshot(ME=1500, TL=3000, BL=3000)]
        unread = events + [snapshot(ME=1500, TL=3000, BL=None)]
        for frame, code, expected in (
            (hu, "A4s", True),
            (multi, "A4s", False),
            (multi, "JJ", True),
            (unread, "A4s", False),
            (events, "A4s", False),  # no frame at all
        ):
            with self.subTest(code=code, seats=str(frame[-1].get("seats"))):
                ctx = dict(KJ, history_events=frame, shown_call=3000)
                result = strategy.unproven_cheap_reraise_call(
                    1500, 9000, 500, ctx, code
                )
                self.assertEqual(result is not None, expected)

    def test_our_later_call_makes_the_next_raise_a_four_bet(self):
        # Review 2026-11-18: the journal missed the 3-bet but saw our call of it.
        events = [
            {"type": "input_sent", "street": "preflop", "action": "open_raise_panel"},
            {"type": "input_sent", "street": "preflop", "action": "raise"},
            {
                "type": "action",
                "street": "preflop",
                "seat": "ME",
                "action": "raise",
                "to": 1500,
            },
            {"type": "input_sent", "street": "preflop", "action": "call"},
        ]
        ctx = dict(KJ, history_events=events, shown_call=4500)
        self.assertIsNone(strategy.unproven_cheap_reraise_call(3000, 15000, 500, ctx))
        called = journal(("ME", "raise", 1500), ("ME", "call", 4500))
        ctx = dict(KJ, history_events=called, shown_call=4500)
        self.assertIsNone(strategy.unproven_cheap_reraise_call(3000, 15000, 500, ctx))

    def test_unknown_behind_conflict_and_stale_frame_fold(self):
        for extra in (
            dict(live_behind=None),
            dict(live_behind=1),
            dict(four_bet_current=False),
            dict(pots={"reasons": sorted(four_bet.PREFLOP_CONFLICTS)[:1]}),
        ):
            with self.subTest(**{k: str(v) for k, v in extra.items()}):
                self.assertIsNone(
                    strategy.unproven_cheap_reraise_call(
                        3245, 12650, 500, dict(KJ, **extra)
                    )
                )

    def test_a_nit_still_folds(self):
        action, _, _ = strategy.preflop(
            ["Ks", "Js"], 3245, 500, "SB", 5, 12650, dict(KJ, villain="nit")
        )
        self.assertEqual(action, "fold")


if __name__ == "__main__":
    unittest.main()
