"""Android settings, screen capture, OCR process and raw input commands."""

import contextlib
import json
import os
import re
import select
import subprocess
import time
from typing import Optional, Tuple

from pokerbot.adapters import logging as logger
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


# Bounded cleanup of a killed OCR process and the pipe read size of one answer.
OCR_CLOSE_WAIT = 1.0
OCR_READ_CHUNK = 1 << 16


class OcrTimeout(IOError):
    """No complete OCR answer within the caller's time."""


class OcrUnreadable(IOError):
    """A complete ERR answer: the image could not be read; the process stays in sync."""


class OcrServer:
    """One long-lived `ocr --serve` process: "id\tpath[\tregion]" in, "id\t<json|ERR>" out.

    The binary alone reads a full frame in 0.15 s instead of 0.39 s and the panel in 0.08 s
    instead of 0.32 s (2026-11-14, saved frames); results matched the one-shot binary on 282
    requests. Every answer must carry the request's id and parse as JSON; anything else,
    a timeout or an interruption kills the process, so an answer can never land on the next
    frame. A binary that answers something other than READY was built before --serve:
    `unsupported` is set and callers use the one-shot path."""

    def __init__(self, binary=None):
        self.binary = binary or OCR_BIN
        self.process = None
        self.unsupported = False
        self.next_id = 0

    def start(self, timeout=IO_TIMEOUT):
        self.close()
        self.process = subprocess.Popen(
            [self.binary, "--serve"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        )
        try:
            ready = self._read_line(timeout)
        except OcrTimeout:
            self.close()
            raise
        except IOError:
            self.close()
            raise  # exited without a word: a transient failure, the next request retries
        if ready != b"READY\n":
            self.close()
            self.unsupported = True
            raise IOError("OCR binary has no --serve mode (old build?)")

    def _read_line(self, timeout):
        deadline = time.monotonic() + timeout
        reply = b""
        fd = self.process.stdout.fileno()
        while not reply.endswith(b"\n"):
            left = deadline - time.monotonic()
            if left <= 0 or not select.select([fd], [], [], left)[0]:
                raise OcrTimeout("OCR timed out")
            chunk = os.read(fd, OCR_READ_CHUNK)
            if not chunk:
                raise IOError("OCR server exited")
            reply += chunk
        return reply

    def close(self):
        """Kill at once: a hung Vision call must not delay the frame past its timeout."""
        process, self.process = self.process, None
        if process is None:
            return
        process.kill()
        for stream in (process.stdin, process.stdout):
            try:
                stream.close()
            except OSError:
                pass
        try:
            process.wait(timeout=OCR_CLOSE_WAIT)
        except subprocess.TimeoutExpired:
            pass  # unkillable for now; the OS reaps it later, the bot goes on

    def request(self, png, region, timeout):
        self.next_id += 1
        request_id = str(self.next_id).encode()
        line = "\t".join([str(self.next_id), png] + [str(v) for v in region or ()])
        try:
            if self.process is None or self.process.poll() is not None:
                self.start(timeout)  # a restart stays inside the caller's time
            self.process.stdin.write(line.encode() + b"\n")
            self.process.stdin.flush()
            reply = self._read_line(timeout)
            answer_id, _, body = reply.rstrip(b"\n").partition(b"\t")
            if answer_id != request_id:
                raise IOError(
                    f"OCR answer {answer_id[:20]!r} for request {request_id!r}"
                )
            if body == b"ERR":
                raise OcrUnreadable("OCR failed (unreadable image)")
            return json.loads(body)
        except BaseException as exc:
            # Only a complete ERR answer keeps the process in sync; everything else kills it.
            if not isinstance(exc, OcrUnreadable):
                self.close()
            if isinstance(exc, ValueError):
                raise IOError(f"OCR answer is not JSON: {exc}") from exc
            raise


# The bot's OCR process, open only inside main's persistent_ocr() block; elsewhere (tests,
# utilities) every call starts the one-shot binary as before.
_server: Optional[OcrServer] = None


@contextlib.contextmanager
def persistent_ocr():
    """Start the server before the first frame, outside any frame budget."""
    global _server
    previous, server = _server, OcrServer()
    try:
        server.start()
    except IOError as exc:
        _log_ocr_mode(server, exc)
    _server = server
    try:
        yield server
    finally:
        _server = previous
        server.close()


def _log_ocr_mode(server, exc):
    if server.unsupported:
        logger.safe_log(f"OCR: {exc}; using the one-shot binary for this run (slower)")
    else:
        logger.safe_log(f"OCR: server start failed ({exc}); retrying on the next frame")


def ocr(
    png: str, region: Optional[Tuple[int, int, int, int]] = None, *, timeout=IO_TIMEOUT
) -> list:
    if (
        _server is not None
        and not _server.unsupported
        and "\t" not in png
        and "\n" not in png
    ):
        try:
            return _server.request(png, region, timeout)
        except IOError as exc:
            if not _server.unsupported:
                raise
            _log_ocr_mode(_server, exc)
            # An old binary: the one-shot path below for the rest of the run.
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
