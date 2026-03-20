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


def _infer_language(idea: str) -> str:
    """Best-effort language inference from the idea text."""
    lower = idea.lower()
    hints = {
        "javascript": ["javascript", "node", "express", "react", "vue", "angular", "npm", "typescript", "ts "],
        "cpp": ["c++", "cpp", "opengl", "sdl", "unreal"],
        "rust": ["rust", "cargo"],
        "go": ["golang", " go "],
        "java": ["java ", "spring", "maven", "gradle"],
        "csharp": ["c#", "csharp", ".net", "unity"],
    }
    for lang, markers in hints.items():
        if any(m in lower for m in markers):
            return lang
    return "python"


def _infer_framework(idea: str) -> str:
    """Best-effort framework inference from the idea text."""
    lower = idea.lower()
    hints = {
        "flask": ["flask", "web app python", "api rest python"],
        "django": ["django"],
        "fastapi": ["fastapi"],
        "react": ["react"],
        "vue": ["vue"],
        "express": ["express"],
        "pygame": ["pygame", "gioco python", "game python", "python game"],
        "tkinter": ["tkinter", "gui python", "interfaccia grafica"],
        "qt": ["pyqt", "qt"],
    }
    for fw, markers in hints.items():
        if any(m in lower for m in markers):
            return fw
    return "none"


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

    language = str(spec.get("language") or _infer_language(idea)).strip().lower()
    framework = str(spec.get("framework") or _infer_framework(idea)).strip().lower()

    file_structure = _normalize_text_list(spec.get("file_structure"))
    if not file_structure:
        file_structure = ["main.py"] if language == "python" else [f"main.{language}"]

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
            "language": _infer_language(idea),
            "framework": _infer_framework(idea),
            "file_structure": ["main.py"],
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
