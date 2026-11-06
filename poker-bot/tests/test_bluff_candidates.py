"""Conservative offline candidates; these tests never authorize live bets."""

import importlib.util
import unittest


def context(**updates):
    result = {
        "hole": ["As", "Qs"],
        "board": ["2s", "7s", "Jd"],
        "call": 0,
        "pot": 300,
        "pot_step": 1,
        "opponents": ["right"],
        "position": "BTN",
        "last_to_act": True,
        "opponent_checked": True,
        "effective_stack": 1000,
        "possible_all_in": False,
        "identity_known": True,
        "villain": None,
        "action": "check",
        "aggressor": False,
    }
    result.update(updates)
    return result


class TestBluffCandidates(unittest.TestCase):
    def evaluate(self, value):
        self.assertIsNotNone(
            importlib.util.find_spec("pokerbot.poker.bluff_candidates"),
            "The pure offline evaluator must exist",
        )
        from pokerbot.poker.bluff_candidates import evaluate

        return evaluate(value)

    def reject(self, reason, **updates):
        result = self.evaluate(context(**updates))
        self.assertFalse(result["candidate"])
        self.assertEqual(result["category"], "rejected")
        self.assertIn(reason, result["reasons"])
        self.assertIs(result["ev_known"], False)
        return result

    def test_nut_flush_draw_has_eight_conservative_outs(self):
        result = self.evaluate(context())
        self.assertTrue(result["candidate"])
        self.assertEqual(result["category"], "semi_bluff")
        self.assertEqual(result["outs"], 9)
        self.assertEqual(result["clean_outs"], 8)  # Js pairs the board.
        self.assertEqual(result["amount"], 100)
        self.assertEqual(result["max_amount"], 333)
        self.assertEqual(result["zero_equity_fold_threshold"], 0.25)
        self.assertIs(result["ev_known"], False)

    def test_real_hand_38_heads_up_variant_has_nut_straight_outs(self):
        result = self.evaluate(context(hole=["Kc", "Tc"], board=["2d", "Jh", "Qc"]))
        self.assertTrue(result["candidate"])
        self.assertEqual((result["outs"], result["clean_outs"]), (8, 8))

    def test_real_hand_38_multiway_stays_rejected(self):
        self.reject(
            "not_heads_up",
            hole=["Kc", "Tc"],
            board=["2d", "Jh", "Qc"],
            opponents=["left", "top", "right"],
        )

    def test_real_hand_29_was_aggressor_with_only_gutshot(self):
        result = self.reject(
            "existing_aggressor_rules",
            hole=["Jh", "Th"],
            board=["Ad", "Qc", "5d"],
            position="SB",
            aggressor=True,
            last_to_act=False,
        )
        self.assertEqual(result["outs"], 4)
        self.assertIn("draw_too_weak", result["reasons"])

    def test_turn_still_accepts_a_proven_nut_combo_draw(self):
        result = self.evaluate(
            context(hole=["As", "Ks"], board=["2s", "7s", "Qd", "Jc"])
        )
        self.assertTrue(result["candidate"])
        self.assertEqual(result["clean_outs"], 10)

    def test_turn_flush_draw_loses_both_board_pairing_outs(self):
        result = self.reject("clean_outs_insufficient", board=["2s", "7s", "Jd", "4c"])
        self.assertEqual(result["clean_outs"], 7)

    def test_missing_each_required_proof_rejects(self):
        for key in context():
            with self.subTest(key=key):
                incomplete = context()
                del incomplete[key]
                self.assertFalse(self.evaluate(incomplete)["candidate"])

    def test_unknown_and_conflicting_proofs_reject(self):
        for key, value, reason in (
            ("call", None, "call_unknown"),
            ("call", True, "call_unknown"),
            ("call", 10, "facing_bet"),
            ("opponents", None, "opponents_unknown"),
            ("opponents", [None], "opponents_unknown"),
            ("opponents", [], "not_heads_up"),
            ("position", None, "position_unknown"),
            ("position", "?", "position_unknown"),
            ("last_to_act", None, "not_last_to_act"),
            ("last_to_act", 1, "not_last_to_act"),
            ("opponent_checked", False, "opponent_check_unproven"),
            ("opponent_checked", 1, "opponent_check_unproven"),
            ("identity_known", False, "identity_unknown"),
            ("possible_all_in", None, "all_in_unknown"),
            ("possible_all_in", True, "possible_all_in"),
            ("aggressor", None, "aggressor_unknown"),
            ("aggressor", True, "existing_aggressor_rules"),
            ("action", None, "action_unknown"),
            ("action", "raise", "existing_action"),
            ("action", "allin", "existing_action"),
            ("action", "call", "existing_action"),
            ("villain", "station", "excluded_villain"),
            ("villain", "maniac", "excluded_villain"),
        ):
            with self.subTest(key=key, value=value):
                self.reject(reason, **{key: value})

    def test_unknown_amounts_and_inexact_pot_reject(self):
        for value in (None, 0, -1, True, 300.0):
            with self.subTest(pot=value):
                self.reject("pot_unknown", pot=value)
            with self.subTest(stack=value):
                self.reject("effective_stack_unknown", effective_stack=value)
        for step in (None, 0, 1000, True):
            with self.subTest(step=step):
                self.reject("pot_inexact", pot_step=step)

    def test_limit_is_not_shrunk_and_never_converted_to_all_in(self):
        result = self.reject("amount_exceeds_cap", pot=1200, effective_stack=1000)
        self.assertEqual((result["amount"], result["max_amount"]), (400, 333))
        self.reject("amount_zero", pot=2)
        self.assertTrue(
            self.evaluate(context(pot=999, effective_stack=1000))["candidate"]
        )

    def test_invalid_cards_and_unsupported_street_reject(self):
        for hole, board in (
            (["As"], ["2s", "7s", "Jd"]),
            (["As", "As"], ["2s", "7s", "Jd"]),
            (["As", "Qs"], ["2s", "7s", "As"]),
            (["As", "?s"], ["2s", "7s", "Jd"]),
            (None, ["2s", "7s", "Jd"]),
        ):
            with self.subTest(hole=hole, board=board):
                self.reject("cards_invalid", hole=hole, board=board)
        for board in ([], ["2s", "7s", "Jd", "4c", "8c"]):
            self.reject("unsupported_street", board=board)

    def test_possible_flush_straight_and_paired_boards_reject(self):
        for board in (["2s", "7s", "Js"], ["8s", "9s", "Jd"], ["2s", "7s", "7d"]):
            with self.subTest(board=board):
                self.reject("dangerous_board", board=board)

    def test_made_pair_with_draw_and_other_made_hands_reject(self):
        for hole, board in (
            (["As", "Qs"], ["2s", "7s", "Qd"]),
            (["7s", "8s"], ["2s", "7d", "Js"]),
            (["Ac", "Ad"], ["2s", "7s", "Jd"]),
            (["Jc", "Jd"], ["2s", "7s", "Jh"]),
            (["Kc", "Tc"], ["Ad", "Jh", "Qc"]),
        ):
            with self.subTest(hole=hole, board=board):
                self.reject("made_hand", hole=hole, board=board)

    def test_non_nut_flush_draw_does_not_claim_clean_outs(self):
        result = self.reject("clean_outs_insufficient", hole=["Ks", "Qs"])
        self.assertEqual(result["outs"], 9)
        self.assertEqual(result["clean_outs"], 0)

    def test_private_straight_flush_completions_are_clean_nut_outs(self):
        for suit in "shdc":
            with self.subTest(suit=suit):
                result = self.evaluate(
                    context(
                        hole=["K" + suit, "Q" + suit],
                        board=["2h" if suit == "d" else "2d", "J" + suit, "T" + suit],
                    )
                )
                self.assertTrue(result["candidate"], result["reasons"])
                self.assertEqual((result["outs"], result["clean_outs"]), (15, 8))

    def test_a_lower_private_straight_flush_is_not_a_clean_nut_out(self):
        result = self.reject(
            "clean_outs_insufficient", hole=["3s", "4s"], board=["5s", "6s", "Kd"]
        )
        # 2s makes our nut straight flush; 7s loses to an opponent holding 8s9s.
        self.assertEqual((result["outs"], result["clean_outs"]), (15, 4))

    def test_flush_completions_allowing_opponent_straight_flush_are_not_clean(self):
        result = self.reject("clean_outs_insufficient", board=["2s", "5s", "Jd"])
        self.assertEqual(result["outs"], 9)
        self.assertEqual(result["clean_outs"], 5)  # 3s/4s/6s allow a straight flush.

    def test_wheel_straight_flush_can_beat_king_high_nut_flush(self):
        result = self.reject(
            "clean_outs_insufficient", hole=["Ks", "9s"], board=["As", "4s", "Jd"]
        )
        self.assertEqual((result["outs"], result["clean_outs"]), (9, 5))

    def test_private_flush_cards_can_block_opponent_straight_flush_windows(self):
        result = self.evaluate(context(hole=["As", "4s"], board=["2s", "5s", "Jd"]))
        self.assertTrue(result["candidate"])
        self.assertEqual(result["clean_outs"], 8)

    def test_non_nut_straight_end_is_removed(self):
        result = self.reject(
            "clean_outs_insufficient", hole=["8c", "7c"], board=["2d", "9h", "Tc"]
        )
        self.assertEqual(result["outs"], 8)
        self.assertEqual(result["clean_outs"], 4)  # J permits a higher KQ straight.

    def test_wheel_ace_and_six_are_both_nut_straight_completions(self):
        result = self.evaluate(context(hole=["4c", "3c"], board=["2d", "5h", "Ks"]))
        self.assertTrue(result["candidate"])
        self.assertEqual((result["outs"], result["clean_outs"]), (8, 8))

    def test_straight_out_that_puts_three_suited_on_board_is_removed(self):
        result = self.reject(
            "clean_outs_insufficient", hole=["Kc", "Tc"], board=["2d", "Jd", "Qc"]
        )
        self.assertEqual(result["outs"], 8)
        self.assertEqual(result["clean_outs"], 6)

    def test_board_only_and_one_card_draws_are_not_clean_draws(self):
        for hole, board in (
            (["Ac", "Kd"], ["5s", "6h", "7d", "8c"]),
            (["9c", "2h"], ["5s", "6h", "7d", "Kc"]),
        ):
            with self.subTest(hole=hole, board=board):
                result = self.evaluate(context(hole=hole, board=board))
                self.assertFalse(result["candidate"])
                self.assertEqual(result["clean_outs"], 0)

    def test_evaluation_does_not_mutate_input(self):
        value = context()
        self.evaluate(value)
        self.assertEqual(value, context())


if __name__ == "__main__":
    unittest.main()
