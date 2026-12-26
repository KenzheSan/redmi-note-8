"""Agreed with the user 2026-12-26: a player all-in since an earlier street is not a second live
opponent when another player shoves over our raise, so the price limit is the heads-up third.

Real hand up to our raise: A♥A♦ 26.12 15:39 on T♦3♠K♥, BR all-in since preflop, TL (station) bet
4 000 into 41 650. The shove is a constructed continuation (review 2026-12-26)."""

import unittest
from copy import deepcopy

from pokerbot.poker import call_bounds, facing_bet, history, players
from pokerbot.poker import strategy as st

HOLE = ["Ah", "Ad"]
BOARD = ["Td", "3s", "Kh"]
BB = 2000


def seat(stack, bet, step=1, badge=None, label=None):
    return dict(
        stack=stack,
        stack_step=step if stack is not None else 0,
        bet=bet,
        bet_step=1,
        bet_exact=True,
        bet_conflict=False,
        cards=True,
        badge=badge,
        label=label,
    )


def frame(number, actor, tl, me, br=None):
    return dict(
        type="snapshot",
        seq=number,
        frame=number,
        street="flop",
        time=f"2026-12-26T15:39:{number:02d}",
        board=list(BOARD),
        bb=BB,
        actor=actor,
        all_in=[],
        seats=dict(
            TL=dict(tl, label="dev406"),
            BR=dict(br or seat(None, 0, badge="allin"), label="dev900"),
            ME=me,
        ),
    )


def frames():
    return [
        frame(13, "TL", seat(105000, 0), seat(605000, 0)),
        frame(14, "TL", seat(105000, 0), seat(605000, 0)),
        frame(15, "ME", seat(101000, 4000), seat(605000, 0)),
        frame(16, "ME", seat(None, 105000, badge="allin"), seat(567900, 37100)),
    ]


def proof(snapshots):
    hand = history.HandHistory("h", list(HOLE))
    hand.events = snapshots
    current = snapshots[-1]
    hand.frame, hand.street = current["frame"], "flop"
    hand.previous = deepcopy(current)
    hand.profile_ids = players.identities(current["seats"])
    return call_bounds.raise_allin_proof(
        hand, HOLE, BOARD, ["TL", "BR"], current["time"], BB
    )


def respond(evidence, pot=183750, call=67900, **changes):
    ctx = dict(
        bb=BB,
        eff=None,
        eff_low=100000,
        hero_stack_low=567900,
        hero_covers=True,
        owed_low=call,
        owed_high=call,
        hero_bet_low=37100,
        shown_call=105000,
        villain="station",
        raise_allin_kinds={"TL": "station", "BR": "station"},
        raised_this_street=True,
        bet_delivered_this_street=True,
        all_in_signal=True,
        villain_allin=True,
        equity={"known": False},
        raise_allin_proof=evidence,
    )
    ctx.update(changes)
    return st.postflop(HOLE, BOARD, call, pot, False, 2, ctx)


class TestBystanderAllinCall(unittest.TestCase):
    def test_aces_call_the_shove_over_the_raise(self):
        evidence = proof(frames())
        self.assertEqual(evidence["bystanders"], ["BR"])
        action, why, _ = respond(evidence)
        self.assertEqual(action, "call", why)
        self.assertIn("allin raise call", why)

    def test_above_a_third_the_fold_stays(self):
        self.assertEqual(respond(proof(frames()), pot=120000)[0], "fold")

    def test_other_refusals_stay(self):
        evidence = proof(frames())
        for change in (
            dict(raise_allin_kinds={"TL": "reg", "BR": "station"}),
            dict(raise_allin_kinds={"TL": "station", "BR": "nit"}),
            dict(hero_covers=False),
            dict(amount_conflict=True),
            dict(raise_allin_proof=None),
        ):
            with self.subTest(change=change):
                self.assertEqual(respond(evidence, **change)[0], "fold")

    def test_the_badge_must_stand_on_every_frame_of_the_street(self):
        cases = dict(
            late_badge=(0, seat(None, 0)),
            read_stack=(1, seat(8280, 0)),
            bet_this_street=(2, seat(None, 4000, badge="allin")),
            unread_bet=(3, seat(None, None, badge="allin")),
        )
        for name, (index, record) in cases.items():
            with self.subTest(name=name):
                snapshots = frames()
                snapshots[index]["seats"]["BR"] = dict(record, label="dev900")
                self.assertIsNone(proof(snapshots))

    def test_one_frame_or_another_player_proves_nothing(self):
        self.assertIsNone(proof(frames()[-1:]))
        snapshots = frames()
        snapshots[0]["seats"]["BR"]["label"] = "dev901"
        self.assertIsNone(proof(snapshots))

    def test_the_other_all_in_rules_do_not_use_the_proof(self):
        evidence = proof(frames())
        self.assertFalse(
            facing_bet.allin_proven({"raise_allin_proof": evidence}, HOLE, BOARD, 2)
        )


if __name__ == "__main__":
    unittest.main()
