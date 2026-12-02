"""Start the desktop program."""

from __future__ import annotations

import sys
from pathlib import Path


def main() -> int:
    from PySide6.QtCore import QTimer
    from PySide6.QtGui import QIcon
    from PySide6.QtWidgets import QApplication

    from app.gui.main_window import MainWindow
    from app.gui.theme import apply_theme

    qt_app = QApplication(sys.argv)
    qt_app.setApplicationName("Sogno")
    icon = Path(__file__).resolve().parent / "assets" / "sogno.ico"
    if icon.is_file():
        qt_app.setWindowIcon(QIcon(str(icon)))
    apply_theme(qt_app)
    window = MainWindow()
    window.show()
    QTimer.singleShot(250, window.maybe_show_guide)
    return qt_app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
