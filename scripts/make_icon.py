"""Draw the program icon (a spark) as app/gui/assets/spark2code.ico and .png."""

from __future__ import annotations

import math
import sys
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QGuiApplication, QImage, QPainter, QPolygonF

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

    def spark(cx: float, cy: float, r: float, color: str) -> None:
        star = QPolygonF()
        for i in range(8):
            radius = r if i % 2 == 0 else r * 0.28
            angle = i * math.pi / 4
            star.append(QPointF(cx + radius * math.sin(angle), cy - radius * math.cos(angle)))
        p.setBrush(QColor(color))
        p.drawPolygon(star)

    # The spark of the idea, plus two smaller ones.
    spark(118 * s, 120 * s, 82 * s, "#5eead4")
    spark(192 * s, 70 * s, 26 * s, "#e6e9ee")
    spark(186 * s, 186 * s, 16 * s, "#99f6e4")
    p.end()
    return image


def main() -> int:
    QGuiApplication(sys.argv)
    ASSETS.mkdir(parents=True, exist_ok=True)
    draw(256).save(str(ASSETS / "spark2code.png"))
    ok = draw(256).save(str(ASSETS / "spark2code.ico"))
    print("ico salvata" if ok else "ico non salvata")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
