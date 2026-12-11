"""The HCWMA icon as a Windows .ico, drawn in code (the repository keeps no image files).

Same blue circle with a white "H" as the tray icon (`app/desktop/shell.py: make_icon`). The
.ico is written to the data folder (`%LOCALAPPDATA%\\HCWMA\\hcwma.ico`) by the installer and used
by the desktop and Start-menu shortcuts. `png_to_ico` is plain Python; only `render_png` needs Qt.
"""

from __future__ import annotations

import struct
from pathlib import Path

ICON_NAME = "hcwma.ico"
SIZES = (256, 48, 32, 16)


def png_to_ico(images: dict[int, bytes]) -> bytes:
    """An .ico container holding one PNG per size (PNG inside .ico: Windows Vista and later)."""
    if not images:
        raise ValueError("an icon needs at least one image")
    count = len(images)
    header = struct.pack("<HHH", 0, 1, count)
    offset = 6 + 16 * count
    entries, blobs = b"", b""
    for size, png in sorted(images.items(), reverse=True):
        if not png.startswith(b"\x89PNG\r\n\x1a\n"):
            raise ValueError("not a PNG image")
        dim = 0 if size >= 256 else size  # 0 means 256 in an .ico directory entry
        entries += struct.pack("<BBBBHHII", dim, dim, 0, 0, 1, 32, len(png), offset + len(blobs))
        blobs += png
    return header + entries + blobs


def render_png(size: int) -> bytes:  # pragma: no cover - needs Qt and a display-less QImage
    from PySide6.QtCore import QBuffer, QByteArray, QIODevice, Qt
    from PySide6.QtGui import QColor, QFont, QImage, QPainter

    image = QImage(size, size, QImage.Format.Format_ARGB32)
    image.fill(QColor(0, 0, 0, 0))
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setBrush(QColor("#2563eb"))
    painter.setPen(QColor("#2563eb"))
    margin = max(1, round(size * 2 / 64))
    painter.drawEllipse(margin, margin, size - 2 * margin, size - 2 * margin)
    painter.setPen(QColor("#ffffff"))
    font = QFont()
    font.setPixelSize(round(size * 40 / 64))
    font.setBold(True)
    painter.setFont(font)
    painter.drawText(image.rect(), Qt.AlignmentFlag.AlignCenter, "H")
    painter.end()
    data = QByteArray()
    buffer = QBuffer(data)
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(buffer, "PNG")
    return bytes(data.data())


def write_icon(path: Path) -> Path:  # pragma: no cover - needs Qt
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(png_to_ico({size: render_png(size) for size in SIZES}))
    return path
