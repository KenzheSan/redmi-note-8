"""A strong hand checks one of four free rivers heads-up when it acts first (agreed with the user 29.11).

Backlog item 14, variant 2b: our river checks held almost no strong hands (4% of 95 checks 24-28.11),
so a reader could bet into every check. The bot bet 71 of 79 strong rivers heads-up 13-28.11. Now a
quarter of them check when we act first; a station keeps the bet (it pays). Last to act a check only
ends the hand and induces nothing, so that keeps the bet too. Real hands from history.jsonl."""

import unittest

from pokerbot.poker import strategy, varied_lines


def scene(**changes):
    # 27.11 18:13 (24e1b2be908a:101): As4h, two pair on 7-K-A-4-3, bet 5425 into 10850 heads-up.
    value = dict(
        hole=["As", "4h"],
        board=["7c", "Kc", "Ad", "4d", "3s"],
        call=0,
        call_known=True,
        free_action_known=True,
        pot_low=10850,
        eff=35350,
        eff_low=35350,
        hero_stack_low=60000,
        bb=500,
        opponents=["TL"],
        opponent_kinds={"TL": {"kind": None, "identity_confirmed": True}},
        attempted=False,
        checked_this_street=False,
        blocked=False,
        hand_id="24e1b2be908a:101",
        aggressor=False,
        prev_street_action="call",
        history_complete=False,
        participation_known=False,
        possible_all_in=None,
        trap_possible_all_in=False,
        money_conflicts=[],
        trap_money_conflicts=[],
        villain=None,
        villain_postflop=None,
        hero_first=True,
    )
    value.update(changes)
    return value


def bet(amount=5425, reason="strong river wet vs1 value", action="raise"):
    return dict(action=action, amount=amount, max_amount=None, reason=reason)


def checks(n=400, baseline=None, **changes):
    return sum(
        varied_lines.evaluate(scene(hand_id=f"s:{i}", **changes), baseline or bet())[
            "action"
        ]
        == "check"
        for i in range(n)
    )


class TestRiverStrongCheck(unittest.TestCase):
    def test_a_quarter_of_strong_rivers_check_when_acting_first(self):
        share = checks() / 400
        self.assertGreater(share, 0.17)
        self.assertLess(share, 0.33)
        # Other real strong rivers: trips (27.11 17:02 QdTd on 9-4-T-T-3) and a set (27.11 18:40 8d8c).
        for hole, board in (
            (["Qd", "Td"], ["9h", "4s", "Th", "Tc", "3s"]),
            (["8d", "8c"], ["Jc", "7h", "Qd", "2s", "8h"]),
        ):
            with self.subTest(hole=hole):
                self.assertGreater(checks(hole=hole, board=board), 0)

    def test_the_mix_is_recorded(self):
        results = [
            varied_lines.evaluate(scene(hand_id=f"s:{i}"), bet()) for i in range(40)
        ]
        checked = [r for r in results if r["action"] == "check"]
        self.assertTrue(checked)
        self.assertEqual(checked[0]["line"], "river_strong_check")
        self.assertEqual(checked[0]["mix"]["check_frequency"], 0.25)

    def test_these_keep_the_bet(self):
        cases = {
            "last to act": dict(hero_first=False),
            "station": dict(villain="station"),
            "station profile": dict(
                opponent_kinds={"TL": {"kind": "station", "identity_confirmed": True}}
            ),
            "multiway": dict(opponents=["TL", "TR"]),
            "already attempted": dict(attempted=True),
            "possible all-in": dict(trap_possible_all_in=True),
            "one pair": dict(hole=["As", "9h"]),
        }
        for name, change in cases.items():
            with self.subTest(name):
                self.assertEqual(checks(n=200, **change), 0)
        with self.subTest("an all-in value bet"):
            self.assertEqual(checks(n=200, baseline=bet(action="allin")), 0)

    def test_after_the_check_a_bet_is_not_folded(self):
        # The strong hand answers a river bet as before: never a fold.
        action, why, _ = strategy.postflop(
            ["As", "4h"],
            ["7c", "Kc", "Ad", "4d", "3s"],
            5425,
            16275,
            False,
            1,
            {"eff": 35350, "bb": 500},
        )
        self.assertIn(action, ("call", "raise", "allin"), why)


if __name__ == "__main__":
    unittest.main()
