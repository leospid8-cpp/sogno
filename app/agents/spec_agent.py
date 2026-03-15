"""Spec agent."""

from __future__ import annotations

import re
from typing import Any

from app.llm import OllamaClient
from app.state import WorkflowState
from app.tools.prompt_loader import render_prompt


def _slugify(value: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9]+", "_", value.strip().lower()).strip("_")
    return cleaned or "python_cli_beta"


def _normalize_text_list(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    items: list[str] = []
    for item in value:
        text = str(item).strip()
        if text:
            items.append(text)
    return items


def normalize_spec(spec: dict[str, Any], idea: str) -> dict[str, Any]:
    """Restrict the spec to the real supported scope of the project."""

    goal = str(spec.get("goal") or idea).strip()
    project_name = _slugify(str(spec.get("project_name") or idea))
    target_user = str(spec.get("target_user") or "A developer evaluating a local CLI beta.").strip()

    requested_features = _normalize_text_list(spec.get("core_features"))
    requested_constraints = _normalize_text_list(spec.get("constraints"))
    requested_out_of_scope = _normalize_text_list(spec.get("out_of_scope"))
    requested_acceptance = _normalize_text_list(spec.get("acceptance_summary"))

    filtered_features = [
        feature for feature in requested_features
        if not any(
            marker in feature.lower()
            for marker in (
                "database",
                "web",
                "api",
                "external",
                "integration",
                "package",
                "pip",
                "deploy",
                "docker",
                "frontend",
                "persist",
                "storage",
            )
        )
    ]
    if not filtered_features:
        filtered_features = [
            "Accept input from the command line",
            "Run a simple user-facing CLI flow tied to the idea",
            "Print clear output and basic errors",
        ]

    base_constraints = [
        "Project type must remain a small Python CLI",
        "Use Python standard library only when possible",
        "Keep the generated project local and small",
        "No web app, database, or arbitrary multi-file architecture",
        "No packaging or install workflow is required",
        "Persistence is out of scope unless it fits the current single-file CLI contract",
    ]
    filtered_constraints = [
        constraint for constraint in requested_constraints
        if not any(
            marker in constraint.lower()
            for marker in (
                "database",
                "web",
                "api",
                "external",
                "integration",
                "package",
                "pip",
                "deploy",
                "docker",
                "frontend",
                "microservice",
            )
        )
    ]

    base_out_of_scope = [
        "Web frontend or web app",
        "Cloud deployment",
        "External databases",
        "Package structure or arbitrary multi-file architectures",
        "External integrations or third-party services",
        "Install via pip or packaging workflow",
        "Complex persistence beyond the current simple CLI contract",
    ]
    filtered_out_of_scope = [
        item for item in requested_out_of_scope
        if not any(marker in item.lower() for marker in ("small python cli", "command line"))
    ]

    acceptance_summary = [
        item for item in requested_acceptance
        if not any(
            marker in item.lower()
            for marker in ("database", "web", "package", "pip", "integration", "external")
        )
    ]
    if not acceptance_summary:
        acceptance_summary = [
            "Project is executable from the command line",
            "Core use case is represented in code",
            "Files remain understandable and within the supported small CLI structure",
        ]

    return {
        "project_name": project_name,
        "goal": goal,
        "target_user": target_user,
        "project_type": "python_cli",
        "core_features": filtered_features[:3],
        "constraints": [*base_constraints, *filtered_constraints][:6],
        "out_of_scope": [*base_out_of_scope, *filtered_out_of_scope][:7],
        "acceptance_summary": acceptance_summary[:3],
    }


class SpecAgent:
    """Creates a compact implementation spec from the user idea."""

    def __init__(self, llm: OllamaClient) -> None:
        self.llm = llm

    def run(self, state: WorkflowState) -> dict[str, Any]:
        idea = state["idea"]
        fallback = {
            "project_name": _slugify(idea),
            "goal": idea.strip(),
            "target_user": "A developer evaluating a local CLI beta.",
            "project_type": "python_cli",
            "core_features": [
                "Accept input from the command line",
                "Run a simple user-facing flow tied to the idea",
                "Print clear output and basic errors",
            ],
            "constraints": [
                "Project type must remain a small Python CLI",
                "Use Python standard library only when possible",
                "Keep the generated project small and local",
                "No web app, database, or arbitrary multi-file architecture",
                "No packaging or install workflow is required",
                "Persistence is out of scope unless it fits the current single-file CLI contract",
            ],
            "out_of_scope": [
                "Web frontend",
                "Cloud deployment",
                "External databases",
                "Package structure or arbitrary multi-file architectures",
                "External integrations or third-party services",
                "Install via pip or packaging workflow",
                "Complex persistence beyond the current simple CLI contract",
            ],
            "acceptance_summary": [
                "Project is executable from the command line",
                "Core use case is represented in code",
                "Files remain understandable and within the supported small CLI structure",
            ],
        }
        prompt = render_prompt("spec.txt", idea=idea)
        raw_spec = self.llm.generate_json(prompt, fallback)
        spec = normalize_spec(raw_spec, idea)
        return {
            "spec": spec,
            "logs": [*state.get("logs", []), "Spec generated."],
        }
