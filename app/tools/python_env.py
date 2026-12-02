"""Locate a real Python interpreter and prepare isolated environments.

When Spark2Code runs from source, the current interpreter is used. When it runs as
a compiled Windows program, ``sys.executable`` is the program itself, so the
generated projects need the Python installed on the computer.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False)) or "__compiled__" in globals()


def _works(cmd: list[str]) -> str:
    """Return the version string if ``cmd`` is a working Python 3.10+."""
    try:
        completed = subprocess.run(
            [*cmd, "-c", "import sys; print('%d.%d.%d' % sys.version_info[:3]); raise SystemExit(sys.version_info < (3, 10))"],
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
            creationflags=NO_WINDOW,
        )
    except (OSError, subprocess.TimeoutExpired):
        return ""
    if completed.returncode != 0:
        return ""
    return completed.stdout.strip()


def find_python() -> list[str]:
    """Return the command that starts a usable Python, or an empty list."""
    if not is_frozen():
        return [sys.executable]

    candidates: list[list[str]] = []
    if shutil.which("py"):
        candidates.append(["py", "-3"])
    python = shutil.which("python")
    # The "python" alias in WindowsApps only opens the Microsoft Store.
    if python and "windowsapps" not in python.lower():
        candidates.append([python])

    for cmd in candidates:
        if _works(cmd):
            return cmd
    return []


def python_version(cmd: list[str]) -> str:
    return _works(cmd) if cmd else ""


def venv_python(venv_dir: Path) -> Path:
    if os.name == "nt":
        return venv_dir / "Scripts" / "python.exe"
    return venv_dir / "bin" / "python"


def requirements_packages(project_root: Path) -> list[str]:
    """Return the real package lines of requirements.txt (no comments)."""
    req = project_root / "requirements.txt"
    if not req.is_file():
        return []
    packages = []
    for line in req.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.split("#", 1)[0].strip()
        if line:
            packages.append(line)
    return packages


def project_python(project_root: Path, base_cmd: list[str]) -> list[str]:
    """Python command for a generated project: its own venv if it has one."""
    candidate = venv_python(project_root / ".venv")
    if candidate.is_file():
        return [str(candidate)]
    return list(base_cmd)
