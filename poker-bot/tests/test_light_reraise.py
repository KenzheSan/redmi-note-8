"""Light re-raises of our unlimped open are called wider heads-up (agreed with the user 2026-11-16).

7-16 Nov we folded 77 of 97 3-bets of our raises (79%), and 9 of the 16 3-bets shown 13-16 Nov were
junk. On top of cheap_reraise_call (14.11): TT/JJ call up to 40% with at most one player behind, and
AQ/AJs/KQs after the re-raiser with nobody behind up to 35%. Nobody may have called the re-raise and
our raise must be a proven open without limpers (review 2026-11-16). Replay: of 11 such folds only
KQs CO 11.11 14:12 changes; three are cheap_reraise_call calls since 14.11, the rest lack the depth,
the price or the position. bb = 100, our open 300; pots are the ones history() rebuilds."""

import unittest

from pokerbot.poker import preflop, session_report
from tests.test_preflop_5max import history


def reraise(hole, pos, raiser, to, blinds, live_behind=0, opponents=None, **ctx):
    """`blinds` is the posted blinds the re-raiser did not cover, so pot = blinds + 300 + to."""
    stacks = ctx.pop("stacks", {raiser: 60000})
    events = ctx.pop("events", None) or history(
        pos, [("ME", 300), (raiser, to)], stacks=stacks
    )
    context = dict(
        aggressor=True,
        eff=ctx.pop("eff", 60000),
        live_behind=live_behind,
        opponents=live_behind + 1 if opponents is None else opponents,
        history_events=events,
    )
    context.update(ctx)
    return preflop.preflop(hole, to - 300, 100, pos, 5, blinds + 300 + to, context)


class TestLightReraise(unittest.TestCase):
    def test_real_kqs_fold_in_position_now_calls(self):
        action, why, _ = reraise(["Kh", "Qh"], "CO", "TL", 1000, 100)
        self.assertEqual(action, "call")
        self.assertIn("vs light reraise price33%", why)

    def test_broadway_window_limits(self):
        self.assertEqual(reraise(["Ah", "Qd"], "BTN", "TL", 1000, 50)[0], "call")
        self.assertEqual(reraise(["Ah", "Qd"], "BTN", "TL", 1100, 50)[0], "fold")
        self.assertEqual(reraise(["Ah", "Qd"], "MP", "BL", 1000, 150)[0], "fold")
        self.assertEqual(
            reraise(["Ah", "Qd"], "BTN", "TL", 1000, 50, live_behind=1)[0], "fold"
        )
        self.assertEqual(reraise(["Kh", "Jh"], "BTN", "TL", 1000, 50)[0], "fold")

    def test_pairs_with_one_player_behind_up_to_forty_percent(self):
        for to, expected in ((1300, "call"), (1800, "call"), (1900, "fold")):
            with self.subTest(to=to):
                action, why, _ = reraise(
                    ["Jh", "Jd"], "MP", "BL", to, 150, live_behind=1
                )
                self.assertEqual(action, expected)
                if expected == "call":
                    self.assertIn("vs light reraise", why)
        self.assertEqual(
            reraise(["Jh", "Jd"], "MP", "BL", 1300, 150, live_behind=2)[0], "fold"
        )

    def test_a_called_reraise_is_no_light_reraise(self):
        action, _, _ = reraise(["Ah", "Qd"], "BTN", "TL", 1000, 50, opponents=2)
        self.assertEqual(action, "fold")

    def test_a_limp_reraise_is_no_light_reraise(self):
        events = history("BTN", [("ME", 300), ("TL", 1000)], stacks={"TL": 60000})
        events[0]["seats"]["TR"]["bet"] = 100
        self.assertEqual(
            reraise(["Ah", "Qd"], "BTN", "TL", 1000, 50, events=events)[0], "fold"
        )

    def test_nits_and_four_bets_keep_folding(self):
        self.assertEqual(
            reraise(["Ah", "Qd"], "BTN", "TL", 1000, 50, villain="nit")[0], "fold"
        )
        events = history("BTN", [("TR", 300), ("ME", 900), ("TL", 2000)])
        ctx = dict(
            aggressor=True, eff=50000, live_behind=0, opponents=1, history_events=events
        )
        self.assertEqual(
            preflop.preflop(["Th", "Td"], 1100, 100, "BTN", 5, 3050, ctx)[0], "fold"
        )

    def test_the_session_report_names_the_rule(self):
        event = dict(street="preflop", why="KQs CO vs light reraise price33%")
        self.assertEqual(
            session_report._decision_reason(event),
            "колл лёгкого 3-бета нашего открытия",
        )


if __name__ == "__main__":
    unittest.main()
