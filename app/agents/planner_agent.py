"""Planner agent."""

from __future__ import annotations

from typing import Any

from app.llm import OllamaClient
from app.state import WorkflowState
from app.tools.prompt_loader import render_prompt

SUPPORTED_V0_FILES = {
    "main.py",
    "README.md",
    "tests/test_main.py",
    "requirements.txt",
}


def build_fallback_tasks() -> list[dict[str, Any]]:
    """Return the supported v0 task plan."""

    return [
        {
            "id": "task-1",
            "title": "Create CLI scaffold",
            "description": "Create the base executable structure for the generated Python CLI.",
            "acceptance_criteria": [
                "main.py exists",
                "requirements.txt exists",
                "The code is importable",
            ],
            "files": ["main.py", "requirements.txt"],
            "status": "pending",
            "attempts": 0,
        },
        {
            "id": "task-2",
            "title": "Implement core CLI flow",
            "description": "Implement the main command-line behavior aligned to the user idea.",
            "acceptance_criteria": [
                "The CLI parses arguments",
                "The main flow is implemented",
                "Basic error handling is present",
            ],
            "files": ["main.py"],
            "status": "pending",
            "attempts": 0,
        },
        {
            "id": "task-3",
            "title": "Add docs and tests",
            "description": "Write a small README and a minimal unit test for the generated CLI.",
            "acceptance_criteria": [
                "README.md exists",
                "tests/test_main.py exists",
                "The reviewer can validate the final task",
            ],
            "files": ["README.md", "tests/test_main.py"],
            "status": "pending",
            "attempts": 0,
        },
    ]


def _task_files_are_supported(task: dict[str, Any]) -> bool:
    files = task.get("files")
    if not isinstance(files, list) or not files:
        return False
    normalized = {str(path).replace("\\", "/") for path in files}
    return normalized.issubset(SUPPORTED_V0_FILES)


def normalize_planner_tasks(raw_tasks: Any) -> list[dict[str, Any]]:
    """Validate the planner output against the v0 contract."""

    fallback = build_fallback_tasks()
    if not isinstance(raw_tasks, list) or not raw_tasks or len(raw_tasks) > 3:
        return fallback

    if any(not isinstance(task, dict) or not _task_files_are_supported(task) for task in raw_tasks):
        return fallback

    covered_files = {
        str(path).replace("\\", "/")
        for task in raw_tasks
        for path in task.get("files", [])
    }
    required_files = {"main.py", "README.md", "tests/test_main.py"}
    if not required_files.issubset(covered_files):
        return fallback

    normalized: list[dict[str, Any]] = []
    for index, task in enumerate(raw_tasks, start=1):
        fallback_task = fallback[index - 1]
        normalized.append(
            {
                "id": f"task-{index}",
                "title": str(task.get("title") or fallback_task["title"]),
                "description": str(task.get("description") or fallback_task["description"]),
                "acceptance_criteria": list(task.get("acceptance_criteria") or fallback_task["acceptance_criteria"]),
                "files": [str(path).replace("\\", "/") for path in task.get("files", [])],
                "status": "pending",
                "attempts": 0,
            }
        )

    return normalized


class PlannerAgent:
    """Breaks the spec into a short ordered task list."""

    def __init__(self, llm: OllamaClient) -> None:
        self.llm = llm

    def run(self, state: WorkflowState) -> dict[str, Any]:
        spec = state["spec"]
        fallback_tasks = build_fallback_tasks()
        fallback = {"tasks": fallback_tasks}
        prompt = render_prompt("planner.txt", spec_json=spec)
        result = self.llm.generate_json(prompt, fallback)
        tasks = normalize_planner_tasks(result.get("tasks", fallback_tasks))
        used_fallback = tasks == fallback_tasks and result.get("tasks") != fallback_tasks
        return {
            "tasks": tasks,
            "current_task_index": 0,
            "attempt_count": 0,
            "logs": [
                *state.get("logs", []),
                f"Planner created {len(tasks)} tasks."
                if not used_fallback
                else "Planner output exceeded the v0 contract; fallback tasks applied.",
            ],
        }
