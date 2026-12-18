"""Missing preflop display on 085c2608e123:144 and 9137e7658b28:102."""

import os
import tempfile
import unittest
from copy import deepcopy
from types import SimpleNamespace
from unittest import mock

from pokerbot.adapters import journal
from pokerbot.adapters.vision import layout, table
from pokerbot.engine import loop, observations, tracking
from pokerbot.engine.state import HandState, SessionState
from pokerbot.poker import strategy
from pokerbot.settings import Settings
from tests.test_parsing import table_header


def seat(name, bet, stack, badge=None):
    return dict(
        name=name,
        label=name,
        bet=bet,
        bet_exact=True,
        bet_step=1,
        stack=stack,
        stack_exact=False,
        stack_step=100 if stack else 0,
        cards=badge != "fold",
        badge=badge,
    )


def frames(kt):
    seats = {
        "TL": seat("a", 0, 8000),
        "TR": seat("b", 250 if kt else 0, 35300),
        "BR": seat("c", 500 if kt else 0, 32400),
        "ME": seat(None, 0 if kt else 250, 91900 if kt else 105000),
        "BL": seat("d", 0 if kt else 500, 14100),
    }
    start = dict(
        time="1",
        board=[],
        dealer="TL" if kt else "BR",
        table_size=5,
        seat_order=list(seats),
        seats=seats,
        bb=500,
        pot=750,
        pot_step=1,
        actor=None,
        at_start=True,
    )
    end = deepcopy(start)
    end.update(time="3", actor="ME", pot=None, pot_step=0, at_start=False)
    if kt:
        start.update(pot=None, pot_step=0, at_start=False)
        seats["TR"]["bet"] = seats["BR"]["bet"] = 0
        end["seats"]["TR"] = seat(None, 250, None)
        return [start, end]
    before = deepcopy(start)
    before.update(time="2", pot=1250, pot_step=10, at_start=False)
    for frame in (before, end):
        frame["seats"]["TL"] = seat("a", 500, 7500, "check_call")
        frame["seats"]["TL"]["stack_step"] = 0
        frame["seats"]["TR"] = seat("b", 0, None, "fold")
    end["seats"]["BR"] = seat("c", 500, None, "check_call")
    end["seats"]["TR"]["name"] = None
    end["seats"]["BL"]["name"] = "d."
    return [start, before, end]


class TestPreflopPot(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.log = journal.Journal(
            os.path.join(tmp.name, "history.jsonl"), session_id="s"
        )
        self.session = SessionState(history=self.log)
        self.prepare()

    def prepare(self, kt=False, change=None):
        hole = ("Kd", "Td") if kt else ("Ah", "Jh")
        key = self.session.hand.history_id + 1
        rows = frames(kt)
        if change:
            change(rows)
        last = rows[-1]
        self.session.hand = HandState(
            hole=hole,
            history_id=key,
            dealer=last["dealer"],
            dealer_confirmed=True,
            position=("MP" if kt else "SB", 5, 5),
        )
        for row in rows:
            self.log.observe(key, hole, row)
        self.hand = self.log.hand
        items = table_header(500) + [
            dict(t="Call 500", x=514, y=2131),
            dict(t="Raise", x=835, y=2150),
        ]
        with mock.patch.object(table.android, "ocr", return_value=items):
            self.info = table.read_table("unused")
        self.screen = SimpleNamespace(
            _history_time=last["time"],
            _bot_table=self.info,
            _bot_call_seats=last["seats"],
            _bot_amounts=dict(
                hand=self.hand, history_id=key, snapshot=self.hand.pot_ledger.resolved
            ),
        )

    def view(self):
        with mock.patch.object(
            table.android, "ocr", side_effect=AssertionError("extra OCR")
        ):
            return observations.decision_table(self.session, self.screen, self.info)

    def test_aj_two_limpers_reach_strategy_without_changing_observations(self):
        raw = deepcopy(self.info)
        before = deepcopy(self.hand.previous)
        view = self.view()
        self.assertEqual(
            (view["pot"], view["pot_step"], view["pot_upper"]), (1750, 1, 1750)
        )
        call = tracking.call_increment(view["call"], self.screen._bot_call_seats["ME"])
        self.assertEqual(call, 250)
        self.assertEqual(
            strategy.decide(["Ah", "Jh"], [], call, view["pot"], 500, "SB")[2], 3000
        )
        self.assertEqual(self.info, raw)
        self.assertEqual(self.hand.previous, before)
        self.assertFalse(self.hand.pot_ledger.context(call)["known"])
        self.assertEqual(
            self.hand.events[-1]["recoveries"][0]["reason"], "preflop_exact_bets"
        )

    def test_kt_unproven_blinds_keep_base_size(self):
        self.prepare(kt=True)
        view = self.view()
        self.assertIsNone(view["pot"])
        self.assertEqual(
            strategy.decide(["Kd", "Td"], [], 500, view["pot"], 500, "MP")[2], 1500
        )

    def assert_base_raise(self):
        view = self.view()
        self.assertIsNone(view["pot"])
        self.assertIsNone(view["pot_upper"])
        self.assertEqual(view["pot_step"], 0)
        self.assertEqual(
            strategy.decide(["Ah", "Jh"], [], 250, view["pot"], 500, "SB")[2], 1500
        )
        self.assertFalse(
            any(e["type"] == "amount_resolution" for e in self.hand.events)
        )

    def test_interruption_survives_the_next_accepted_frame(self):
        for kind in ("covered", "covered_duplicate", "pot_ahead", "stack_animation"):

            def interrupt(rows):
                middle = deepcopy(rows[1])
                middle["time"] = "2a"
                if kind.startswith("covered"):
                    middle["felt_covered"] = True
                else:
                    middle.update(pot=1750, pot_step=1)
                    middle["seats"]["BR"].update(
                        bet=100, stack=31900 if kind == "stack_animation" else None
                    )
                if kind == "covered_duplicate":
                    rows.insert(2, dict(deepcopy(rows[1]), time="2b"))
                rows.insert(2, middle)

            with self.subTest(kind=kind):
                self.prepare(change=interrupt)
                self.assertEqual(self.hand.frame, 3)
                self.assertFalse(self.hand.covered)
                self.assertIsNone(self.hand.pending_pot_snapshot)
                self.assert_base_raise()
                self.assertTrue(self.hand.events[-1]["interrupted_before"])

    def test_break_before_a_self_sufficient_pair_does_not_poison_the_pair(self):
        def fresh_pair(rows):
            rows.insert(1, dict(deepcopy(rows[0]), time="1a", felt_covered=True))
            rows[2]["seats"]["TL"]["stack_step"] = 100

        self.prepare(change=fresh_pair)
        self.assertEqual(self.view()["pot"], 1750)
        snapshots = [e for e in self.hand.events if e["type"] == "snapshot"]
        self.assertTrue(snapshots[-2]["interrupted_before"])
        self.assertNotIn("interrupted_before", snapshots[-1])

    def test_unread_limper_cannot_rule_out_his_last_blind(self):
        for stack, step, shown, expected in (
            (500, 1, None, None),
            (500, 100, None, None),
            (8000, 0, 7500, None),
            (None, 0, None, None),
            (8000, 100, None, 1750),
        ):

            def limper(rows):
                rows[0]["seats"]["TL"].update(
                    stack=stack, stack_step=step, stack_exact=step == 1
                )
                for row in rows[1:]:
                    row["seats"]["TL"]["stack"] = shown

            with self.subTest(stack=stack, step=step):
                self.prepare(change=limper)
                if expected is None:
                    self.assert_base_raise()
                else:
                    self.assertEqual(self.view()["pot"], expected)

    def test_earlier_stack_needs_continuity_and_identity(self):
        for change in (
            lambda rows: rows[0]["seats"]["TL"].update(label="other"),
            lambda rows: rows[0].update(dealer="TL"),
            lambda rows: rows.insert(
                1, dict(deepcopy(rows[0]), time="1a", felt_covered=True)
            ),
        ):
            with self.subTest(line=change.__code__.co_firstlineno):
                self.prepare(change=change)
                self.assert_base_raise()

    def test_limp_must_reconcile_with_the_stack_before_payment(self):
        for start, step, after, last, expected in (
            (500, 1, 500, None, None),
            (500, 1, None, 500, None),
            (500, 1, 500, 500, None),
            (500, 100, 500, None, None),
            (1000, 1, 1000, None, None),
            (1000, 1, 500, None, 1750),
            (1000, 100, 500, 500, 1750),
        ):

            def stacks(rows):
                for frame, value in zip(rows, (start, after, last)):
                    frame["seats"]["TL"].update(
                        stack=value,
                        stack_step=step if value is not None else 0,
                        stack_exact=value is not None and step == 1,
                    )

            with self.subTest(start=start, step=step, after=after, last=last):
                self.prepare(change=stacks)
                if expected is None:
                    self.assert_base_raise()
                else:
                    self.assertEqual(self.view()["pot"], expected)

    def test_partial_limp_cannot_anchor_two_hidden_stacks(self):
        def partial_limp(rows):
            rows[0].update(pot=1050, at_start=False)
            rows[0]["seats"]["TL"].update(
                bet=300, stack=500, stack_step=1, stack_exact=True
            )
            for row in rows[1:]:
                row["seats"]["TL"].update(stack=None, stack_step=0)

        self.prepare(change=partial_limp)
        self.assert_base_raise()

    def test_conflicting_source_cannot_establish_remaining_chips(self):
        for changes in (dict(pot=1000), dict(actor="BL"), dict(pot=None, pot_step=0)):
            with self.subTest(changes=changes):
                self.prepare(change=lambda rows: rows[0].update(changes))
                self.assert_base_raise()

    def test_known_actor_must_be_next_to_act_before_our_turn(self):
        for actor in ("BL", "TL", "TR", "ME", "other", "BR", None):
            with self.subTest(actor=actor):
                self.prepare(change=lambda rows: rows[1].update(actor=actor))
                if actor in ("BR", None):
                    self.assertEqual(self.view()["pot"], 1750)
                else:
                    self.assert_base_raise()

    def test_later_limp_cannot_precede_the_first_players_turn(self):
        def reversed_order(rows):
            rows[1].update(actor=actor)
            rows[1]["seats"]["TL"] = deepcopy(rows[0]["seats"]["TL"])
            rows[1]["seats"]["BR"] = seat("c", 500, 31900, "check_call")
            rows[2]["seats"]["TL"]["stack_step"] = 100

        for actor in ("TL", None):
            with self.subTest(actor=actor):
                self.prepare(change=reversed_order)
                self.assert_base_raise()

    def test_normalized_exact_call_needs_an_unambiguous_middle_label(self):
        for labels, expected in (
            (("Call 5O0",), 1750),
            (("Call: 500",), 1750),
            (("Call", "5O0"), 1750),
            (("500",), None),
            (("Call Any", "500"), None),
            (("All-in", "500"), None),
            (("Call", "500", "All-in"), None),
            (("Call 500", "600"), None),
        ):
            items = table_header(500) + [
                dict(t=label, x=514, y=2131) for label in labels
            ]
            items.append(dict(t="Raise", x=835, y=2150))
            with (
                self.subTest(labels=labels),
                mock.patch.object(table.android, "ocr", return_value=items),
            ):
                self.screen._bot_table = self.info = table.read_table("unused")
                if expected:
                    self.assertEqual(
                        (self.info["call"], self.info["call_step"]), (500, 1)
                    )
                self.assertEqual(self.view()["pot"], expected)

    def test_indented_pot_is_never_missing(self):
        for label, issue, pot in (
            ("   Pot: .87K", "malformed", None),
            ("  pOt: 1250", None, 1250),
        ):
            items = self.info["items"][:3] + [dict(t=label, x=450, y=800)]
            with (
                self.subTest(label=label),
                mock.patch.object(table.android, "ocr", return_value=items),
            ):
                self.screen._bot_table = self.info = table.read_table("unused")
                view = self.view()
                self.assertEqual(view.get("pot_read_issue"), issue)
                self.assertEqual(view["pot"], pot)

    def test_decision_loop_uses_only_the_proven_pot(self):
        for kt, expected in ((False, (1750, 250, 3000)), (True, (None, 500, 1500))):
            self.prepare(kt)
            last = frames(kt)[-1]
            self.session.hand.observed = True
            self.session.hand.history_id += 1
            for row in frames(kt)[:-1]:
                self.log.observe(
                    self.session.hand.history_id, self.session.hand.hole, row
                )
            live = [
                key
                for key, row in last["seats"].items()
                if key != "ME" and row["cards"]
            ]
            screen = SimpleNamespace(_bot_table=self.info)
            with (
                self.subTest(kt=kt),
                mock.patch.object(loop.timings, "capture", return_value=screen),
                mock.patch.object(
                    loop.cards,
                    "read_cards",
                    return_value=(list(self.session.hand.hole), [], []),
                ),
                mock.patch.object(table, "dealer_seat", return_value=last["dealer"]),
                mock.patch.object(
                    table, "read_history_seats", return_value=last["seats"]
                ),
                mock.patch.object(table, "acting_seat", return_value="ME"),
                mock.patch.object(tracking, "track_hand"),
                mock.patch.object(tracking, "observe_depth"),
                mock.patch.object(
                    tracking,
                    "table_context",
                    return_value=(layout.SEATS_5, last["seats"], live, None),
                ),
                mock.patch.object(loop, "pre_step"),
                mock.patch.object(
                    loop,
                    "player_notes",
                    active=lambda s: False,
                    close_stray=lambda *a, **k: False,
                    maybe_start=lambda *a: False,
                ),
                mock.patch.object(loop.logger, "log"),
                mock.patch.object(
                    loop.turn_execution, "execute", return_value=False
                ) as execute,
            ):
                loop.turn_step(self.session, Settings(dry_run=True), [])
                execute.assert_called_once()
                entry = next(e for e in self.log.hand.events if e["type"] == "decision")
                self.assertEqual(
                    (entry["pot"], entry["call"], entry["requested_to"]), expected
                )
                self.assertEqual(entry["pot_read_issue"], "missing")

    def test_requires_original_exact_price_and_missing_label(self):
        for changes in (
            dict(pot_read_issue="conflict"),
            dict(pot_read_issue="malformed"),
            dict(pot_read_issue=None),
            dict(call_step=10),
            dict(call_known=False),
            dict(call=250),
            dict(bb=None),
            dict(buttons=[]),
        ):
            with self.subTest(changes=changes), mock.patch.dict(self.info, changes):
                self.assertIsNone(self.view()["pot"])
        with mock.patch.dict(self.info, pot=1250, pot_step=1):
            self.assertEqual(self.view()["pot"], 1250)

    def test_contradictory_or_incomplete_frames_never_prove_the_pot(self):
        for change in (
            lambda rows: rows.pop(-2),
            lambda rows: rows[-2].update(pot=1500, pot_step=1),
            lambda rows: rows[-2].update(dealer="TL"),
            lambda rows: rows[-1].update(actor="BR"),
            lambda rows: rows[-1].update(board=["2s", "3c", "5d"]),
            lambda rows: rows[-1]["seats"].pop("TR"),
            lambda rows: rows[-1]["seats"]["BR"].update(label="new"),
            lambda rows: rows[-1]["seats"]["BR"].update(label=None),
            lambda rows: rows[-1]["seats"]["BR"].update(label="a"),
            lambda rows: rows[-1]["seats"]["BR"].update(bet=None, bet_step=0),
            lambda rows: rows[-1]["seats"]["BR"].update(bet=1500),
            lambda rows: rows[-1]["seats"]["BR"].update(bet=300),
            lambda rows: rows[-1]["seats"]["BR"].update(bet_step=10, bet_exact=False),
            lambda rows: rows[-1]["seats"]["BR"].update(bet_conflict=True),
            lambda rows: rows[-1]["seats"]["BR"].update(badge="allin"),
            lambda rows: rows[-1]["seats"]["BR"].update(stack=0),
            lambda rows: rows[-2]["seats"]["BR"].update(stack=500),
            lambda rows: rows[-1]["seats"]["ME"].update(stack=200),
            lambda rows: rows[-1]["seats"]["BR"].update(stack=32400),
            lambda rows: rows[-1]["seats"]["BR"].update(cards=False),
            lambda rows: rows[-1]["seats"]["BL"].update(bet=0),
            lambda rows: rows[-1]["seats"]["TL"].update(bet=0),
        ):
            with self.subTest(line=change.__code__.co_firstlineno):
                self.prepare(change=change)
                self.assertIsNone(self.view()["pot"])

    def test_no_stale_or_interrupted_proof(self):
        for obj, key, value in (
            (self.session, "table_size", 9),
            (self.session.hand, "position", ("MP", 5, 5)),
            (self.session.hand, "history_id", 99),
            (self.screen, "_history_time", "4"),
            (self.hand, "pending_pot_snapshot", {}),
            (self.hand, "frame", 99),
        ):
            with self.subTest(key=key), mock.patch.object(obj, key, value):
                self.assertIsNone(self.view()["pot"])
        for kind in ("gap", "input_sent", "uncalled_return", "player_changed"):
            with self.subTest(kind=kind):
                self.hand.record(kind, "3", reason="unread_bet")
                self.assertIsNone(self.view()["pot"])
                self.hand.events.pop()
