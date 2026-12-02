"""Save, reopen and export generated projects."""

from __future__ import annotations

import json
import re
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Any

from app.tools.filesystem import project_files

STATE_DIR = ".spark2code"
STATE_FILE = "stato.json"


def new_project_dir(projects_root: Path, idea: str) -> Path:
    """A fresh, unique folder name built from the first words of the idea."""
    words = re.sub(r"[^a-zA-Z0-9àèéìòù]+", " ", idea.lower()).split()
    stopwords = {"crea", "un", "una", "uno", "il", "lo", "la", "per", "che", "di", "a", "create", "make", "the", "for", "to"}
    meaningful = [w for w in words if w not in stopwords][:4] or ["progetto"]
    slug = "-".join(meaningful)
    slug = re.sub(r"[^a-z0-9-]", "", slug.encode("ascii", "ignore").decode()) or "progetto"
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    return projects_root / f"{slug[:40]}-{stamp}"


def save_state(project_dir: Path, state: dict[str, Any]) -> None:
    folder = project_dir / STATE_DIR
    folder.mkdir(parents=True, exist_ok=True)
    data = {key: value for key, value in state.items() if key != "logs"}
    data["saved_at"] = datetime.now().isoformat(timespec="seconds")
    (folder / STATE_FILE).write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


def load_state(project_dir: Path) -> dict[str, Any] | None:
    try:
        return json.loads((project_dir / STATE_DIR / STATE_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def is_project(project_dir: Path) -> bool:
    return (project_dir / STATE_DIR / STATE_FILE).is_file()


def recent_projects(projects_root: Path, limit: int = 10) -> list[Path]:
    if not projects_root.is_dir():
        return []
    found = [p for p in projects_root.iterdir() if p.is_dir() and is_project(p)]
    found.sort(key=lambda p: (p / STATE_DIR / STATE_FILE).stat().st_mtime, reverse=True)
    return found[:limit]


def export_zip(project_dir: Path, destination: Path) -> Path:
    """Zip the project files (without .venv, caches and Spark2Code's own state)."""
    with zipfile.ZipFile(destination, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for path in project_files(project_dir):
            archive.write(path, Path(project_dir.name) / path.relative_to(project_dir))
    return destination
