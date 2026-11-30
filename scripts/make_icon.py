"""Draw the app icon (PNG sizes plus a Windows .ico) into packaging/build with Qt. No extra tools needed."""

from __future__ import annotations

import os
import struct
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QPointF, QRectF, Qt  # noqa: E402
from PySide6.QtGui import QColor, QGuiApplication, QImage, QPainter, QPainterPath, QPen  # noqa: E402

ACCENT = QColor("#7c5cff")
BG = QColor("#16181d")


def draw(size: int) -> QImage:
    img = QImage(size, size, QImage.Format.Format_ARGB32)
    img.fill(Qt.GlobalColor.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    s = size / 256
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(BG)
    p.drawRoundedRect(QRectF(8 * s, 8 * s, 240 * s, 240 * s), 52 * s, 52 * s)
    # A waveform made of rounded bars.
    heights = [40, 90, 150, 110, 180, 120, 70, 130, 60]
    w = 16 * s
    gap = (240 - 9 * 16) / 10 * s
    for i, h in enumerate(heights):
        x = 8 * s + gap + i * (w + gap)
        hh = h * s * 0.9
        path = QPainterPath()
        path.addRoundedRect(QRectF(x, 128 * s - hh / 2, w, hh), w / 2, w / 2)
        p.fillPath(path, ACCENT if i % 2 == 0 else QColor("#e6e8ec"))
    p.setPen(QPen(ACCENT, 6 * s))
    p.drawPoint(QPointF(128 * s, 128 * s))
    p.end()
    return img


def png_bytes(img: QImage) -> bytes:
    data = QByteArray()
    buf = QBuffer(data)
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    img.save(buf, "PNG")
    return bytes(data.data())


def write_ico(path: Path, sizes: list[int]) -> None:
    """An .ico file holding PNG images (supported since Windows Vista)."""
    images = [png_bytes(draw(n)) for n in sizes]
    header = struct.pack("<HHH", 0, 1, len(images))
    offset = 6 + 16 * len(images)
    entries = b""
    for n, data in zip(sizes, images, strict=True):
        entries += struct.pack("<BBBBHHII", n % 256, n % 256, 0, 0, 1, 32, len(data), offset)
        offset += len(data)
    path.write_bytes(header + entries + b"".join(images))


def main(out: Path) -> None:
    _app = QGuiApplication(sys.argv[:1])
    out.mkdir(parents=True, exist_ok=True)
    draw(256).save(str(out / "icon.png"))
    write_ico(out / "icon.ico", [16, 24, 32, 48, 64, 128, 256])
    print(f"Icons written to {out}")


if __name__ == "__main__":
    main(
        Path(sys.argv[1])
        if len(sys.argv) > 1
        else Path(__file__).resolve().parents[1] / "packaging" / "build"
    )
