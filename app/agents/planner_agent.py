"""Planner agent."""

from __future__ import annotations

from typing import Any

from app.llm import GroqClient
from app.state import WorkflowState
from app.tools.prompt_loader import render_prompt


def _distribute_files(file_structure: list[str]) -> dict[str, list[str]]:
    """Split file_structure into three task buckets."""
    scaffold: list[str] = []
    core: list[str] = []
    docs: list[str] = []

    for path in file_structure:
        normalized = path.replace("\\", "/")
        if normalized == "main.py":
            scaffold.append(normalized)
        elif normalized == "requirements.txt":
            scaffold.append(normalized)
        elif normalized == "README.md":
            docs.append(normalized)
        elif normalized.endswith(".py") and "test" not in normalized.lower():
            core.append(normalized)
        elif "test" in normalized.lower() and normalized.endswith(".py"):
            docs.append(normalized)
        else:
            docs.append(normalized)

    if "main.py" not in scaffold:
        scaffold.insert(0, "main.py")
    if "requirements.txt" not in scaffold:
        scaffold.append("requirements.txt")
    if "README.md" not in docs:
        docs.insert(0, "README.md")
    # main.py is finished in the core step too: it is where the window, the
    # drawing and the input live. Without it a game got its rules in logic.py
    # but kept the empty window from the scaffold.
    if core:
        core.append("main.py")
        # The scaffold also creates the other modules (as a first skeleton):
        # main.py usually imports them, and the import must work from step 1.
        scaffold[1:1] = [path for path in core if path != "main.py"]

    return {"scaffold": scaffold, "core": core, "docs": docs}


def build_fallback_tasks(file_structure: list[str] | None = None) -> list[dict[str, Any]]:
    """Return a task plan distributing files from file_structure."""

    if not file_structure:
        file_structure = ["main.py", "requirements.txt", "README.md", "tests/test_main.py"]

    buckets = _distribute_files(file_structure)

    task_2_files = buckets["core"] if buckets["core"] else ["main.py"]
    task_2_criteria = [
        "The main flow is implemented",
        "Basic error handling is present",
    ]
    if len(buckets["core"]) > 1:
        task_2_criteria.insert(0, f"All {len(buckets['core'])} source files are created")

    return [
        {
            "id": "task-1",
            "title": "Struttura del progetto",
            "description": "Create the base executable structure for the generated project.",
            "acceptance_criteria": [
                "main.py exists",
                "requirements.txt exists",
                "The code is importable",
            ],
            "files": buckets["scaffold"],
            "status": "pending",
            "attempts": 0,
        },
        {
            "id": "task-2",
            "title": "Logica principale",
            "description": "Implement the core project logic across all source files.",
            "acceptance_criteria": task_2_criteria,
            "files": task_2_files,
            "status": "pending",
            "attempts": 0,
        },
        {
            "id": "task-3",
            "title": "Documentazione e test",
            "description": "Write documentation, tests, and any remaining config or asset files.",
            "acceptance_criteria": [
                "README.md exists",
                "All remaining project files are present",
                "The reviewer can validate the final task",
            ],
            "files": buckets["docs"],
            "status": "pending",
            "attempts": 0,
        },
    ]


def normalize_planner_tasks(
    raw_tasks: Any,
    file_structure: list[str] | None = None,
) -> list[dict[str, Any]]:
    """Normalize planner output. Files are ALWAYS forced from _distribute_files();
    only title/description/acceptance_criteria come from the LLM."""

    fallback = build_fallback_tasks(file_structure)
    buckets = _distribute_files(file_structure or [])
    forced_files = [
        buckets["scaffold"],
        buckets["core"] if buckets["core"] else ["main.py"],
        buckets["docs"],
    ]

    if not isinstance(raw_tasks, list) or not raw_tasks or len(raw_tasks) > 3:
        return fallback

    if any(not isinstance(task, dict) for task in raw_tasks):
        return fallback

    normalized: list[dict[str, Any]] = []
    for index, task in enumerate(raw_tasks, start=1):
        fallback_task = fallback[index - 1] if index <= len(fallback) else fallback[-1]
        task_forced_files = forced_files[index - 1] if index <= len(forced_files) else forced_files[-1]
        normalized.append(
            {
                "id": f"task-{index}",
                "title": str(task.get("title") or fallback_task["title"]),
                "description": str(task.get("description") or fallback_task["description"]),
                "acceptance_criteria": list(task.get("acceptance_criteria") or fallback_task["acceptance_criteria"]),
                "files": task_forced_files,
                "status": "pending",
                "attempts": 0,
            }
        )

    return normalized


class PlannerAgent:
    """Breaks the spec into a short ordered task list."""

    def __init__(self, llm: GroqClient) -> None:
        self.llm = llm

    def run(self, state: WorkflowState) -> dict[str, Any]:
        spec = state["spec"]
        file_structure = spec.get("file_structure", [])
        fallback_tasks = build_fallback_tasks(file_structure)
        fallback = {"tasks": fallback_tasks}
        prompt = render_prompt("planner.txt", spec_json=spec)
        result = self.llm.generate_json(prompt, fallback)
        tasks = normalize_planner_tasks(result.get("tasks", fallback_tasks), file_structure)
        used_fallback = tasks == fallback_tasks and result.get("tasks") != fallback_tasks
        return {
            "tasks": tasks,
            "current_task_index": 0,
            "attempt_count": 0,
            "logs": [
                *state.get("logs", []),
                f"Planner created {len(tasks)} tasks."
                if not used_fallback
                else "Planner output exceeded contract; fallback tasks applied.",
            ],
        }
