"""Android settings, screen capture, OCR process and raw input commands."""

import json
import os
import re
import subprocess
import time
from typing import Optional, Tuple

from pokerbot.adapters.vision import layout
from pokerbot.adapters.vision.image import Screen
from pokerbot.settings import IO_TIMEOUT, OCR_BIN, SHOT_PNG


def require_connected():
    """One bounded device-state probe before reading or mutating phone settings."""
    message = "телефон не подключён: проверь кабель и adb devices"
    try:
        result = subprocess.run(
            ["adb", "get-state"], capture_output=True, text=True, timeout=IO_TIMEOUT
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise IOError(message) from exc
    if result.returncode != 0 or result.stdout.strip() != "device":
        raise IOError(message)


def setting(
    ns: str, key: str, value: Optional[str] = None, *, delete: bool = False
) -> Optional[str]:
    """Read, write or delete an Android setting, rejecting unconfirmed results."""
    operation = "delete" if delete else "get" if value is None else "put"
    command = ["adb", "shell", "settings", operation, ns, key]
    if value is not None and not delete:
        command.append(value)
    try:
        result = subprocess.run(
            command, capture_output=True, text=True, timeout=IO_TIMEOUT
        )
    except subprocess.TimeoutExpired as exc:
        raise IOError(f"settings {operation} {ns}.{key} timed out") from exc
    if result.returncode != 0:
        raise IOError(
            f"settings {operation} {ns}.{key} failed (exit {result.returncode})"
        )
    if operation == "get":
        original = result.stdout.strip()
        if not original:
            raise IOError(f"settings get {ns}.{key} returned no value")
        return original
    return None


def _capture(*, timeout=IO_TIMEOUT) -> bytes:
    # Plain screencap: gzip on the phone only helps on near-blank screens; a table frame compresses
    # ~2.7x and takes longer in total (0.93s raw vs 1.2s gzip, measured 2026-10-22).
    try:
        result = subprocess.run(
            ["adb", "exec-out", "screencap"], capture_output=True, timeout=timeout
        )
    except subprocess.TimeoutExpired:
        return b""
    return result.stdout if result.returncode == 0 else b""


def _screen(data: bytes) -> Optional[Screen]:
    """A complete portrait frame, or None for a truncated or empty one."""
    if len(data) < 16:
        return None
    w = int.from_bytes(data[0:4], "little")
    h = int.from_bytes(data[4:8], "little")
    header = len(data) - w * h * 4
    if w == layout.SCREEN_SIZE[0] and h == layout.SCREEN_SIZE[1] and 12 <= header <= 16:
        return Screen(data, w, h, header)
    return None


def grab() -> Screen:
    """Raw RGBA screenshot; retries when adb returns a truncated or empty frame."""
    for _ in range(5):
        screen = _screen(_capture())
        if screen is not None:
            return screen
        time.sleep(0.5)
    raise IOError("screencap failed 5 times (phone disconnected?)")


def grab_once(*, timeout=IO_TIMEOUT) -> Screen:
    """One bounded capture for a UI workflow; never spend its deadline retrying."""
    if timeout <= 0:
        raise IOError("screen capture deadline expired")
    screen = _screen(_capture(timeout=timeout))
    if screen is None:
        raise IOError("single screencap failed")
    return screen


def grab_png(path: str = SHOT_PNG) -> str:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        try:
            result = subprocess.run(
                ["adb", "exec-out", "screencap", "-p"], stdout=f, timeout=IO_TIMEOUT
            )
        except subprocess.TimeoutExpired as exc:
            raise IOError("PNG screencap timed out") from exc
    if result.returncode != 0:
        raise IOError(f"PNG screencap failed (exit {result.returncode})")
    return path


def ocr(
    png: str, region: Optional[Tuple[int, int, int, int]] = None, *, timeout=IO_TIMEOUT
) -> list:
    cmd = [OCR_BIN, png] + ([str(v) for v in region] if region else [])
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        raise IOError("OCR timed out") from exc
    if result.returncode != 0:
        raise IOError(f"OCR failed (exit {result.returncode})")
    try:
        return json.loads(result.stdout)
    except ValueError:
        return []


def tap(x, y, *, timeout=IO_TIMEOUT):
    return subprocess.run(
        ["adb", "shell", "input", "tap", str(x), str(y)], timeout=timeout
    )


def _validate_note_text(text):
    if not isinstance(text, str) or re.fullmatch(r"bot[0-9]{3,12}", text) is None:
        raise ValueError("only a generated botNNN note can be typed")


def type_text(text, *, timeout=IO_TIMEOUT):
    """Only generated ASCII identities may reach Android's shell input parser."""
    _validate_note_text(text)
    return subprocess.run(["adb", "shell", "input", "text", text], timeout=timeout)


def fill_note(text, *, timeout=IO_TIMEOUT):
    """Type a generated identity, then select yellow only if typing succeeded."""
    _validate_note_text(text)
    x, y = layout.NOTE_EDITOR_YELLOW
    command = f"input text {text} && input tap {x} {y}"
    return subprocess.run(["adb", "shell", command], timeout=timeout)


def swipe(x1, y1, x2, y2, ms):
    return subprocess.run(
        ["adb", "shell", "input", "swipe"] + [str(v) for v in (x1, y1, x2, y2, ms)],
        timeout=IO_TIMEOUT,
    )
