"""Refiner agent — interprets user feedback and produces targeted modification tasks."""

from __future__ import annotations

from typing import Any

from app.llm import GroqClient
from app.state import WorkflowState
from app.tools.filesystem import read_project_snapshot
from app.tools.prompt_loader import render_prompt


class RefinerAgent:
    """Analyzes user feedback and creates targeted tasks for the builder."""

    def __init__(self, llm: GroqClient) -> None:
        self.llm = llm

    def run(self, state: WorkflowState) -> dict[str, Any]:
        feedback = state.get("user_feedback", "")
        if not feedback:
            return {
                "logs": [*state.get("logs", []), "Refiner skipped: no user feedback."],
            }

        spec = state.get("spec", {})
        workspace_dir = state.get("workspace_dir", "")

        from pathlib import Path

        snapshot = read_project_snapshot(Path(workspace_dir)) if workspace_dir else []

        existing_files = [item["path"] for item in snapshot]
        fallback = {
            "summary": f"Apply user feedback: {feedback}",
            "files_to_modify": existing_files,
            "tasks": [
                {
                    "id": "refine-1",
                    "title": "Apply user feedback",
                    "description": feedback,
                    "files": existing_files,
                    "status": "pending",
                    "attempts": 0,
                }
            ],
        }

        prompt = render_prompt(
            "refiner.txt",
            language=spec.get("language", "python"),
            framework=spec.get("framework", "none"),
            user_feedback=feedback,
            spec_json=spec,
            snapshot_json=snapshot,
        )

        result = self.llm.generate_json(prompt, fallback)

        tasks = result.get("tasks", fallback["tasks"])
        if not isinstance(tasks, list) or not tasks:
            tasks = fallback["tasks"]

        normalized_tasks: list[dict[str, Any]] = []
        for index, task in enumerate(tasks, start=1):
            if not isinstance(task, dict):
                continue
            files = task.get("files", [])
            if not isinstance(files, list) or not files:
                continue
            normalized_tasks.append(
                {
                    "id": f"refine-{index}",
                    "title": str(task.get("title", f"Refine step {index}")),
                    "description": str(task.get("description", feedback)),
                    "acceptance_criteria": list(task.get("acceptance_criteria", ["User feedback addressed"])),
                    "files": [str(f).replace("\\", "/") for f in files],
                    "status": "pending",
                    "attempts": 0,
                }
            )

        if not normalized_tasks:
            normalized_tasks = fallback["tasks"]

        summary = str(result.get("summary", fallback["summary"]))

        return {
            "tasks": normalized_tasks,
            "current_task_index": 0,
            "attempt_count": 0,
            "review_report": {},
            "halt_reason": "",
            "final_output": {},
            "last_builder_output": {},
            "logs": [*state.get("logs", []), f"Refiner created {len(normalized_tasks)} task(s): {summary}"],
        }
