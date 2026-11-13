"""13.11 18:26 AhAc BB: a slider raise to 2500 was logged as sent, the flop came with our 500."""

import unittest
from unittest import mock

from pokerbot.engine import raise_watch
from pokerbot.engine.state import SessionState

PANEL, LATER = object(), object()


def seats(bet):
    return {"ME": {"bet": bet}, "TL": {"bet": 500}}


class TestRaiseWatch(unittest.TestCase):
    def setUp(self):
        self.session = SessionState()
        self.session.hand.history_id = 57
        patches = (
            mock.patch.object(raise_watch.image, "png_from"),
            mock.patch.object(
                raise_watch.storage,
                "keep_debug",
                side_effect=lambda tag: f"debug/{tag}.png",
            ),
            mock.patch.object(raise_watch.logger, "safe_log"),
            mock.patch.object(raise_watch.events, "emit_history"),
        )
        self.png, self.keep, self.log, self.emit = (p.start() for p in patches)
        for p in patches:
            self.addCleanup(p.stop)

    def sent(self, result="raised via slider=2500", board=()):
        raise_watch.panel_opened(self.session, PANEL)
        raise_watch.start(self.session, result, 2500, list(board))

    def test_aa_raise_never_shown_keeps_both_frames(self):
        self.sent()
        for _ in range(raise_watch.MISSING_FRAMES):
            raise_watch.check(self.session, LATER, [], seats(500))
        self.assertIsNone(self.session.hand.raise_watch)
        self.assertEqual([c.args[0] for c in self.png.call_args_list], [PANEL, LATER])
        fields = self.emit.call_args.kwargs
        self.assertEqual(self.emit.call_args.args[1], "raise_not_seen")
        self.assertEqual(
            (fields["preset"], fields["expected"], fields["our_bet"], fields["reason"]),
            ("slider", 2500, 500, "bet_not_seen"),
        )
        self.assertEqual(fields["panel_shot"], "debug/raise-not-seen-panel.png")
        self.assertIn("raise not seen: via slider=2500", self.log.call_args.args[0])

    def test_flop_dealt_without_our_raise_reports_at_once(self):
        self.sent()
        raise_watch.check(self.session, LATER, ["9s", "Ks", "4d"], seats(0))
        self.assertEqual(self.emit.call_args.kwargs["reason"], "street_changed")

    def test_raise_on_the_table_closes_the_watch_quietly(self):
        self.sent()
        raise_watch.check(self.session, LATER, [], seats(500))
        raise_watch.check(self.session, LATER, [], seats(2500))
        self.assertIsNone(self.session.hand.raise_watch)
        for _ in range(raise_watch.MISSING_FRAMES):
            raise_watch.check(self.session, LATER, [], seats(500))
        self.emit.assert_not_called()
        self.png.assert_not_called()

    def test_rounded_label_counts_as_seen(self):
        self.sent("raised via half=3630")
        raise_watch.check(self.session, LATER, [], seats(3600))
        self.assertIsNone(self.session.hand.raise_watch)
        self.emit.assert_not_called()

    def test_cancelled_panel_starts_nothing(self):
        self.sent("panel cards changed; cancelled")
        self.assertIsNone(self.session.hand.raise_watch)
        raise_watch.check(self.session, LATER, ["9s", "Ks", "4d"], seats(0))
        self.emit.assert_not_called()

    def test_next_hand_drops_the_watch(self):
        self.sent()
        self.session.hand.history_id += 1
        raise_watch.check(self.session, LATER, [], seats(0))
        self.assertIsNone(self.session.hand.raise_watch)
        self.emit.assert_not_called()

    def test_failing_diagnostic_does_not_stop_the_loop(self):
        self.keep.side_effect = OSError("disk full")
        self.sent()
        raise_watch.check(self.session, LATER, ["9s", "Ks", "4d"], seats(0))
        self.assertIsNone(self.session.hand.raise_watch)


if __name__ == "__main__":
    unittest.main()
