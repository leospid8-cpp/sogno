"""Spec agent."""

from __future__ import annotations

import re
from typing import Any

from app.llm import GroqClient
from app.state import WorkflowState
from app.tools.prompt_loader import render_prompt


def _slugify(value: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9]+", "_", value.strip().lower()).strip("_")
    return cleaned or "project"


def _normalize_text_list(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    items: list[str] = []
    for item in value:
        text = str(item).strip()
        if text:
            items.append(text)
    return items


SUPPORTED_FRAMEWORKS = ("none", "tkinter", "pygame")

GUI_HINTS = {
    "pygame": ["pygame", "gioco", "game", "videogioco", "arcade", "platform", "snake", "serpente", "pong", "tetris", "breakout", "asteroid", "flappy", "labirinto", "maze"],
    "tkinter": ["tkinter", "gui", "interfaccia grafica", "finestra", "window", "desktop app", "app desktop"],
}


def _infer_framework(idea: str) -> str:
    """Best-effort framework inference from the idea text."""
    lower = idea.lower()
    for fw, markers in GUI_HINTS.items():
        if any(m in lower for m in markers):
            return fw
    return "none"


def _supported_framework(value: str, idea: str) -> tuple[str, str]:
    """Map any framework to one Spark2Code can verify. Returns (framework, dropped)."""
    framework = value.strip().lower() or "none"
    if framework in SUPPORTED_FRAMEWORKS:
        return framework, ""
    if framework in {"qt", "pyqt", "pyqt5", "pyqt6", "pyside", "pyside6", "wx", "kivy"}:
        return "tkinter", framework
    if framework in {"pyglet", "arcade"}:
        return "pygame", framework
    inferred = _infer_framework(idea)
    return inferred, framework


def normalize_spec(spec: dict[str, Any], idea: str) -> dict[str, Any]:
    """Normalize and enrich the spec with inferred fields."""

    goal = str(spec.get("goal") or idea).strip()
    project_name = _slugify(str(spec.get("project_name") or idea))
    target_user = str(spec.get("target_user") or "A developer or end user.").strip()

    core_features = _normalize_text_list(spec.get("core_features"))
    if not core_features:
        core_features = [
            "Accept user input",
            "Run the main flow tied to the idea",
            "Print clear output and handle basic errors",
        ]

    constraints = _normalize_text_list(spec.get("constraints"))
    if not constraints:
        constraints = ["Keep the project well-scoped and functional"]

    out_of_scope = _normalize_text_list(spec.get("out_of_scope"))
    acceptance_summary = _normalize_text_list(spec.get("acceptance_summary"))
    if not acceptance_summary:
        acceptance_summary = [
            "Project is executable",
            "Core use case is represented in code",
        ]

    # The beta builds and verifies only Python projects: a command line tool,
    # a Tkinter window or a Pygame game. Everything else is out of scope.
    language = "python"
    requested_language = str(spec.get("language") or "python").strip().lower()
    framework, dropped = _supported_framework(str(spec.get("framework") or _infer_framework(idea)), idea)
    if requested_language not in {"python", ""}:
        out_of_scope.append(f"{requested_language} (Spark2Code builds Python projects only)")
    if dropped:
        out_of_scope.append(f"{dropped} (replaced with {framework})")

    file_structure = [
        path.replace("\\", "/")
        for path in _normalize_text_list(spec.get("file_structure"))
        if path.replace("\\", "/").endswith((".py", ".md", ".txt", ".json"))
    ]
    for required in ("main.py", "README.md"):
        if required not in file_structure:
            file_structure.append(required)
    # Every project gets tests. Games keep their rules in logic.py, so the
    # tests can check them without opening a window.
    if "tests/test_main.py" not in file_structure:
        file_structure.append("tests/test_main.py")
    if framework == "pygame" and not any(p not in ("main.py",) and p.endswith(".py") and "test" not in p for p in file_structure):
        file_structure.insert(1, "logic.py")
    if framework != "none" and "requirements.txt" not in file_structure:
        file_structure.append("requirements.txt")

    return {
        "project_name": project_name,
        "goal": goal,
        "target_user": target_user,
        "language": language,
        "framework": framework,
        "file_structure": file_structure,
        "core_features": core_features,
        "constraints": constraints,
        "out_of_scope": out_of_scope,
        "acceptance_summary": acceptance_summary,
    }


class SpecAgent:
    """Creates a structured implementation spec from the user idea."""

    def __init__(self, llm: GroqClient) -> None:
        self.llm = llm

    def run(self, state: WorkflowState) -> dict[str, Any]:
        idea = state["idea"]
        fallback = {
            "project_name": _slugify(idea),
            "goal": idea.strip(),
            "target_user": "A developer or end user.",
            "language": "python",
            "framework": _infer_framework(idea),
            "file_structure": ["main.py", "README.md", "tests/test_main.py"],
            "core_features": [
                "Accept user input",
                "Run the main flow tied to the idea",
                "Print clear output and handle basic errors",
            ],
            "constraints": [
                "Keep the project well-scoped and functional",
            ],
            "out_of_scope": [],
            "acceptance_summary": [
                "Project is executable",
                "Core use case is represented in code",
            ],
        }
        prompt = render_prompt("spec.txt", idea=idea)
        raw_spec = self.llm.generate_json(prompt, fallback)
        spec = normalize_spec(raw_spec, idea)
        return {
            "spec": spec,
            "logs": [*state.get("logs", []), "Spec generated."],
        }
