"""ATs, AJ, AQ, JJ and TT call the big raise of an opponent on tilt (agreed 2026-12-29, backlog 77).
TT, AQ and AT are folds from the journal."""

import os
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

from pokerbot.adapters import journal
from pokerbot.adapters.vision import layout, table
from pokerbot.engine import decision_context, observations, tracking
from pokerbot.engine.state import HandState, SessionState
from pokerbot.poker import hand_story, preflop, rule_report, strategy, tilt


def spot(hole, call, pot, bb, pos, raiser, kinds, **ctx):
    base = dict(
        eff=None,
        villain=None,
        opponents=len(kinds),
        live_behind=len(kinds) - 1,
        shown_call=call,
        owed_low=call - 100,
        owed_high=call + 99,
        owed_by_seat={
            seat: call + 99 if seat == raiser else call // 2 for seat in kinds
        },
        hero_stack_low=250 * bb,
        amount_conflict=False,
        hero_stack_conflict=False,
        villain_allin=False,
        all_in_signal=False,
        raise_allin_kinds=kinds,
        tilting_seats=(raiser,),
    )
    return dict(
        hole=hole.split(), call=call, pot=pot, bb=bb, pos=pos, ctx=dict(base, **ctx)
    )


TT = spot(
    "Td Tc",
    92950,
    115500,
    2000,
    "MP",
    "BL",
    {"BL": "station"},
    owed_high=93949,
    owed_by_seat={"TR": 0, "BR": 0, "BL": 93949},
    eff_low=101051,
)
AQ = spot(
    "Ac Qc",
    29050,
    85550,
    2000,
    "BB",
    "BL",
    {"TR": None, "BL": "station"},
    live_behind=0,
    owed_high=29149,
    owed_by_seat={"TR": 16749, "BR": 0, "BL": 29149},
    eff_low=117951,
)
AT = spot("Ac Tc", 23905, 32350, 1000, "MP", "BL", {"BL": None}, eff_low=25346)


def decide(hand, **changes):
    ctx = dict(hand["ctx"], **changes)
    return strategy.decide(
        hand["hole"],
        [],
        hand["call"],
        hand["pot"],
        hand["bb"],
        pos=hand["pos"],
        size=5,
        aggressor=True,
        opponents=ctx["opponents"],
        ctx=ctx,
    )


class TestTiltCall(unittest.TestCase):
    def assert_folds(self, hand, **changes):
        self.assertEqual(decide(hand, **changes)[0], "fold")

    def test_real_folds_become_calls(self):
        for hand in (TT, AQ, AT):
            with self.subTest(hole=hand["hole"]):
                action, why, _ = decide(hand)
                self.assertEqual(action, "call", why)
                self.assertIn(preflop.TILT_CALL, why)

    def test_only_the_agreed_hands(self):
        for hole in ("Ac Jd", "Ac Jc", "Ac Qd", "Jc Jd"):
            with self.subTest(hole=hole):
                self.assertEqual(decide(dict(AT, hole=hole.split()))[0], "call")
        for hole in ("Ac Td", "9c 9d", "Kc Qc", "Ac 9c"):
            with self.subTest(hole=hole):
                self.assert_folds(dict(AT, hole=hole.split()))

    def test_the_raiser_himself_must_be_on_tilt(self):
        self.assert_folds(AQ, tilting_seats=())
        self.assert_folds(AQ, tilting_seats=("TR",))
        self.assert_folds(AQ, tilting_seats=None)

    def test_price_and_size_limits(self):
        self.assert_folds(dict(TT, bb=1800))
        self.assert_folds(dict(AT, pot=26000))
        self.assert_folds(AT, owed_high=30000, owed_by_seat={"BL": 30000})

    def test_a_second_player_at_the_top_bet_or_two_behind_fold(self):
        self.assert_folds(AQ, owed_by_seat={"TR": 29149, "BL": 29149})
        self.assert_folds(
            AQ,
            opponents=3,
            live_behind=2,
            raise_allin_kinds={"TR": None, "BL": None, "TL": None},
        )
        self.assert_folds(AQ, live_behind=None)

    def test_a_known_all_in_of_a_third_player_keeps_the_fold(self):
        """The label prices the whole pot, but a shorter all-in splits it (review 2026-12-29)."""
        for hand, other in ((AT, "TR"), (AQ, "TR")):
            with self.subTest(hole=hand["hole"]):
                self.assert_folds(hand, pots={"all_in": [other]})
                self.assert_folds(hand, pots={"all_in": ["BL", other]})
                action, why, _ = decide(
                    hand,
                    pots={"all_in": ["BL"]},
                    all_in_signal=True,
                    top_bet_allin=True,
                )
                self.assertEqual(action, "call", why)

    def test_refusals_keep_the_fold(self):
        cases = {
            "nit raiser": dict(raise_allin_kinds={"BL": "nit"}),
            "regular raiser": dict(raise_allin_kinds={"BL": "reg"}),
            "unconfirmed": dict(raise_allin_kinds={"BL": "unconfirmed"}),
            "kinds unread": dict(raise_allin_kinds=None),
            "debt unread": dict(owed_high=None),
            "debts unread": dict(owed_by_seat=None),
            "label outside the debt": dict(owed_low=24000),
            "amount conflict": dict(amount_conflict=True),
            "stack conflict": dict(hero_stack_conflict=True),
            "pot conflict": dict(pot_conflict=True),
            "our stack unread": dict(hero_stack_low=None),
            "call for our whole stack": dict(hero_stack_low=24004),
        }
        for name, changes in cases.items():
            with self.subTest(case=name):
                self.assert_folds(AT, **changes)

    def test_a_nine_seat_table_keeps_the_fold(self):
        hand = AT
        result = strategy.decide(
            hand["hole"],
            [],
            hand["call"],
            hand["pot"],
            hand["bb"],
            pos="MP",
            size=9,
            aggressor=True,
            opponents=1,
            ctx=hand["ctx"],
        )
        self.assertEqual(result[0], "fold")

    def test_the_call_is_reported_in_russian(self):
        self.assertIn(preflop.TILT_CALL, {r[2] for r in rule_report.RULES})
        self.assertIn("на тильте", hand_story.reason(decide(AT)[1]))


def hand(*wagers, bb=1000):
    events = [{"type": "hand_start", "street": "preflop", "bb": bb}]
    for frame, (seat, to, action) in enumerate(wagers):
        events.append(
            dict(
                type="action",
                street="preflop",
                seat=seat,
                to=to,
                action=action,
                frame=frame,
            )
        )
    return events


BIG = hand(("TR", 20000, "raise"))
SMALL = hand(("TR", 3000, "raise"))
LABELS = {"TR": "label:a", "BL": "label:b"}


class TestTiltEvidence(unittest.TestCase):
    def play(self, *hands, seats=None):
        recent = {}
        for events in hands:
            tilt.record(recent, events, seats or LABELS)
        return recent

    def test_two_big_raises_put_a_player_on_tilt(self):
        recent = self.play(BIG, SMALL, BIG)
        self.assertTrue(tilt.tilting(recent, "label:a"))
        self.assertFalse(tilt.tilting(recent, "label:b"))
        self.assertFalse(tilt.tilting(recent, None))
        self.assertFalse(tilt.tilting(self.play(BIG, SMALL), "label:a"))

    def test_tilt_wears_off_after_fifteen_hands(self):
        self.assertTrue(tilt.tilting(self.play(BIG, BIG, *[SMALL] * 13), "label:a"))
        self.assertFalse(tilt.tilting(self.play(BIG, BIG, *[SMALL] * 14), "label:a"))

    def test_hands_without_the_player_do_not_count(self):
        recent = self.play(BIG, BIG)
        for _ in range(20):
            tilt.record(recent, SMALL, {"TR": "label:b"})
        self.assertTrue(tilt.tilting(recent, "label:a"))

    def test_a_call_of_a_big_raise_is_not_a_raise(self):
        events = hand(("TR", 20000, "raise"), ("BL", 20100, "contribution"))
        self.assertEqual(tilt.big_raisers(events), {"TR"})
        ours = hand(("ME", 20000, "raise"), ("BL", 20000, "contribution"))
        self.assertEqual(tilt.big_raisers(ours), set())

    def test_a_raise_first_read_as_a_standing_bet_is_not_the_callers(self):
        def bets(number, **seats):
            seats = {seat: {"bet": bet} for seat, bet in seats.items()}
            return dict(type="snapshot", street="preflop", frame=number, seats=seats)

        def act(number, seat, action, to):
            return dict(
                type="action",
                street="preflop",
                frame=number,
                seat=seat,
                action=action,
                to=to,
            )

        real = [
            {"type": "hand_start", "bb": 1000},
            act(4, "TL", "contribution", 1000),
            bets(4, TL=1000, TR=1000, BR=17500),
            act(7, "TR", "call", 17500),
            bets(7, TL=1000, TR=17500, BR=17500),
        ]
        self.assertEqual(tilt.big_raisers(real), set())
        unread = [dict(e, action="contribution") if e.get("seat") else e for e in real]
        self.assertEqual(tilt.big_raisers(unread), set())
        reraise = real[:3] + [act(7, "TR", "raise", 40000)]
        self.assertEqual(tilt.big_raisers(reraise), {"TR"})
        nobody = [real[0], act(7, "TR", "call", 17500)]
        self.assertEqual(tilt.big_raisers(nobody), set())

    def test_two_equal_bets_of_one_frame_prove_no_raiser(self):
        events = hand(("TR", 20000, "contribution"), ("BL", 20000, "contribution"))
        for event in events[1:]:
            event["frame"] = 5
        self.assertEqual(tilt.big_raisers(events), set())

    def test_below_fifteen_blinds_postflop_and_an_unread_blind_do_not_count(self):
        self.assertEqual(tilt.big_raisers(hand(("TR", 14900, "raise"))), set())
        self.assertEqual(tilt.big_raisers(hand(("TR", 20000, "raise"), bb=None)), set())
        flop = [dict(e, street="flop") for e in BIG[1:]]
        self.assertEqual(tilt.big_raisers(BIG[:1] + flop), set())


def frame(street, **labels):
    seats = {seat: {"label": label} for seat, label in labels.items()}
    return {"type": "snapshot", "street": street, "seats": seats}


class TestPreflopIdentities(unittest.TestCase):
    """The label is covered by the combination's name at showdown: 13.11 10:00 nphne55 became RohnBair
    on the river."""

    def identities(self, *frames, **start):
        players = {seat: {"label": label} for seat, label in start.items()}
        opening = {"type": "hand_start", "street": "preflop", "players": players}
        return tilt.preflop_identities([opening, *frames])

    def test_a_label_misread_after_the_flop_keeps_the_player(self):
        found = self.identities(
            frame("preflop", TR="nphne55", ME=None),
            frame("river", TR="RohnBair", ME=None),
            frame("river", TR=None, ME=None),
            TR="nphne55",
            ME=None,
        )
        self.assertEqual(found, {"TR": "label:nphne55"})

    def test_a_label_first_read_before_the_flop_counts(self):
        found = self.identities(frame("preflop", TR="dev908"), TR=None)
        self.assertEqual(found, {"TR": "label:dev908"})

    def test_another_label_before_the_flop_proves_nobody(self):
        found = self.identities(frame("preflop", TR="dev2", BL="dev3"), TR="dev1")
        self.assertEqual(found, {"BL": "label:dev3"})

    def test_a_shared_label_proves_nobody(self):
        self.assertEqual(self.identities(TR="dev1", BL="dev1"), {})
        moved = self.identities(frame("preflop", TR=None, BL="dev1"), TR="dev1")
        self.assertEqual(moved, {})


class TestTiltRuntime(unittest.TestCase):
    def observe(self, session, labels, board=()):
        seat = dict(stack=100000, bet=0, cards=True, bet_step=1, stack_step=1)
        raw = {
            name: dict(seat, name=None, label=labels.get(name), badge=None)
            for name in "TR ME BL".split()
        }
        with (
            mock.patch.object(table, "table_layout", return_value=layout.SEATS_5),
            mock.patch.object(table, "read_history_seats", return_value=raw),
            mock.patch.object(table, "acting_seat", return_value="ME"),
            mock.patch.object(table, "dealer_seat", return_value="TR"),
            mock.patch.object(observations.raise_watch, "check"),
        ):
            observations.observe_history(
                session,
                SimpleNamespace(),
                SimpleNamespace(bb=None, dry_run=True),
                list(session.hand.hole),
                list(board),
                info=dict(items=[], bb=1000, pot=1500, pot_step=1, buttons=[]),
                force=True,
            )

    def test_a_finished_hand_is_recorded_for_its_players(self):
        with tempfile.TemporaryDirectory() as folder:
            session = SessionState(
                hand=HandState(hole=("Qd", "Td"), history_id=1),
                history=journal.Journal(
                    os.path.join(folder, "history.jsonl"), session_id="s"
                ),
            )
            self.observe(session, {"TR": "a", "BL": "b"})
            session.history.hand.events.extend(BIG[1:])
            self.observe(session, {"TR": "fullhouse"}, ["2c", "7d", "Th"])
            self.assertEqual(session.recent_raises, {})
            session.hand.history_id = 2
            self.observe(session, {})
        self.assertEqual(
            session.recent_raises, {"label:a": (True,), "label:b": (False,)}
        )

    def test_the_context_names_the_seats_on_tilt_before_the_flop(self):
        session = SessionState(
            recent_raises={"label:dev1": (True, True), "label:dev2": (True,)}
        )
        seats = {
            seat: dict(
                label=label, bet=0, bet_step=1, stack=9000, stack_step=1, cards=True
            )
            for seat, label in (("TR", "dev1"), ("BL", "dev2"), ("ME", None))
        }
        self.assertEqual(tracking.tilting_seats(session, seats, ["TR", "BL"]), ("TR",))
        for board, expected in (([], ("TR",)), (["2c", "7d", "Th"], ())):
            with self.subTest(board=board):
                built, _, _ = decision_context.build(
                    session,
                    SimpleNamespace(),
                    board,
                    {"call": 3000, "pot": 4500},
                    history_hand=None,
                    seat_info=seats,
                    in_hand=["TR", "BL"],
                    eff=None,
                    bb=1000,
                )
                self.assertEqual(built["tilting_seats"], expected)


if __name__ == "__main__":
    unittest.main()
