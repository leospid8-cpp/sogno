"""Draw the program icon (a crescent moon with a star) as app/gui/assets/sogno.ico and .png."""

from __future__ import annotations

import sys
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QGuiApplication, QImage, QPainter, QPainterPath, QPolygonF

ASSETS = Path(__file__).resolve().parent.parent / "app" / "gui" / "assets"


def draw(size: int) -> QImage:
    image = QImage(size, size, QImage.Format.Format_ARGB32)
    image.fill(Qt.GlobalColor.transparent)
    p = QPainter(image)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    s = size / 256

    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor("#171b21"))
    p.drawRoundedRect(QRectF(8 * s, 8 * s, 240 * s, 240 * s), 56 * s, 56 * s)

    moon = QPainterPath()
    moon.addEllipse(QRectF(52 * s, 48 * s, 156 * s, 156 * s))
    bite = QPainterPath()
    bite.addEllipse(QRectF(100 * s, 30 * s, 140 * s, 140 * s))
    p.setBrush(QColor("#5eead4"))
    p.drawPath(moon.subtracted(bite))

    cx, cy, r = 178 * s, 170 * s, 26 * s
    star = QPolygonF()
    for i in range(8):
        radius = r if i % 2 == 0 else r * 0.32
        angle = i * 3.14159265 / 4
        from math import cos, sin

        star.append(QPointF(cx + radius * sin(angle), cy - radius * cos(angle)))
    p.setBrush(QColor("#e6e9ee"))
    p.drawPolygon(star)
    p.end()
    return image


def main() -> int:
    QGuiApplication(sys.argv)
    ASSETS.mkdir(parents=True, exist_ok=True)
    draw(256).save(str(ASSETS / "sogno.png"))
    ok = draw(256).save(str(ASSETS / "sogno.ico"))
    print("ico salvata" if ok else "ico non salvata")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
