"""Decision seats and range positions on the December audit hands."""

import unittest
from copy import deepcopy
from types import SimpleNamespace
from unittest import mock

from pokerbot.adapters.vision import layout, table
from pokerbot.engine import decision_context, range_diagnostics, tracking
from pokerbot.engine.state import HandState, SessionState
from pokerbot.poker import analysis, history, history_events, pots, strategy
from tests.test_history import frame, seat
from tests.test_sit_out_blinds import BLINDS, FIRST, observe

ORDER = [name for name, _, _ in layout.SEATS_5]


def session_for(hand):
    return SessionState(
        hand=HandState(history_id=1),
        history=SimpleNamespace(hand=hand, key=1, disabled=False, event=hand.record),
    )


def evaluate(session, board, call, visible):
    return decision_context.record_equity(
        session,
        SimpleNamespace(),
        session.history.hand.hole,
        board,
        call,
        layout.SEATS_5,
        None,
        {"shown_call": call},
        in_hand=visible,
    )


def read_seats(occupied, visible):
    screen = SimpleNamespace(px=lambda x, y: (71, 107, 141))
    with (
        mock.patch.object(table, "occupied", return_value=occupied),
        mock.patch.object(table, "card_strip_seats", return_value=visible),
        mock.patch.object(table, "action_badge", return_value=None),
    ):
        return table.read_history_seats([], layout.SEATS_5, screen, True)


class TestEquitySeats(unittest.TestCase):
    def test_qts_bettor_with_cards_survives_missing_avatar(self):
        hand = history.HandHistory("66127a33e409:54", ["Qh", "Th"])
        board = ["Qc", "9c", "7d"]
        raw = read_seats(["TL", "BR", "ME", "BL"], ["TL", "TR", "BL"])
        self.assertIn("TR", raw)
        self.assertTrue(raw["TR"]["cards"])
        self.assertIsNone(raw["TR"]["stack"])
        self.assertFalse(raw["BR"]["cards"])
        raw["BR"]["badge"] = "fold"
        raw["TR"].update(bet=None, bet_step=0, bet_exact=False)
        hand.observe(
            frame(raw, board=board, bb=1000, dealer="TL", pot=7500, seat_order=ORDER)
        )
        self.assertEqual(analysis.showdown_opponents(hand), ["BL", "TL", "TR"])

        session = session_for(hand)

        conflict, _, _ = evaluate(session, board, 2500, ["BR", "TL", "BL"])
        self.assertEqual(
            conflict["roster_conflict"],
            {"missing_from_model": ["BR"], "only_in_model": ["TR"]},
        )
        result, _, _ = evaluate(session, board, 2500, ["BL", "TR", "TL"])
        self.assertNotIn("roster_conflict", result)
        self.assertTrue(result["known"], result["reasons"])
        self.assertEqual(set(result["assumptions"]), {"BL", "TL", "TR"})
        self.assertEqual(hand.decision_ranges["opponents"], ["BL", "TL", "TR"])
        self.assertEqual(
            strategy.decide(
                hand.hole, board, 2500, 7495, 1000, opponents=3, ctx={"equity": result}
            )[0],
            "call",
        )

    def test_confirmed_all_in_is_part_of_the_expected_roster_without_card_backs(self):
        hand = history.HandHistory("66127a33e409:54", ["Qh", "Th"])
        board = ["Qc", "9c", "7d"]
        players = {name: seat(bet=1000) for name in ("ME", "TR", "BL")}
        players["TR"]["stack"] = 2500
        hand.observe(frame(players, bb=1000, pot=3000, seat_order=ORDER))
        players = {
            "ME": seat(),
            "TR": seat(stack=0, bet=2500, badge="allin"),
            "BL": seat(),
        }
        hand.observe(frame(players, board=board, bb=1000, pot=5500, seat_order=ORDER))
        players["TR"] = seat(stack=None, bet=2500, cards=False)
        hand.observe(frame(players, board=board, bb=1000, pot=5500, seat_order=ORDER))
        self.assertEqual(hand.pot_ledger.all_in, {"TR"})
        result, _, _ = evaluate(session_for(hand), board, 2500, ["BL"])
        self.assertEqual(set(result["assumptions"]), {"TR", "BL"})
        self.assertNotIn("roster_conflict", result)

    def test_ako_full_model_keeps_the_fold_to_822(self):
        hand = history.HandHistory("2f9258a62523:68", ["Ac", "Ks"])
        board = ["Js", "7c", "8s"]
        raw = read_seats(["TR", "BR", "ME", "BL"], ["TL", "TR", "BR", "BL"])
        for name in ("TR", "BR"):
            raw[name]["bet"] = 822
        hand.observe(
            frame(raw, board=board, bb=500, dealer="TL", pot=9960, seat_order=ORDER)
        )
        result = analysis.context(hand, hand.hole, board, 822, seat_order=ORDER)
        self.assertTrue(result["known"], result["reasons"])
        self.assertEqual(set(result["assumptions"]), {"TL", "TR", "BR", "BL"})
        self.assertEqual(
            strategy.decide(
                hand.hole,
                board,
                822,
                9955,
                500,
                opponents=4,
                ctx={"eff": None, "eff_low": 77701, "live_behind": 1, "equity": result},
            )[0],
            "fold",
        )

    def test_ako_cards_first_seen_after_the_opening_frame_keep_the_fold(self):
        hand = history.HandHistory("2f9258a62523:68", ["Ac", "Ks"])
        board = ["Js", "7c", "8s"]
        players = {
            n: seat(stack)
            for n, stack in zip(("TR", "BR", "ME", "BL"), (30000, 136000, 92800, 30700))
        }
        hand.observe(
            frame(players, actor=None, bb=500, dealer="TL", pot=None, seat_order=ORDER)
        )
        players["TL"] = seat(stack=None, bet=None)
        players["TR"]["bet"], players["BR"]["bet"] = 250, 500
        hand.observe(frame(players, bb=500, dealer="TL", pot=750, seat_order=ORDER))
        players["TR"]["bet"] = players["BR"]["bet"] = 0
        hand.observe(
            frame(
                players,
                actor="TL",
                board=board,
                bb=500,
                dealer="TL",
                pot=7500,
                seat_order=ORDER,
            )
        )
        players["TR"]["bet"] = players["BR"]["bet"] = 822
        hand.observe(
            frame(players, board=board, bb=500, dealer="TL", pot=9960, seat_order=ORDER)
        )
        result, _, _ = evaluate(session_for(hand), board, 822, ["TL", "TR", "BR", "BL"])
        action = strategy.decide(
            hand.hole,
            board,
            822,
            9955,
            500,
            opponents=4,
            ctx={"eff_low": 77701, "live_behind": 1, "equity": result},
        )
        self.assertEqual(action[0], "fold", action)
        self.assertTrue(result["known"], result["reasons"])
        self.assertEqual(result["scope"], "showdown")
        self.assertFalse(result["money_known"])
        self.assertIsNone(result["call_ev"])
        self.assertEqual(set(result["assumptions"]), {"TL", "TR", "BR", "BL"})
        self.assertNotIn("roster_conflict", result)
        self.assertFalse(hand.pot_ledger.sizing_anchor_known)
        self.assertIn("late_card_read", result["money_reasons"])
        self.assertNotIn("seat_changed", result["money_reasons"])

    def test_deferred_cards_require_a_resolved_status_before_showdown(self):
        board = ["Js", "7c", "8s"]
        hand = history.HandHistory("2f9258a62523:68", ["Ac", "Ks"])
        players = {"ME": seat(91300), "TR": seat(28500), "BR": seat(134000)}

        def observe_bet(bet, tl, actor):
            players.update(TR=seat(27600, bet), TL=tl)
            return hand.observe(
                frame(
                    players, board, 9140, actor, dealer="TL", bb=500, seat_order=ORDER
                )
            )

        hand.observe(
            frame(players, board, 8320, "TR", dealer="TL", bb=500, seat_order=ORDER)
        )
        events = observe_bet(300, seat(None, None), None)
        self.assertFalse(any(e["type"] == "snapshot" for e in events))
        self.assertEqual(
            [e["seats"] for e in events if e["type"] == "deferred_cards"],
            [{"TL": {"cards": True}}],
        )
        self.assertEqual(hand.previous["seats"]["TR"]["bet"], 0)
        observe_bet(822, seat(30000, cards=False), "BR")
        result, _, _ = evaluate(session_for(hand), board, 822, ["TR", "BR"])
        self.assertIn("late_card_read", result["money_reasons"])
        self.assertFalse(result["known"])
        self.assertIn("participants_unknown", result["reasons"])
        self.assertIn("TL", history_events.dealt_seats(hand.events))
        for status, expected in (
            (seat(30000), ["BR", "TL", "TR"]),
            (seat(30000, cards=False, badge="fold"), ["BR", "TR"]),
        ):
            resolved = deepcopy(hand)
            players["TL"] = status
            resolved.observe(
                frame(players, board, 9140, "BR", dealer="TL", bb=500, seat_order=ORDER)
            )
            self.assertEqual(analysis.showdown_opponents(resolved), expected)
            self.assertFalse(resolved.pot_ledger.context(822)["known"])

    def test_wrong_flop_on_deferred_frame_cannot_add_a_participant(self):
        board = ["7c", "9d", "7h"]
        hand = history.HandHistory("e141a4e48185:18", ["Ah", "Ks"])
        players = {
            "TR": seat(10000),
            "BR": seat(11000),
            "ME": seat(5000),
            "TL": seat(30000, cards=False),
        }
        hand.observe(frame(players, board, 10000, "TR", seat_order=ORDER))
        players.update(TR=seat(5000, 2000), TL=seat(30000))
        events = hand.observe(
            frame(players, ["7c", "9d", "2h"], 15000, None, seat_order=ORDER)
        )
        self.assertFalse(any(e["type"] == "snapshot" for e in events))
        self.assertTrue(hand.interrupted_before_snapshot)
        players.update(TR=seat(5000, 5000), TL=seat(30000, cards=False))
        hand.observe(frame(players, board, 15000, "ME", seat_order=ORDER))
        result, _, _ = evaluate(session_for(hand), board, 5000, ["TR", "BR"])
        self.assertTrue(result["known"], result["reasons"])
        self.assertEqual(set(result["assumptions"]), {"TR", "BR"})
        self.assertFalse(any(e["type"] == "deferred_cards" for e in events))
        self.assertNotIn("TL", history_events.held_seats(hand.events))
        self.assertNotIn("TL", history_events.dealt_seats(hand.events))

    def test_unresolved_cards_cannot_open_allin_overcards(self):
        hand = history.HandHistory("e141a4e48185:18", ["Ks", "Qc"])
        board = ["7c", "9d", "7h"]
        players = {"ME": seat(5000), "BR": seat(11000)}
        for tr, tl_cards, pot, actor in (
            (seat(10000), False, 10000, "TR"),
            (seat(5000, 2000), True, 15000, None),
            (seat(5000, 5000), False, 20000, "ME"),
        ):
            players.update(TR=tr, TL=seat(30000, cards=tl_cards))
            if actor == "ME":
                players["BR"] = seat(6000, 5000)
            hand.observe(frame(players, board, pot, actor, bb=200, seat_order=ORDER))
        result, _, _ = evaluate(session_for(hand), board, 5000, ["TR", "BR"])
        self.assertIn("participants_unknown", result["reasons"])
        self.assertNotIn("late_card_read", result["money_reasons"])

        def decide(equity):
            return strategy.decide(
                hand.hole,
                board,
                5000,
                20000,
                200,
                opponents=2,
                ctx={"eff": 5000, "equity": equity},
            )

        self.assertEqual(decide({"known": True, "equity": 0.21})[0], "fold")
        fallback = decide({"known": False, "reasons": ["timeout"]})
        self.assertEqual(fallback[0], "call")
        self.assertIn("allin overcards", fallback[1])
        action = decide(result)
        self.assertEqual(action[0], "fold", action)

    def test_ako_unresolved_cards_cannot_open_cheap_wide(self):
        board = ["Js", "7c", "8s"]

        def decide(equity):
            return strategy.decide(
                ["Ac", "Ks"],
                board,
                822,
                9955,
                500,
                opponents=3,
                ctx={"eff_low": 77701, "live_behind": 1, "equity": equity},
            )

        for seated in (True, False):
            with self.subTest(seated=seated):
                hand = history.HandHistory("2f9258a62523:68", ["Ac", "Ks"])
                players = {
                    "ME": seat(91300),
                    "TR": seat(28500),
                    "BR": seat(134000),
                    "BL": seat(29200),
                }
                if seated:
                    players["TL"] = seat(30000, cards=False)
                for changes, pot, actor in (
                    ({}, 8320, "TR"),
                    ({"TR": seat(27600, 300), "TL": seat(30000)}, 9140, None),
                    (
                        {"TR": seat(27600, 822), "TL": seat(30000, cards=False)},
                        9140,
                        "BR",
                    ),
                    ({"BR": seat(134000, 822)}, 9960, "ME"),
                ):
                    players.update(changes)
                    hand.observe(
                        frame(
                            players,
                            board,
                            pot,
                            actor,
                            dealer="TL",
                            bb=500,
                            seat_order=ORDER,
                        )
                    )
                result, _, _ = evaluate(
                    session_for(hand), board, 822, ["TR", "BR", "BL"]
                )
                self.assertFalse(result["known"])
                self.assertIn("participants_unknown", result["reasons"])
                self.assertEqual(
                    "late_card_read" in result["money_reasons"], not seated
                )
                action = decide(result)
                self.assertEqual(action[0], "fold", action)
        fallback = decide({"known": False, "reasons": ["timeout"]})
        self.assertEqual(fallback[0], "call")
        self.assertIn("cheap wide", fallback[1])

    def test_late_read_with_observed_bet_and_call_has_no_shadow_price(self):
        hand = history.HandHistory("check:1", ["As", "6d"])
        board = ["Js", "7c", "8s"]
        players = {"ME": seat(2000), "TR": seat(23000)}
        for changes, pot, actor in (
            ({}, 3000, "TR"),
            ({"BR": seat(18000)}, 3000, "TR"),
            ({"TR": seat(15000, 8000)}, 11000, "BR"),
            ({"BR": seat(10000, 8000)}, 19000, "ME"),
        ):
            players.update(changes)
            hand.observe(frame(players, board, pot, actor, bb=500, seat_order=ORDER))
        result, _, _ = evaluate(session_for(hand), board, 2000, ["TR", "BR"])
        self.assertTrue(result["known"])
        self.assertEqual(result["scope"], "showdown")
        self.assertIn("late_card_read", result["money_reasons"])
        self.assertIsNotNone(result["equity"])
        self.assertIsNone(result["call_ev"])
        self.assertIsNone(analysis.range_advice(result, hand.hole, board, 2000, 19000))
        self.assertIsNone(analysis.range_advice(result, hand.hole, board, 2000, 3000))

    def test_late_read_showdown_cannot_price_a_short_call_from_the_side_pot(self):
        hand = history.HandHistory("check:1", ["As", "6d"])
        board = ["Js", "7c", "8s"]
        hand.observe(
            frame(
                {"ME": seat(2000), "TR": seat(23000)},
                bb=500,
                pot=3000,
                actor="TR",
                board=board,
                seat_order=ORDER,
            )
        )
        hand.observe(
            frame(
                {"ME": seat(2000), "TR": seat(15000, 8000), "BR": seat(10000, 8000)},
                bb=500,
                pot=19000,
                board=board,
                seat_order=ORDER,
            )
        )
        exact = pots.call_context(
            {"ME": 1000, "TR": 9000, "BR": 9000},
            {"ME": 0, "TR": 8000, "BR": 8000},
            {"ME": 2000, "TR": 15000, "BR": 10000},
            set(),
            "ME",
            2000,
        )
        self.assertEqual(exact["eligible_pot_after_call"], 9000)
        result = analysis.context(hand, hand.hole, board, 2000, seat_order=ORDER)
        self.assertTrue(result["known"], result["reasons"])
        self.assertEqual(result["scope"], "showdown")
        self.assertIn("late_card_read", result["money_reasons"])
        self.assertIsNone(result["call_ev"])
        ctx = dict(
            eff=2000, pots=hand.pot_ledger.context(2000), equity=result, live_behind=0
        )
        action = strategy.decide(
            hand.hole, board, 2000, 19000, 500, opponents=2, ctx=ctx
        )
        self.assertEqual(action[0], "fold", action)
        self.assertIsNone(
            strategy.allin_equity_call(
                hand.hole,
                board,
                2000,
                19000,
                500,
                2,
                dict(ctx, equity=dict(result, equity=0.99)),
            )
        )

    def test_start_map_needs_the_same_seats_even_with_equal_counts(self):
        hand = history.HandHistory("check:3", ["Ac", "Ks"])
        players = {"ME": seat(), "TR": seat(), "BL": seat(cards=False)}
        hand.observe(frame(players, bb=1000, dealer="TR", seat_order=ORDER))
        players["BR"] = seat()
        hand.observe(frame(players, bb=1000, dealer="TR", seat_order=ORDER))
        self.assertEqual(
            set(analysis.journal_positions(hand, ORDER)), {"ME", "TR", "BL"}
        )
        self.assertEqual(history_events.dealt_seats(hand.events), {"ME", "TR", "BR"})
        self.assertEqual(analysis._positions(hand, ORDER), {})

    def test_late_fifth_player_invalidates_four_start_positions(self):
        hand = history.HandHistory("check:2", ["Ac", "Ks"])
        players = {n: seat() for n in ("TR", "BR", "ME", "BL")}
        players["BR"]["bet"], players["ME"]["bet"] = 500, 1000
        hand.observe(
            frame(players, actor="BL", bb=1000, pot=1500, dealer="TR", seat_order=ORDER)
        )
        session = session_for(hand)
        with mock.patch.object(table, "dealer_seat", return_value=None):
            self.assertEqual(
                tracking.hand_position(session, SimpleNamespace(), []), ("BB", 4, 5)
            )
        self.assertEqual(
            decision_context.range_positions(session, hand, ORDER)["BL"], "CO"
        )
        board = ["Js", "7c", "8s"]
        hand.observe(
            frame(
                {n: seat() for n in ORDER},
                bb=1000,
                pot=5000,
                board=board,
                dealer="TR",
                seat_order=ORDER,
            )
        )
        self.assertIsNone(tracking.blind_button(session))
        self.assertEqual(analysis._positions(hand, ORDER), {})
        self.assertEqual(decision_context.range_positions(session, hand, ORDER), {})
        result, profiles, _ = evaluate(session, board, 0, ["TL", "TR", "BR", "BL"])
        self.assertTrue(result["known"], result["reasons"])
        self.assertEqual(set(result["assumptions"]), {"TL", "TR", "BR", "BL"})
        self.assertTrue(
            all(a["position"] is None for a in result["assumptions"].values())
        )
        request = range_diagnostics.prepare(session, hand.hole, board, profiles, ORDER)
        self.assertEqual(request["context"]["positions"], {})

    def test_disputed_roster_keeps_the_fixed_blind_position_for_play(self):
        hand = observe(FIRST, BLINDS)
        session = session_for(hand)
        with mock.patch.object(table, "dealer_seat", return_value=None):
            self.assertEqual(
                tracking.hand_position(session, SimpleNamespace(), []), ("BB", 4, 5)
            )
            hand.observe(
                deepcopy(dict(BLINDS, time="2026-11-18T23:40:50.000", actor="BR"))
            )
            self.assertIsNone(tracking.blind_button(session))
            self.assertEqual(decision_context.range_positions(session, hand, ORDER), {})
            self.assertEqual(
                tracking.hand_position(session, SimpleNamespace(), []), ("BB", 4, 5)
            )
            self.assertIsNone(
                tracking.hand_position(session_for(hand), SimpleNamespace(), [])
            )

    def test_disputed_seat_blocks_start_map_without_confirmed_button(self):
        turn = dict(BLINDS, time="2026-11-18T23:40:50.000", actor="BR")
        hand = observe(FIRST, BLINDS, turn)
        session = session_for(hand)
        self.assertIsNone(session.hand.position)
        self.assertFalse(session.hand.dealer_confirmed)
        self.assertEqual(analysis._positions(hand, ORDER), {})
        self.assertEqual(decision_context.range_positions(session, hand, ORDER), {})
        request = range_diagnostics.prepare(session, hand.hole, [], {}, ORDER)
        self.assertEqual(request["context"]["positions"], {})
        resolved = deepcopy(turn)
        resolved["time"] = "2026-11-18T23:40:51.000"
        resolved["seats"]["BR"]["cards"] = True
        hand.observe(resolved)
        self.assertIn("BR", analysis._positions(hand, ORDER))

    def test_first_flop_model_keeps_positions_unknown_after_indicator_only(self):
        turn = dict(BLINDS, time="2026-11-18T23:40:50.000", actor="BR")
        hand = observe(FIRST, BLINDS, turn)
        board = ["Qc", "9c", "7d"]
        flop = deepcopy(turn)
        flop.update(time="2026-11-18T23:40:53.000", board=board, actor="ME", pot=4000)
        for rec in flop["seats"].values():
            rec.update(bet=0, bet_step=1, bet_exact=True)
        flop["seats"]["BR"]["stack"] = 30000
        hand.observe(flop)
        session = session_for(hand)
        result, profiles, _ = evaluate(session, board, 0, ["TL", "TR", "BL"])
        self.assertTrue(result["known"], result["reasons"])
        self.assertEqual(hand.decision_ranges["positions"], {})
        self.assertTrue(
            all(a["position"] is None for a in result["assumptions"].values())
        )
        request = range_diagnostics.prepare(session, hand.hole, board, profiles, ORDER)
        self.assertEqual(request["context"]["baseline_source"], "equity_analysis")
        self.assertEqual(request["context"]["positions"], {})

    def test_confirmed_dead_button_orders_the_deal_without_becoming_an_opponent(self):
        hand = history.HandHistory("9410500ad3fc:10", ["8s", "6s"])
        players = {"TR": seat(22100), "BR": seat(86800), "ME": seat(97000)}
        hand.observe(
            frame(players, actor=None, bb=500, dealer="BL", pot=250, seat_order=ORDER)
        )
        players["TR"] = seat(21600, 500)
        hand.observe(
            frame(players, actor="BR", bb=500, dealer="BL", pot=750, seat_order=ORDER)
        )
        players["BR"] = seat(36300, 500, badge="check_call")
        hand.observe(frame(players, bb=500, dealer="BL", pot=1250, seat_order=ORDER))
        session = session_for(hand)
        session.hand.dealer = "BL"
        session.hand.dealer_confirmed = True
        dealt = history_events.dealt_seats(hand.events)
        self.assertEqual(dealt, {"TR", "BR", "ME"})
        self.assertIsNone(tracking.blind_button(session))
        session.hand.position = table.position(None, layout.SEATS_5, dealt, "BL")
        self.assertEqual(session.hand.position, ("CO", 4, 5))
        request = range_diagnostics.prepare(session, hand.hole, [], {}, ORDER)
        self.assertEqual(
            request["context"]["positions"],
            {"BL": "BTN", "TR": "SB", "BR": "BB", "ME": "CO"},
        )
        self.assertEqual(request["context"]["opponents"], ["BR", "TR"])
        self.assertEqual(analysis.showdown_opponents(hand), ["BR", "TR"])
        self.assertEqual(history_events.dealt_seats(hand.events), dealt)
        session.hand.dealer_confirmed = False
        self.assertEqual(decision_context.range_positions(session, hand, ORDER), {})

    def test_disputed_seat_blocks_the_confirmed_chip_until_cards_arrive(self):
        turn = dict(BLINDS, time="2026-11-18T23:40:50.000", actor="BR")
        hand = observe(FIRST, BLINDS, turn)
        session = session_for(hand)
        session.hand.position = ("BB", 4, 5)
        session.hand.dealer = "TL"
        session.hand.dealer_confirmed = True
        self.assertIsNone(tracking.blind_button(session))
        self.assertEqual(analysis._positions(hand, ORDER, confirmed_dealer="TL"), {})
        self.assertEqual(decision_context.range_positions(session, hand, ORDER), {})
        request = range_diagnostics.prepare(session, hand.hole, [], {}, ORDER)
        self.assertEqual(request["context"]["positions"], {})
        resolved = deepcopy(turn)
        resolved["time"] = "2026-11-18T23:40:51.000"
        resolved["seats"]["BR"]["cards"] = True
        hand.observe(resolved)
        self.assertEqual(
            analysis._positions(hand, ORDER, confirmed_dealer="TL")["BR"], "BB"
        )
        self.assertEqual(decision_context.range_positions(session, hand, ORDER), {})

    def test_late_read_does_not_bypass_a_confirmed_player_change(self):
        hand = history.HandHistory("2f9258a62523:68", ["Ac", "Ks"])
        board = ["Js", "7c", "8s"]
        players = {"ME": seat(), "TR": seat()}
        hand.observe(frame(players, board=board, bb=500, pot=7500, seat_order=ORDER))
        players["TL"] = dict(seat(), label="bot123")
        hand.observe(frame(players, board=board, bb=500, pot=7500, seat_order=ORDER))
        players["TL"]["label"] = "bot456"
        hand.observe(frame(players, board=board, bb=500, pot=7500, seat_order=ORDER))
        result = analysis.context(hand, hand.hole, board, 0, seat_order=ORDER)
        self.assertFalse(result["known"])
        self.assertIn("player_changed", result["reasons"])

    def test_a8s_range_request_uses_heads_up_blinds_after_empty_button_leaves(self):
        hand = history.HandHistory("5094ce4db390:160", ["Ad", "8d"])
        hand.observe(
            frame(
                {"TL": seat(), "ME": seat(), "BL": seat(cards=False)},
                pot=None,
                actor=None,
                dealer="BL",
                bb=1000,
                seat_order=ORDER,
            )
        )
        hand.observe(
            frame(
                {"TL": seat(bet=1000), "ME": seat(bet=500)},
                pot=1500,
                dealer="TL",
                bb=1000,
                seat_order=ORDER,
            )
        )
        session = session_for(hand)
        self.assertEqual(tracking.blind_button(session), "ME")
        request = range_diagnostics.prepare(session, hand.hole, [], {}, ORDER)
        self.assertEqual(request["context"]["positions"], {"ME": "BTN", "TL": "BB"})

    def test_postflop_amounts_cannot_prove_blinds(self):
        hand = history.HandHistory("5094ce4db390:160", ["Ad", "8d"])
        hand.observe(
            frame(
                {"TL": seat(bet=1000), "ME": seat(bet=500)},
                board=["5d", "2s", "Jh"],
                pot=1500,
                dealer="TL",
                bb=1000,
                seat_order=ORDER,
            )
        )
        self.assertIsNone(tracking.blind_button(session_for(hand)))
        self.assertEqual(analysis._positions(hand, ORDER), {"TL": "BTN", "ME": "BB"})

    def test_bb_without_readable_blinds_uses_confirmed_dealer_and_fixed_deal(self):
        hand = history.HandHistory("5094ce4db390:26", ["5s", "2c"])
        players = {"TR": seat(), "BR": seat(cards=False), "ME": seat(), "BL": seat()}
        hand.observe(
            frame(players, pot=None, actor=None, dealer="BL", bb=1000, seat_order=ORDER)
        )
        players["TR"]["bet"] = 1000
        hand.observe(frame(players, pot=1500, dealer="BL", bb=1000, seat_order=ORDER))
        session = session_for(hand)
        session.hand.position = ("BB", 3, 5)
        session.hand.dealer = "BL"
        session.hand.dealer_confirmed = True
        request = range_diagnostics.prepare(session, hand.hole, [], {}, ORDER)
        self.assertEqual(
            request["context"]["positions"], {"BL": "BTN", "TR": "SB", "ME": "BB"}
        )
        players["TR"]["bet"] = 0
        board = ["5d", "2s", "Jh"]
        hand.observe(
            frame(
                players, board=board, pot=3000, dealer="BL", bb=1000, seat_order=ORDER
            )
        )
        result, profiles, _ = evaluate(session, board, 0, ["TR", "BL"])
        self.assertTrue(result["known"], result["reasons"])
        self.assertEqual(result["assumptions"]["TR"]["position"], "SB")
        actual = range_diagnostics.prepare(session, hand.hole, board, profiles, ORDER)
        self.assertEqual(
            actual["context"]["positions"], request["context"]["positions"]
        )
        self.assertEqual(actual["context"]["baseline_source"], "equity_analysis")
        session.hand.position = ("BB", 4, 5)
        self.assertEqual(decision_context.range_positions(session, hand, ORDER), {})

    def test_late_cards_restore_button_proof_on_the_full_deal(self):
        hand = history.HandHistory("0de82b01ea9e:84", ["6c", "3c"])
        players = {n: seat(cards=n != "TR") for n in ORDER}
        hand.observe(
            frame(players, pot=None, actor=None, dealer="TL", seat_order=ORDER)
        )
        players["BR"]["bet"] = 1000
        players["ME"]["bet"] = 2000
        hand.observe(frame(players, actor="BL", dealer="TL", seat_order=ORDER))
        players["TR"]["cards"] = True
        hand.observe(frame(players, actor=None, dealer="TL", seat_order=ORDER))
        self.assertEqual(analysis._positions(hand, ORDER)["ME"], "BB")
