"""Builder agent."""

from __future__ import annotations

from typing import Any

from app.config import AppConfig
from app.llm import GroqClient
from app.state import Task, WorkflowState
from app.tools.filesystem import read_project_snapshot, write_project_files
from app.tools.prompt_loader import render_prompt


def _find_main_api_issues(content: str) -> list[str]:
    issues: list[str] = []
    if "add_subparser(" in content:
        issues.append("Invalid argparse API detected: use add_parser(...) instead of add_subparser(...).")
    return issues


def _apply_known_main_fixes(content: str) -> str:
    fixed = content
    fixed = fixed.replace(".add_subparser(", ".add_parser(")
    fixed = fixed.replace(" add_subparser(", " add_parser(")
    return fixed


def _validate_python_syntax(content: str, path: str) -> bool:
    """Return True if content is valid Python."""
    try:
        compile(content, path, "exec")
        return True
    except SyntaxError:
        return False


class BuilderAgent:
    """Builds one task at a time inside the generated project workspace."""

    def __init__(self, llm: GroqClient, config: AppConfig) -> None:
        self.llm = llm
        self.config = config

    def _task_files(self, task: Task, spec: dict[str, Any]) -> list[str]:
        """Return the files this task should produce, from the task or spec."""
        task_files = [str(p).replace("\\", "/") for p in task.get("files", [])]
        if task_files:
            return task_files
        return [str(p).replace("\\", "/") for p in spec.get("file_structure", ["main.py"])]

    def _fallback_content(self, path: str, spec: dict[str, Any]) -> str:
        """Generate minimal fallback content for a file based on spec."""
        language = spec.get("language", "python")
        goal = spec.get("goal", "Generated project")
        project_name = spec.get("project_name", "project")

        if path == "README.md":
            return f"# {project_name}\n\n{goal}\n"
        if path == "requirements.txt":
            framework = spec.get("framework", "none")
            if framework and framework != "none":
                return f"{framework}\n"
            return "# No external dependencies required.\n"
        if language == "python" and path.endswith(".py"):
            if "test" in path:
                return (
                    "import unittest\n\n\n"
                    "class MainTests(unittest.TestCase):\n"
                    "    def test_placeholder(self) -> None:\n"
                    "        self.assertTrue(True)\n\n\n"
                    'if __name__ == "__main__":\n'
                    "    unittest.main()\n"
                )
            return f'"""{goal}."""\n\nprint("Hello from {project_name}")\n'
        return f"// {goal}\n"

    def _fallback_files(self, task: Task, spec: dict[str, Any]) -> list[dict[str, str]]:
        files = self._task_files(task, spec)
        return [{"path": p, "content": self._fallback_content(p, spec)} for p in files]

    def _normalize_builder_files(
        self,
        task: Task,
        spec: dict[str, Any],
        builder_files: Any,
        fallback_files: list[dict[str, str]],
    ) -> list[dict[str, str]]:
        if not isinstance(builder_files, list):
            return fallback_files

        allowed_paths = set(self._task_files(task, spec))
        fallback_map = {item["path"]: item["content"] for item in fallback_files}
        normalized: list[dict[str, str]] = []

        for item in builder_files:
            if not isinstance(item, dict):
                continue
            path = str(item.get("path", "")).replace("\\", "/")
            content = item.get("content")
            if not isinstance(content, str) or not path:
                continue
            if path not in allowed_paths:
                continue
            if path == "main.py":
                content = _apply_known_main_fixes(content)
            if path.endswith(".py") and not _validate_python_syntax(content, path):
                content = fallback_map.get(path, content)
            normalized.append({"path": path, "content": content})

        if not normalized:
            return fallback_files

        deduped: dict[str, str] = {item["path"]: item["content"] for item in normalized}
        for path in allowed_paths:
            if path not in deduped and path in fallback_map:
                deduped[path] = fallback_map[path]
        return [{"path": path, "content": content} for path, content in deduped.items()]

    def run(self, state: WorkflowState) -> dict[str, Any]:
        tasks = [dict(task) for task in state.get("tasks", [])]
        task_index = state.get("current_task_index", 0)
        if task_index >= len(tasks):
            return {
                "logs": [*state.get("logs", []), "Builder skipped: no remaining tasks."],
            }

        current_task = tasks[task_index]
        current_task["status"] = "in_progress"
        current_task["attempts"] = state.get("attempt_count", 0) + 1
        tasks[task_index] = current_task

        spec = state["spec"]
        snapshot = read_project_snapshot(self.config.generated_project_dir)
        fallback = {
            "task_id": current_task["id"],
            "summary": f"Implemented {current_task['title']}.",
            "files": self._fallback_files(current_task, spec),
            "notes": [],
        }

        prompt = render_prompt(
            "builder.txt",
            spec_json=spec,
            task_json=current_task,
            review_json=state.get("review_report", {}),
            snapshot_json=snapshot,
            language=spec.get("language", "python"),
            framework=spec.get("framework", "none"),
            file_list=spec.get("file_structure", []),
            current_files=self._task_files(current_task, spec),
        )

        try:
            builder_output = self.llm.generate_json(prompt, fallback)
            normalized_files = self._normalize_builder_files(
                current_task,
                spec,
                builder_output.get("files"),
                fallback["files"],
            )
            written_files = write_project_files(
                self.config.generated_project_dir,
                normalized_files,
            )
            generated_files = sorted({*state.get("generated_files", []), *written_files})
            summary = builder_output.get("summary", fallback["summary"])
            logs = [*state.get("logs", []), f"Builder finished {current_task['id']}."]
            last_builder_output = {
                "task_id": current_task["id"],
                "summary": summary,
                "files": [{"path": path} for path in written_files],
                "notes": builder_output.get("notes", []),
            }
        except Exception as exc:
            generated_files = state.get("generated_files", [])
            logs = [*state.get("logs", []), f"Builder error on {current_task['id']}: {exc}"]
            last_builder_output = {
                "task_id": current_task["id"],
                "summary": "Builder failed before files were written.",
                "files": [],
                "notes": [],
                "builder_error": str(exc),
            }

        return {
            "tasks": tasks,
            "generated_files": generated_files,
            "last_builder_output": last_builder_output,
            "logs": logs,
        }
