"""The current frame shares proven amounts without a second OCR or stale hand cache."""

import os
import tempfile
import unittest
from copy import deepcopy
from types import SimpleNamespace
from unittest import mock

from pokerbot.adapters import journal
from pokerbot.adapters.vision import layout, table
from pokerbot.engine import observations, tracking
from pokerbot.engine.state import HandState, SessionState
from pokerbot.poker import players
from tests.test_amount_accounting import opening, rounded


class TestAmountDecisions(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.journal = journal.Journal(
            os.path.join(temporary.name, "history.jsonl"), session_id="s"
        )
        self.session = SessionState(
            hand=HandState(hole=("Qd", "Td"), history_id=1), history=self.journal
        )

    def observe(self, snapshot, call=0, call_step=1):
        screen = SimpleNamespace()
        info = dict(
            items=[],
            bb=2000,
            pot=snapshot["pot"],
            pot_step=snapshot.get("pot_step", 1),
            call=call,
            call_step=call_step,
            call_known=True,
            buttons=[],
        )
        with (
            mock.patch.object(table, "table_layout", return_value=layout.SEATS_5),
            mock.patch.object(
                table, "read_history_seats", return_value=snapshot["seats"]
            ),
            mock.patch.object(table, "acting_seat", return_value="ME"),
            mock.patch.object(table, "dealer_seat", return_value="TR"),
        ):
            observations.observe_history(
                self.session,
                screen,
                SimpleNamespace(bb=None),
                ["Qd", "Td"],
                snapshot["board"],
                info=info,
                force=True,
            )
        return screen, info

    def test_current_proven_bets_restore_call_and_pot_without_more_ocr(self):
        self.observe(opening())
        after = opening()
        after["seats"]["TR"].update(bet=12345, stack=87655)
        after.update(pot=13000, pot_step=1000, at_start=False)
        # The button prints the total to call: our 1000 plus the 11345 owed reads 'Call 12K'.
        screen, info = self.observe(
            rounded(after, "TR", "bet", 12000, 1000), 12000, 1000
        )
        original = deepcopy(info)
        with mock.patch.object(
            table.android, "ocr", side_effect=AssertionError("extra OCR")
        ):
            view = observations.decision_table(self.session, screen, info)
        self.assertEqual((view["call"], view["pot"]), (12345, 13345))
        self.assertEqual(view["pot_upper"], 13345)
        self.assertTrue(view["call_known"])
        self.assertEqual((view["call_step"], view["pot_step"]), (1, 1))
        self.assertEqual(info, original)
        rows = journal.load(self.journal.path)
        report = next(e for e in rows if e["type"] == "amount_resolution")
        self.assertEqual({r["field"] for r in report["recoveries"]}, {"call", "pot"})

    def test_unknown_money_or_absent_current_frame_cannot_repair_display(self):
        screen, info = self.observe(
            rounded(opening(), "ME", "bet", 1000, 1000), 1000, 1000
        )
        for frame in (screen, SimpleNamespace()):
            with self.subTest(current=frame is screen):
                view = observations.decision_table(
                    self.session, frame, dict(info, pot_step=1000)
                )
                self.assertFalse(view["call_known"])
                # "3K" proves only 2500..3999; the lowest value keeps the step mark.
                self.assertEqual((view["pot"], view["pot_step"]), (2500, 1000))

    def test_new_hand_cannot_reuse_previous_frame_proof(self):
        screen, info = self.observe(opening(), 1000, 1000)
        self.journal.observe(2, ["As", "Ad"], opening())
        self.session.hand.history_id = 2
        view = observations.decision_table(
            self.session, screen, dict(info, pot_step=1000)
        )
        self.assertFalse(view["call_known"])
        self.assertEqual((view["pot"], view["pot_step"]), (2500, 1000))

    def test_rounded_pot_display_uses_its_lowest_possible_value(self):
        # Live 25/50 hand: KQs on 4s Tc 2s showed "Pot: 1.62K" and folded as unsure.
        screen, info = self.observe(opening())
        view = observations.decision_table(
            self.session, SimpleNamespace(), dict(info, pot=1620, pot_step=10)
        )
        self.assertEqual((view["pot"], view["pot_step"]), (1615, 10))
        self.assertEqual(view["pot_upper"], 1629)

    def test_unread_pot_display_stays_unknown(self):
        screen, info = self.observe(opening())
        view = observations.decision_table(
            self.session, SimpleNamespace(), dict(info, pot=None, pot_step=0)
        )
        self.assertIsNone(view["pot"])

    def test_three_digit_k_price_is_paid_as_displayed(self):
        # 40K-400K table, 2026-10-22: "Call 2K" and "Call 5.5K" (three significant digits).
        screen, info = self.observe(opening())
        for call in (2000, 5500):
            with self.subTest(call=call):
                view = observations.decision_table(
                    self.session,
                    SimpleNamespace(),
                    dict(info, call=call, call_step=table.amount_step("5.5K")),
                )
                self.assertTrue(view["call_known"])
                self.assertEqual(view["call"], call)

    def test_coarse_or_unread_price_stays_unknown(self):
        screen, info = self.observe(opening())
        for call, step in ((1000, 1000), (2000, 0)):
            with self.subTest(call=call, step=step):
                view = observations.decision_table(
                    self.session,
                    SimpleNamespace(),
                    dict(info, call=call, call_step=step),
                )
                self.assertFalse(view["call_known"])

    def test_unread_price_is_not_filled_from_the_ledger(self):
        screen, info = self.observe(opening())
        view = observations.decision_table(
            self.session, screen, dict(info, call=0, call_step=0, call_known=False)
        )
        self.assertFalse(view["call_known"])

    def test_tracking_uses_normalized_precision_and_keeps_unknown_depth_unknown(self):
        self.observe(opening())
        after = opening()
        after["seats"]["TR"].update(bet=12345, stack=87655)
        after.update(pot=13345, at_start=False)
        after = rounded(after, "TR", "stack", 87000, 1000)
        screen, _ = self.observe(after)
        with (
            mock.patch.object(table, "table_layout", return_value=layout.SEATS_5),
            mock.patch.object(
                table, "read_seats", return_value=deepcopy(after["seats"])
            ),
            mock.patch.object(table, "in_hand_seats", return_value=["TR"]),
        ):
            _, seats, _, effective = tracking.table_context(self.session, screen, [])
        self.assertEqual(seats["TR"]["stack"], 87655)
        self.assertEqual(effective, 100000)
        self.assertEqual(self.session.hand.stacks["TR"], 100000)

    def test_k_table_stacks_give_depth_from_their_lowest_value(self):
        # 15:56:13 QJs: '165K' for us and '6.13K' behind the villain gave eff=None, so no All-in was
        # possible. Three-significant-digit labels now give depth 6125, still never cached as exact.
        after = rounded(opening(), "ME", "stack", 165000, 1000)
        after = rounded(after, "TR", "stack", 6130, 10)
        after["seats"]["TR"].update(bet=0)
        screen, _ = self.observe(after)
        with (
            mock.patch.object(table, "table_layout", return_value=layout.SEATS_5),
            mock.patch.object(
                table, "read_seats", return_value=deepcopy(after["seats"])
            ),
            mock.patch.object(table, "in_hand_seats", return_value=["TR"]),
        ):
            _, _, _, effective = tracking.table_context(self.session, screen, [])
        self.assertEqual(effective, 6125)
        self.assertNotIn("TR", self.session.hand.stacks)

    def test_tracking_does_not_cache_unsupported_rounded_stacks_as_exact(self):
        after = rounded(opening(), "TR", "stack", 98000, 1000)
        screen, _ = self.observe(after)
        with (
            mock.patch.object(table, "table_layout", return_value=layout.SEATS_5),
            mock.patch.object(
                table, "read_seats", return_value=deepcopy(after["seats"])
            ),
            mock.patch.object(table, "in_hand_seats", return_value=["TR"]),
        ):
            _, _, _, effective = tracking.table_context(self.session, screen, [])
        self.assertIsNone(effective)
        self.assertNotIn("TR", self.session.hand.stacks)

    def test_unread_bet_cannot_be_saved_as_a_starting_total(self):
        self.session.hand.start_pending = True
        tracking.record_hand_start(
            self.session,
            {"ME": {"stack": 99000, "bet": None}},
            2000,
            "BTN",
            persist=False,
        )
        self.assertTrue(self.session.hand.start_pending)
        self.assertIsNone(self.session.hand.start)

    def test_malformed_display_steps_do_not_become_exact_prices(self):
        screen, info = self.observe(opening())
        for step in (True, 0, -1, None, "1"):
            with self.subTest(step=step):
                view = observations.decision_table(
                    self.session, screen, dict(info, call_step=step, pot_step=step)
                )
                self.assertFalse(view["call_known"])
                self.assertIsNone(view["pot"])

    def test_previous_frame_cannot_use_a_newer_observation_of_the_same_hand(self):
        screen, info = self.observe(opening(), 1000, 1000)
        self.observe(opening())
        view = observations.decision_table(self.session, screen, info)
        self.assertFalse(view["call_known"])

    def test_short_stack_can_match_the_exact_full_price_printed_on_call(self):
        before = opening()
        before["seats"]["ME"]["stack"] = 5000
        self.observe(before)
        after = deepcopy(before)
        after["seats"]["TR"].update(bet=13345, stack=86655)
        after["pot"] = 14345
        # The full total (1000 in front + 12345 owed) prints as 'Call 13K'.
        screen, info = self.observe(after, 13000, 1000)
        view = observations.decision_table(self.session, screen, info)
        self.assertTrue(view["call_known"])
        self.assertEqual(view["call"], 13345)
        self.assertEqual(
            self.journal.hand.pot_ledger.context(view["call"] - 1000)["call_cost"], 5000
        )

    def test_two_display_compatible_call_prices_are_not_arbitrarily_selected(self):
        before = opening()
        before["seats"]["ME"]["stack"] = 10500
        self.observe(before)
        after = deepcopy(before)
        after["seats"]["TR"].update(bet=12000, stack=88000)
        after["pot"] = 13000
        # 'Call 12K' fits both totals: 1000 + 11000 owed and 1000 + 10500 stack-capped.
        screen, info = self.observe(after, 12000, 1000)
        view = observations.decision_table(self.session, screen, info)
        self.assertFalse(view["call_known"])

    def test_unrecorded_or_missing_seat_cannot_poison_depth_cache_with_rounded_ocr(
        self,
    ):
        items = [
            {"t": "12K", "x": 957, "y": 238, "w": 95, "h": 30},
            {"t": "50000", "x": 546, "y": 1652, "w": 61, "h": 30},
        ]
        for missing_seat in (False, True):
            with self.subTest(missing_seat=missing_seat):
                self.session.hand.stacks = {}
                if missing_seat:
                    value = opening()
                    value["seats"].pop("TR")
                    value["pot"] = 1000
                    screen, _ = self.observe(value)
                    screen.px = lambda x, y: (71, 107, 141)
                else:
                    screen = SimpleNamespace(px=lambda x, y: (71, 107, 141))
                with (
                    mock.patch.object(
                        table, "table_layout", return_value=layout.SEATS_5
                    ),
                    mock.patch.object(table, "in_hand_seats", return_value=["TR"]),
                    mock.patch.object(table, "badge", return_value=False),
                ):
                    effective = tracking.table_context(self.session, screen, items)[3]
                # '12K' (12.0K) is a depth estimate from its lowest value, never cached as exact.
                self.assertEqual(effective, 11950)
                self.assertNotIn("TR", self.session.hand.stacks)

    def test_replacement_player_cannot_inherit_a_previous_players_depth_cache(self):
        self.observe(opening())
        self.session.hand.stacks = {"ME": 100000, "TR": 100000}
        after = rounded(opening(), "TR", "stack", 200000, 1000)
        after["seats"]["TR"]["name"] = "Replacement"
        screen, _ = self.observe(after)
        with (
            mock.patch.object(table, "table_layout", return_value=layout.SEATS_5),
            mock.patch.object(
                table, "read_seats", return_value=deepcopy(after["seats"])
            ),
            mock.patch.object(table, "in_hand_seats", return_value=["TR"]),
        ):
            effective = tracking.table_context(self.session, screen, [])[3]
        # Depth comes from the newcomer's own '200K' (lowest 199500), not the old player's cache.
        self.assertEqual(effective, 100000)
        self.assertNotIn("TR", self.session.hand.stacks)

    def test_cached_depth_preserves_unknown_current_bet_and_villain(self):
        self.session.hand.stacks = {"TR": 100000}
        raw = {
            "ME": {"stack": 99000, "bet": 1000},
            "TR": {
                "stack": 88000,
                "bet": 12000,
                "bet_exact": False,
                "bet_step": 1000,
                "name": "Nico",
                "label": "nico-note",
            },
            "BR": {
                "stack": 96000,
                "bet": 4000,
                "name": "Other",
                "label": "other-note",
            },
        }
        with (
            mock.patch.object(table, "table_layout", return_value=layout.SEATS_5),
            mock.patch.object(table, "read_seats", return_value=deepcopy(raw)),
            mock.patch.object(table, "in_hand_seats", return_value=["TR", "BR"]),
            mock.patch.object(
                tracking.players, "kind", return_value="wrong-profile"
            ) as kind,
        ):
            _, current, opponents, depth = tracking.table_context(
                self.session, SimpleNamespace(), []
            )
            self.assertIsNone(
                tracking.villain_kind(self.session, [], current, opponents)
            )
            kind.assert_not_called()
        self.assertIsNone(current["TR"]["bet"])
        self.assertEqual(current["TR"]["stack"], 88000)
        self.assertEqual(depth, 100000)
        with (
            mock.patch.object(table, "occupied", return_value=["ME", "TR", "BR"]),
            mock.patch.object(table, "dealer_seat", return_value="ME"),
            mock.patch.object(tracking.players, "observe") as observe,
            mock.patch.object(tracking.storage, "save_players") as save,
        ):
            tracking.observe_opponents(
                self.session,
                SimpleNamespace(),
                layout.SEATS_5,
                current,
                opponents,
                2000,
            )
        # The exact bet stays unknown, but the rounded 12K is still the largest proven bet: Nico
        # raised. Other's 4K is voluntary above the BB without proving who raised.
        samples = {c.args[1]: c.kwargs for c in observe.call_args_list}
        self.assertEqual(
            samples,
            {
                players.profile_id("nico-note"): {"vpip": True, "pfr": True},
                players.profile_id("other-note"): {"vpip": True, "pfr": None},
            },
        )
        save.assert_called_once()


if __name__ == "__main__":
    unittest.main()
