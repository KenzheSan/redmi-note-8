"""Our open/isolation is sized to the table read (agreed with the user 2026-11-16).

13-16 Nov our 3bb opens were called 63% when the opponents still in averaged >= 70% VPIP (89 opens),
48% below 50%. A loose table (two profiles with 10 known hands, no nit) gets a 3.5bb open from MP/CO/BTN,
exactly the panel's Pot preset, and one big blind more over limpers (the slider sends 5-8bb). Review
2026-11-16: 4bb and 2.5bb have no preset and are too short for the slider, so the tighter-table size
was dropped. Hands are from history.jsonl 15.11, VPIPs from the players' profiles."""

import unittest
from types import SimpleNamespace
from unittest import mock

from pokerbot.engine import decision_context, tracking
from pokerbot.poker import session_report
from pokerbot.poker import strategy as st

BB = 500


def read(*vpips, nit=False):
    return dict(vpip=sum(vpips) / len(vpips), known=len(vpips), nit=nit)


def raise_size(hole, pos, pot, table, eff=50000, call=BB, **ctx):
    context = dict(eff=eff, table_read=table)
    context.update(ctx)
    return st.preflop(hole, call, BB, pos, 5, pot, context)


class TestLooseTable(unittest.TestCase):
    def test_real_opens_at_loose_tables_go_pot_sized(self):
        for hole, pos, vpips in (
            (["Kc", "Th"], "CO", (1.0, 0.81)),  # 15.11 03:25 KTo CO
            (["Ad", "Ac"], "CO", (0.58, 0.74, 0.96)),  # 15.11 04:16 AA CO
            (["Qs", "Qh"], "MP", (1.0, 0.74, 0.64, 0.96)),  # 15.11 04:28 QQ MP
        ):
            with self.subTest(hole=hole):
                action, why, size = raise_size(hole, pos, 750, read(*vpips))
                self.assertEqual((action, size), ("raise", 1750))
                self.assertIn("loose table", why)

    def test_real_isolations_get_one_big_blind_more(self):
        # 15.11 03:20 QTo BTN over one limper: 5bb -> 6bb; 04:30 KJo SB over three: 7bb -> 8bb.
        self.assertEqual(
            raise_size(["Qc", "Th"], "BTN", 1245, read(1.0, 0.71))[2], 3000
        )
        self.assertEqual(
            raise_size(["Kh", "Jc"], "SB", 2245, read(1.0, 0.74, 0.64, 0.96))[2], 4000
        )

    def test_the_small_blind_open_keeps_three_big_blinds(self):
        # From the SB the Pot preset is 3bb, so a 3.5bb target would not be what is sent.
        action, why, size = raise_size(
            ["Ad", "Ac"], "SB", 750, read(0.9, 0.8), call=250
        )
        self.assertEqual((action, size), ("raise", 1500))
        self.assertNotIn("loose table", why)

    def test_unknown_thin_tight_or_nit_tables_and_an_unread_pot_keep_sizes(self):
        for table, pot in (
            (None, 750),
            (dict(vpip=0.9, known=1, nit=False), 750),
            (read(0.6, 0.5), 750),
            (read(0.4, 0.3), 750),  # no tighter-table size any more
            (read(0.9, 0.8, nit=True), 750),
            (read(0.9, 0.8), 0),  # pot unread: the limper count is unproven
        ):
            with self.subTest(table=table, pot=pot):
                action, why, size = raise_size(["Kc", "Th"], "CO", pot, table)
                self.assertEqual((action, size), ("raise", 1500))
                self.assertNotIn("table", why)

    def test_three_bets_are_not_marked_and_keep_their_size(self):
        base = raise_size(["Ah", "Kd"], "CO", 2250, None, call=1500)
        loose = raise_size(["Ah", "Kd"], "CO", 2250, read(0.9, 0.8), call=1500)
        self.assertEqual(base, loose)
        self.assertNotIn("table", loose[1])

    def test_a_bigger_open_keeps_the_same_3bet_answer(self):
        # JJ on the BTN: a 3x re-raise of a 3bb open (9bb) and of a 3.5bb open (10.5bb) both call.
        ctx = dict(aggressor=True, eff=60000)
        three = st.preflop(
            ["Jh", "Jd"], 3000, BB, "BTN", 5, 6000, dict(ctx, shown_call=4500)
        )
        bigger = st.preflop(
            ["Jh", "Jd"], 3500, BB, "BTN", 5, 6750, dict(ctx, shown_call=5250)
        )
        self.assertEqual(three[0], "call")
        self.assertEqual(bigger[0], "call")
        # Above the scaled limit it still folds.
        far = st.preflop(
            ["Jh", "Jd"], 4500, BB, "BTN", 5, 7750, dict(ctx, shown_call=6250)
        )
        self.assertEqual(far[0], "fold")

    def test_scale_only_for_our_loose_open(self):
        # Review 2026-11-16 (P1): an all-in above our stack caps the call cost; JJ BTN after a 3bb
        # open facing a 200bb shove with 100bb behind keeps the old fold.
        ctx = dict(aggressor=True, eff=50000, shown_call=100000)
        self.assertEqual(st.open_scale(100000, 48500, BB), 1.0)
        self.assertEqual(
            st.preflop(["Jh", "Jd"], 48500, BB, "BTN", 5, 101500, ctx)[0], "fold"
        )
        # Review 2026-11-16 (P2): after our own 3-bet to 9bb a 4-bet to 27bb keeps the old fold.
        self.assertEqual(st.open_scale(13500, 9000, BB), 1.0)
        ctx = dict(aggressor=True, eff=100000, shown_call=13500)
        self.assertEqual(
            st.preflop(["Jh", "Jd"], 9000, BB, "BTN", 5, 18000, ctx)[0], "fold"
        )
        # Our 3bb open keeps 1.0, the 3.5bb loose open scales by 3.5/3.
        self.assertEqual(st.open_scale(4500, 3000, BB), 1.0)
        self.assertAlmostEqual(st.open_scale(5250, 3500, BB), 3.5 / 3)

    def test_the_session_report_names_the_rule(self):
        event = dict(street="preflop", why="KTo CO loose table")
        self.assertEqual(
            session_report._decision_reason(event),
            "опен или изоляция крупнее за лузовым столом",
        )


def behind(*vpips, nit=False, reg=False):
    """The loop's table read with the loose-player count (agreed 2026-11-18)."""
    table = read(*vpips, nit=nit)
    table.update(loose=sum(v >= 0.5 for v in vpips), reg=reg)
    return table


class TestLooseCallersOpen(unittest.TestCase):
    """Agreed 2026-11-18: 5bb from MP/CO/BTN with two or more loose players left to act.

    13-18.11 our 3bb opens went multiway 27% with no loose player behind and 60% with two or more
    (139 opens, +4.4 BB each). Hands from history.jsonl 18.11 (BB 1000 there; BB 500 here),
    VPIPs from players.json."""

    def test_real_opens_with_loose_players_behind_go_5bb(self):
        for hole, pos, vpips in (
            (["Kh", "Jc"], "MP", (0.82, 1.0, 0.76, 0.9)),  # 18.11 00:31 KJo MP, 3bb
            (["Ac", "Kd"], "MP", (0.82, 1.0, 0.76, 0.9)),  # 18.11 00:34 AKo MP, 3bb
            (["Kd", "Qc"], "CO", (0.5, 0.54, 0.92)),  # 18.11 02:14 KQo CO, 3bb
            (["As", "Ks"], "CO", (0.9, 0.82)),  # 18.11 00:42 AKs CO, 3.5bb loose table
        ):
            with self.subTest(hole=hole):
                action, why, size = raise_size(hole, pos, 750, behind(*vpips))
                self.assertEqual((action, size), ("raise", 5 * BB))
                self.assertIn("loose callers", why)

    def test_one_loose_player_a_nit_or_a_regular_keep_the_old_size(self):
        for table, size in (
            (behind(0.9, 0.4), 3 * BB),  # one loose player
            (behind(0.9, 0.8, nit=True), 3 * BB),
            (
                behind(0.9, 0.8, reg=True),
                3 * BB + BB // 2,
            ),  # the loose-table read stays
            (behind(1.0, 0.45, 0.7), 5 * BB),
        ):
            with self.subTest(table=table):
                self.assertEqual(raise_size(["Kc", "Th"], "CO", 750, table)[2], size)

    def test_limpers_small_blind_and_unread_pot_are_unchanged(self):
        loose = behind(0.9, 0.8, 0.7)
        # Over one limper the loose-table isolation (5bb + 1bb) stays.
        self.assertEqual(raise_size(["Qc", "Th"], "BTN", 1245, loose)[2], 3000)
        # The SB has only the BB behind; an unread pot proves no unopened pot.
        self.assertEqual(
            raise_size(["Ad", "Ac"], "SB", 750, loose, call=250)[2], 3 * BB
        )
        self.assertEqual(raise_size(["Kc", "Th"], "CO", 0, loose)[2], 3 * BB)

    def test_the_3bet_answer_scales_with_the_5bb_open(self):
        # JJ BTN: a 3x re-raise of our delivered 5bb open (15bb) calls like 9bb after a 3bb open.
        self.assertAlmostEqual(st.open_scale(7500, 5000, BB, 2500), 5 / 3)
        ctx = dict(aggressor=True, eff=60000, shown_call=7500, hero_open_to=2500)
        self.assertEqual(
            st.preflop(["Jh", "Jd"], 5000, BB, "BTN", 5, 10250, ctx)[0], "call"
        )
        # Review 2026-11-18: the slider may land 5% above the target (2525 here: 5050 at BB 1000).
        self.assertAlmostEqual(st.open_scale(7575, 5050, BB, 2500), 2525 / 1500)
        # Without a recorded open (an isolation over one limper at 5bb) the answer is unscaled.
        self.assertEqual(st.open_scale(7500, 5000, BB), 1.0)
        # Our own 3-bet to 9bb is still not an open (review 2026-11-16 P2).
        self.assertEqual(st.open_scale(13500, 9000, BB, 2500), 1.0)

    def test_only_table_sized_opens_are_recorded(self):
        self.assertTrue(st.sized_open("KJo MP loose callers", 2500, BB))
        self.assertTrue(st.sized_open("KTo CO loose table", 1750, BB))
        # A loose-table isolation (6bb over one limper) and a plain 3bb open are not.
        self.assertFalse(st.sized_open("QTo BTN loose table", 3000, BB))
        self.assertFalse(st.sized_open("AKo MP", 1500, BB))

    def test_the_session_report_names_the_rule(self):
        event = dict(street="preflop", why="KJo MP loose callers")
        self.assertEqual(
            session_report._decision_reason(event),
            "опен 5 ББ: после нас двое и больше лузовых игроков",
        )


class TestTableRead(unittest.TestCase):
    def test_average_of_known_profiles_only(self):
        session = SimpleNamespace(
            players={
                "label:a": dict(vpip=16, vpip_hands=20),  # 80%
                "label:b": dict(vpip=12, vpip_hands=20),  # 60%
                "label:c": dict(vpip=5, vpip_hands=5),  # too few hands
                "label:d": dict(vpip=2, vpip_hands=20),  # 10%: a nit by players.kind
            }
        )
        info = {seat: {"label": seat} for seat in ("TL", "TR", "BR", "BL")}
        ids = {"TL": "label:a", "TR": "label:b", "BR": "label:c", "BL": None}
        with mock.patch.object(
            tracking, "current_identity", lambda s, i, seat: ids[seat]
        ):
            first = tracking.table_read(session, info, ["TL", "TR", "BR", "BL"])
            ids["BL"] = "label:d"
            second = tracking.table_read(session, info, ["TL", "TR", "BR", "BL"])
        self.assertEqual(first["known"], 2)
        self.assertAlmostEqual(first["vpip"], 0.7)
        self.assertFalse(first["nit"])
        self.assertEqual(second["known"], 3)
        self.assertTrue(second["nit"])
        # 2026-11-18: players at 50%+ VPIP are counted for the 5bb open; no note reads "reg" here.
        self.assertEqual(first["loose"], 2)
        self.assertEqual(second["loose"], 2)
        self.assertFalse(second["reg"])

    def test_a_regular_note_counts_with_few_hands(self):
        # Review 2026-11-18: a freshly noted regular (5 hands) still forbids the 5bb open.
        session = SimpleNamespace(
            players={
                "label:a": dict(vpip=16, vpip_hands=20),
                "label:b": dict(vpip=12, vpip_hands=20),
                "label:c": dict(vpip=5, vpip_hands=5),
            }
        )
        info = {"TL": {"label": "a"}, "TR": {"label": "b"}, "BR": {"label": "c"}}
        ids = {"TL": "label:a", "TR": "label:b", "BR": "label:c"}
        kinds = {"TL": None, "TR": None, "BR": "reg"}
        with (
            mock.patch.object(
                tracking, "current_identity", lambda s, i, seat: ids[seat]
            ),
            mock.patch.object(
                tracking, "seat_kind", lambda s, i, seat, identity: kinds[seat]
            ),
        ):
            result = tracking.table_read(session, info, ["TL", "TR", "BR"])
        self.assertTrue(result["reg"])
        self.assertEqual(result["known"], 2)

    def test_loop_reads_the_table_only_where_an_open_may_follow(self):
        with mock.patch.object(tracking, "table_read", return_value="read") as table:
            self.assertEqual(
                decision_context._table_read(None, [], dict(call=500, bb=500), {}, []),
                "read",
            )
            self.assertIsNone(
                decision_context._table_read(
                    None, ["Ah", "Kd", "2c"], dict(call=0, bb=500), {}, []
                )
            )
            self.assertIsNone(
                decision_context._table_read(None, [], dict(call=1500, bb=500), {}, [])
            )
            self.assertIsNone(
                decision_context._table_read(None, [], dict(call=None, bb=500), {}, [])
            )
        table.assert_called_once()


if __name__ == "__main__":
    unittest.main()
