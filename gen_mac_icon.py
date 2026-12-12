#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""生成 macOS 的 app.icns（纯标准库，在 macOS 上跑）。

Windows 上也能跑（只是生成的文件在 Mac 上才用得到）：
    python gen_mac_icon.py

做法：生成多尺寸 PNG → 用 iconutil 或手工拼 icns。
iconutil 只在 macOS 上有，所以这里直接按 ICNS 规范手工拼。
"""
from __future__ import annotations

import struct
import zlib
from pathlib import Path

BASE = Path(__file__).resolve().parent
S = 4  # 超采样


def _chunk(tag: bytes, data: bytes) -> bytes:
    return (struct.pack(">I", len(data)) + tag + data
            + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))


def _png_bytes(size: int) -> bytes:
    """画一个 size×size 的圆角方块 + 白色 W，返回 PNG 字节。"""
    big = size * S
    px = [[(0, 0, 0, 0)] * big for _ in range(big)]

    radius = big * 0.23
    for y in range(big):
        for x in range(big):
            cx = min(max(x, radius), big - 1 - radius)
            cy = min(max(y, radius), big - 1 - radius)
            if (x - cx) ** 2 + (y - cy) ** 2 <= radius * radius:
                px[y][x] = (24, 24, 27, 255)

    # W 的四个折点（相对 0~1）
    pts = [(0.26, 0.34), (0.36, 0.70), (0.50, 0.44), (0.64, 0.70), (0.74, 0.34)]
    width = max(2, int(big * 0.062))
    for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
        ax, ay = x0 * big, y0 * big
        bx, by = x1 * big, y1 * big
        dx, dy = bx - ax, by - ay
        ll = dx * dx + dy * dy or 1
        half = width / 2
        for y in range(int(min(ay, by) - half - 1), int(max(ay, by) + half + 2)):
            if not 0 <= y < big:
                continue
            for x in range(int(min(ax, bx) - half - 1), int(max(ax, bx) + half + 2)):
                if not 0 <= x < big:
                    continue
                t = max(0.0, min(1.0, ((x - ax) * dx + (y - ay) * dy) / ll))
                if (x - (ax + t * dx)) ** 2 + (y - (ay + t * dy)) ** 2 <= half * half:
                    px[y][x] = (255, 255, 255, 255)

    # 降采样
    rows = []
    for ly in range(size):
        row = bytearray()
        for lx in range(size):
            rs = gs = bs = n = 0
            for sy in range(S):
                for sx in range(S):
                    r, g, b, a = px[ly * S + sy][lx * S + sx]
                    if a:
                        rs += r
                        gs += g
                        bs += b
                        n += 1
            if n:
                row += bytes((rs // n, gs // n, bs // n, int(255 * n / (S * S))))
            else:
                row += b"\x00\x00\x00\x00"
        rows.append(bytes(row))

    raw = b"".join(b"\x00" + r for r in rows)
    return (b"\x89PNG\r\n\x1a\n"
            + _chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0))
            + _chunk(b"IDAT", zlib.compress(raw, 9))
            + _chunk(b"IEND", b""))


# ICNS 里各尺寸对应的类型码
ICNS_TYPES = [
    (b"icp4", 16), (b"icp5", 32), (b"icp6", 64),
    (b"ic07", 128), (b"ic08", 256), (b"ic09", 512),
    (b"ic10", 1024), (b"ic11", 32), (b"ic12", 64),
    (b"ic13", 256), (b"ic14", 512),
]


def main() -> None:
    body = b""
    for code, size in ICNS_TYPES:
        png = _png_bytes(size)
        body += code + struct.pack(">I", len(png) + 8) + png
    icns = b"icns" + struct.pack(">I", len(body) + 8) + body
    out = BASE / "app.icns"
    out.write_bytes(icns)
    print(f"已生成 {out}（{len(icns)} 字节）")


if __name__ == "__main__":
    main()
