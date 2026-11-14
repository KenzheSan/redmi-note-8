"""Android settings, screen capture, OCR process and raw input commands."""

import contextlib
import json
import os
import re
import secrets
import select
import socket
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


# The frame streams from `screencap | nc` on the phone to a one-shot listener on the Mac through
# `adb reverse`: the exec-out shell channel tops out at ~10 MB/s on this phone even for
# /dev/zero. Measured 2026-11-14 from Python, phone straight into the Mac: 1.47 s per frame with
# exec-out, 0.65 s streamed. Nothing is written to the phone's flash or the Mac's disk (a file
# and `adb pull` took 0.78 s and wrote 10 MB per frame to the phone's flash).
FRAME_MAX_BYTES = 16 + layout.SCREEN_SIZE[0] * layout.SCREEN_SIZE[1] * 4
FRAME_READ_CHUNK = 1 << 20
# A silent wait for the phone's connection checks this often whether its command already ended.
ACCEPT_POLL = 0.05
# Cleanup after the deadline: at most 0.2 s for a killed adb client plus 0.3 s for the ~15 ms
# tunnel removal, so a capture ends no later than 0.5 s past its timeout.
SENDER_KILL_WAIT = 0.2
REVERSE_REMOVE_TIMEOUT = 0.3


def _left(deadline):
    left = deadline - time.monotonic()
    if left <= 0:
        raise socket.timeout("capture deadline expired")
    return left


def _accept(listener, sender, deadline):
    """The phone's connection, or None once its command ended without one (no nc, offline)."""
    ended = False
    while True:
        listener.settimeout(min(ACCEPT_POLL, _left(deadline)))
        try:
            return listener.accept()[0]
        except socket.timeout:
            if ended:
                return None
            ended = (
                sender.poll() is not None
            )  # one more accept for a connection just queued


def _read(connection, token, deadline) -> bytes:
    """The frame after our token until the sender closes; b"" for a foreign or oversized stream."""
    data = bytearray()
    with connection:
        while True:
            connection.settimeout(_left(deadline))
            chunk = connection.recv(FRAME_READ_CHUNK)
            if not chunk:
                break
            data += chunk
            if len(data) > len(token) + FRAME_MAX_BYTES:
                return b""
    return bytes(data[len(token) :]) if data.startswith(token) else b""


def _stream_frame(listener, port, deadline) -> bytes:
    """Run the phone command and take its frame only with our token and exit code 0.

    The random token keeps out a stream from any other local client that connects first; with
    pipefail the exit code covers screencap, not only nc."""
    token = secrets.token_hex(8)
    sender = subprocess.Popen(
        [
            "adb",
            "shell",
            f"set -o pipefail; {{ echo {token} && screencap; }} | nc 127.0.0.1 {port}",
        ],
        stdin=subprocess.DEVNULL,  # the adb shell client would otherwise read the bot's terminal
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
    )
    try:
        connection = _accept(listener, sender, deadline)
        data = (
            b""
            if connection is None
            else _read(connection, f"{token}\n".encode(), deadline)
        )
        _, error = sender.communicate(timeout=_left(deadline))
        if sender.returncode != 0:
            reason = error.decode(errors="replace").strip()[:200]
            logger.safe_log(
                f"capture: phone command exit {sender.returncode}: {reason}"
            )
            return b""
        return data
    except (OSError, subprocess.TimeoutExpired):
        return b""
    finally:
        if sender.poll() is None:
            sender.kill()
            with contextlib.suppress(subprocess.TimeoutExpired):
                sender.communicate(timeout=SENDER_KILL_WAIT)


def _capture(*, timeout=IO_TIMEOUT) -> bytes:
    """One raw frame within `timeout` seconds (plus at most 0.5 s of cleanup), or b"".

    Each capture listens on a free Mac port before mirroring it on the phone (`--no-rebind`: a
    tunnel someone else owns is never taken over) and removes the tunnel afterwards, so no state
    outlives the call and two processes never share a channel. A short or empty stream is
    rejected by _screen. Plain screencap: gzip on the phone was slower (2026-10-22)."""
    deadline = time.monotonic() + timeout
    try:
        listener = socket.socket()
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
    except OSError:
        return b""
    with listener:
        port = listener.getsockname()[1]
        tunnel = f"tcp:{port}"
        owned = True  # a timed-out `adb reverse` may still have built our tunnel
        try:
            result = subprocess.run(
                ["adb", "reverse", "--no-rebind", tunnel, tunnel],
                capture_output=True,
                timeout=_left(deadline),
            )
            if result.returncode != 0:
                owned = False  # refused: the phone port may be someone else's tunnel
                return b""
            return _stream_frame(listener, port, deadline)
        except (OSError, subprocess.TimeoutExpired):
            return b""
        finally:
            if owned:
                _remove_tunnel(tunnel)


def _remove_tunnel(tunnel):
    try:
        result = subprocess.run(
            ["adb", "reverse", "--remove", tunnel],
            capture_output=True,
            timeout=REVERSE_REMOVE_TIMEOUT,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        logger.safe_log(f"capture: tunnel {tunnel} not removed ({exc})")
        return
    if result.returncode != 0 and b"not found" not in result.stderr:
        reason = result.stderr.decode(errors="replace").strip()[:200]
        logger.safe_log(f"capture: tunnel {tunnel} not removed: {reason}")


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
