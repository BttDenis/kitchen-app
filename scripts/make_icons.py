"""Генерирует PNG-иконки приложения без сторонних библиотек: тарелка на терракотовом фоне.

python scripts/make_icons.py  → app/static/icons/icon-192.png, icon-512.png, apple-touch-icon.png
"""
import math
import struct
import zlib
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "app" / "static" / "icons"
BG = (194, 100, 58)        # --accent
PLATE = (247, 244, 239)    # --bg
RIM = (232, 225, 216)      # --line
FOOD = (79, 138, 91)       # --ok
YOLK = (226, 178, 87)      # --warn (dark)


def png(path: Path, w: int, h: int, pixels: list[bytes]) -> None:
    raw = b"".join(b"\x00" + row for row in pixels)

    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    path.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
                     + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))


def color_at(x: float, y: float) -> tuple:
    """x, y в [0,1]. Полный фон (подходит для maskable): тарелка, листья, яйцо."""
    cx, cy = x - 0.5, y - 0.5
    r = math.hypot(cx, cy)
    if r > 0.36:
        return BG
    if r > 0.30:
        return PLATE if r < 0.355 else RIM
    if r > 0.285:
        return RIM
    # «еда»: желток и два листика
    if math.hypot(cx - 0.06, cy + 0.03) < 0.09:
        return YOLK
    for lx, ly, ang in ((-0.11, 0.08, 0.6), (-0.02, 0.15, -0.3)):
        dx, dy = cx - lx, cy - ly
        u = dx * math.cos(ang) + dy * math.sin(ang)
        v = -dx * math.sin(ang) + dy * math.cos(ang)
        if (u / 0.09) ** 2 + (v / 0.04) ** 2 < 1:
            return FOOD
    return PLATE


def render(size: int, ss: int = 3) -> list[bytes]:
    rows = []
    for j in range(size):
        row = bytearray()
        for i in range(size):
            acc = [0, 0, 0]
            for a in range(ss):
                for b in range(ss):
                    c = color_at((i + (a + 0.5) / ss) / size, (j + (b + 0.5) / ss) / size)
                    acc[0] += c[0]; acc[1] += c[1]; acc[2] += c[2]
            n = ss * ss
            row += bytes((acc[0] // n, acc[1] // n, acc[2] // n))
        rows.append(bytes(row))
    return rows


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    for name, size in (("icon-192.png", 192), ("icon-512.png", 512), ("apple-touch-icon.png", 180)):
        png(OUT / name, size, size, render(size))
        print(OUT / name)


if __name__ == "__main__":
    main()
