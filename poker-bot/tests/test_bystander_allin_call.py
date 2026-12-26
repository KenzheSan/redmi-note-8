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
        pot=41700,
        pot_step=1,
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


def model(equity, hole=HOLE):
    """A range model where TL raised on the flop and BR only acted before it."""

    def act(street, action):
        return [dict(street=street, action=action)]

    return dict(
        known=True,
        equity=equity,
        stderr_equity=0.0,
        hole=list(hole),
        board=list(BOARD),
        assumptions=dict(
            TL=dict(actions=act("flop", "raise"), skipped=[]),
            BR=dict(actions=act("preflop", "call"), skipped=[]),
        ),
    )


def respond(evidence, pot=183750, call=67900, hole=HOLE, opponents=2, **changes):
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
    return st.postflop(hole, BOARD, call, pot, False, opponents, ctx)


class TestBystanderAllinCall(unittest.TestCase):
    def test_aces_call_the_shove_over_the_raise(self):
        evidence = proof(frames())
        self.assertEqual(evidence["bystanders"], ["BR"])
        action, why, _ = respond(evidence)
        self.assertEqual(action, "call", why)
        self.assertIn("allin raise call", why)

    def test_the_range_model_still_refuses_a_low_equity(self):
        """Review 2026-12-26: BR cannot act on the flop, which hid the equity of 15%."""
        hole = ["Kd", "4d"]
        evidence = dict(proof(frames()), hole=hole)
        self.assertEqual(
            respond(evidence, hole=hole, equity=model(0.15, hole))[0], "fold"
        )
        self.assertEqual(respond(proof(frames()), equity=model(0.7))[0], "call")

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

    def test_a_read_zero_stack_is_proven_for_every_rule_as_before(self):
        """Review 2026-12-26: AhKd lost its call at 19% when BR showed a zero stack."""
        snapshots = frames()
        for snapshot in snapshots:
            snapshot["seats"]["BR"].update(stack=0, stack_step=1)
        evidence = proof(snapshots)
        self.assertEqual(evidence["bystanders"], ["BR"])
        self.assertTrue(
            facing_bet.allin_proven({"raise_allin_proof": evidence}, HOLE, BOARD, 2)
        )

    def test_the_badge_misread_as_a_tiny_stack_keeps_the_proof(self):
        """The All-in label over the stack is read as 11 at step 0 (354 hands, 8413dce965b5:273)."""
        snapshots = frames()
        for snapshot in snapshots:
            snapshot["seats"]["BR"].update(stack=11, stack_step=0)
        self.assertEqual(respond(proof(snapshots), equity=model(0.7))[0], "call")
        snapshots = frames()
        snapshots[1]["seats"]["BR"].update(stack=11, stack_step=0)
        self.assertEqual(respond(proof(snapshots))[0], "call")
        for stack, step in ((11, 1), (8280, 0)):
            with self.subTest(stack=stack, step=step):
                snapshots[1]["seats"]["BR"].update(stack=stack, stack_step=step)
                self.assertEqual(respond(proof(snapshots))[0], "fold")

    def test_the_other_all_in_rules_do_not_use_the_proof(self):
        evidence = proof(frames())
        self.assertFalse(
            facing_bet.allin_proven({"raise_allin_proof": evidence}, HOLE, BOARD, 2)
        )


def reraised(top=80000, behind=25000, br=None):
    """TL led 4 000, we raised to 37 100 and he made it 80 000 with 25 000 behind."""
    snapshots = frames()
    snapshots[-1] = frame(16, "ME", seat(behind, top), seat(567900, 37100), br)
    hand = history.HandHistory("h", list(HOLE))
    hand.events = snapshots
    hand.previous = deepcopy(snapshots[-1])
    hand.profile_ids = players.identities(snapshots[-1]["seats"])
    return call_bounds.street_depth_upper(
        hand, HOLE, BOARD, ["TL", "BR"], snapshots[-1]["time"]
    )


class TestBystanderCommittedRaise(unittest.TestCase):
    """Agreed with the user 2026-12-26: AA folded at 21% to a raise that left 25 000 behind."""

    def answer(self, depth, **changes):
        base = dict(villain_allin=False, eff_low=103996, depth_upper=depth)
        return respond(None, pot=158750, call=42900, **{**base, **changes})

    def test_aces_shove_over_the_raise(self):
        depth = reraised()
        self.assertEqual(depth["bystanders"], ["BR"])
        action, why, amount = self.answer(depth)
        self.assertEqual((action, amount), ("allin", 105000), why)
        self.assertIn("committed raise allin", why)

    def test_heads_up_aces_shove_when_the_opponent_led(self):
        """Agreed with the user 2026-12-26: a lead leaves no unbet frame on our turn."""
        snapshots = frames()
        snapshots[-1] = frame(16, "ME", seat(25000, 80000), seat(567900, 37100))
        for snapshot in snapshots:
            del snapshot["seats"]["BR"]
        hand = history.HandHistory("h", list(HOLE))
        hand.events = snapshots
        hand.previous = deepcopy(snapshots[-1])
        hand.profile_ids = players.identities(snapshots[-1]["seats"])
        depth = call_bounds.street_depth_upper(
            hand, HOLE, BOARD, ["TL"], snapshots[-1]["time"]
        )
        action, why, amount = self.answer(
            depth,
            opponents=1,
            all_in_signal=False,
            raise_allin_kinds={"TL": "station"},
        )
        self.assertEqual((action, amount), ("allin", 105000), why)

    def test_a_noisy_all_in_label_keeps_the_shove(self):
        noise = seat(11, 0, badge="allin")
        noise["stack_step"] = 0
        self.assertEqual(self.answer(reraised(br=noise))[0], "allin")

    def test_without_the_proof_the_fold_stays(self):
        for record in (seat(8280, 0), seat(None, 4000, badge="allin")):
            with self.subTest(record=record):
                self.assertEqual(self.answer(reraised(br=record))[0], "fold")
        self.assertEqual(self.answer(None)[0], "fold")
        for change in (
            dict(villain_allin=True),
            dict(raise_allin_kinds={"TL": "unconfirmed", "BR": "station"}),
            dict(equity=model(0.15)),
        ):
            with self.subTest(change=change):
                self.assertNotEqual(self.answer(reraised(), **change)[0], "allin")


class TestShoverProvenByBadge(unittest.TestCase):
    """Agreed with the user 2026-12-26: one read of the street plus the All-in badge prove the shove
    when the bet takes that whole read (8413dce965b5:335 had a single read of 86 500)."""

    def snapshots(self, read=105000, top=105000, **shover):
        """TL's stack is read once, disputed on the bet frame, and gone under the shove."""
        result = frames()[1:]
        result[0]["seats"]["TL"].update(stack=read)
        result[1]["seats"]["TL"].update(stack=51000, stack_step=0)
        result[2]["seats"]["TL"].update(bet=top, **shover)
        return result

    def test_one_read_and_the_badge_call(self):
        self.assertEqual(respond(proof(self.snapshots()))[0], "call")

    def test_the_label_misread_as_a_tiny_stack_calls(self):
        """The shover's own All-in label was read as 11 in 68 of 519 decisions."""
        noise = dict(stack=11, stack_step=0)
        self.assertEqual(respond(proof(self.snapshots(**noise)))[0], "call")

    def test_anything_less_keeps_the_fold(self):
        cases = dict(
            no_badge=dict(badge=None),
            noise_without_badge=dict(badge=None, stack=11, stack_step=0),
            chips_left=dict(top=80000),
            bet_above_the_read=dict(top=140000),
            disputed_big_stack=dict(stack=50000, stack_step=0),
        )
        for name, change in cases.items():
            with self.subTest(name=name):
                self.assertIsNone(proof(self.snapshots(**change)))

    def test_no_read_at_all_keeps_the_fold(self):
        snapshots = self.snapshots()
        snapshots[0]["seats"]["TL"].update(stack=None, stack_step=0)
        self.assertIsNone(proof(snapshots))


if __name__ == "__main__":
    unittest.main()
