"""River nuts after a raise of our delivered bet go All-in (agreed with the user 2026-12-05)."""

import gzip
import json
import unittest
from contextlib import ExitStack
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from pokerbot.adapters import android
from pokerbot.adapters.vision import cards as card_vision
from pokerbot.adapters.vision import image as screen_image
from pokerbot.adapters.vision import table as table_vision
from pokerbot.engine import actions, loop, observations, tracking
from pokerbot.engine.state import HandState, SessionState
from pokerbot.poker import facing_bet
from pokerbot.poker import strategy as st
from tests.test_allin_raise_call import recorded

FIXTURE = Path(__file__).parent / "fixtures" / "river-nuts-reraise-20261205.json.gz"
A3, A2 = "05663b9380fe:36", "129ee0c91983:75"
A3_BOARD = ("4d", "5s", "9s", "Ks", "Ad")
A2_BOARD = ("Js", "4s", "Ah", "5c", "Qs")
ALLIN = "strong river wet vs1 river nuts reraise allin"


def raised_ctx(**changes):
    """Journal 2026-12-04 22:57 (05663b9380fe:36, seq 94): A♠3♠ bet 9 990, Fisno raised to 34 900."""
    ctx = dict(
        eff=None,
        eff_low=52736,
        hero_stack_low=194500,
        hero_bet_low=9985,
        owed_low=24851,
        owed_high=25014,
        shown_call=34900,
        villain=None,
        villain_allin=False,
        all_in_signal=False,
        raise_allin_proof=None,
        amount_conflict=False,
        hero_stack_conflict=False,
        raised_this_street=True,
        bet_delivered_this_street=True,
    )
    ctx.update(changes)
    return ctx


def a3(board=A3_BOARD, hole=("As", "3s"), opponents=1, **changes):
    return st.decide(
        list(hole),
        list(board),
        24915,
        64850,
        1000,
        "BB",
        5,
        False,
        opponents,
        raised_ctx(**changes),
    )


class TestRiverNutsReraise(unittest.TestCase):
    def test_the_nut_flush_raised_on_0412_goes_all_in_with_our_whole_stack(self):
        self.assertEqual(a3(), ("allin", ALLIN, 194500 + 9985))

    def test_the_nut_flush_raised_on_2511_goes_all_in_without_a_read_villain_stack(
        self,
    ):
        ctx = raised_ctx(
            eff_low=26406,
            hero_stack_low=208500,
            hero_bet_low=3655,
            owed_low=7325 - 3664,
            owed_high=7334 - 3655,
            shown_call=7330,
        )
        self.assertEqual(
            st.decide(
                ["As", "2s"], list(A2_BOARD), 3675, 15750, 500, "BB", 5, False, 1, ctx
            ),
            ("allin", ALLIN, 208500 + 3655),
        )

    def test_a_second_attempt_on_the_street_calls(self):
        self.assertEqual(
            a3(allin_attempted_this_street=True),
            ("call", "strong river wet vs1 river nuts reraise call after attempt", 0),
        )

    def test_unproven_money_or_an_all_in_sign_keeps_the_call(self):
        for changes in (
            dict(villain_allin=True),
            dict(all_in_signal=True),
            dict(raise_allin_proof={"upper": 300}),
            dict(amount_conflict=True),
            dict(hero_stack_conflict=True),
            dict(hero_stack_low=None),
            dict(hero_bet_low=None),
            dict(bet_delivered_this_street=False),
            dict(hero_stack_low=20000),
        ):
            with self.subTest(**changes):
                self.assertEqual(a3(**changes), ("call", "strong river wet vs1", 0))

    def test_a_raise_the_frame_bets_do_not_prove_keeps_the_call(self):
        for changes in (
            dict(owed_low=None, owed_high=None),
            dict(owed_low=0, owed_high=0),
            dict(owed_low=24851, owed_high=None),
            dict(owed_low=25000, owed_high=25100),
            dict(owed_low=24000, owed_high=24900),
        ):
            with self.subTest(**changes):
                self.assertEqual(a3(**changes), ("call", "strong river wet vs1", 0))

    def test_kings_kicker_to_board_quads_goes_all_in_outside_the_strong_class(self):
        ctx = raised_ctx(
            hero_stack_low=100000,
            hero_bet_low=10000,
            shown_call=30000,
            owed_low=19950,
            owed_high=20050,
        )
        quads = ["Ah", "Ad", "Ac", "2d", "As"]
        self.assertEqual(
            st.decide(["Kh", "Qc"], quads, 20000, 60000, 1000, "BB", 5, False, 1, ctx),
            (
                "allin",
                "weak river dry vs1" + facing_bet.RIVER_NUTS_RERAISE_ALLIN,
                110000,
            ),
        )
        self.assertEqual(
            st.decide(["Kh", "Qc"], quads, 20000, 60000, 1000, "BB", 5, False, 2, ctx)[
                0
            ],
            "call",
        )
        self.assertEqual(
            st.decide(["Qh", "Jc"], quads, 20000, 60000, 1000, "BB", 5, False, 1, ctx),
            ("fold", "weak river dry vs1", 0),
        )

    def test_two_opponents_keep_the_call(self):
        self.assertEqual(a3(opponents=2)[0], "call")

    def test_a_beatable_flush_keeps_the_call(self):
        ctx = raised_ctx(hero_stack_low=208500, hero_bet_low=3655, shown_call=7330)
        self.assertEqual(
            st.decide(
                ["Ks", "7s"], list(A2_BOARD), 3675, 15750, 500, "BB", 5, False, 1, ctx
            )[0],
            "call",
        )

    def test_a_hand_that_only_plays_the_board_keeps_the_call(self):
        self.assertEqual(
            a3(board=("Th", "Jh", "Qh", "Kh", "Ah"), hole=("2c", "3d"))[0], "call"
        )

    def test_the_turn_keeps_the_call(self):
        self.assertEqual(a3(board=A3_BOARD[:4])[0], "call")


def rows(hand_id):
    return deepcopy(json.loads(gzip.decompress(FIXTURE.read_bytes()))[hand_id])


class TestRiverNutsReraiseRuntime(unittest.TestCase):
    """Both journal hands through the real loop: our stack and bet come from the frame's seats."""

    def run_scene(self, hand_id, call_label, *, depth_low=None, street_action="raise"):
        hand, decision = recorded(hand_id, rows(hand_id))
        board = hand.previous["board"]
        seats = hand.previous["seats"]
        journal_rows = []
        hand.pot_ledger.context = lambda call: {
            "required": False,
            "known": False,
            "reasons": ["contributions_unknown"],
            "obligations": {},
        }
        journal = SimpleNamespace(
            hand=hand,
            key=1,
            disabled=False,
            event=lambda kind, now, **fields: journal_rows.append(
                dict(type=kind, **fields)
            ),
        )
        session = SessionState(
            history=journal,
            hand=HandState(
                hole=tuple(hand.hole),
                history_id=1,
                observed=True,
                dealer=hand.previous["dealer"],
                dealer_confirmed=True,
                depth_low=decision["eff_low"] if depth_low is None else depth_low,
                street_actions={5: street_action},
                bet_delivered_board=tuple(board),
                raised_board=tuple(board),
            ),
        )
        raw = {
            "items": [],
            "bb": decision["bb"],
            "pot": hand.previous["pot"],
            "pot_step": hand.previous["pot_step"],
            "call": seats["BR"]["bet"],
            "call_step": 100,
            "call_known": True,
            "buttons": [
                ("Fold", 140, 2150),
                (call_label, 500, 2140),
                ("Raise", 835, 2150),
            ],
        }
        info = dict(raw, pot=decision["pot"])
        view = {seat: tracking._depth_view(rec) for seat, rec in seats.items()}
        screen = SimpleNamespace(_bot_call_seats=seats)
        args = SimpleNamespace(
            dry_run=False, bb=None, varied_lines=False, auto_notes=False
        )
        with ExitStack() as stack:

            def mocked(obj, name, **kwargs):
                return stack.enter_context(mock.patch.object(obj, name, **kwargs))

            mocked(loop.android, "grab", return_value=screen)
            mocked(loop.events, "timestamp", return_value=hand.previous["time"])
            mocked(loop.cards, "read_cards", return_value=(hand.hole, board, []))
            mocked(loop.observations, "read_frame_table", return_value=raw)
            mocked(loop.observations, "decision_table", return_value=info)
            mocked(loop.observations, "observe_history")
            mocked(loop.observations, "observe_shown")
            mocked(loop.actions, "handle_open_panel", return_value=False)
            mocked(loop.table, "screen_kind", return_value="table")
            mocked(loop.tracking, "track_hand")
            mocked(loop, "pre_step")
            mocked(loop.player_notes, "maybe_start", return_value=False)
            mocked(loop.tracking, "hand_position", return_value=("BB", 5, 5))
            mocked(
                loop.tracking,
                "table_context",
                return_value=([(n, 0, 0) for n in seats], view, ["BR"], None),
            )
            mocked(loop.hand_analysis, "context", return_value=None)
            mocked(loop.range_diagnostics, "prepare", return_value=None)
            mocked(loop.range_diagnostics, "record")
            mocked(loop.logger, "log")
            mocked(loop.logger, "safe_log")
            tap = mocked(loop.actions, "tap")
            shove = mocked(loop.actions, "do_raise", return_value="raised via max")
            loop.turn_step(session, args, [])
        decision = next(e for e in journal_rows if e["type"] == "decision")
        return decision, tap, shove

    def assert_shove(self, hand_id, call_label, target):
        decision, tap, shove = self.run_scene(hand_id, call_label)
        self.assertEqual(decision["action"], "allin")
        self.assertIn(facing_bet.RIVER_NUTS_RERAISE_ALLIN, decision["why"])
        tap.assert_not_called()
        shove.assert_called_once()
        self.assertEqual(shove.call_args.args[1], target)
        self.assertIs(shove.call_args.kwargs["allin"], True)
        self.assertIs(shove.call_args.kwargs["lower_bound_push"], False)
        self.assertIs(shove.call_args.kwargs["call_fallback"], True)

    def test_0412_shoves_our_whole_stack(self):
        self.assert_shove(A3, "Call 34.9K", 194500 + 9985)

    def test_2511_shoves_our_whole_stack(self):
        self.assert_shove(A2, "Call 7.33K", 208500 + 3655)

    def test_a_lower_bound_equal_to_the_target_does_not_enable_max_above_it(self):
        _, _, shove = self.run_scene(A3, "Call 34.9K", depth_low=194500 + 9985)
        self.assertIs(shove.call_args.kwargs["lower_bound_push"], False)

    def test_after_an_attempt_the_street_calls(self):
        decision, tap, shove = self.run_scene(A3, "Call 34.9K", street_action="allin")
        self.assertEqual(decision["action"], "call")
        self.assertIn(facing_bet.RIVER_NUTS_RERAISE_CALL, decision["why"])
        shove.assert_not_called()
        tap.assert_called_once()


def preset(amount, upper=None, y=1910):
    return table_vision.PanelPreset(amount, 712, y, amount if upper is None else upper)


HERO_SEAT = dict(stack=195000, stack_step=1000, bet=9990, bet_step=10)


def facing_raise_bar(*extra):
    """The 04.12 bar: a 34.9K Call in the middle and Raise on the right."""
    return {
        "bb": 1000,
        "call": 34900,
        "call_step": 100,
        "call_known": True,
        "items": [{"t": "500/1000", "x": 460, "y": 100, "w": 120, "h": 30}],
        "buttons": [
            ("Fold", 140, 2150),
            ("Call 34.9K", 509, 2132),
            ("Raise", 835, 2150),
            *extra,
        ],
    }


class TestRiverNutsReraiseExecutor(unittest.TestCase):
    """The All-in target is our whole stack; the panel's top preset decides what goes in."""

    def setUp(self):
        self.session = SessionState(hand=HandState(hole=("As", "3s"), history_id=101))

    def push(self, panel, bar=None, **options):
        with (
            mock.patch.object(
                observations,
                "read_frame_table",
                return_value=bar or facing_raise_bar(),
            ),
            mock.patch.object(
                actions, "tap", return_value=SimpleNamespace(returncode=0)
            ) as tap,
            mock.patch.object(android, "grab", return_value=SimpleNamespace()),
            mock.patch.object(actions, "_hero_seat", return_value=HERO_SEAT),
            mock.patch.object(
                card_vision,
                "read_cards",
                return_value=(["As", "3s"], list(A3_BOARD), []),
            ),
            mock.patch.object(table_vision, "our_turn", return_value=True),
            mock.patch.object(screen_image, "png_from"),
            mock.patch.object(table_vision, "read_panel", return_value=panel),
            mock.patch.object(
                actions, "tap_at", return_value=SimpleNamespace(returncode=0)
            ) as tap_at,
            mock.patch.object(android, "swipe") as swipe,
            mock.patch.object(loop.time, "sleep"),
        ):
            result = actions.do_raise(
                self.session,
                194500 + 9985,
                allin=True,
                expected_cards=(("As", "3s"), A3_BOARD),
                minimum_amount=1000,
                **options,
            )
        swipe.assert_not_called()
        return result, tap, tap_at

    def test_a_shorter_raiser_gets_the_max_preset_of_the_short_panel(self):
        panel = {
            "min": preset(54300, 54399),
            "max": preset(54300, 54399, y=1190),
            "cancel": (None, 712, 2120),
        }
        result, _, tap_at = self.push(panel, call_fallback=True)
        self.assertEqual(result, "raised via max=54300")
        self.assertEqual(tap_at.call_args.args[1:4], (712, 1190, "allin"))

    def test_a_deeper_raiser_gets_our_all_in(self):
        panel = {
            "min": preset(59810),
            "plus2": preset(61810, y=1729),
            "half": preset(99600, 99699, y=1551),
            "pot": preset(164000, 164999, y=1371),
            "allin": preset(205000, 205999, y=1190),
            "cancel": (None, 712, 2120),
        }
        result, _, tap_at = self.push(panel, call_fallback=True)
        self.assertEqual(result, "raised via allin=205000")
        self.assertEqual(tap_at.call_args.args[1:4], (712, 1190, "allin"))

    def test_an_unreadable_right_button_with_an_unproven_call_keeps_the_call(self):
        bar = facing_raise_bar(("~", 910, 2140), ("~", 600, 2160))
        result, tap, tap_at = self.push({}, bar, call_fallback=True)
        self.assertEqual(result, "raise unavailable -> call")
        tap.assert_called_once_with(self.session, "mid", action="call")
        tap_at.assert_not_called()

    def test_without_the_call_fallback_the_same_frame_still_folds(self):
        bar = facing_raise_bar(("~", 910, 2140), ("~", 600, 2160))
        result, tap, _ = self.push({}, bar)
        self.assertEqual(result, "raise unavailable -> fold")
        tap.assert_called_once_with(self.session, "left", action="fold")


if __name__ == "__main__":
    unittest.main()
