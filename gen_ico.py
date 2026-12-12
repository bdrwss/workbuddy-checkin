#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""用标准库生成一个 32x32 的 W 图标（传统 BMP 格式 ICO，兼容性好）。"""
import struct
from pathlib import Path

W = H = 32
px = [[(0, 0, 0, 0) for _ in range(W)] for _ in range(H)]


def rounded(x0, y0, x1, y1, r, color):
    for y in range(y0, y1):
        for x in range(x0, x1):
            cx = min(max(x, x0 + r), x1 - 1 - r)
            cy = min(max(y, y0 + r), y1 - 1 - r)
            if (x - cx) ** 2 + (y - cy) ** 2 <= r * r:
                px[y][x] = color


def line(x0, y0, x1, y1, color, width=2):
    dx, dy = abs(x1 - x0), abs(y1 - y0)
    sx = 1 if x0 < x1 else -1
    sy = 1 if y0 < y1 else -1
    err = dx - dy
    while True:
        for ox in range(width):
            for oy in range(width):
                xx, yy = x0 + ox, y0 + oy
                if 0 <= xx < W and 0 <= yy < H:
                    px[yy][xx] = color
        if x0 == x1 and y0 == y1:
            break
        e2 = 2 * err
        if e2 > -dy:
            err -= dy
            x0 += sx
        if e2 < dx:
            err += dx
            y0 += sy


rounded(1, 1, 31, 31, 8, (24, 24, 27, 255))
for a, b in zip([(8, 11), (11, 22), (16, 14), (21, 22), (24, 11)],
                [(11, 22), (16, 14), (21, 22), (24, 11)]):
    line(*a, *b, (255, 255, 255, 255), 2)

# BITMAPINFOHEADER（高度是 XOR + AND 两层）
xor_size = W * H * 4
and_size = (W // 8) * H
header = struct.pack("<IiiHHIIiiII", 40, W, H * 2, 1, 32, 0,
                     xor_size + and_size, 0, 0, 0, 0)
xor = bytearray()
for y in range(H - 1, -1, -1):
    for x in range(W):
        r, g, b, a = px[y][x]
        xor += bytes((b, g, r, a))
and_mask = bytearray()
row_bytes = (W + 31) // 32 * 4
for y in range(H - 1, -1, -1):
    value = 0
    for x in range(W):
        if px[y][x][3] == 0:
            value |= 1 << (31 - x)
    and_mask += struct.pack(">I", value)[:row_bytes]
image = header + bytes(xor) + bytes(and_mask)
ico = (struct.pack("<HHH", 0, 1, 1)
       + struct.pack("<BBBBHHII", 32, 32, 0, 0, 1, 32, len(image), 22)
       + image)
out = Path(__file__).resolve().parent / "app.ico"
out.write_bytes(ico)
print(f"ICO 生成：{out}（{len(ico)} 字节）")
