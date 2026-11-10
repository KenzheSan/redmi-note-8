"""Fresh, labelled action bars for screen-free raise executor tests."""

from unittest import mock

from pokerbot.engine import observations


def active_raise_frame(*, bb=None, label="Raise"):
    """Describe the active bar before opening; keep label parsing real in tests."""
    return {
        "bb": bb,
        "call": 0,
        "items": (
            [{"t": f"{bb // 2}/{bb}", "x": 460, "y": 100, "w": 120, "h": 30}]
            if bb is not None
            else []
        ),
        "buttons": [
            ("Fold", 140, 2150),
            ("Check", 509, 2132),
            (label, 835, 2150),
        ],
    }


def raise_frame_patch(**kwargs):
    """Patch only frame OCR, leaving turn, cards and the actual guard intact."""
    return mock.patch.object(
        observations, "read_frame_table", return_value=active_raise_frame(**kwargs)
    )


def patch_raise_frame(test_case, **kwargs):
    """Install the same fixture for a test class, with unittest-owned cleanup."""
    patcher = raise_frame_patch(**kwargs)
    test_case.addCleanup(patcher.stop)
    return patcher.start()
