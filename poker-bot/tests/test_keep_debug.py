"""A diagnostic shot never fails a decision when no frame was written yet (14.11)."""

import unittest
from unittest import mock

from pokerbot.adapters import storage


class TestKeepDebug(unittest.TestCase):
    def test_missing_frame_is_reported_not_raised(self):
        with (
            mock.patch.object(storage, "SHOT_PNG", "/nonexistent/last.png"),
            mock.patch.object(storage.shutil, "copy") as copy,
        ):
            copy.side_effect = FileNotFoundError("no frame")
            self.assertEqual(storage.keep_debug("unsure"), "unavailable (no frame)")
        copy.assert_called_once()

    def test_files_removed_during_rotation_keep_the_saved_shot(self):
        with (
            mock.patch.object(storage.shutil, "copy"),
            mock.patch.object(storage.os, "listdir", return_value=["1-unsure.png"]),
            mock.patch.object(
                storage.os.path, "getmtime", side_effect=FileNotFoundError
            ),
        ):
            self.assertTrue(storage.keep_debug("unsure").endswith("-unsure.png"))


if __name__ == "__main__":
    unittest.main()
