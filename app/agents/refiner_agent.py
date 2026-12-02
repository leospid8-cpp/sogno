"""Refiner agent — interprets user feedback and produces targeted modification tasks."""

from __future__ import annotations

from typing import Any

from pathlib import Path
from typing import Callable

from app.llm import GroqClient
from app.state import WorkflowState
from app.tools.file_blocks import format_file_blocks
from app.tools.filesystem import project_context, project_files
from app.tools.prompt_loader import render_prompt


class RefinerAgent:
    """Analyzes user feedback and creates targeted tasks for the builder."""

    def __init__(self, llm: GroqClient, check_tests: Callable[[Path], list[str]] | None = None) -> None:
        self.llm = llm
        # Runs the project's tests and returns the failures (from the reviewer).
        self.check_tests = check_tests

    def run(self, state: WorkflowState) -> dict[str, Any]:
        feedback = state.get("user_feedback", "")
        if not feedback:
            return {
                "logs": [*state.get("logs", []), "Refiner skipped: no user feedback."],
            }

        spec = state.get("spec", {})
        workspace_dir = state.get("workspace_dir", "")

        from pathlib import Path

        root = Path(workspace_dir) if workspace_dir else None
        snapshot = project_context(root) if root else []
        existing_files = [p.relative_to(root).as_posix() for p in project_files(root)] if root else []
        fallback = {
            "summary": f"Apply user feedback: {feedback}",
            "files_to_modify": existing_files,
            "tasks": [
                {
                    "id": "refine-1",
                    "title": "Applica la modifica richiesta",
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
            snapshot_json=format_file_blocks(snapshot) if snapshot else "(no files)",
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

        # Tests that already fail would block every step of the change, since
        # the reviewer runs them each time: fixing them comes first.
        failures = self.check_tests(root) if (self.check_tests and root) else []
        if failures:
            test_files = [f for f in existing_files if f.startswith("tests/") and f.endswith(".py")]
            modules = [f for f in existing_files if f.endswith(".py") and not f.startswith("tests/") and f != "main.py"]
            fix_files = [*modules, *test_files] or existing_files
            normalized_tasks = [
                {
                    "id": "refine-0",
                    "title": "Correggere i test che falliscono",
                    "description": (
                        "Some tests of the project fail before any change. Find out whether the rule code or the "
                        "test is wrong and fix it, so that every test passes. Failure: " + " | ".join(failures)[:1500]
                    ),
                    "acceptance_criteria": ["All tests pass"],
                    "files": fix_files,
                    "status": "pending",
                    "attempts": 0,
                },
                *[task for task in normalized_tasks if set(task["files"]) != set(fix_files)],
            ]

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
