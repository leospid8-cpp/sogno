"""Filesystem helpers."""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

from app.tools.text import read_text_file

# Folders and files that belong to the environment, not to the project.
SKIPPED_DIRS = {".venv", ".spark2code", "__pycache__", ".pytest_cache", ".git"}
SKIPPED_SUFFIXES = {".pyc", ".pyo"}


def project_files(project_root: Path) -> list[Path]:
    """Files that make up the generated project, sorted, without .venv and caches."""
    if not project_root.exists():
        return []
    result = []
    for path in sorted(project_root.rglob("*")):
        if not path.is_file():
            continue
        relative = path.relative_to(project_root)
        if any(part in SKIPPED_DIRS for part in relative.parts) or path.suffix in SKIPPED_SUFFIXES:
            continue
        result.append(path)
    return result


def _resolve_project_path(project_root: Path, relative_path: str) -> Path:
    normalized = Path(relative_path.replace("\\", "/"))
    if normalized.is_absolute() or ".." in normalized.parts:
        raise ValueError(f"Unsafe relative path: {relative_path}")
    return project_root / normalized


def write_project_files(project_root: Path, files: list[dict[str, Any]]) -> list[str]:
    """Write a list of relative-path files inside the generated project."""

    written: list[str] = []
    project_root.mkdir(parents=True, exist_ok=True)

    for file_item in files:
        relative_path = str(file_item["path"])
        content = str(file_item["content"])
        destination = _resolve_project_path(project_root, relative_path)
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(content, encoding="utf-8")
        written.append(relative_path.replace("\\", "/"))

    return written


def reset_project_directory(project_root: Path) -> None:
    """Remove a generated project directory and recreate it empty."""

    if project_root.exists():
        shutil.rmtree(project_root)
    project_root.mkdir(parents=True, exist_ok=True)


def read_project_snapshot(project_root: Path, limit_chars: int = 4000) -> list[dict[str, str]]:
    """Return a small snapshot of the current generated files."""

    snapshot: list[dict[str, str]] = []
    if not project_root.exists():
        return snapshot

    for path in sorted(project_root.rglob("*")):
        if not path.is_file():
            continue
        relative = path.relative_to(project_root)
        if any(part in SKIPPED_DIRS for part in relative.parts) or path.suffix in SKIPPED_SUFFIXES:
            continue
        relative_path = relative.as_posix()
        content = read_text_file(path)
        snapshot.append({"path": relative_path, "content": content[:limit_chars]})
    return snapshot


def outline(content: str, max_lines: int = 60) -> str:
    """The skeleton of a Python file: imports, constants, class and def lines."""
    keep = []
    for line in content.splitlines():
        stripped = line.strip()
        top_level_constant = line[:1].isupper() and "=" in line
        if stripped.startswith(("import ", "from ", "class ", "def ", "async def ", "@")) or top_level_constant:
            keep.append(line.rstrip())
    if len(keep) > max_lines:
        keep = keep[:max_lines] + ["# ..."]
    return "# outline only: bodies omitted\n" + "\n".join(keep) + "\n"


def project_context(project_root: Path, full_paths: list[str] | None = None, small_file_chars: int = 1500) -> list[dict[str, str]]:
    """Project files for a prompt, kept small to respect the model's token limits.

    Files in ``full_paths`` (and short files) are sent whole; the other Python
    files are sent as an outline, the other long files are cut.
    """
    wanted = set(full_paths or [])
    context = []
    for item in read_project_snapshot(project_root, limit_chars=200_000):
        path, content = item["path"], item["content"]
        if path in wanted or len(content) <= small_file_chars:
            context.append(item)
        elif path.endswith(".py"):
            context.append({"path": path, "content": outline(content)})
        else:
            context.append({"path": path, "content": content[:small_file_chars] + "\n[...]\n"})
    return context
