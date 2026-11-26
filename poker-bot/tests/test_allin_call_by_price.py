"""Agreed all-in calls, including the 2026-11-10 journal decisions."""

import unittest
from copy import deepcopy
from types import SimpleNamespace
from unittest import mock

from pokerbot.adapters.vision import layout, table
from pokerbot.engine import tracking
from pokerbot.engine.state import SessionState
from pokerbot.poker import strategy


class AllinCallTests(unittest.TestCase):
    def setUp(self):
        self.session = SessionState()

    def pre(self, hole=("9s", "9h"), call=55150, pot=133500, pos="BTN", **changes):
        ctx = dict(villain_allin=True, hero_covers=True, live_behind=1, aggressor=True)
        ctx.update(changes)
        return strategy.preflop(list(hole), call, 5000, pos, 5, pot, ctx)

    def test_real_99(self):
        self.assertEqual(self.pre()[0], "call")
        self.assertIn("vs allin price29%", self.pre()[1])

    def test_real_88_live_behind(self):
        # BL still has cards and 194K: 28.45% uses the 40% range, excluding 88.
        self.assertEqual(self.pre(("8h", "8c"), 60250, 151500, pos="BB")[0], "fold")
        self.assertEqual(
            self.pre(("8h", "8c"), 60250, 151500, pos="BB", live_behind=0)[0], "call"
        )

    def test_pre_guards_preserve_old_decision(self):
        for changes in (
            {"villain": "nit"},
            {"villain_allin": False},
            {"hero_covers": False},
        ):
            self.assertEqual(self.pre(**changes)[0], "fold")
        for hole in [("9c", "5s"), ("Kd", "2s"), ("5c", "5s")]:
            self.assertEqual(self.pre(hole)[0], "fold")

    def test_premiums_keep_isolation_with_live_players_behind(self):
        for hole in (
            ("Ah", "Ad"),
            ("Kh", "Kd"),
            ("Qh", "Qd"),
            ("Ah", "Kh"),
            ("Ah", "Kd"),
        ):
            for aggressor in (False, True):
                for live in (1, 2):
                    with self.subTest(hole=hole, aggressor=aggressor, live=live):
                        ctx = dict(live_behind=live, aggressor=aggressor, eff=300000)
                        result = self.pre(hole, 20000, 80000, **ctx)
                        self.assertEqual(result[0], "raise")
                        self.assertIn("4bet" if aggressor else "3bet", result[1])
                        not_allin = self.pre(
                            hole, 20000, 80000, villain_allin=False, **ctx
                        )
                        # Agreed 2026-11-18: re-raised AA/KK shove unless the villain is all-in.
                        if aggressor and hole[0][0] == hole[1][0] in "AK":
                            self.assertEqual(not_allin[0], "allin")
                            self.assertIn("vs reraise shove", not_allin[1])
                        else:
                            self.assertEqual(result, not_allin)

    def test_premium_calls_by_allin_price_without_live_players_behind(self):
        result = self.pre(("Ah", "Ad"), 20000, 80000, live_behind=0, eff=300000)
        self.assertEqual(result[0], "call")
        self.assertIn("vs allin price20%", result[1])

    def test_premium_with_live_players_keeps_old_big_raise_call(self):
        result = self.pre(("Ah", "Ad"), 80000, 320000, live_behind=2, eff=400000)
        self.assertEqual(result[0], "call")
        self.assertIn("vs big raise", result[1])
        self.assertNotIn("vs allin", result[1])

    def test_inclusive_boundaries_and_tightening(self):
        for call, pot, hole in [
            (25, 75, ("As", "2s")),
            (33, 67, ("As", "9h")),
            (40, 60, ("As", "Jh")),
        ]:
            self.assertEqual(self.pre(hole, call, pot, live_behind=0)[0], "call")
        self.assertNotIn("vs allin", self.pre(("As", "Jh"), 41, 59, live_behind=0)[1])
        self.assertNotIn("vs allin", self.pre(("As", "Jh"), 40, 60)[1])

    def post(self, hole=("Ad", "Jh"), call=46900, pot=106500, **changes):
        ctx = dict(
            villain_allin=True,
            hero_covers=True,
            villain="station",
            eff_low=45346,
            bb=5000,
        )
        ctx.update(changes)
        return strategy.postflop(
            list(hole), ["Jc", "2h", "8h"], call, pot, False, 1, ctx
        )

    def test_real_aj(self):
        # 0b30ebf1a47d:47 / seq45: no delivered flop bet before TL's shove.
        self.assertEqual(self.post()[0], "call")
        self.assertIn("vs allin price31%", self.post()[1])

    def test_post_shove_after_delivered_bet_calls_by_price_except_reg(self):
        # Since 2026-11-26 a shove over our bet is called by price up to 33% (allin_raise_pair_call);
        # a regular keeps the old fold, and an unproven all-in is still a deep raise.
        for villain in ("station", "reg", "maniac", None):
            with self.subTest(villain=villain):
                ctx = dict(villain=villain, bet_delivered_this_street=True)
                # The 2026-11-26 call needs our stack to cover the uncapped debt and every
                # opponent's profile (review 2026-11-26).
                result = self.post(
                    hero_stack_low=100000,
                    owed_high=46900,
                    raise_allin_kinds={"TL": villain},
                    **ctx,
                )
                deep = self.post(villain_allin=False, **ctx)
                self.assertEqual(deep[0], "fold")
                if villain == "reg":
                    self.assertEqual(result, deep)
                    self.assertIn("raised by reg", result[1])
                else:
                    self.assertEqual(result[0], "call")
                    self.assertIn("allin raise call price31%", result[1])
                if villain == "station":
                    self.assertIn("raised by station", deep[1])

    def test_post_donk_and_shove_after_check_keep_allin_call(self):
        for raised in (False, True):
            with self.subTest(raised_this_street=raised):
                # A cancelled panel marks an attempt, not a delivered bet.
                result = self.post(
                    bet_delivered_this_street=False, raised_this_street=raised
                )
                self.assertEqual(result[0], "call")
                self.assertIn("vs allin price31%", result[1])

    def test_post_guards(self):
        for changes in (
            {"villain": "nit"},
            {"villain_allin": False},
            {"hero_covers": False},
        ):
            self.assertEqual(self.post(**changes)[0], "fold")
        self.assertEqual(self.post(("8c", "7s"))[0], "fold")
        self.assertEqual(self.post(call=60000, pot=106500)[0], "fold")

    def test_context_same_fake_frame(self):
        frame = SimpleNamespace()
        raw = {
            "ME": dict(stack=259000, stack_step=1000, bet=0),
            "TL": dict(cards=True, badge="allin", stack=11, bet=46900),
            "BL": dict(cards=True, badge=None, stack=194000, bet=0),
        }
        frame._bot_call_seats = raw
        ctx = tracking.allin_call_context(self.session, frame, 46900, 5000)
        self.assertEqual(
            ctx,
            dict(
                villain_allin=True,
                hero_covers=True,
                live_behind=1,
                allin_badge_max=True,
                single_raise=True,
                owed_high=46900,
                owed_low=46900,
                top_bet_high=46900,
                other_bets_low=0,
                hero_stack_conflict=False,
                amount_conflict=False,
                owed_from_label=False,
            ),
        )
        self.assertFalse(
            tracking.allin_call_context(self.session, SimpleNamespace(), 46900, 5000)[
                "villain_allin"
            ]
        )
        for stack in (5000, None):
            raw["TL"]["stack"] = stack
            self.assertEqual(
                tracking.allin_call_context(self.session, frame, 46900, 5000)[
                    "villain_allin"
                ],
                stack is None,
            )
        for stack, step in [(46900, 1), (None, 1), (259000, 10000)]:
            raw["ME"].update(stack=stack, stack_step=step)
            self.assertFalse(
                tracking.allin_call_context(self.session, frame, 46900, 5000)[
                    "hero_covers"
                ]
            )

    def test_weak_kicker_profiles_and_overpair(self):
        for villain in ("station", "maniac", None):
            self.assertIn("vs allin", self.post(("Jd", "9h"), villain=villain)[1])
        for villain in ("nit", "reg"):
            self.assertNotIn("vs allin", self.post(("Jd", "9h"), villain=villain)[1])
        self.assertIn("vs allin", self.post(("Qd", "Qh"), villain="reg")[1])

    def test_context_price_leader_badge_and_hero_conflict(self):
        raw = {
            "ME": dict(stack=235000, stack_step=1000, bet=24900),
            "TR": dict(cards=True, badge="allin", stack=None, bet=80000),
            "BL": dict(cards=True, badge=None, stack=43000, bet=24900),
        }
        frame = SimpleNamespace(_bot_call_seats=raw)
        self.assertTrue(
            tracking.allin_call_context(self.session, frame, 55150, 5000)["hero_covers"]
        )
        frame._bot_call_conflicts = ["ME:stack:display_mismatch"]
        self.assertFalse(
            tracking.allin_call_context(self.session, frame, 55150, 5000)["hero_covers"]
        )
        raw["TR"]["badge"] = None
        self.assertFalse(tracking.allin_call_values(raw, 55150, 5000)["villain_allin"])
        raw["TR"]["badge"] = "allin"
        raw["BL"]["bet"] = 90000
        self.assertFalse(tracking.allin_call_values(raw, 55150, 5000)["villain_allin"])

    def test_absent_range_keeps_old_raise_and_invalid_price(self):
        result = self.pre(("As", "Ah"), 5000, 12450, villain_allin=False)
        self.assertEqual(result[0], "raise")
        for pot in (None, 0):
            # Unknown pots use the normal preflop sizing contract (zero proven limpers).
            self.assertNotIn("vs allin", self.pre(pot=pot or 0)[1])

    def test_real_trash_decisions(self):
        # d799b990b6ae:50 and :41, respectively.
        self.assertEqual(self.pre(("9c", "5s"), 95005, 111500, pos="BB")[0], "fold")
        self.assertEqual(self.pre(("Kd", "2s"), 79905, 94850, pos="SB")[0], "fold")

    def test_context_closed_caller_and_unknown_response(self):
        raw = {
            "ME": dict(stack=235000, stack_step=1000, bet=24900),
            "TR": dict(cards=True, badge="allin", stack=None, bet=80000),
            "BL": dict(cards=True, badge=None, stack=43000, bet=80000),
        }
        self.assertEqual(tracking.allin_call_values(raw, 55150, 5000)["live_behind"], 0)
        raw["BL"]["bet"] = None
        self.assertEqual(tracking.allin_call_values(raw, 55150, 5000)["live_behind"], 1)
        self.assertFalse(tracking.allin_call_values(raw, 55150, 5000)["villain_allin"])

    def test_rounded_shover_keeps_confirmed_nit_exclusion(self):
        # 99 BTN at 29.23% must keep the old Fold against a known nit even
        # though the rounded 80K bet stays inexact; its disjoint interval now selects the nit.
        raw = {
            "ME": dict(stack=235000, stack_step=1000, bet=24900),
            "TR": dict(
                cards=True,
                badge="allin",
                stack=None,
                bet=80000,
                bet_exact=False,
                bet_step=100,
                label="tight-player",
            ),
            "BL": dict(cards=True, badge=None, stack=43000, bet=24900),
        }
        self.session.players["label:tight-player"] = dict(vpip=1, vpip_hands=20)
        self.session.history = SimpleNamespace(
            key=0,
            hand=SimpleNamespace(
                profile_ids={"TR": "label:tight-player"},
                pot_ledger=SimpleNamespace(permanent=set(), participant_resets=0),
            ),
        )
        frame = SimpleNamespace(_bot_call_seats=raw)
        with (
            mock.patch.object(table, "table_layout", return_value=layout.SEATS_5),
            mock.patch.object(table, "read_seats", return_value=deepcopy(raw)),
            mock.patch.object(table, "in_hand_seats", return_value=["TR", "BL"]),
        ):
            _, info, opponents, _ = tracking.table_context(self.session, frame, [])
        self.assertIsNone(info["TR"]["bet"])
        villain = tracking.villain_kind(self.session, [], info, opponents)
        self.assertEqual(villain, "nit")
        ctx = tracking.allin_call_context(self.session, frame, 55150, 5000)
        self.assertEqual(self.pre(villain=villain, **ctx)[0], "fold")

    def test_mixed_precision_shovers_keep_possible_maximum_nit_excluded(self):
        # The nit's actual 80050 prints as 80K while another shove reads 80040.
        # Its 79950..80099 interval can still set the price for the 99 BTN hand.
        self.session.players["label:tight-player"] = dict(vpip=1, vpip_hands=20)
        self.session.history = SimpleNamespace(
            key=0,
            hand=SimpleNamespace(
                profile_ids={"TR": "label:tight-player"},
                pot_ledger=SimpleNamespace(permanent=set(), participant_resets=0),
            ),
        )
        for other_bet, other_step, expected in (
            (80040, 1, "fold"),
            (80099, 1, "fold"),
            (80100, 1, "call"),
            (80100, 100, "fold"),
        ):
            with self.subTest(other_bet=other_bet, other_step=other_step):
                raw = {
                    "ME": dict(stack=235000, stack_step=1000, bet=24900),
                    "TR": dict(
                        cards=True,
                        badge="allin",
                        stack=None,
                        bet=80000,
                        bet_step=100,
                        bet_exact=False,
                        label="tight-player",
                    ),
                    "BL": dict(
                        cards=True,
                        badge="allin",
                        stack=None,
                        bet=other_bet,
                        bet_step=other_step,
                        bet_exact=other_step == 1,
                    ),
                }
                frame = SimpleNamespace(_bot_call_seats=raw)
                with (
                    mock.patch.object(
                        table, "table_layout", return_value=layout.SEATS_5
                    ),
                    mock.patch.object(table, "read_seats", return_value=deepcopy(raw)),
                    mock.patch.object(
                        table, "in_hand_seats", return_value=["TR", "BL"]
                    ),
                ):
                    _, info, opponents, _ = tracking.table_context(
                        self.session, frame, []
                    )
                villain = tracking.villain_kind(self.session, [], info, opponents)
                self.assertIsNone(villain)
                ctx = tracking.allin_call_context(self.session, frame, 55150, 5000)
                self.assertEqual(self.pre(villain=villain, **ctx)[0], expected)

    def test_equal_rounded_bets_leave_live_response(self):
        # A short shove to 90040 and a live player's 90000 both print 90K.
        raw = {
            "ME": dict(stack=235000, stack_step=1000, bet=24900),
            "TR": dict(
                cards=True,
                badge="allin",
                stack=None,
                bet=90000,
                bet_step=100,
                bet_exact=False,
            ),
            "BL": dict(
                cards=True,
                badge=None,
                stack=43000,
                bet=90000,
                bet_step=100,
                bet_exact=False,
            ),
        }
        ctx = tracking.allin_call_values(raw, 65040, 5000)
        self.assertTrue(ctx["villain_allin"])
        self.assertEqual(self.pre(("Ks", "Ts"), 65040, 230000, **ctx)[0], "fold")
        self.assertEqual(ctx["live_behind"], 1)

    def test_shover_profile_requires_its_current_confirmed_label(self):
        self.session.players["label:tight-player"] = dict(vpip=1, vpip_hands=20)
        raw = {
            "ME": dict(stack=235000, bet=24900),
            "TR": dict(
                cards=True,
                badge="allin",
                stack=None,
                bet=80000,
                bet_exact=False,
                bet_step=100,
                label="tight-player",
            ),
            "BL": dict(cards=True, badge=None, stack=43000, bet=24900),
        }
        for profile_id, other_label, permitted in (
            ("label:tight-player", None, False),
            ("label:previous-player", None, True),
            ("label:tight-player", "tight-player", True),
        ):
            with self.subTest(profile_id=profile_id, other_label=other_label):
                self.session.history = SimpleNamespace(
                    key=0, hand=SimpleNamespace(profile_ids={"TR": profile_id})
                )
                raw["BL"]["label"] = other_label
                ctx = tracking.allin_call_context(
                    self.session, SimpleNamespace(_bot_call_seats=raw), 55150, 5000
                )
                self.assertEqual(ctx["villain_allin"], permitted)

    def test_nit_elsewhere_does_not_replace_shover_profile(self):
        self.session.players["label:tight-player"] = dict(vpip=1, vpip_hands=20)
        raw = {
            "ME": dict(stack=235000, bet=24900),
            "TR": dict(cards=True, badge="allin", stack=None, bet=80000),
            "BL": dict(
                cards=True,
                badge=None,
                stack=43000,
                bet=24900,
                label="tight-player",
            ),
        }
        frame = SimpleNamespace(_bot_call_seats=raw)
        self.assertTrue(
            tracking.allin_call_context(self.session, frame, 55150, 5000)[
                "villain_allin"
            ]
        )
        raw["BL"].update(badge="allin", stack=None)
        self.assertTrue(
            tracking.allin_call_context(self.session, frame, 55150, 5000)[
                "villain_allin"
            ]
        )
        raw["BL"]["bet"] = 80000
        self.assertFalse(
            tracking.allin_call_context(self.session, frame, 55150, 5000)[
                "villain_allin"
            ]
        )

    def test_live_response_uses_interval_endpoints(self):
        raw = {
            "ME": dict(stack=235000, bet=24900),
            "TR": dict(cards=True, badge="allin", stack=None),
            "BL": dict(cards=True, badge=None, stack=43000),
        }
        for shover_bet, shover_step, other_bet, other_step, live in (
            (90000, 1, 90000, 1, 0),
            (90040, 1, 90000, 1, 1),
            (90040, 1, 90040, 1, 0),
            (90040, 1, 90000, 100, 1),
            (90000, 100, 90000, 1, 1),
            (90000, 100, 90098, 1, 1),
            (90000, 100, 90099, 1, 0),
            (90000, 100, 90000, 0, 1),
        ):
            with self.subTest(
                shover=(shover_bet, shover_step), other=(other_bet, other_step)
            ):
                raw["TR"].update(bet=shover_bet, bet_step=shover_step)
                raw["BL"].update(bet=other_bet, bet_step=other_step)
                self.assertEqual(
                    tracking.allin_call_values(raw, 65040, 5000)["live_behind"], live
                )
