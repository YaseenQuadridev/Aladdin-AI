"""Cuts the owner's picture out along its golden frame and writes the pictures of the app.

    python packaging/make_logo.py "Aladdin_LOGO.jpg"    (with the Python that has PySide6)

Writes mascot.png and icon.ico into src/aladdin/desktop/images.
"""

from __future__ import annotations

import struct
import sys
from pathlib import Path

from PySide6.QtCore import QBuffer, QRect, QSize, Qt
from PySide6.QtGui import QImage, QImageReader, QPainter

IMAGES = Path(__file__).parents[1] / "src" / "aladdin" / "desktop" / "images"
WORK = 1600  # pixels; enough for every size below
SMALL = 32  # at this size and below, the icon shows the face only
SIZES = (16, 20, 24, 32, 40, 48, 64, 128, 256)


def cut_out(path: str) -> QImage:
    """Everything outside the golden frame becomes transparent."""
    QImageReader.setAllocationLimit(1200)
    reader = QImageReader(path)
    reader.setScaledSize(QSize(WORK, WORK))
    picture = reader.read().convertToFormat(QImage.Format.Format_RGBA8888)
    if picture.isNull():
        raise SystemExit(reader.errorString())
    data = bytearray(picture.constBits())
    # Blue is high in white and in the shine around the frame, and low in gold.
    waiting = [0, WORK - 1, WORK * (WORK - 1), WORK * WORK - 1]
    seen = bytearray(WORK * WORK)
    while waiting:
        place = waiting.pop()
        if seen[place] or data[place * 4 + 2] < 170:
            continue
        seen[place] = 1
        data[place * 4 : place * 4 + 4] = b"\0\0\0\0"
        column = place % WORK
        if column:
            waiting.append(place - 1)
        if column < WORK - 1:
            waiting.append(place + 1)
        if place >= WORK:
            waiting.append(place - WORK)
        if place < WORK * (WORK - 1):
            waiting.append(place + WORK)
    picture = QImage(bytes(data), WORK, WORK, QImage.Format.Format_RGBA8888).copy()
    rows = [y for y in range(WORK) if 0 in seen[y * WORK : (y + 1) * WORK]]
    columns = [x for x in range(WORK) if 0 in seen[x::WORK]]
    return picture.copy(QRect(columns[0], rows[0], columns[-1] - columns[0] + 1,
                              rows[-1] - rows[0] + 1))


def shrink(picture: QImage, width: int, height: int) -> QImage:
    picture = picture.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
    while picture.height() > 2 * height:  # halving keeps thin lines
        picture = picture.scaled(picture.width() // 2, picture.height() // 2,
                                 Qt.AspectRatioMode.IgnoreAspectRatio,
                                 Qt.TransformationMode.SmoothTransformation)
    return picture.scaled(width, height, Qt.AspectRatioMode.KeepAspectRatio,
                          Qt.TransformationMode.SmoothTransformation)


def square(badge: QImage, size: int) -> QImage:
    if size <= SMALL:
        # The whole frame is unreadable here: hat, face and collar.
        side = round(badge.width() * 0.75)
        badge = badge.copy(QRect(round(badge.width() * 0.12), round(badge.height() * 0.155), side, side))
    small = shrink(badge, size, size)
    picture = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
    picture.fill(Qt.GlobalColor.transparent)
    painter = QPainter(picture)
    painter.drawImage((size - small.width()) // 2, (size - small.height()) // 2, small)
    painter.end()
    return picture


def as_icon(pictures: list[QImage]) -> bytes:
    """Windows reads small sizes best as plain pixels, and 256 as PNG."""
    bodies = []
    for picture in pictures:
        size = picture.width()
        if size == 256:
            buffer = QBuffer()
            buffer.open(QBuffer.OpenModeFlag.WriteOnly)
            picture.save(buffer, "PNG")
            bodies.append(bytes(buffer.data()))
            continue
        plain = picture.convertToFormat(QImage.Format.Format_ARGB32)  # kept while it is read
        pixels = bytes(plain.constBits())
        rows = [pixels[y * size * 4 : (y + 1) * size * 4] for y in reversed(range(size))]
        mask = bytes(((size + 31) // 32) * 4 * size)
        bodies.append(struct.pack("<IiiHHIIiiII", 40, size, size * 2, 1, 32, 0, 0, 0, 0, 0, 0)
                      + b"".join(rows) + mask)
    head, place = struct.pack("<HHH", 0, 1, len(bodies)), 6 + 16 * len(bodies)
    for picture, body in zip(pictures, bodies, strict=True):
        side = picture.width() % 256
        head += struct.pack("<BBBBHHII", side, side, 0, 0, 1, 32, len(body), place)
        place += len(body)
    return head + b"".join(bodies)


def main() -> None:
    badge = cut_out(sys.argv[1])
    shrink(badge, 400, 400).save(str(IMAGES / "mascot.png"))
    (IMAGES / "icon.ico").write_bytes(as_icon([square(badge, size) for size in SIZES]))


if __name__ == "__main__":
    main()
