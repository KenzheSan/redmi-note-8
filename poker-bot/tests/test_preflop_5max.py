"""5-max preflop agreed with the user on 2026-10-26: positional opens, value 3-bets, no 3-bet bluffs."""

import unittest

from pokerbot.poker import ranges
from pokerbot.poker import strategy as st
from tests.test_strategy import combos

BB = 10


def act(hole, call, pos, pot, **ctx):
    """Preflop on a 5-seat table at blinds 5/10."""
    return st.preflop(hole, call, BB, pos, 5, pot, ctx)


class TestOpens(unittest.TestCase):
    def test_range_sizes(self):
        for pos, pct in (("MP", 16.4), ("CO", 24.6), ("BTN", 33.9), ("SB", 24.3)):
            with self.subTest(pos=pos):
                self.assertAlmostEqual(
                    combos(ranges.OPEN_5MAX[pos]) / 1326 * 100, pct, delta=0.1
                )

    def test_each_position_opens_its_own_range(self):
        for pos, hole, expected in (
            ("MP", ["6c", "6d"], "fold"),  # 22--66 excluded by the user on 2026-11-09
            ("MP", ["Ah", "5h"], "raise"),
            ("MP", ["Kd", "Jc"], "raise"),
            ("MP", ["Ad", "Tc"], "raise"),  # 17:57 ATo MP folded unopened
            ("MP", ["Ad", "9c"], "fold"),
            ("CO", ["Ah", "8s"], "raise"),  # 17:50 / 18:04 A8o CO folded
            ("CO", ["Kh", "8h"], "raise"),  # 18:12 K8s CO folded
            ("CO", ["Kd", "7d"], "fold"),
            ("CO", ["Ah", "2h"], "raise"),
            ("CO", ["Qd", "Tc"], "raise"),
            ("CO", ["8h", "7h"], "raise"),
            ("CO", ["7h", "6h"], "fold"),
            ("BTN", ["Kh", "8h"], "raise"),
            ("BTN", ["Ad", "8c"], "raise"),
            ("BTN", ["Kd", "9c"], "raise"),
            ("BTN", ["9s", "8d"], "raise"),  # BTN widened to ~34% (2026-10-26)
            ("BTN", ["Ad", "6s"], "raise"),  # 18:10 A6o BTN folded
            ("BTN", ["Tc", "8s"], "raise"),  # 17:50 T8o BTN folded
            ("BTN", ["9d", "7s"], "fold"),
            ("BTN", ["5h", "4h"], "fold"),
            ("SB", ["Ad", "8c"], "raise"),
            ("SB", ["Qh", "8h"], "fold"),
        ):
            with self.subTest(pos=pos, hole=hole):
                self.assertEqual(act(hole, 10, pos, 15)[0], expected)

    def test_open_size_is_unchanged(self):
        self.assertEqual(act(["7c", "7d"], 10, "MP", 15), ("raise", "77 MP", 30))

    def test_isolation_is_one_step_tighter(self):
        # One limper (pot 25): BTN isolates with the CO range, CO and SB with the MP range.
        self.assertEqual(act(["Ah", "9d"], 10, "BTN", 25), ("raise", "A9o BTN", 50))
        self.assertEqual(act(["Kh", "8h"], 10, "BTN", 25)[0], "fold")
        self.assertEqual(act(["Qd", "Tc"], 10, "CO", 25)[0], "fold")
        self.assertEqual(act(["7c", "7d"], 10, "CO", 25)[0], "raise")
        self.assertEqual(act(["Ad", "8c"], 5, "SB", 25)[0], "fold")

    def test_big_blind_raises_limpers_with_the_mp_range(self):
        self.assertEqual(act(["7c", "7d"], 0, "BB", 30)[0], "raise")
        self.assertEqual(act(["6c", "6d"], 0, "BB", 30)[0], "check")
        self.assertEqual(act(["Kh", "9h"], 0, "BB", 30)[0], "check")


class TestVsRaise(unittest.TestCase):
    def test_value_3bets_and_sizes(self):
        # A 3bb open: BTN calls 30 and 3-bets x3; the blinds (posted 5 / 10) 3-bet x4.
        self.assertEqual(act(["Qh", "Qd"], 30, "BTN", 45), ("raise", "QQ BTN 3bet", 90))
        self.assertEqual(act(["Ah", "Kd"], 25, "SB", 45), ("raise", "AKo SB 3bet", 120))
        # TT/JJ call a raise since 2026-11-18 (the pool shoves over our 3-bet).
        self.assertEqual(act(["Jh", "Jd"], 20, "BB", 45), ("call", "JJ BB", 0))
        self.assertEqual(act(["Ah", "Qh"], 30, "BTN", 45)[0], "raise")
        # Against an unknown raiser CO 3-bets them for value too (agreed 2026-11-07); a regular gets a call.
        # JJ calls since 2026-11-18, except against a maniac.
        self.assertEqual(act(["Jh", "Jd"], 30, "CO", 45)[0], "call")
        maniac = st.preflop(["Jh", "Jd"], 30, 10, "CO", 5, 45, {"villain": "maniac"})
        self.assertEqual(maniac[:2], ("raise", "JJ CO 3bet vs maniac"))
        self.assertEqual(act(["Ah", "Qh"], 30, "CO", 45)[0], "raise")
        reg = st.preflop(["Jh", "Jd"], 30, 10, "CO", 5, 45, {"villain": "reg"})
        self.assertEqual(reg[0], "call")

    def test_calls_in_position(self):
        for hole, expected in (
            (["Ah", "Jd"], "call"),
            (["Th", "9h"], "call"),
            (["Ah", "9h"], "fold"),
            (["Kd", "Tc"], "fold"),
        ):
            with self.subTest(hole=hole):
                self.assertEqual(act(hole, 30, "BTN", 45)[0], expected)

    def test_small_blind_calls_tight(self):
        # TT and AJs call an unknown raiser since 2026-11-18 (AJs 3-bet 2026-11-07..18), and a regular.
        for hole, expected in ((["Th", "Td"], "call"), (["Ah", "Jh"], "call")):
            self.assertEqual(act(hole, 25, "SB", 45)[0], expected)
            self.assertEqual(
                st.preflop(hole, 25, 10, "SB", 5, 45, {"villain": "reg"})[0], "call"
            )
        self.assertEqual(act(["Kh", "Jh"], 25, "SB", 45)[0], "fold")
        self.assertEqual(act(["5h", "5d"], 25, "SB", 45)[0], "fold")

    def test_big_blind_defends_by_raise_size(self):
        # Up to 2.5bb: the wide defence; a 3bb raise: the 15% range.
        self.assertEqual(act(["Kh", "9h"], 10, "BB", 35)[0], "call")
        self.assertEqual(act(["Kh", "9h"], 20, "BB", 45)[0], "fold")
        self.assertEqual(act(["Kh", "Th"], 20, "BB", 45)[0], "call")
        self.assertEqual(act(["9h", "8h"], 20, "BB", 45)[0], "call")

    def test_small_pairs_stay_excluded_against_raises_even_with_implied_odds(self):
        # The new limp window does not permit set-mining against a raise.
        self.assertEqual(act(["5h", "5d"], 40, "BTN", 55)[0], "fold")
        self.assertEqual(act(["5h", "5d"], 40, "BTN", 55, eff=600)[0], "fold")
        self.assertEqual(act(["5h", "5d"], 40, "BTN", 55, eff=599)[0], "fold")
        self.assertEqual(act(["5h", "5d"], 30, "BTN", 45)[0], "fold")

    def test_big_raises_still_fold_except_premiums(self):
        # TT/JJ call a raise up to 10bb (agreed 2026-11-21), above it they fold.
        self.assertEqual(
            act(
                ["Jh", "Jd"],
                60,
                "BTN",
                75,
                single_raise=True,
                top_bet_high=60,
                other_bets_low=15,
            )[0],
            "call",
        )
        self.assertEqual(
            act(["Jh", "Jd"], 60, "BTN", 75)[0], "fold"
        )  # unproven single raise
        self.assertEqual(act(["Jh", "Jd"], 110, "BTN", 125)[0], "fold")
        self.assertEqual(act(["9h", "9d"], 60, "BTN", 75)[0], "fold")
        self.assertEqual(act(["Kh", "Kd"], 60, "BTN", 75)[0], "raise")


class TestVs3Bet(unittest.TestCase):
    def test_jj_tt_aqs_call_a_3bet_in_position(self):
        for hole in (["Jh", "Jd"], ["Th", "Td"], ["Ah", "Qh"]):
            with self.subTest(hole=hole):
                self.assertEqual(act(hole, 60, "BTN", 135, aggressor=True)[0], "call")
                self.assertEqual(act(hole, 60, "MP", 135, aggressor=True)[0], "fold")
        self.assertEqual(act(["Ah", "Jh"], 60, "BTN", 135, aggressor=True)[0], "fold")
        # Above 10bb even JJ folds; premiums keep the 4-bet.
        self.assertEqual(act(["Jh", "Jd"], 110, "BTN", 185, aggressor=True)[0], "fold")
        self.assertEqual(act(["Ah", "Kd"], 60, "BTN", 135, aggressor=True)[0], "raise")


# Clockwise seats; postflop order runs from the seat left of the dealer.
SEATS = ["TL", "TR", "BR", "ME", "BL"]
# Dealer per our position. MP: TR SB, BR BB, BL CO, TL BTN. CO: TL SB, TR BB, BR MP, BL BTN.
# BTN: BL SB, TL BB, TR MP, BR CO.
DEALER = {"MP": "TL", "CO": "BL", "BTN": "ME"}


def history(pos, raises, stacks=None, badge=None):
    """Blinds, then each (seat, to) raise with its frame; bb = 100, everyone 20000 deep."""
    dealer = DEALER[pos]
    order = SEATS[SEATS.index(dealer) + 1 :] + SEATS[: SEATS.index(dealer) + 1]
    bets = {n: 0 for n in SEATS}
    bets[order[0]], bets[order[1]] = 50, 100
    stacks = dict({n: 20000 for n in SEATS}, **(stacks or {}))

    def snapshot(frame):
        seats = {
            n: dict(bet=bets[n], bet_step=1, cards=True, stack=stacks[n], stack_step=1)
            for n in SEATS
        }
        if badge:
            seats[badge]["badge"] = "allin"
        return dict(
            type="snapshot",
            street="preflop",
            frame=frame,
            board=[],
            dealer=dealer,
            seat_order=SEATS,
            seats=seats,
        )

    events = [snapshot(1)]
    for frame, (seat, to) in enumerate(raises, start=2):
        events.append(
            dict(
                type="action",
                street="preflop",
                frame=frame,
                seat=seat,
                action="raise",
                to=to,
                certainty="inferred",
            )
        )
        bets[seat] = to
        events.append(snapshot(frame))
    return events


class TestCheapReraise(unittest.TestCase):
    """Agreed 2026-11-14: a proven re-raise of our open is called by its price (bb = 100)."""

    def reraise(self, hole, pos, raises, call, pot, eff=20000, events=None, **ctx):
        context = dict(
            aggressor=True,
            eff=eff,
            live_behind=0,
            history_events=history(pos, raises) if events is None else events,
        )
        context.update(ctx)
        return st.preflop(hole, call, 100, pos, 5, pot, context)

    def test_live_folds_now_call(self):
        # Real folds 7-13 Nov: (hole, seat, re-raiser, our open, his total, pot).
        for hole, pos, raiser, opened, to, pot in (
            (["Jh", "Jd"], "MP", "BL", 300, 500, 1650),  # 11.11 10:27, 11%
            (["Kh", "Qd"], "BTN", "TL", 300, 500, 1300),  # 13.11 23:33, 13%
            (["Ah", "Th"], "CO", "TL", 500, 900, 2490),  # 13.11 21:19, 14%
            (["Kh", "Qh"], "MP", "BL", 300, 750, 2630),  # 13.11 23:25, 15%
            (["Ah", "Qd"], "CO", "BL", 300, 1050, 2430),  # 07.11 23:36, 24%
        ):
            with self.subTest(hole=hole):
                action, why, _ = self.reraise(
                    hole, pos, [("ME", opened), (raiser, to)], to - opened, pot
                )
                self.assertEqual(action, "call")
                self.assertIn("vs cheap reraise", why)

    def test_price_tiers(self):
        # Our open 300, the re-raise to 720: a 420 call.
        cases = (
            (["Ah", "6h"], "CO", "BL", 1900, "call"),  # 18%: any hand we opened
            (["Ah", "6h"], "CO", "BL", 1070, "fold"),  # 28%: not the strong part
            (["Kh", "Jh"], "BTN", "TL", 1070, "call"),  # 28%: KJs after the big blind
            (["Kh", "Jh"], "MP", "BL", 1070, "fold"),  # 28%: KJs before the re-raiser
            (["Ah", "Qd"], "MP", "BL", 1070, "call"),  # 28%: AQo is the strong part
        )
        for hole, pos, raiser, pot, action in cases:
            with self.subTest(hole=hole, pos=pos, pot=pot):
                self.assertEqual(
                    self.reraise(hole, pos, [("ME", 300), (raiser, 720)], 420, pot)[0],
                    action,
                )

    def test_position_is_relative_to_the_re_raiser(self):
        # Review 14.11: CO facing the button's re-raise plays out of position.
        self.assertEqual(
            self.reraise(["Kh", "Jh"], "CO", [("ME", 300), ("TL", 720)], 420, 1070)[0],
            "call",  # TL is the small blind: we act after it
        )
        self.assertEqual(
            self.reraise(["Kh", "Jh"], "CO", [("ME", 300), ("BL", 720)], 420, 1070)[0],
            "fold",  # BL is the button: it acts after us
        )

    def test_tens_and_jacks_call_up_to_forty_percent(self):
        raises = [("ME", 300), ("BL", 1300)]
        self.assertEqual(
            self.reraise(["Th", "Td"], "MP", raises, 1000, 1860)[0], "call"
        )
        self.assertEqual(
            self.reraise(["Th", "Td"], "MP", raises, 1000, 1300)[0], "fold"
        )

    def test_players_behind_make_it_one_tier_stricter(self):
        raises = [("ME", 300), ("BL", 720)]
        # 18%: any opened hand alone, the strong part only with someone still to act.
        self.assertEqual(self.reraise(["Ah", "6h"], "MP", raises, 420, 1900)[0], "call")
        self.assertEqual(
            self.reraise(["Ah", "6h"], "MP", raises, 420, 1900, live_behind=1)[0],
            "fold",
        )
        self.assertEqual(
            self.reraise(["Ah", "Qd"], "MP", raises, 420, 1900, live_behind=1)[0],
            "call",
        )

    def test_four_bet_after_our_three_bet_keeps_the_old_fold(self):
        # Review 14.11: our 3-bet to 900 faced a 4-bet to 2000 at 27%.
        events = history("BTN", [("TR", 300), ("ME", 900), ("TR", 2000)])
        for hole in (["Ah", "Jh"], ["Kh", "Qh"], ["Ah", "Qd"], ["Th", "Td"]):
            with self.subTest(hole=hole):
                self.assertEqual(
                    self.reraise(
                        hole, "BTN", None, 1100, 3050, events=events, eff=50000
                    )[0],
                    "fold",
                )

    def test_cold_four_bet_after_another_three_bet_keeps_the_old_fold(self):
        events = history("MP", [("ME", 300), ("BL", 900), ("TL", 2000)])
        self.assertEqual(
            self.reraise(
                ["Th", "Td"], "MP", None, 1700, 3350, events=events, eff=30000
            )[0],
            "fold",
        )

    def test_re_raiser_depth_and_all_in_are_proven(self):
        raises = [("ME", 300), ("BL", 500)]
        live = (["Kh", "Qd"], "MP", raises, 200, 1300)
        # A short re-raiser in a deep game: under 15 calls behind him.
        short = history("MP", raises, stacks={"BL": 2000})
        self.assertEqual(
            self.reraise(*live[:2], None, *live[3:], events=short)[0], "fold"
        )
        unread = history("MP", raises, stacks={"BL": None})
        self.assertEqual(
            self.reraise(*live[:2], None, *live[3:], events=unread)[0], "fold"
        )
        allin = history("MP", raises, badge="BL")
        self.assertEqual(
            self.reraise(*live[:2], None, *live[3:], events=allin)[0], "fold"
        )
        self.assertEqual(self.reraise(*live, eff=2000)[0], "fold")  # our own depth
        self.assertEqual(self.reraise(*live, eff=None)[0], "fold")  # unknown depth
        self.assertEqual(self.reraise(*live, eff=None, eff_low=20000)[0], "call")
        self.assertEqual(self.reraise(*live, eff=0, eff_low=20000)[0], "fold")
        self.assertEqual(self.reraise(*live, villain="nit")[0], "fold")
        # No journal at all: not even our own raise is shown, so the 2026-11-18 unproven call
        # (unproven_cheap_reraise_call) does not apply either.
        self.assertEqual(self.reraise(*live, events=())[0], "fold")

    def test_raiser_stack_hidden_after_the_raise_uses_the_last_read(self):
        # 11.11 10:27 JJ: TL read 185000 before raising to 25000, step 0 afterwards.
        events = history("MP", [("ME", 300), ("BL", 500)])
        for snapshot in events[-1:]:
            snapshot["seats"]["BL"].update(stack=19500, stack_step=0)
        self.assertEqual(
            self.reraise(["Kh", "Qd"], "MP", None, 200, 1300, events=events)[0], "call"
        )
        for snapshot in events:
            if snapshot["type"] == "snapshot":
                snapshot["seats"]["BL"].update(stack=None)
        self.assertEqual(
            self.reraise(["Kh", "Qd"], "MP", None, 200, 1300, events=events)[0], "fold"
        )

    def test_premiums_still_four_bet(self):
        # AA/KK shove a re-raise since 2026-11-18; QQ/AK keep the 4-bet.
        self.assertEqual(
            self.reraise(["Ah", "Ad"], "MP", [("ME", 300), ("BL", 500)], 200, 1300)[0],
            "allin",
        )
        self.assertEqual(
            self.reraise(["Qh", "Qd"], "MP", [("ME", 300), ("BL", 500)], 200, 1300)[0],
            "raise",
        )

    def test_decide_path_with_the_shown_total(self):
        # decide() passes the Call label as shown_call; the price uses the call increment.
        action, why, _ = st.decide(
            ["Jh", "Jd"],
            [],
            200,
            1650,
            100,
            "MP",
            5,
            True,
            1,
            dict(
                aggressor=True,
                eff=20000,
                live_behind=0,
                shown_call=500,
                history_events=history("MP", [("ME", 300), ("BL", 500)]),
            ),
        )
        self.assertEqual(action, "call")
        self.assertIn("vs cheap reraise price11%", why)


class TestOtherTablesKeepTheBlueChart(unittest.TestCase):
    def test_nine_seat_and_unknown_positions(self):
        self.assertEqual(st.preflop(["6c", "6d"], 10, BB, "CO", 9, 15)[0], "fold")
        self.assertEqual(st.preflop(["Ad", "Tc"], 10, BB, "MP", 9, 15)[0], "raise")
        self.assertEqual(act(["6c", "6d"], 10, None, 15)[0], "fold")


if __name__ == "__main__":
    unittest.main()
