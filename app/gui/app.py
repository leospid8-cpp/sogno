"""Start the desktop program."""

from __future__ import annotations

import sys
from pathlib import Path


def self_check() -> int:
    """`Spark2Code.exe --verifica`: run the whole pipeline with fixed answers (no Groq)
    in a temporary folder and write a report next to it. Useful to check an
    installation without a key."""
    import tempfile
    import traceback

    report = Path(tempfile.gettempdir()) / "spark2code-verifica.txt"
    lines: list[str] = []
    try:
        from app.config import AppConfig
        from app.gui.settings import load_api_key
        from app.runner import run_steps
        from app.state import create_initial_state
        from app.tools.python_env import python_version

        root = Path(tempfile.mkdtemp(prefix="spark2code-verifica-"))
        config = AppConfig(project_root=Path(__file__).resolve().parent.parent.parent, workspace_root=root, use_mock_llm=True)
        lines.append(f"python: {config.python_cmd} {python_version(config.python_cmd)}")
        lines.append(f"chiave salvata: {'si' if load_api_key() else 'no'}")
        for idea in ("Un programma da riga di comando che saluta", "Un piccolo gioco con Pygame"):
            steps = []
            final: dict = {}
            for name, state in run_steps(config, create_initial_state(idea, config)):
                steps.append(name)
                final = state
            status = final.get("final_output", {}).get("status")
            lines.append(f"{idea}: {status} ({' > '.join(steps)})")
            if status != "completed":
                lines.append(f"  revisione: {final.get('review_report')}")
        ok = all(": completed" in line for line in lines[2:] if not line.startswith("  "))
        lines.append("ESITO: OK" if ok else "ESITO: PROBLEMI")
    except Exception:
        lines.append(traceback.format_exc())
        lines.append("ESITO: ERRORE")
        ok = False
    report.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return 0 if ok else 1


def main() -> int:
    if "--verifica" in sys.argv:
        return self_check()

    from PySide6.QtCore import QTimer
    from PySide6.QtGui import QIcon
    from PySide6.QtWidgets import QApplication

    from app.gui.main_window import MainWindow
    from app.gui.theme import apply_theme

    qt_app = QApplication(sys.argv)
    qt_app.setApplicationName("Spark2Code")
    icon = Path(__file__).resolve().parent / "assets" / "spark2code.ico"
    if icon.is_file():
        qt_app.setWindowIcon(QIcon(str(icon)))
    apply_theme(qt_app)
    window = MainWindow()
    window.showMaximized()
    QTimer.singleShot(250, window.maybe_show_guide)
    # A project folder given on the command line is opened right away.
    folders = [Path(arg) for arg in sys.argv[1:] if not arg.startswith("-") and Path(arg).is_dir()]
    if folders:
        QTimer.singleShot(400, lambda: window._open_project(folders[0]))
    return qt_app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
