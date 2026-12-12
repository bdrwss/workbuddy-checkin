#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""用标准库生成抗锯齿 PNG 资源（4x 超采样后降采样），给 tkinter 界面用。

生成：switch_on.png / switch_off.png / icon_ok.png / icon_warn.png
"""
import struct
import zlib
from pathlib import Path

BASE = Path(__file__).resolve().parent
S = 4  # 超采样倍数


def chunk(tag: bytes, data: bytes) -> bytes:
    return (struct.pack(">I", len(data)) + tag + data
            + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))


def write_png(path: Path, w: int, h: int, pixels: list) -> None:
    raw = b"".join(b"\x00" + b"".join(bytes(p) for p in row) for row in pixels)
    data = (b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw))
            + chunk(b"IEND", b""))
    path.write_bytes(data)


class Surf:
    def __init__(self, w: int, h: int) -> None:
        self.w, self.h = w * S, h * S
        self.px = [[(0, 0, 0, 0) for _ in range(self.w)] for _ in range(self.h)]

    def dot(self, x: int, y: int, color: tuple) -> None:
        if 0 <= x < self.w and 0 <= y < self.h:
            self.px[y][x] = color

    def fill_rect(self, x0: int, y0: int, x1: int, y1: int, color: tuple) -> None:
        for y in range(max(0, y0 * S), min(self.h, y1 * S)):
            for x in range(max(0, x0 * S), min(self.w, x1 * S)):
                self.dot(x, y, color)

    def fill_circle(self, cx: float, cy: float, r: float, color: tuple) -> None:
        cx, cy, r = cx * S, cy * S, r * S
        for y in range(max(0, int(cy - r)), min(self.h, int(cy + r) + 1)):
            for x in range(max(0, int(cx - r)), min(self.w, int(cx + r) + 1)):
                if (x - cx) ** 2 + (y - cy) ** 2 <= r * r:
                    self.dot(x, y, color)

    def stroke_circle(self, cx: float, cy: float, r: float, width: float,
                      color: tuple) -> None:
        cx, cy, r, half = cx * S, cy * S, r * S, width * S / 2
        lo, hi = (r - half) ** 2, (r + half) ** 2
        for y in range(max(0, int(cy - r - half)), min(self.h, int(cy + r + half) + 1)):
            for x in range(max(0, int(cx - r - half)), min(self.w, int(cx + r + half) + 1)):
                d2 = (x - cx) ** 2 + (y - cy) ** 2
                if lo <= d2 <= hi:
                    self.dot(x, y, color)

    def stroke_line(self, x0: float, y0: float, x1: float, y1: float,
                    width: float, color: tuple) -> None:
        x0, y0, x1, y1 = x0 * S, y0 * S, x1 * S, y1 * S
        half = width * S / 2
        dx, dy = x1 - x0, y1 - y0
        ll = dx * dx + dy * dy
        for y in range(max(0, int(min(y0, y1) - half - 2)),
                       min(self.h, int(max(y0, y1) + half + 2))):
            for x in range(max(0, int(min(x0, x1) - half - 2)),
                           min(self.w, int(max(x0, x1) + half + 2))):
                t = max(0.0, min(1.0, ((x - x0) * dx + (y - y0) * dy) / ll)) if ll else 0
                px, py = x0 + t * dx, y0 + t * dy
                if (x - px) ** 2 + (y - py) ** 2 <= half * half:
                    self.dot(x, y, color)

    def result(self, w: int, h: int) -> list:
        out = []
        for ly in range(h):
            row = []
            for lx in range(w):
                rs = gs = bs = count = 0
                for sy in range(S):
                    for sx in range(S):
                        r, g, b, a = self.px[ly * S + sy][lx * S + sx]
                        if a:
                            rs += r
                            gs += g
                            bs += b
                            count += 1
                if count:
                    row.append((rs // count, gs // count, bs // count,
                                int(255 * count / (S * S))))
                else:
                    row.append((0, 0, 0, 0))
            out.append(row)
        return out


def make_switch(on: bool) -> None:
    surf = Surf(40, 24)
    color = (37, 99, 235, 255) if on else (212, 212, 216, 255)
    surf.fill_circle(12, 12, 12, color)
    surf.fill_circle(28, 12, 12, color)
    surf.fill_rect(12, 0, 28, 24, color)
    surf.fill_circle(28 if on else 12, 12, 9, (255, 255, 255, 255))
    name = "switch_on.png" if on else "switch_off.png"
    write_png(BASE / name, 40, 24, surf.result(40, 24))
    print("生成", name)


def make_icon_ok() -> None:
    surf = Surf(56, 56)
    g = (22, 163, 74, 255)
    surf.stroke_circle(28, 28, 23, 3, g)
    surf.stroke_line(17, 29, 25, 37, 3, g)
    surf.stroke_line(25, 37, 40, 19, 3, g)
    write_png(BASE / "icon_ok.png", 56, 56, surf.result(56, 56))
    print("生成 icon_ok.png")


def make_icon_warn() -> None:
    surf = Surf(56, 56)
    o = (217, 119, 6, 255)
    surf.stroke_line(28, 6, 50, 46, 3, o)
    surf.stroke_line(50, 46, 6, 46, 3, o)
    surf.stroke_line(6, 46, 28, 6, 3, o)
    surf.stroke_line(28, 18, 28, 32, 3, o)
    surf.fill_circle(28, 40, 2, o)
    write_png(BASE / "icon_warn.png", 56, 56, surf.result(56, 56))
    print("生成 icon_warn.png")


if __name__ == "__main__":
    make_switch(True)
    make_switch(False)
    make_icon_ok()
    make_icon_warn()
