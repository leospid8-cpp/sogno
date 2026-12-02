"""Builder agent."""

from __future__ import annotations

from typing import Any

from app.config import AppConfig
from app.llm import GroqClient, is_fatal_service_error
from app.state import Task, WorkflowState
from app.tools.fallbacks import fallback_content
from app.tools.file_blocks import format_file_blocks, parse_file_blocks
from app.tools.filesystem import project_context, write_project_files
from app.tools.prompt_loader import render_prompt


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
        return fallback_content(path, spec)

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
            normalized.append({"path": path, "content": content})

        # Files the model left out are not replaced with placeholders: the
        # reviewer reports them as missing and the builder gets another try.
        deduped: dict[str, str] = {item["path"]: item["content"] for item in normalized}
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
        # Files of this step in full (they get rewritten), the others as an outline.
        snapshot = project_context(self.config.generated_project_dir, self._task_files(current_task, spec))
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
            snapshot_json=format_file_blocks(snapshot) if snapshot else "(no files yet)",
            language=spec.get("language", "python"),
            framework=spec.get("framework", "none"),
            file_list=spec.get("file_structure", []),
            current_files=self._task_files(current_task, spec),
        )

        task_files = self._task_files(current_task, spec)
        try:
            answer = self.llm.generate_text(prompt, format_file_blocks(fallback["files"], fallback["summary"]))
            parsed, summary = parse_file_blocks(answer)
            for item in parsed:
                if not item["path"]:
                    python_files = [f for f in task_files if f.endswith(".py") and "test" not in f]
                    item["path"] = python_files[0] if len(python_files) == 1 else "main.py"
            if not parsed:
                raise ValueError("the answer contained no file in the requested format")
            normalized_files = self._normalize_builder_files(current_task, spec, parsed, fallback["files"])
            if not normalized_files:
                raise ValueError("the answer contained none of the files of this step")
            written_files = write_project_files(self.config.generated_project_dir, normalized_files)
            generated_files = sorted({*state.get("generated_files", []), *written_files})
            logs = [*state.get("logs", []), f"Builder finished {current_task['id']}."]
            last_builder_output = {
                "task_id": current_task["id"],
                "summary": summary or fallback["summary"],
                "files": [{"path": path} for path in written_files],
                "notes": [],
            }
        except RuntimeError as exc:
            if is_fatal_service_error(str(exc)):
                # Wrong key, retired model, no network: retrying cannot help.
                raise
            generated_files = state.get("generated_files", [])
            logs = [*state.get("logs", []), f"Builder service error on {current_task['id']}: {exc}"]
            last_builder_output = {
                "task_id": current_task["id"],
                "summary": "The AI service did not return usable code.",
                "files": [],
                "notes": [],
                "builder_error": str(exc),
                "service_error": True,
            }
        except ValueError as exc:
            generated_files = state.get("generated_files", [])
            logs = [*state.get("logs", []), f"Builder format error on {current_task['id']}: {exc}"]
            last_builder_output = {
                "task_id": current_task["id"],
                "summary": "The answer could not be read.",
                "files": [],
                "notes": [],
                "builder_error": f"{exc}. Use the === FILE: path === ... === END FILE === format.",
            }

        return {
            "tasks": tasks,
            "generated_files": generated_files,
            "last_builder_output": last_builder_output,
            "logs": logs,
        }
