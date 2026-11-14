"""Test doubles for the streamed frame capture (`android._capture`), no phone or adb."""

import re
import socket
import subprocess
import threading
from types import SimpleNamespace

FRAME = (
    (1080).to_bytes(4, "little")
    + (2340).to_bytes(4, "little")
    + bytes(8 + 1080 * 2340 * 4)
)
COMMAND = re.compile(
    r"^set -o pipefail; \{ echo ([0-9a-f]{16}) && screencap; \} \| nc 127\.0\.0\.1 (\d+)$"
)


class FakeSender:
    """Stands in for the `adb shell` pipeline: a local thread sends the token line and payload.

    `code` is the pipeline's exit code under pipefail (screencap or nc failing); `connect=False`
    is a phone command that ends without connecting (no nc, device offline)."""

    def __init__(self, payload=FRAME, code=0, connect=True, hang=False, token=True):
        self.payload, self.code, self.connect = payload, code, connect
        self.hang, self.send_token = hang, token
        self.commands, self.kwargs, self.killed = [], [], False
        self.returncode = None

    def __call__(self, command, **kwargs):
        self.commands.append(command)
        self.kwargs.append(kwargs)
        self.done = threading.Event()
        token, port = COMMAND.match(command[-1]).groups()
        threading.Thread(target=self.send, args=(token, int(port)), daemon=True).start()
        return self

    def send(self, token, port):
        try:
            if self.connect:
                with socket.create_connection(("127.0.0.1", port), timeout=2) as conn:
                    prefix = f"{token}\n".encode() if self.send_token else b""
                    conn.sendall(prefix + self.payload)
        finally:
            if not self.hang:
                self.done.set()

    def poll(self):
        if self.done.is_set() and self.returncode is None:
            self.returncode = -9 if self.killed else self.code
        return self.returncode

    def communicate(self, timeout=None):
        if not self.done.wait(timeout):
            raise subprocess.TimeoutExpired("adb shell", timeout)
        self.poll()
        return None, b"" if self.returncode == 0 else b"/system/bin/sh: nc: not found"

    def kill(self):
        self.killed = True
        self.done.set()


def adb_ok(commands, code=0, stderr=b""):
    """subprocess.run for `adb reverse` calls: records (command, timeout) and answers `code`."""

    def run(command, **kwargs):
        commands.append((command, kwargs["timeout"]))
        return SimpleNamespace(returncode=code, stderr=stderr)

    return run
