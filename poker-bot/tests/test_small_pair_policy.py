"""The 22--66 exclusion remains outside the approved bounded limp window."""

import unittest
from itertools import combinations, product

from pokerbot.poker import strategy as st


class TestSmallPairPolicy(unittest.TestCase):
    def test_real_44_co_and_33_sb_opens_are_now_folds(self):
        # 4beb8d2eef5a:26 and :28 used to open 15000 and isolate to 30000.
        for hole, call, pot, pos in (
            (["4d", "4c"], 5000, 7495, "CO"),
            (["3s", "3d"], 2505, 17450, "SB"),
        ):
            with self.subTest(hole=hole, pos=pos):
                self.assertEqual(
                    st.decide(hole, [], call, pot, 5000, pos, 5)[0], "fold"
                )

    def test_66_no_longer_opens_the_real_five_seat_mp_chart(self):
        self.assertEqual(st.preflop(["6c", "6d"], 10, 10, "MP", 5, 15)[0], "fold")

    def test_each_small_pair_folds_outside_the_new_limp_window(self):
        for rank, suits, size, pos in product(
            "23456",
            combinations("shdc", 2),
            (5, 6, 9),
            ("MP", "CO", "BTN", "SB", "BB", None),
        ):
            hole = [rank + suit for suit in suits]
            with self.subTest(hole=hole, size=size, pos=pos):
                for call, pot in ((5, 25), (10, 15), (30, 45), (40, 55)):
                    for eff in (None, 100, 600, 10000):
                        # These deep cheap limps are covered explicitly in test_limped_pots.
                        if (
                            size == 5
                            and pos in ("SB", "CO", "BTN")
                            and call == 5
                            and eff in (600, 10000)
                        ):
                            continue
                        # The deep BB set-mine of a raise up to 4bb (2026-12-02) is covered in
                        # test_bb_defense_wider; a 5bb raise (call 40) still folds here.
                        if (
                            size == 5
                            and pos == "BB"
                            and call <= 30
                            and eff in (600, 10000)
                        ):
                            continue
                        ctx = {"eff": eff, "villain": None, "pusher": True}
                        self.assertEqual(
                            st.decide(hole, [], call, pot, 10, pos, size, ctx=ctx)[0],
                            "fold",
                        )

    def test_small_pair_checks_for_free_even_with_a_short_stack_or_limpers(self):
        for rank, eff, size in product("23456", (None, 50, 1000), (5, 6, 9)):
            with self.subTest(rank=rank, eff=eff, size=size):
                self.assertEqual(
                    st.decide(
                        [rank + "s", rank + "d"],
                        [],
                        0,
                        30,
                        10,
                        "BB",
                        size,
                        ctx={"eff": eff},
                    )[0],
                    "check",
                )

    def test_exclusion_also_applies_after_a_previous_preflop_raise(self):
        for rank in "23456":
            with self.subTest(rank=rank):
                result = st.preflop(
                    [rank + "c", rank + "d"],
                    40,
                    10,
                    "BTN",
                    5,
                    95,
                    {"aggressor": True, "eff": 100, "pusher": True},
                )
                self.assertEqual(result[0], "fold")

    def test_77_keeps_its_existing_open_and_short_push(self):
        self.assertEqual(st.preflop(["7c", "7d"], 10, 10, "MP", 5, 15)[0], "raise")
        self.assertEqual(
            st.preflop(["7c", "7d"], 5, 10, "SB", 5, 15, {"eff": 100})[0],
            "allin",
        )

    def test_opponent_range_models_can_still_contain_small_pairs(self):
        self.assertIn("22", st.open_range("BTN", 5))
        self.assertIn("66", st.open_range("MP", 9))

    def test_preflop_playability_recognizes_only_the_new_small_pair_positions(self):
        for rank in "23456":
            with self.subTest(rank=rank):
                for pos in ("SB", "CO", "BTN", "MP", "BB", None):
                    self.assertEqual(
                        st.playable_preflop([rank + "c", rank + "d"], pos, 5, 100, 10),
                        # The BB joined on 2026-12-02 (set-mine).
                        pos in ("SB", "CO", "BTN", "BB"),
                    )

    def test_a_set_after_a_free_flop_uses_the_existing_postflop_rules(self):
        self.assertEqual(
            st.decide(["5h", "5d"], ["5c", "Kd", "2s"], 0, 200, 10, "BB", 5)[0],
            "raise",
        )


if __name__ == "__main__":
    unittest.main()
