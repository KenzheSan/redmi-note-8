"""Normal play enables the agreed lines; legacy play remains explicitly available."""

import unittest
from unittest.mock import patch

from pokerbot.settings import parse_args


class TestVariedSettings(unittest.TestCase):
    def test_default_is_enabled(self):
        with patch("sys.argv", ["bot.py"]):
            self.assertIs(getattr(parse_args(), "varied_lines", None), True)

    def test_explicit_legacy_mode_disables_lines(self):
        with patch("sys.argv", ["bot.py", "--no-varied-lines"]):
            self.assertFalse(parse_args().varied_lines)

    def test_flag_combines_with_dry_run(self):
        with patch("sys.argv", ["bot.py", "--dry-run", "--varied-lines"]):
            args = parse_args()
            self.assertTrue(args.varied_lines)
            self.assertTrue(args.dry_run)
