"""用纯标准库生成软件图标（薄荷绿圆角方块 + 绿色星芒，轻快浅色，PNG 内嵌 ICO，无需 Pillow）。

用法：python tools/make_icon.py
输出：assets/minclean.ico（含 16/32/48/64/128/256 六种尺寸）+ assets/minclean.png
"""
from __future__ import annotations

import math
import os
import struct
import zlib

OUT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "assets", "minclean.ico")
OUT_PNG = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "assets", "minclean.png")
BASE = 512  # 先按 512 渲染，再缩到各尺寸


def _mix(c1, c2, t):
    return tuple(int(round(a + (b - a) * t)) for a, b in zip(c1, c2))


def _clamp01(v):
    return 0.0 if v < 0 else 1.0 if v > 1 else v


def _star(u: float, v: float, cx: float, cy: float, r: float, p: float) -> float:
    """四角星芒：|dx/r|^p + |dy/r|^p，返回值 <= 1 表示在星芒内部。"""
    dx = abs(u - cx) / r
    dy = abs(v - cy) / r
    return dx ** p + dy ** p


def sample(u: float, v: float):
    """u,v ∈ [0,1]，返回 (r,g,b,a)，a ∈ [0,1]。"""
    # 圆角方形底
    r_corner = 0.22
    qx = abs(u - 0.5) - (0.5 - r_corner)
    qy = abs(v - 0.5) - (0.5 - r_corner)
    dist = math.hypot(max(qx, 0.0), max(qy, 0.0)) - r_corner
    if dist > 0.0:
        return (0, 0, 0, 0.0)

    # 薄荷浅底：左上更亮、右下略深
    t = _clamp01(u * 0.5 + v * 0.5)
    bg = _mix((238, 250, 243), (207, 238, 224), t)

    # 主星芒（清新绿渐变）
    if _star(u, v, 0.455, 0.535, 0.30, 0.72) <= 1.0:
        t2 = _clamp01(u * 0.45 + v * 0.55)
        col = _mix((64, 206, 140), (26, 150, 92), t2)
        return (*col, 1.0)
    # 右上小星芒（墨黑，点一下提神）
    if _star(u, v, 0.755, 0.245, 0.115, 0.72) <= 1.0:
        return (22, 24, 27, 1.0)
    return (*bg, 1.0)


def render(size: int) -> bytes:
    """返回 RGBA 字节。"""
    ss = 3 if size <= 64 else 2
    w = size * ss
    buf = bytearray(size * size * 4)
    inv = 1.0 / (w - 1)
    acc = [[0.0, 0.0, 0.0, 0.0] for _ in range(size * size)]
    for y in range(w):
        v = y * inv
        row = (y // ss) * size
        for x in range(w):
            u = x * inv
            r, g, b, a = sample(u, v)
            idx = row + (x // ss)
            cell = acc[idx]
            cell[0] += r * a
            cell[1] += g * a
            cell[2] += b * a
            cell[3] += a
    n = ss * ss
    for i, (r, g, b, a) in enumerate(acc):
        if a <= 0.0:
            continue
        buf[i * 4 + 0] = min(255, int(round(r / a)))
        buf[i * 4 + 1] = min(255, int(round(g / a)))
        buf[i * 4 + 2] = min(255, int(round(b / a)))
        buf[i * 4 + 3] = min(255, int(round(a / n * 255)))
    return bytes(buf)


def png_encode(size: int, rgba: bytes) -> bytes:
    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    raw = bytearray()
    stride = size * 4
    for y in range(size):
        raw.append(0)  # filter type 0
        raw += rgba[y * stride:(y + 1) * stride]
    ihdr = struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", ihdr)
        + chunk(b"IDAT", zlib.compress(bytes(raw), 9))
        + chunk(b"IEND", b"")
    )


def build_ico(path: str) -> None:
    sizes = [16, 32, 48, 64, 128, 256]
    frames = []
    for s in sizes:
        frames.append((s, png_encode(s, render(s))))
    header = struct.pack("<HHH", 0, 1, len(frames))
    offset = 6 + 16 * len(frames)
    entries = bytearray()
    blob = bytearray()
    for s, data in frames:
        w = 0 if s >= 256 else s
        entries += struct.pack("<BBBBHHII", w, w, 0, 0, 1, 32, len(data), offset)
        blob += data
        offset += len(data)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as fh:
        fh.write(header + entries + blob)
    print("written", path, os.path.getsize(path), "bytes")


if __name__ == "__main__":
    build_ico(OUT)
    # 同时导出一张 PNG 给安装程序界面用
    with open(OUT_PNG, "wb") as fh:
        fh.write(png_encode(128, render(128)))
    print("written", OUT_PNG, os.path.getsize(OUT_PNG), "bytes")
