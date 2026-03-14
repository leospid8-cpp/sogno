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
                "Use Python standard library only when possible",
                "Keep the generated project small and local",
            ],
            "out_of_scope": [
                "Web frontend",
                "Cloud deployment",
                "External databases",
            ],
            "acceptance_summary": [
                "Project is executable from the command line",
                "Core use case is represented in code",
                "Files are understandable and minimal",
            ],
        }
        prompt = render_prompt("spec.txt", idea=idea)
        spec = self.llm.generate_json(prompt, fallback)
        return {
            "spec": spec,
            "logs": [*state.get("logs", []), "Spec generated."],
        }
