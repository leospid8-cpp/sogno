"""Builder agent."""

from __future__ import annotations

import ast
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


def _contains_out_of_scope_persistence(content: str) -> bool:
    lowered = content.lower()
    markers = (
        "tasks.txt",
        "notes.txt",
        "books.txt",
        "contacts.txt",
        "expenses.txt",
        "persist to disk",
        "save to file",
        "saved to file",
        "stored in file",
        "local storage",
        "sqlite",
        "database",
    )
    return any(marker in lowered for marker in markers)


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


def _detect_domain(goal: str) -> dict[str, Any]:
    text = goal.lower()
    if "book" in text or "libr" in text:
        return {
            "name": "books",
            "description": "Manage a small local list of books from the command line.",
            "commands": [
                {
                    "name": "add",
                    "help": "Add a book title to the in-memory list.",
                    "args": [('title', 'Book title to add.')],
                    "handler": 'print(f"Added book: {args.title}")',
                },
                {
                    "name": "list",
                    "help": "List sample books.",
                    "args": [],
                    "handler": 'print("\\n".join(["- Deep Work", "- Clean Code", "- The Pragmatic Programmer"]))',
                },
                {
                    "name": "remove",
                    "help": "Remove a book title from the in-memory list.",
                    "args": [('title', 'Book title to remove.')],
                    "handler": 'print(f"Removed book: {args.title}")',
                },
            ],
            "examples": [
                "python main.py add \"Clean Code\"",
                "python main.py list",
                "python main.py remove \"Clean Code\"",
            ],
        }
    if "note" in text:
        return {
            "name": "notes",
            "description": "Manage a small local notes CLI.",
            "commands": [
                {
                    "name": "add",
                    "help": "Add a note text to the in-memory list.",
                    "args": [('text', 'Note text to add.')],
                    "handler": 'print(f"Added note: {args.text}")',
                },
                {
                    "name": "list",
                    "help": "List sample notes.",
                    "args": [],
                    "handler": 'print("\\n".join(["- Buy milk", "- Draft release notes"]))',
                },
                {
                    "name": "remove",
                    "help": "Remove a note text from the in-memory list.",
                    "args": [('text', 'Note text to remove.')],
                    "handler": 'print(f"Removed note: {args.text}")',
                },
            ],
            "examples": [
                "python main.py add \"Buy milk\"",
                "python main.py list",
                "python main.py remove \"Buy milk\"",
            ],
        }
    if "expense" in text or "spes" in text:
        return {
            "name": "expenses",
            "description": "Manage a small local expenses CLI.",
            "commands": [
                {
                    "name": "add",
                    "help": "Add a new expense entry.",
                    "args": [('label', 'Expense label.'), ('amount', 'Expense amount.')],
                    "handler": 'print(f"Added expense: {args.label} ({args.amount})")',
                },
                {
                    "name": "list",
                    "help": "List sample expenses.",
                    "args": [],
                    "handler": 'print("\\n".join(["- coffee: 2.50", "- books: 18.00"]))',
                },
                {
                    "name": "total",
                    "help": "Show a sample total for local expenses.",
                    "args": [],
                    "handler": 'print("Total expenses: 20.50")',
                },
            ],
            "examples": [
                "python main.py add coffee 2.50",
                "python main.py list",
                "python main.py total",
            ],
        }
    if "contact" in text or "contatt" in text:
        return {
            "name": "contacts",
            "description": "Manage a small local contacts CLI.",
            "commands": [
                {
                    "name": "add",
                    "help": "Add a contact name to the in-memory list.",
                    "args": [('name', 'Contact name to add.')],
                    "handler": 'print(f"Added contact: {args.name}")',
                },
                {
                    "name": "list",
                    "help": "List sample contacts.",
                    "args": [],
                    "handler": 'print("\\n".join(["- Alice", "- Bob"]))',
                },
                {
                    "name": "remove",
                    "help": "Remove a contact name from the in-memory list.",
                    "args": [('name', 'Contact name to remove.')],
                    "handler": 'print(f"Removed contact: {args.name}")',
                },
            ],
            "examples": [
                "python main.py add Alice",
                "python main.py list",
                "python main.py remove Alice",
            ],
        }
    if "task" in text or "todo" in text:
        return {
            "name": "tasks",
            "description": "Manage a small local tasks CLI.",
            "commands": [
                {
                    "name": "add",
                    "help": "Add a task title to the in-memory list.",
                    "args": [('title', 'Task title to add.')],
                    "handler": 'print(f"Added task: {args.title}")',
                },
                {
                    "name": "list",
                    "help": "List sample tasks.",
                    "args": [],
                    "handler": 'print("\\n".join(["- Write report", "- Review PR"]))',
                },
                {
                    "name": "complete",
                    "help": "Mark a task title as completed.",
                    "args": [('title', 'Task title to complete.')],
                    "handler": 'print(f"Completed task: {args.title}")',
                },
            ],
            "examples": [
                "python main.py add \"Write report\"",
                "python main.py list",
                "python main.py complete \"Write report\"",
            ],
        }
    return {
        "name": "generic",
        "description": "Run a small local CLI related to the requested idea.",
        "commands": [
            {
                "name": "run",
                "help": "Run the default CLI action.",
                "args": [('subject', 'Input text for the CLI flow.')],
                "handler": 'print(f"{PROJECT_GOAL}: {args.subject}")',
            },
            {
                "name": "list",
                "help": "List sample items for the requested idea.",
                "args": [],
                "handler": 'print("\\n".join(["- sample item 1", "- sample item 2"]))',
            },
        ],
        "examples": [
            "python main.py run demo",
            "python main.py list",
        ],
    }


def _build_command_parser_lines(commands: list[dict[str, Any]]) -> str:
    lines: list[str] = ['    subparsers = parser.add_subparsers(dest="command", required=True)']
    for command in commands:
        command_name = command["name"]
        command_help = command["help"].replace('"', "'")
        parser_name = f"{command_name}_parser"
        lines.append(
            f'    {parser_name} = subparsers.add_parser("{command_name}", help="{command_help}")'
        )
        for arg_name, arg_help in command.get("args", []):
            safe_help = arg_help.replace('"', "'")
            lines.append(f'    {parser_name}.add_argument("{arg_name}", help="{safe_help}")')
    lines.append("    return parser")
    return "\n".join(lines)


def _build_dispatch_lines(commands: list[dict[str, Any]]) -> str:
    lines: list[str] = []
    for index, command in enumerate(commands):
        prefix = "if" if index == 0 else "elif"
        lines.append(f'    {prefix} args.command == "{command["name"]}":')
        lines.append(f"        {command['handler']}")
        lines.append("        return 0")
    lines.append('    parser.error("Unsupported command.")')
    return "\n".join(lines)


def _main_file_content(goal: str, include_help_text: bool) -> str:
    doc = goal.replace('"', "'").strip()
    domain = _detect_domain(goal)
    help_text = domain["description"].replace('"', "'") if include_help_text else "Generated CLI."
    parser_lines = _build_command_parser_lines(domain["commands"])
    dispatch_lines = _build_dispatch_lines(domain["commands"])
    return f'''"""Generated CLI entrypoint for: {doc}."""

from __future__ import annotations

import argparse
PROJECT_GOAL = "{doc}"


def create_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="{help_text}")
{parser_lines}


def main(argv=None) -> int:
    parser = create_parser()
    args = parser.parse_args(argv)
{dispatch_lines}


if __name__ == "__main__":
    raise SystemExit(main())
'''


def _readme_content(project_name: str, goal: str) -> str:
    domain = _detect_domain(goal)
    examples = "\n".join(f"{line}" for line in domain["examples"])
    return f"""# {project_name}

Small local Python CLI generated from this goal:

> {goal}

## Run

```bash
{examples}
```

## Notes

- standard library only
- minimal structure for local experimentation
- domain-oriented commands for {domain["name"]}
- in-memory demo behavior only
- no file or database persistence in this version
"""


def _test_content() -> str:
    return '''import subprocess
import sys
import unittest

import main as generated_main


class MainTests(unittest.TestCase):
    def test_main_module_exposes_main(self) -> None:
        self.assertTrue(callable(generated_main.main))

    def test_main_accepts_help(self) -> None:
        with self.assertRaises(SystemExit) as ctx:
            generated_main.main(["--help"])
        self.assertEqual(ctx.exception.code, 0)

    def test_cli_help_smoke(self) -> None:
        completed = subprocess.run(
            [sys.executable, "main.py", "--help"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
        self.assertEqual(completed.returncode, 0)
        self.assertIn("usage", completed.stdout.lower())


if __name__ == "__main__":
    unittest.main()
'''


def _is_main_contract_valid(content: str) -> bool:
    if _find_main_api_issues(content):
        return False
    try:
        tree = ast.parse(content)
    except SyntaxError:
        return False

    has_argparse_import = False
    has_main_function = False
    has_main_argv = False
    has_main_guard = False

    for node in tree.body:
        if isinstance(node, ast.Import):
            if any(alias.name == "argparse" for alias in node.names):
                has_argparse_import = True
        elif isinstance(node, ast.ImportFrom):
            if node.module == "argparse":
                has_argparse_import = True
        elif isinstance(node, ast.FunctionDef) and node.name == "main":
            has_main_function = True
            args = node.args.args
            returns_int = isinstance(node.returns, ast.Name) and node.returns.id == "int"
            if len(args) == 1 and args[0].arg == "argv" and len(node.args.defaults) == 1 and returns_int:
                default = node.args.defaults[0]
                if isinstance(default, ast.Constant) and default.value is None:
                    has_main_argv = True
        elif isinstance(node, ast.If):
            test = node.test
            if (
                isinstance(test, ast.Compare)
                and isinstance(test.left, ast.Name)
                and test.left.id == "__name__"
                and len(test.comparators) == 1
                and isinstance(test.comparators[0], ast.Constant)
                and test.comparators[0].value == "__main__"
            ):
                has_main_guard = True

    markers = ("ArgumentParser", "parse_args", 'if __name__ == "__main__":', "raise SystemExit(main())")
    has_markers = all(marker in content for marker in markers)
    return has_argparse_import and has_main_function and has_main_argv and has_main_guard and has_markers


def _is_test_contract_valid(content: str) -> bool:
    try:
        ast.parse(content)
    except SyntaxError:
        return False

    required_markers = (
        "import main as generated_main",
        "main.py",
        "--help",
        "unittest",
        "generated_main.main([\"--help\"])",
        "[sys.executable, \"main.py\", \"--help\"]",
    )
    forbidden_markers = (
        "build_message",
        "run_cli(",
        "[\"add\"",
        "[\"list\"",
        "[\"remove\"",
        "[\"complete\"",
        "[\"total\"",
        "books.txt",
        "tasks.txt",
        "notes.txt",
        "contacts.txt",
    )
    return all(marker in content for marker in required_markers) and not any(
        marker in content for marker in forbidden_markers
    )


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
            if path == "main.py":
                content = _apply_known_main_fixes(content)
                if _contains_out_of_scope_persistence(content) or not _is_main_contract_valid(content):
                    content = fallback_map.get(path, content)
            elif path == "tests/test_main.py":
                if _contains_out_of_scope_persistence(content) or not _is_test_contract_valid(content):
                    content = fallback_map.get(path, content)
            elif path == "README.md" and _contains_out_of_scope_persistence(content):
                content = fallback_map.get(path, content)
            elif path.endswith(".py"):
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
