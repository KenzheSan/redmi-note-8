"""Per-rule results over the journal (history.py --rules): how often each agreed rule acted and what
those hands brought, so a rule is judged over distance with one command (user's plan 2026-12-02).

The decision reasons below are real journal strings; a rule acted only when its input was sent
(input_sent after the decision), and the hand result is the journaled balance change, corrected by a
hand-fixed hands.csv row when there is one (review xhigh 2026-12-02)."""

import datetime
import gzip
import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

from pokerbot.adapters import journal
from pokerbot.cli import history
from pokerbot.poker import facing_bet, preflop, rule_report
from pokerbot.poker import strategy as st


def decision(hand, why, action="raise", street="turn", dry_run=False, day="2026-11-29"):
    return {
        "schema": 1,
        "type": "decision",
        "hand_id": hand,
        "street": street,
        "action": action,
        "why": why,
        "dry_run": dry_run,
        "time": day + "T10:00:00",
    }


def sent(hand, action):
    return {"schema": 1, "type": "input_sent", "hand_id": hand, "action": action}


def result(hand, delta, kind="unattributed_balance_change", csv_time=None):
    return {
        "schema": 1,
        "type": kind,
        "hand_id": hand + "-next",
        "result_hand_id": hand,
        "delta_bb": delta,
        "csv_time": csv_time,
    }


def acted(hand, why, delta, action="raise", inputs=("raise",), **kwargs):
    rows = [decision(hand, why, action, **kwargs)]
    rows += [sent(hand, item) for item in inputs]
    return rows + [result(hand, delta)]


DELAYED = "weak river wet vs1" + st.RIVER_DELAYED_BLUFF
BARREL = "weak turn dry vs1" + st.TURN_BARREL + " bluff"
PRE_CHEAP = "K9s BTN cheap price7%"
POST_CHEAP = "pair_mid flop dry vs2 cheap price4.8%"


def big_three_bet_rows(hand="23a1047a1aa4:84"):
    """Project the December 5 AKs squeeze and mark it for the December 11 rule."""
    rows = [
        dict(
            type="action",
            frame=3,
            seat="TR",
            action="raise",
            to=1750,
            certainty="inferred",
        ),
        dict(
            type="action",
            frame=4,
            seat="BR",
            action="call",
            to=1750,
            certainty="inferred",
        ),
        dict(
            decision(hand, "AKs BTN" + preflop.BIG_THREE_BET, street="preflop"),
            frame=5,
            bb=500,
            call=1750,
            single_raise=True,
            requested_to=7000,
            fallback_raise_to=5250,
        ),
        dict(type="input_sent", frame=5, action="open_raise_panel"),
        dict(
            type="input_sent",
            frame=5,
            action="raise",
            requested_to=7000,
            actual_to=7000,
            min_actual_to=6894,
            max_actual_to=7150,
        ),
        dict(type="gap", frame=6, seat="ME", reason="unread_bet"),
        dict(type="gap", frame=7, seat="ME", reason="unknown_action", to=7030),
        dict(
            type="action",
            frame=7,
            seat="ME",
            action="contribution",
            to=7030,
            certainty="unknown",
        ),
        dict(
            type="action",
            frame=8,
            seat="TL",
            action="fold",
            to=500,
            certainty="observed",
        ),
        dict(
            type="action",
            frame=9,
            seat="TR",
            action="fold",
            to=1750,
            certainty="observed",
        ),
    ]
    return [dict(row, schema=1, hand_id=hand, street="preflop") for row in rows]


class TestRuleReport(unittest.TestCase):
    def test_opening_contribution_is_proven_by_the_archived_turn_and_bets(self):
        fixture = (
            Path(__file__).parent / "fixtures" / "three-bet-opener-20261203.json.gz"
        )
        with gzip.open(fixture, "rt") as file:
            rows = json.load(file)
        pick = next(i for i, row in enumerate(rows) if row["type"] == "decision")
        sent = next(
            i
            for i, row in enumerate(rows)
            if row["type"] == "input_sent" and row.get("action") == "raise"
        )
        self.assertEqual(rule_report._opener_response(rows, pick, sent), "fold")
        before = next(
            row for row in rows if row["type"] == "snapshot" and row["frame"] == 2
        )
        before["actor"] = None
        self.assertIsNone(rule_report._opener_response(rows, pick, sent))

    def test_short_allin_call_by_another_player_keeps_the_openers_fold(self):
        rows = big_three_bet_rows()
        rows.insert(
            -1,
            dict(
                rows[-1],
                frame=8,
                seat="BR",
                action="call",
                to=1200,
                certainty="inferred",
                allin=True,
            ),
        )
        stats = rule_report.summarize(rows)["big_three_bet"]
        self.assertEqual((stats["opener_confirmed"], stats["opener_folds"]), (1, 1))
        rows[-2]["allin"] = False
        self.assertEqual(
            rule_report.summarize(rows)["big_three_bet"]["opener_confirmed"], 0
        )

    def test_exact_opener_call_matches_the_rounded_hero_raise_interval(self):
        rows = big_three_bet_rows()
        rows.insert(
            8,
            dict(
                rows[7],
                type="snapshot",
                seats={"ME": dict(bet=7030, bet_step=10, bet_exact=False)},
            ),
        )
        rows[-1].update(action="call", to=7035, rounded=True, certainty="inferred")
        rows.append(
            dict(
                rows[-1],
                type="snapshot",
                seats={"TR": dict(bet=7035, bet_step=1, bet_exact=True)},
            )
        )
        stats = rule_report.summarize(rows)["big_three_bet"]
        self.assertEqual((stats["opener_confirmed"], stats["opener_folds"]), (1, 0))
        rows[-2]["to"] = rows[-1]["seats"]["TR"]["bet"] = 7040
        self.assertEqual(
            rule_report.summarize(rows)["big_three_bet"]["opener_confirmed"], 0
        )

    def test_proven_calls_before_the_three_bet_preserve_the_opener(self):
        rows = big_three_bet_rows()
        scope = dict(schema=1, frame=4, street="preflop", hand_id=rows[0]["hand_id"])
        rows[1:2] = [
            dict(scope, type="gap", reason="ambiguous_actions", seats=["BR", "BL"]),
            dict(rows[1], sequence=True),
            dict(rows[1], seat="BL", sequence=True),
            dict(
                scope, type="snapshot", actor="ME", seat_order=["TR", "BR", "BL", "ME"]
            ),
        ]
        stats = rule_report.summarize(rows)["big_three_bet"]
        self.assertEqual((stats["opener_confirmed"], stats["opener_folds"]), (1, 1))
        rows[3]["sequence"] = False
        self.assertEqual(
            rule_report.summarize(rows)["big_three_bet"]["opener_confirmed"], 0
        )

    def test_rounded_open_is_matched_by_its_original_snapshot_interval(self):
        rows = big_three_bet_rows()
        rows[0].update(to=4500, rounded=True)
        rows[1].update(to=4505)
        rows[2].update(call=4505, single_raise_bounds=[4505, 4505])
        rows[-1].update(to=4505)
        snapshot = dict(
            rows[0],
            type="snapshot",
            seats={"TR": dict(bet=4500, bet_step=10, bet_exact=False)},
        )
        rows.insert(1, snapshot)
        stats = rule_report.summarize(rows)["big_three_bet"]
        self.assertEqual((stats["opener_confirmed"], stats["opener_folds"]), (1, 1))
        snapshot["seats"]["TR"].update(bet_step=1, bet_exact=True)
        self.assertEqual(
            rule_report.summarize(rows)["big_three_bet"]["opener_confirmed"], 0
        )

    def test_new_cap_before_input_keeps_an_increase_in_the_report(self):
        rows = big_three_bet_rows()
        rows[4].update(
            requested_to=6950, actual_to=6900, min_actual_to=6800, max_actual_to=6950
        )
        rows[6]["to"] = rows[7]["to"] = 6910
        stats = rule_report.summarize(rows)["big_three_bet"]
        self.assertEqual((stats["hands"], stats["opener_folds"]), (1, 1))

    def test_opener_call_in_a_proven_same_frame_sequence_counts(self):
        rows = big_three_bet_rows()[:-1]
        scope = dict(schema=1, frame=9, street="preflop", hand_id=rows[0]["hand_id"])
        rows += [
            dict(scope, type="gap", reason="ambiguous_actions", seats=["TR", "BR"]),
            dict(
                scope,
                type="action",
                action="call",
                seat="BR",
                to=7030,
                certainty="inferred",
                sequence=True,
            ),
            dict(
                scope,
                type="action",
                action="call",
                seat="TR",
                to=7030,
                certainty="inferred",
                sequence=True,
            ),
            dict(scope, type="snapshot", actor="ME", seat_order=["TR", "BR", "ME"]),
        ]
        self.assertEqual(
            rule_report.summarize(rows)["big_three_bet"]["opener_confirmed"], 1
        )
        rows[-2]["to"] = 7040
        rows[-1]["seats"] = {"TR": dict(bet=7040, bet_step=1, bet_exact=True)}
        self.assertEqual(
            rule_report.summarize(rows)["big_three_bet"]["opener_confirmed"], 0
        )
        rows[-2]["to"] = rows[-1]["seats"]["TR"]["bet"] = 7030
        for index, changes in (
            (-4, dict(seats=["TR", "BR", "BL"])),
            (-3, dict(sequence=False)),
            (-1, dict(actor=None)),
        ):
            with self.subTest(changes=changes):
                variant = list(rows)
                variant[index] = dict(rows[index], **changes)
                self.assertEqual(
                    rule_report.summarize(variant)["big_three_bet"]["opener_confirmed"],
                    0,
                )

    def test_previous_size_sent_instead_of_increased_decision_is_not_counted(self):
        rows = big_three_bet_rows()
        rows[4]["requested_to"] = 5250
        self.assertNotIn("big_three_bet", rule_report.summarize(rows))

    def test_matching_target_without_a_proven_increase_is_not_counted(self):
        for amount, low, exact in (
            (5250, None, True),
            (5700, 5250, False),
            (5700, None, False),
        ):
            with self.subTest(amount=amount, low=low, exact=exact):
                rows = big_three_bet_rows()
                rows[4].update(
                    actual_to=amount, actual_to_exact=exact, max_actual_to=amount
                )
                if low is None:
                    rows[4].pop("min_actual_to")
                else:
                    rows[4]["min_actual_to"] = low
                self.assertNotIn("big_three_bet", rule_report.summarize(rows))

    def test_exact_size_above_the_previous_target_counts_without_a_lower_bound_field(
        self,
    ):
        rows = big_three_bet_rows()
        rows[4].update(actual_to=7030, max_actual_to=7030, actual_to_exact=True)
        rows[4].pop("min_actual_to")
        stats = rule_report.summarize(rows)["big_three_bet"]
        self.assertEqual((stats["hands"], stats["opener_folds"]), (1, 1))
        rows[2].pop("fallback_raise_to")
        self.assertNotIn("big_three_bet", rule_report.summarize(rows))

    def test_opener_fold_rate_uses_only_confirmed_responses(self):
        fold = big_three_bet_rows()
        call = big_three_bet_rows("a:call")
        call[-1].update(action="call", to=7030, certainty="inferred")
        missing = big_three_bet_rows("a:missing")[:-1]
        dry_run = [dict(row, dry_run=True) for row in big_three_bet_rows("a:dry")]
        cancelled = big_three_bet_rows("a:cancelled")
        cancelled[4]["action"] = "cancel_raise"
        rows = fold + call + missing + dry_run + cancelled
        summary = rule_report.summarize(rows)
        stats = summary["big_three_bet"]
        self.assertEqual(stats["hands"], 3)
        self.assertEqual(stats["opener_folds"], 1)
        self.assertEqual(stats["opener_confirmed"], 2)
        self.assertIn("1 из 2 (50,0%)", rule_report.render(summary))
        self.assertIn("неполных наблюдений — 1", rule_report.render(summary))

    def test_unrelated_or_unconfirmed_actions_do_not_prove_a_response(self):
        rows = big_three_bet_rows()
        variants = (
            rows[:1] + rows[2:7] + rows[8:],
            rows[:-1] + [dict(rows[-1], street="flop")],
            rows[:-2] + [dict(rows[-2], action="raise", to=9000)] + rows[-1:],
            rows[:-2] + [dict(rows[-2], action="contribution", to=9000)] + rows[-1:],
            rows[:-2]
            + [dict(rows[-2], type="gap", reason="player_changed", seat="TR")]
            + rows[-1:],
            rows[:-2] + [dict(rows[-2], type="input_sent", action="call")] + rows[-1:],
            rows[:-1] + [dict(rows[-1], certainty="unknown")],
        )
        for variant in variants:
            with self.subTest(variant=variant[-3:]):
                summary = rule_report.summarize(variant)
                self.assertEqual(summary["big_three_bet"]["opener_confirmed"], 0)
                self.assertIn("нет подтверждённых ответов", rule_report.render(summary))

    def test_each_rule_counts_its_hands_and_their_result(self):
        rows = acted("a:1", BARREL, 5.0) + acted("a:2", BARREL, -3.0, day="2026-11-30")
        stats = rule_report.summarize(rows)["turn_barrel"]
        self.assertEqual((stats["hands"], stats["known"], stats["won"]), (2, 2, 1))
        self.assertAlmostEqual(stats["total_bb"], 2.0)
        self.assertAlmostEqual(stats["mean_bb"], 1.0)
        self.assertEqual((stats["first"], stats["last"]), ("2026-11-29", "2026-11-30"))

    def test_the_delayed_river_bluff_is_its_own_rule(self):
        stats = rule_report.summarize(acted("a:1", DELAYED, 4.0, street="river"))
        self.assertIn("river_delayed_bluff", stats)
        self.assertNotIn("river_bluff", stats)

    def test_only_a_sent_input_counts(self):
        rows = [
            decision(
                "a:1",
                "weak river wet vs1" + st.RIVER_BLUFF + " stack limit unknown",
                "check",
            ),
            sent("a:1", "check"),
            decision("a:2", "weak flop dry vs1" + st.BLUFF_CBET),
            sent("a:2", "check"),
            result("a:2", -1.0),
            decision("a:3", BARREL),
            sent("a:3", "open_raise_panel"),
            sent("a:3", "raise"),
            result("a:3", 2.0),
            decision("a:4", BARREL, dry_run=True),
        ]
        rows += acted("a:5", BARREL, 1.0) + acted("a:5", BARREL, 1.0)
        stats = rule_report.summarize(rows)
        self.assertNotIn("river_bluff", stats)
        self.assertNotIn("bluff_cbet", stats)
        self.assertEqual(stats["turn_barrel"]["hands"], 2)

    def test_preflop_and_postflop_cheap_calls_are_apart(self):
        rows = acted("p:1", PRE_CHEAP, -6.0, "call", ("call",), street="preflop")
        rows += acted("f:1", POST_CHEAP, -15.0, "call", ("call",), street="flop")
        stats = rule_report.summarize(rows)
        self.assertAlmostEqual(stats["preflop_cheap"]["total_bb"], -6.0)
        self.assertAlmostEqual(stats["cheap_call_postflop"]["total_bb"], -15.0)

    def test_attributed_results_and_hand_fixed_csv_rows_count(self):
        rows = [decision("a:1", BARREL), sent("a:1", "raise")]
        rows.append(result("a:1", 3.0, kind="hand_result"))
        rows += [decision("a:2", BARREL), sent("a:2", "raise")]
        rows.append(result("a:2", 14.4, csv_time="2026-11-28 00:53:37"))
        stats = rule_report.summarize(
            rows, corrections={"2026-11-28 00:53:37": -185.6}
        )["turn_barrel"]
        self.assertAlmostEqual(stats["total_bb"], 3.0 - 185.6)

    def test_few_hands_get_no_interval(self):
        rows = acted("a:1", BARREL, -7.0) + acted("a:2", BARREL, -7.0)
        rows += [decision("a:3", BARREL), sent("a:3", "raise")]
        stats = rule_report.summarize(rows)["turn_barrel"]
        self.assertEqual((stats["hands"], stats["known"]), (3, 2))
        self.assertIsNone(stats["ci_bb"])
        self.assertIn("мало раздач", rule_report.render({"turn_barrel": stats}))

    def test_enough_hands_get_a_t_interval(self):
        n = rule_report.MIN_HANDS
        rows = []
        for i in range(n):
            rows += acted(f"a:{i}", BARREL, 10.0 if i % 2 else -10.0)
        stats = rule_report.summarize(rows)["turn_barrel"]
        sd = (sum(d**2 for d in [10.0, -10.0] * (n // 2)) / (n - 1)) ** 0.5
        self.assertAlmostEqual(stats["ci_bb"], 2.093 * sd / n**0.5, places=2)

    def test_since_drops_older_hands(self):
        rows = acted("a:1", BARREL, 9.0, day="2026-11-20")
        rows += acted("a:2", BARREL, 1.0, day="2026-12-10")
        stats = rule_report.summarize(rows, since=datetime.date(2026, 12, 2))
        self.assertEqual(stats["turn_barrel"]["hands"], 1)

    def test_listed_rules(self):
        keys = {rule[0] for rule in rule_report.RULES}
        for key in (
            "bb_wide_suited",
            "bb_wide_offsuit_hu",
            "bb_vs_raise_hu",
            "bb_set_mine",
            "turn_scare_bluff",
            "river_block_bet",
            "cheap_reraise",
            "light_reraise",
            "cheap_equity_call",
            "flop_draw_call",
            "river_raise_made_fold",
            "flush_turn_call",
            "flush_turn_raise_fold",
            "weak_strong_raise",
            "cheap_call_postflop",
            "committed_raise_allin",
            "river_nuts_reraise",
            "river_low_full_house_call",
            "cheap_raise_call",
            "allin_behind_call",
        ):
            self.assertIn(key, keys)
        rows = acted(
            "b:1",
            "K2s BB" + preflop.BB_WIDE_SUITED,
            -1.0,
            "call",
            ("call",),
            street="preflop",
        )
        self.assertIn("bb_wide_suited", rule_report.summarize(rows))

    def test_the_allin_call_with_players_behind_has_its_own_row(self):
        stats = rule_report.summarize(
            acted(
                "f:1",
                "99 MP" + preflop.ALLIN_BEHIND_CALL + " price44%",
                -3.0,
                "call",
                ("call",),
                street="preflop",
            )
        )
        self.assertIn("allin_behind_call", stats)

    def test_the_edge_overlimp_has_its_own_row(self):
        stats = rule_report.summarize(
            acted(
                "e:1",
                "A5s CO" + preflop.LIMP_EDGE,
                1.0,
                "call",
                ("call",),
                street="preflop",
            )
        )
        self.assertIn("overlimp_edge", stats)
        self.assertNotIn("overlimp", stats)

    def test_multiway_flop_draw_has_its_own_row(self):
        why = "draw flop wet vs4 outs9" + facing_bet.MULTIWAY_FLOP_DRAW + "9 price22%"
        stats = rule_report.summarize(
            acted("m:1", why, -2.0, "call", ("call",), street="flop")
        )
        self.assertIn("multiway_flop_draw_call", stats)
        self.assertNotIn("flop_draw_call", stats)

    def test_committed_raise_allin_counts_a_sent_shove(self):
        why = (
            "pair_top flop wet vs1 station"
            + facing_bet.COMMITTED_RAISE_ALLIN
            + " spr0.62"
        )
        stats = rule_report.summarize(
            acted("k:1", why, 66.0, "allin", ("allin",), street="flop")
        )
        self.assertEqual(stats["committed_raise_allin"]["hands"], 1)
        self.assertNotIn("spr_commit", stats)

    def test_river_nuts_reraise_counts_a_sent_shove(self):
        why = "strong river wet vs1" + facing_bet.RIVER_NUTS_RERAISE_ALLIN
        stats = rule_report.summarize(
            acted("n:1", why, 54.3, "allin", ("allin",), street="river")
        )
        self.assertEqual(stats["river_nuts_reraise"]["hands"], 1)
        self.assertNotIn("committed_raise_allin", stats)

    def test_river_low_full_house_counts_a_sent_call(self):
        why = "strong river dry vs1 short stack upper22899 river low full house beaten9.4%"
        stats = rule_report.summarize(
            acted("f:1", why, -50.0, "call", ("call",), street="river")
        )
        self.assertEqual(stats["river_low_full_house_call"]["hands"], 1)
        self.assertEqual(len(stats), 1)

    def test_render_is_russian_and_names_each_rule(self):
        text = rule_report.render(rule_report.summarize(acted("a:1", BARREL, 5.0)))
        self.assertIn("Вторая ставка на тёрне", text)
        self.assertIn("ББ", text)
        self.assertEqual(rule_report.render({}), "Правила в журнале не срабатывали")


class TestJournalStreaming(unittest.TestCase):
    def write(self, folder, name, rows, cut=False):
        path = os.path.join(folder, name)
        data = "".join(json.dumps(row) + "\n" for row in rows).encode()
        if name.endswith(".gz"):
            data = gzip.compress(data)
            if cut:
                data = data[: len(data) // 2]
        with open(path, "wb") as f:
            f.write(data)
        return path

    def test_records_streams_only_the_asked_types_from_gzip_and_plain(self):
        snapshot = {"schema": 1, "type": "snapshot", "hand_id": "a:1"}
        rows = [decision("a:1", BARREL), sent("a:1", "raise"), snapshot]
        with tempfile.TemporaryDirectory() as folder:
            for name in ("history.jsonl", "history-2026-11-13_18.jsonl.gz"):
                path = self.write(folder, name, rows)
                got = list(journal.records(path, ("decision", "input_sent")))
                self.assertEqual(
                    [row["type"] for row in got], ["decision", "input_sent"]
                )

    def test_records_skips_unselected_hands_before_decoding(self):
        picked = {"schema": 1, "type": "snapshot", "hand_id": "a:1"}
        rows = [dict(picked, hand_id="a:10"), picked]
        with tempfile.TemporaryDirectory() as folder:
            for name in ("history.jsonl", "history-x.jsonl.gz"):
                path = self.write(folder, name, rows)
                with mock.patch.object(
                    journal, "_record", wraps=journal._record
                ) as decode:
                    self.assertEqual(
                        list(journal.records(path, ("snapshot",), hand_ids={"a:1"})),
                        [picked],
                    )
                    decode.assert_called_once()

    def test_a_cut_archive_is_reported_not_raised(self):
        rows = [decision(f"a:{i}", BARREL + str(i)) for i in range(3000)]
        with tempfile.TemporaryDirectory() as folder:
            path = self.write(folder, "history-x.jsonl.gz", rows, cut=True)
            problems = []
            list(journal.records(path, ("decision",), problems))
            self.assertEqual(problems, [path])
            self.assertIsInstance(journal.load(path), list)

    def test_archive_paths_finds_only_rotated_journals_oldest_first(self):
        with tempfile.TemporaryDirectory() as folder:
            os.makedirs(os.path.join(folder, "archive"))
            for name in (
                "history-2026-11-18_24.jsonl.gz",
                "history-2026-11-13_18.jsonl.gz",
                "bot-2026-11-13_18.log.gz",
                "history-notes.txt",
                "history-9-2026-12-02_10.jsonl.gz",
            ):
                open(os.path.join(folder, "archive", name), "w").close()
            live = os.path.join(folder, "history.jsonl")
            with mock.patch.object(journal, "PATH", live):
                names = [os.path.basename(p) for p in journal.archive_paths()]
        self.assertEqual(
            names, ["history-2026-11-13_18.jsonl.gz", "history-2026-11-18_24.jsonl.gz"]
        )


class TestRulesCli(unittest.TestCase):
    def run_cli(self, *argv, rows=(), hands=()):
        out, err = io.StringIO(), io.StringIO()
        patches = (
            mock.patch.object(
                history.journal,
                "records",
                side_effect=lambda path, types, problems, hand_ids=None: (
                    row
                    for row in rows
                    if row["type"] in types
                    and (hand_ids is None or row["hand_id"] in hand_ids)
                ),
            ),
            mock.patch.object(history.journal, "archive_paths", return_value=[]),
            mock.patch.object(history.storage, "load_hands", return_value=list(hands)),
            mock.patch("sys.argv", ["history.py", *argv]),
        )
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)
        try:
            with redirect_stdout(out), redirect_stderr(err):
                history.main()
        except SystemExit as exc:
            return out.getvalue(), exc.code
        finally:
            for patch in patches:
                patch.stop()
        return out.getvalue(), 0

    def test_rules_prints_the_report_with_csv_corrections(self):
        rows = [
            decision("a:1", BARREL),
            sent("a:1", "raise"),
            result("a:1", 14.4, csv_time="t1"),
        ]
        out, code = self.run_cli(
            "--rules", rows=rows, hands=[{"time": "t1", "delta_bb": "-185.6"}]
        )
        self.assertEqual(code, 0)
        self.assertIn("Вторая ставка на тёрне", out)
        self.assertIn("-185.6", out)

    def test_rules_reads_the_opener_response(self):
        out, code = self.run_cli("--rules", rows=big_three_bet_rows())
        self.assertEqual(code, 0)
        self.assertIn("1 из 1 (100,0%)", out)

    def test_rules_reads_details_only_for_sent_big_three_bets(self):
        finished = big_three_bet_rows()
        cancelled = big_three_bet_rows("a:cancelled")
        cancelled[4]["action"] = "cancel_raise"
        rows = cancelled + finished

        def records(path, types, problems, *, hand_ids=None):
            return (
                row
                for row in rows
                if row["type"] in types
                and (hand_ids is None or row["hand_id"] in hand_ids)
            )

        with (
            mock.patch.object(history.journal, "records", side_effect=records) as read,
            mock.patch.object(history.storage, "load_hands", return_value=[]),
        ):
            first = (
                "decision",
                "input_sent",
                "hand_result",
                "unattributed_balance_change",
            )
            summary = history.rules_report("journal", False, None, 5)
            self.assertIn("1 из 1 (100,0%)", summary)
            self.assertEqual(read.call_args_list[0].args[1], first)
            self.assertEqual(
                read.call_args_list[1].kwargs["hand_ids"], {finished[0]["hand_id"]}
            )
            rows = cancelled
            read.reset_mock()
            history.rules_report("journal", False, None, 5)
            read.assert_called_once_with("journal", first, [])

    def test_bad_since_and_conflicting_flags_are_errors(self):
        for argv in (
            ("--rules", "--since", "2026-12-2"),
            ("--rules", "--since", "02.12.2026"),
            ("--rules", "--dry-run"),
            ("--rules", "--last", "50"),
            ("--rules", "--short"),
            ("--rules", "--hand", "a:1"),
            ("--rules", "--bluff-audit"),
            ("--since", "2026-12-02"),
        ):
            with self.subTest(argv=argv):
                self.assertEqual(self.run_cli(*argv)[1], 2)


if __name__ == "__main__":
    unittest.main()
