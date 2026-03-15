"""Builder agent."""

from __future__ import annotations

from typing import Any

from app.config import AppConfig
from app.llm import OllamaClient
from app.state import Task, WorkflowState
from app.tools.filesystem import read_project_snapshot, write_project_files
from app.tools.prompt_loader import render_prompt

SUPPORTED_V0_FILES = {
    "main.py",
    "README.md",
    "tests/test_main.py",
    "requirements.txt",
}


def _main_file_content(goal: str, include_help_text: bool) -> str:
    doc = goal.replace('"', "'").strip()
    help_text = (
        'description="Run the generated CLI for the requested idea."'
        if include_help_text
        else 'description="Generated CLI."'
    )
    return f'''"""Generated CLI entrypoint for: {doc}."""

from __future__ import annotations

import argparse
from typing import Sequence


PROJECT_GOAL = "{doc}"


def build_message(subject: str, repeat: int = 1) -> str:
    subject = (subject or "sample").strip()
    repeat = max(1, int(repeat))
    line = f"{{PROJECT_GOAL}}: {{subject}}"
    return "\\n".join(line for _ in range(repeat))


def create_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser({help_text})
    parser.add_argument("subject", nargs="?", default="demo", help="Input string for the CLI flow.")
    parser.add_argument("--repeat", type=int, default=1, help="Repeat the output N times.")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = create_parser()
    args = parser.parse_args(argv)

    if args.repeat < 1:
        parser.error("--repeat must be at least 1")

    print(build_message(args.subject, args.repeat))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
'''


def _readme_content(project_name: str, goal: str) -> str:
    return f"""# {project_name}

Small local Python CLI generated from this goal:

> {goal}

## Run

```bash
python main.py demo
python main.py hello --repeat 2
```

## Notes

- standard library only
- minimal structure for local experimentation
"""


def _test_content() -> str:
    return '''import unittest

from main import build_message, main


class MainTests(unittest.TestCase):
    def test_build_message_repeats_output(self) -> None:
        output = build_message("alpha", 2)
        self.assertEqual(len(output.splitlines()), 2)
        self.assertIn("alpha", output)

    def test_main_returns_zero(self) -> None:
        exit_code = main(["demo"])
        self.assertEqual(exit_code, 0)


if __name__ == "__main__":
    unittest.main()
'''


class BuilderAgent:
    """Builds one task at a time inside the generated project workspace."""

    def __init__(self, llm: OllamaClient, config: AppConfig) -> None:
        self.llm = llm
        self.config = config

    def _normalized_task_files(self, task: Task) -> list[str]:
        files = [str(path).replace("\\", "/") for path in task.get("files", [])]
        return [path for path in files if path in SUPPORTED_V0_FILES]

    def _fallback_files(self, task: Task, spec: dict[str, Any]) -> list[dict[str, str]]:
        goal = str(spec.get("goal", "Generated Python CLI")).strip()
        project_name = str(spec.get("project_name", "generated_cli"))
        task_files = self._normalized_task_files(task)
        fallback_files: list[dict[str, str]] = []

        if "main.py" in task_files:
            include_help_text = "requirements.txt" not in task_files
            fallback_files.append(
                {"path": "main.py", "content": _main_file_content(goal, include_help_text=include_help_text)}
            )
        if "requirements.txt" in task_files:
            fallback_files.append({"path": "requirements.txt", "content": "# No external dependencies required.\n"})
        if "README.md" in task_files:
            fallback_files.append({"path": "README.md", "content": _readme_content(project_name, goal)})
        if "tests/test_main.py" in task_files:
            fallback_files.append({"path": "tests/test_main.py", "content": _test_content()})

        return fallback_files

    def _normalize_builder_files(
        self,
        task: Task,
        builder_files: Any,
        fallback_files: list[dict[str, str]],
    ) -> list[dict[str, str]]:
        if not isinstance(builder_files, list):
            return fallback_files

        allowed_paths = set(self._normalized_task_files(task))
        fallback_map = {item["path"]: item["content"] for item in fallback_files}
        normalized: list[dict[str, str]] = []

        for item in builder_files:
            if not isinstance(item, dict):
                continue
            path = str(item.get("path", "")).replace("\\", "/")
            content = item.get("content")
            if path not in allowed_paths or not isinstance(content, str):
                continue
            if path.endswith(".py"):
                try:
                    compile(content, path, "exec")
                except SyntaxError:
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

        snapshot = read_project_snapshot(self.config.generated_project_dir)
        fallback = {
            "task_id": current_task["id"],
            "summary": f"Implemented {current_task['title']}.",
            "files": self._fallback_files(current_task, state["spec"]),
            "notes": [],
        }

        prompt = render_prompt(
            "builder.txt",
            spec_json=state["spec"],
            task_json=current_task,
            review_json=state.get("review_report", {}),
            snapshot_json=snapshot,
        )

        try:
            builder_output = self.llm.generate_json(prompt, fallback)
            normalized_files = self._normalize_builder_files(
                current_task,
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
