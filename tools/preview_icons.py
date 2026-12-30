"""Composite the generated scope icons onto a dark background, upscaled.

Reads node_marks/icons/<name>.png (white alpha) and writes
tools/preview/<name>_big.png on a dark fill, 4x upscaled, so the glyphs are
visible in image viewers that flatten transparency to white.
"""

from __future__ import annotations

import os
import struct
import sys
import zlib

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PREVIEW_DIR = os.path.join(ROOT_DIR, "tools", "preview")
ICONS_DIR = os.path.join(ROOT_DIR, "node_marks", "icons")
BG = (46, 46, 46)
SCALE = 4


def read_png(path: str) -> tuple[int, int, list]:
    data = open(path, "rb").read()
    pos = 8
    idat = b""
    width = height = 0
    while pos < len(data):
        length = struct.unpack(">I", data[pos : pos + 4])[0]
        tag = data[pos + 4 : pos + 8]
        if tag == b"IHDR":
            width, height = struct.unpack(">II", data[pos + 8 : pos + 16])
        if tag == b"IDAT":
            idat += data[pos + 8 : pos + 8 + length]
        pos += 12 + length
    raw = zlib.decompress(idat)
    rows = []
    stride = width * 4
    previous = bytearray(stride)
    for y in range(height):
        filter_type = raw[y * (stride + 1)]
        line = bytearray(raw[y * (stride + 1) + 1 : (y + 1) * (stride + 1)])
        if filter_type == 1:
            for i in range(4, stride):
                line[i] = (line[i] + line[i - 4]) & 255
        elif filter_type == 2:
            for i in range(stride):
                line[i] = (line[i] + previous[i]) & 255
        elif filter_type == 3:
            for i in range(stride):
                left = line[i - 4] if i >= 4 else 0
                line[i] = (line[i] + (left + previous[i]) // 2) & 255
        elif filter_type == 4:
            for i in range(stride):
                left = line[i - 4] if i >= 4 else 0
                up = previous[i]
                upper_left = previous[i - 4] if i >= 4 else 0
                p = left + up - upper_left
                pa, pb, pc = abs(p - left), abs(p - up), abs(p - upper_left)
                pred = left if pa <= pb and pa <= pc else (up if pb <= pc else upper_left)
                line[i] = (line[i] + pred) & 255
        rows.append(line)
        previous = line
    return width, height, rows


def write_png(width: int, height: int, rows: list) -> bytes:
    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))

    body = b""
    for row in rows:
        body += b"\x00" + bytes(row)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(body, 9))
        + chunk(b"IEND", b"")
    )


def main(names: list[str]) -> None:
    for name in names:
        width, height, rows = read_png(os.path.join(ICONS_DIR, name + ".png"))
        out_w, out_h = width * SCALE, height * SCALE
        scaled = []
        for y in range(out_h):
            line = bytearray()
            for x in range(out_w):
                t = rows[y // SCALE][x // SCALE * 4 + 3] / 255
                line += bytes(round(BG[j] * (1 - t) + 255 * t) for j in range(3)) + b"\xff"
            scaled.append(line)
        with open(os.path.join(PREVIEW_DIR, name + "_big.png"), "wb") as handle:
            handle.write(write_png(out_w, out_h, scaled))
        print("preview", name)


if __name__ == "__main__":
    main(sys.argv[1:])
