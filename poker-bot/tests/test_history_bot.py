"""Bot integration: passive observations, one OCR per frame and separate decisions/inputs."""
import os
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import bot
import history
import vision
from tests.test_history import frame, seat
from tests.test_pots import snapshot


class TestHistoryBot(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.journal = history.Journal(os.path.join(self.tmp.name, "history.jsonl"), session_id="s")
        for patch in (mock.patch.object(bot, "HISTORY", self.journal, create=True),
                      mock.patch.object(bot, "HISTORY_LAST_AT", 0, create=True),
                      mock.patch.object(bot, "ACTION_READY_AT", 0, create=True),
                      mock.patch.dict(bot.HAND, hole=("Qd", "Td"), history_id=1, start_pending=False,
                                      observed=True, aggressor=False, between_hands=False, dealer="BR")):
            patch.start()
            self.addCleanup(patch.stop)

    def test_frame_ocr_is_shared_but_next_frame_is_fresh(self):
        s = SimpleNamespace()
        with mock.patch.object(vision, "png_from"), mock.patch.object(vision, "read_table", return_value={"items": []}) as read:
            self.assertIs(bot.read_frame_table(s), bot.read_frame_table(s))
            bot.read_frame_table(SimpleNamespace())
        self.assertEqual(read.call_count, 2)

    def test_passive_observation_uses_raw_stacks_after_hero_fold(self):
        raw = {"ME": seat(None, 0, False), "TR": seat(120000, 12000, True, "Бабайка")}
        with mock.patch.object(vision, "table_layout", return_value=vision.SEATS_5), \
                mock.patch.object(vision, "read_history_seats", return_value=raw) as read, \
                mock.patch.object(vision, "acting_seat", return_value="TR"), \
                mock.patch.object(vision, "dealer_seat", return_value="BR"), \
                mock.patch.object(bot, "table_context") as cached, mock.patch.object(bot, "tap") as tap:
            bot.observe_history(SimpleNamespace(), SimpleNamespace(bb=None), [], [],
                                info={"items": [], "bb": 2000, "pot": 21000}, force=True)
        cached.assert_not_called()
        tap.assert_not_called()
        self.assertIs(read.call_args.args[-1], False)
        snapshot = [e for e in history.load(self.journal.path) if e["type"] == "snapshot"][0]
        self.assertIsNone(snapshot["seats"]["ME"]["stack"])
        self.assertEqual(snapshot["actor"], "TR")

    def test_cooldown_observes_even_on_our_turn_without_any_input(self):
        with mock.patch.object(bot, "ACTION_READY_AT", float("inf")), \
                mock.patch.object(vision, "grab", return_value=SimpleNamespace()), \
                mock.patch.object(vision, "read_cards", return_value=([], ["3c", "3h", "Kd"], [])), \
                mock.patch.object(vision, "our_turn", return_value=True), \
                mock.patch.object(bot, "confirm_open_panel") as confirm, \
                mock.patch.object(bot, "pre_step") as pre, mock.patch.object(bot, "tap") as tap, \
                mock.patch.object(bot, "observe_history") as observe:
            self.assertFalse(bot.turn_step(SimpleNamespace(dry_run=False, bb=None), []))
        observe.assert_called_once()
        confirm.assert_not_called()
        pre.assert_not_called()
        tap.assert_not_called()

    def test_sent_input_requires_successful_adb_return_code(self):
        self.journal.observe(1, ["Qd", "Td"], frame())
        with mock.patch.object(bot.subprocess, "run", return_value=SimpleNamespace(returncode=0)):
            bot.tap("mid", action="call")
        with mock.patch.object(bot.subprocess, "run", return_value=SimpleNamespace(returncode=1)):
            bot.tap("left", action="fold")
        rows = history.load(self.journal.path)
        self.assertEqual([e["action"] for e in rows if e["type"] == "input_sent"], ["call"])
        self.assertTrue(any(e.get("reason") == "input_failed" for e in rows))
        self.assertFalse(any(e["type"] == "action" for e in rows))

    def test_raise_records_requested_and_actual_preset(self):
        self.journal.observe(1, ["Qd", "Td"], frame())
        with mock.patch.object(vision, "grab"), mock.patch.object(vision, "png_from"), \
                mock.patch.object(vision, "read_panel", return_value={"pot": (11000, 12, 34), "allin": (99000, 56, 78)}), \
                mock.patch.object(bot.time, "sleep"), \
                mock.patch.object(bot.subprocess, "run", return_value=SimpleNamespace(returncode=0)):
            bot.do_raise(12000)
        sent = [e for e in history.load(self.journal.path) if e["type"] == "input_sent"]
        self.assertEqual([e["action"] for e in sent], ["open_raise_panel", "raise"])
        self.assertEqual((sent[-1]["requested_to"], sent[-1]["actual_to"]), (12000, 11000))

    def test_dry_run_records_decision_without_sending_input(self):
        self.journal.dry_run = True
        s = SimpleNamespace()
        info = {"items": [], "bb": 2000, "pot": 5000, "call": 2000,
                "buttons": [("Fold", 140, 2150), ("Call 2K", 500, 2140), ("Raise", 835, 2150)]}
        raw = {"ME": seat(99000, 1000), "TR": seat(182000, 2000)}
        with mock.patch.object(vision, "grab", return_value=s), \
                mock.patch.object(vision, "our_turn", return_value=True), \
                mock.patch.object(vision, "read_cards", return_value=(["Qd", "Td"], [], [])), \
                mock.patch.object(vision, "table_layout", return_value=vision.SEATS_5), \
                mock.patch.object(vision, "dealer_seat", return_value="BR"), \
                mock.patch.object(vision, "position", return_value=("SB", 5, 5)), \
                mock.patch.object(vision, "acting_seat", return_value="ME"), \
                mock.patch.object(vision, "read_history_seats", return_value=raw), \
                mock.patch.object(vision, "png_from"), mock.patch.object(vision, "read_table", return_value=info) as read, \
                mock.patch.object(bot, "table_context", return_value=(vision.SEATS_5, raw, ["TR"], 100000)), \
                mock.patch.object(bot.strategy, "decide", return_value=("call", "QTs SB", 0)), \
                mock.patch.object(bot, "log"), mock.patch.object(bot.time, "sleep") as sleep, \
                mock.patch.object(bot.subprocess, "run") as run:
            self.assertTrue(bot.turn_step(SimpleNamespace(dry_run=True, bb=None), []))
        rows = history.load(self.journal.path)
        self.assertEqual(read.call_count, 1)
        self.assertEqual(len([e for e in rows if e["type"] == "decision"]), 1)
        self.assertFalse(any(e["type"] == "input_sent" for e in rows))
        self.assertTrue(all(e["dry_run"] for e in rows))
        run.assert_not_called()
        sleep.assert_not_called()
        self.assertGreater(bot.ACTION_READY_AT, 0)

    def test_same_hole_new_dealer_gets_new_history_key(self):
        bot.track_hand(["Qd", "Td"], [], "ME")
        self.assertEqual(bot.HAND["history_id"], 2)

    def run_pot_turn(self, hole, board, raw, info, dry_run=True, our_turns=None):
        s = SimpleNamespace()
        with mock.patch.dict(bot.HAND, hole=tuple(hole)), \
                mock.patch.object(vision, "grab", return_value=s), \
                mock.patch.object(vision, "our_turn", return_value=True, side_effect=our_turns), \
                mock.patch.object(bot, "confirm_open_panel", return_value=False), \
                mock.patch.object(vision, "read_cards", return_value=(hole, board, [])), \
                mock.patch.object(vision, "table_layout", return_value=vision.SEATS_5), \
                mock.patch.object(vision, "dealer_seat", return_value="BR"), \
                mock.patch.object(vision, "position", return_value=("BB", 4, 5)), \
                mock.patch.object(vision, "acting_seat", return_value="ME"), \
                mock.patch.object(vision, "read_history_seats", return_value=raw), \
                mock.patch.object(vision, "png_from"), mock.patch.object(vision, "read_table", return_value=info) as read, \
                mock.patch.object(bot, "table_context", return_value=(vision.SEATS_5, raw, ["TL", "TR", "BR"], 100)), \
                mock.patch.object(bot, "log"), mock.patch.object(bot.time, "sleep"), \
                mock.patch.object(bot.subprocess, "run") as run:
            bot.turn_step(SimpleNamespace(dry_run=dry_run, bb=None), [])
        self.assertEqual(read.call_count, 1)
        run.assert_not_called()
        return history.load(self.journal.path)

    def test_exact_side_pot_context_reaches_decision_and_journal_without_extra_ocr(self):
        hole = ["Ah", "Kd"]
        stacks = {"ME": 100, "TL": 0, "TR": 400, "BR": 400}
        self.journal.observe(1, hole, snapshot(dict.fromkeys(stacks, 100), stacks))
        self.journal.observe(1, hole, snapshot(dict.fromkeys(stacks, 0), stacks, board=["Qh", "Jh", "2c"], pot=400))
        self.journal.observe(1, hole, snapshot(dict.fromkeys(stacks, 0), stacks, board=["Qh", "Jh", "2c", "7s"], pot=400))
        raw = {"ME": seat(100, 0), "TL": seat(0, 0), "TR": seat(0, 400), "BR": seat(0, 400)}
        info = {"items": [], "bb": 10, "pot": 1200, "call": 100,
                "buttons": [("Fold", 140, 2150), ("Call 100", 500, 2140)]}
        rows = self.run_pot_turn(hole, ["Qh", "Jh", "2c", "7s"], raw, info)
        ctx = [e for e in rows if e["type"] == "pot_context"][-1]
        self.assertTrue(ctx["known"])
        self.assertEqual((ctx["eligible_pot_after_call"], ctx["call_cost"]), (700, 100))
        # Closing all-ins now use full-runout range equity instead of the old one-card outs rule.
        equity = [e for e in rows if e["type"] == "equity_context"][-1]
        self.assertTrue(equity["known"] and equity["required"])
        self.assertEqual(equity["eligible_pot_after_call"], 700)
        self.assertGreater(equity["call_ev"], 2 * equity["stderr_return"])
        self.assertEqual([e for e in rows if e["type"] == "decision"][-1]["action"], "call")
        self.assertFalse(any(e["type"] == "input_sent" for e in rows))

    def test_late_start_with_all_in_does_not_raise_a_set(self):
        raw = {"ME": seat(100, 100), "TL": seat(0, 100), "TR": seat(0, 500), "BR": seat(0, 500)}
        info = {"items": [], "bb": 10, "pot": 1200, "call": 400,
                "buttons": [("Fold", 140, 2150), ("Call 400", 500, 2140), ("Raise", 835, 2150)]}
        rows = self.run_pot_turn(["As", "Ad"], ["Ac", "7d", "2s"], raw, info)
        decision = [e for e in rows if e["type"] == "decision"][-1]
        self.assertEqual(decision["action"], "fold")
        self.assertIn("side_pot_unknown", decision["why"])

    def test_river_equity_reaches_journal_and_calls_against_explicit_range(self):
        hole = ["Ah", "Kd"]
        board = ["Qh", "Jh", "2c", "7s", "3d"]
        stacks = {"ME": 1000, "A": 900}
        self.journal.observe(1, hole, snapshot({"ME": 100, "A": 100}, stacks))
        for count in (3, 4, 5):
            self.journal.observe(1, hole, snapshot({"ME": 0, "A": 0}, stacks, board=board[:count], pot=200))
        raw = {"ME": seat(1000, 0), "A": seat(900, 100)}
        info = {"items": [], "bb": 10, "pot": 300, "call": 100,
                "buttons": [("Fold", 140, 2150), ("Call 100", 500, 2140)]}
        model = {"ranges": {"A": [(("Th", "9s"), 1)]}, "assumptions": {"A": {"model": "explicit-test"}}}
        with mock.patch("opponent_ranges.build", return_value=model):
            rows = self.run_pot_turn(hole, board, raw, info)
        e = [e for e in rows if e["type"] == "equity_context"][-1]
        self.assertTrue(e["known"])
        self.assertTrue(e["required"])
        self.assertEqual(e["call_ev"], 300)
        self.assertEqual(e["per_pot"][0]["win"], 1)
        self.assertEqual([e for e in rows if e["type"] == "decision"][-1]["action"], "call")
        self.assertFalse(any(e["type"] == "input_sent" for e in rows))
        self.assertIn("explicit-test", history.render(rows))

    def test_new_equity_analysis_never_sends_a_stale_turn(self):
        with mock.patch.object(vision, "grab", return_value=SimpleNamespace()), \
                mock.patch.object(vision, "our_turn", return_value=False), \
                mock.patch.object(bot, "tap") as tap:
            self.assertFalse(bot.decision_still_current([], ["As", "Ad"], ["Ac", "7d", "2s"]))
        tap.assert_not_called()

    def test_changed_cards_after_analysis_are_rejected(self):
        with mock.patch.object(vision, "grab", return_value=SimpleNamespace()), \
                mock.patch.object(vision, "our_turn", return_value=True), \
                mock.patch.object(vision, "read_cards", return_value=(["Ks", "Kd"], ["Ac", "7d", "2s"], [])):
            self.assertFalse(bot.decision_still_current([], ["As", "Ad"], ["Ac", "7d", "2s"]))

    def test_turn_step_discards_equity_decision_after_turn_expires(self):
        hole, board = ["As", "Ad"], ["Ac", "7d", "2s"]
        self.journal.observe(1, hole, snapshot({"ME": 100, "A": 100}, {"ME": 1000, "A": 100}))
        raw = {"ME": seat(1000, 0), "A": seat(0, 100)}
        info = {"items": [], "bb": 10, "pot": 300, "call": 100,
                "buttons": [("Fold", 140, 2150), ("Call 100", 500, 2140)]}
        rows = self.run_pot_turn(hole, board, raw, info, dry_run=False, our_turns=[True, False])
        self.assertTrue(any(e["type"] == "equity_context" and e["known"] for e in rows))
        self.assertTrue(any(e.get("reason") == "decision_stale_after_equity" for e in rows))
        self.assertFalse(any(e["type"] in ("decision", "input_sent") for e in rows))


if __name__ == "__main__":
    unittest.main()
