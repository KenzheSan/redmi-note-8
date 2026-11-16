"""Our open/isolation is sized to the table read (agreed with the user 2026-11-16).

13-16 Nov our 3bb opens were called 63% when the opponents still in averaged >= 70% VPIP (89 opens),
48% below 50%. A loose table (two profiles with 10 known hands, no nit) gets a 3.5bb open from MP/CO/BTN,
exactly the panel's Pot preset, and one big blind more over limpers (the slider sends 5-8bb). Review
2026-11-16: 4bb and 2.5bb have no preset and are too short for the slider, so the tighter-table size
was dropped. Hands are from history.jsonl 15.11, VPIPs from the players' profiles."""

import unittest
from types import SimpleNamespace
from unittest import mock

from pokerbot.engine import loop, tracking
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

    def test_loop_reads_the_table_only_where_an_open_may_follow(self):
        with mock.patch.object(tracking, "table_read", return_value="read") as table:
            self.assertEqual(
                loop._table_read(None, [], dict(call=500, bb=500), {}, []), "read"
            )
            self.assertIsNone(
                loop._table_read(None, ["Ah", "Kd", "2c"], dict(call=0, bb=500), {}, [])
            )
            self.assertIsNone(
                loop._table_read(None, [], dict(call=1500, bb=500), {}, [])
            )
            self.assertIsNone(
                loop._table_read(None, [], dict(call=None, bb=500), {}, [])
            )
        table.assert_called_once()


if __name__ == "__main__":
    unittest.main()
