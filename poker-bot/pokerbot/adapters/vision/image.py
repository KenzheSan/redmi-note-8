"""Raw screen pixels and PNG serialization without device commands."""

import os
import struct
import zlib

from pokerbot.settings import SHOT_PNG


class Screen:
    def __init__(self, data, w, h, header):
        self.data, self.w, self.h, self.header = data, w, h, header

    def px(self, x, y):
        i = self.header + (y * self.w + x) * 4
        return self.data[i], self.data[i + 1], self.data[i + 2]


def png_from(s, path=SHOT_PNG):
    """Write the raw frame we already have as a PNG on the Mac (~0.2s). `screencap -p` makes the phone
    compress it instead, which takes ~3s - too slow for the turn timer."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    row = s.w * 4
    raw = b"".join(
        b"\x00" + s.data[s.header + y * row : s.header + (y + 1) * row]
        for y in range(s.h)
    )

    def chunk(tag, data):
        c = struct.pack(">I", len(data)) + tag + data
        return c + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    png = b"\x89PNG\r\n\x1a\n" + chunk(
        b"IHDR", struct.pack(">IIBBBBB", s.w, s.h, 8, 6, 0, 0, 0)
    )
    png += chunk(b"IDAT", zlib.compress(raw, 1)) + chunk(b"IEND", b"")
    with open(path, "wb") as f:
        f.write(png)
    return path


def write_png(path, pixels, w, h):
    raw = b"".join(
        b"\x00" + bytes(pixels[y * w * 3 : (y + 1) * w * 3]) for y in range(h)
    )

    def chunk(tag, data):
        c = struct.pack(">I", len(data)) + tag + data
        return c + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    png = b"\x89PNG\r\n\x1a\n" + chunk(
        b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)
    )
    png += chunk(b"IDAT", zlib.compress(raw, 6)) + chunk(b"IEND", b"")
    open(path, "wb").write(png)
