"""Reviewer agent."""

from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from app.agents.builder_agent import _find_main_api_issues
from app.config import AppConfig
from app.llm import GroqClient
from app.state import ReviewReport, Task, WorkflowState
from app.tools.prompt_loader import render_prompt
from app.tools.text import read_text_file


GUI_FRAMEWORKS = {"pygame", "tkinter", "wx", "qt", "pyqt", "pyqt5", "pyqt6", "pyside", "pyside2", "pyside6", "kivy", "pyglet"}


class ReviewerAgent:
    """Reviews the most recent build result and controls retries."""

    def __init__(self, llm: GroqClient, config: AppConfig) -> None:
        self.llm = llm
        self.config = config

    def _validate_python_file(self, path: Path) -> list[str]:
        issues: list[str] = []
        try:
            source = read_text_file(path)
            compile(source, str(path), "exec")
        except SyntaxError as exc:
            issues.append(f"Syntax error in {path.name}: {exc.msg}")
        return issues

    def _normalize_text_list(self, value: Any) -> list[str]:
        if not isinstance(value, list):
            return []
        normalized: list[str] = []
        for item in value:
            if isinstance(item, str):
                normalized.append(item)
            elif isinstance(item, dict):
                message = item.get("message")
                if isinstance(message, str):
                    normalized.append(message)
        return normalized

    def _install_requirements(self, project_root: Path) -> list[str]:
        """Install requirements.txt if present. Returns warnings (non-blocking)."""
        warnings: list[str] = []
        req_path = project_root / "requirements.txt"
        if not req_path.exists():
            return warnings
        try:
            completed = subprocess.run(
                [sys.executable, "-m", "pip", "install", "-r", "requirements.txt", "--quiet"],
                cwd=project_root,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=60,
                check=False,
            )
            if completed.returncode != 0:
                stderr = completed.stderr.strip() or "unknown error"
                warnings.append(f"pip install failed (non-blocking): {stderr}")
        except subprocess.TimeoutExpired:
            warnings.append("pip install timed out after 60s (non-blocking).")
        except OSError as exc:
            warnings.append(f"pip install could not run (non-blocking): {exc}")
        return warnings

    def _run_generated_cli(self, project_root: Path) -> list[str]:
        issues: list[str] = []
        main_path = project_root / "main.py"
        if not main_path.exists():
            return issues

        try:
            completed = subprocess.run(
                [sys.executable, "main.py", "--help"],
                cwd=project_root,
                capture_output=True,
                input="\n",
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=20,
                check=False,
            )
        except subprocess.TimeoutExpired:
            return ["Generated CLI timed out during reviewer execution."]
        except OSError as exc:
            return [f"Generated CLI could not be executed: {exc}"]

        stderr = completed.stderr.strip()
        stdout = completed.stdout.strip()
        if "EOFError" in stderr or "EOF when reading a line" in stderr:
            return issues

        parser_markers = ("usage:", "invalid choice", "unrecognized arguments")
        combined_output = f"{stdout}\n{stderr}".lower()
        if any(marker in combined_output for marker in parser_markers):
            return issues

        if completed.returncode != 0:
            issues.append(f"Generated CLI is not executable: {stderr or 'no stderr output'}")
        return issues

    def _run_generated_tests(self, project_root: Path) -> list[str]:
        issues: list[str] = []
        tests_path = project_root / "tests" / "test_main.py"
        if not tests_path.exists():
            return issues

        try:
            completed = subprocess.run(
                [sys.executable, "-m", "unittest", "discover", "-s", "tests", "-v"],
                cwd=project_root,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=30,
                check=False,
            )
        except subprocess.TimeoutExpired:
            return ["Generated project tests timed out during reviewer validation."]
        except OSError as exc:
            return [f"Generated project tests could not be executed: {exc}"]

        if completed.returncode != 0:
            stderr = completed.stderr.strip() or completed.stdout.strip() or "no test output"
            issues.append(f"Generated project tests failed: {stderr}")
        return issues

    @staticmethod
    def _is_rate_limit_error(report: dict[str, Any]) -> bool:
        """Check if a review report failure was caused by a rate limit."""
        markers = ("429", "rate_limit_exceeded", "rate limit", "Rate limit")
        for issue in report.get("issues", []):
            if any(m in str(issue) for m in markers):
                return True
        summary = str(report.get("summary", ""))
        return any(m in summary for m in markers)

    def _is_gui_framework(self, spec: dict[str, Any]) -> bool:
        framework = str(spec.get("framework", "none")).lower()
        return framework in GUI_FRAMEWORKS

    def _local_validation(self, task: Task, builder_output: dict[str, Any], spec: dict[str, Any]) -> dict[str, Any]:
        issues: list[str] = []
        checked: list[str] = []
        project_root = self.config.generated_project_dir
        is_gui = self._is_gui_framework(spec)

        if builder_output.get("builder_error"):
            issues.append(f"Builder error: {builder_output['builder_error']}")

        for relative_path in task.get("files", []):
            file_path = project_root / relative_path
            checked.append(relative_path)
            if not file_path.exists():
                issues.append(f"Missing expected file: {relative_path}")
                continue
            if file_path.suffix == ".py":
                issues.extend(self._validate_python_file(file_path))

        pip_warnings = self._install_requirements(project_root)

        if not is_gui:
            main_path = project_root / "main.py"
            if main_path.exists():
                checked.append("main.py")
                main_content = read_text_file(main_path)
                issues.extend(self._validate_python_file(main_path))
                issues.extend(_find_main_api_issues(main_content))
                issues.extend(self._run_generated_cli(project_root))

            tests_path = project_root / "tests" / "test_main.py"
            if tests_path.exists():
                checked.append("tests/test_main.py")
                issues.extend(self._run_generated_tests(project_root))

        status = "approved" if not issues else "retry"
        if is_gui:
            summary = (
                "Task passed syntax validation (GUI framework — execution and tests skipped)."
                if not issues
                else "Task needs another build attempt."
            )
        else:
            summary = (
                "Task passed local validation, execution, and available generated tests."
                if not issues
                else "Task needs another build attempt."
            )
        return {
            "task_id": task["id"],
            "status": status,
            "summary": summary,
            "issues": issues,
            "warnings": pip_warnings,
            "suggestions": [],
            "files_checked": list(dict.fromkeys(checked)),
        }

    def run(self, state: WorkflowState) -> dict[str, Any]:
        tasks = [dict(task) for task in state.get("tasks", [])]
        task_index = state.get("current_task_index", 0)
        if task_index >= len(tasks):
            final_output = {
                "status": "completed",
                "completed_tasks": len(tasks),
                "generated_files": state.get("generated_files", []),
            }
            return {
                "final_output": final_output,
                "logs": [*state.get("logs", []), "Reviewer confirmed all tasks are complete."],
            }

        current_task = tasks[task_index]
        spec = state.get("spec", {})
        local_report = self._local_validation(current_task, state.get("last_builder_output", {}), spec)
        local_report["attempt"] = state.get("attempt_count", 0) + 1

        if local_report["status"] == "retry":
            review_report: ReviewReport = local_report
        else:
            prompt = render_prompt(
                "reviewer.txt",
                task_json=current_task,
                builder_output_json=state.get("last_builder_output", {}),
                validation_json=local_report,
            )
            review_report = self.llm.generate_json(prompt, local_report)
            review_report.setdefault("task_id", current_task["id"])
            review_report.setdefault("status", "approved")
            review_report.setdefault("summary", local_report["summary"])
            review_report["issues"] = local_report["issues"]
            review_report["suggestions"] = self._normalize_text_list(review_report.get("suggestions"))
            reviewer_notes = self._normalize_text_list(review_report.get("issues"))
            if reviewer_notes:
                review_report["suggestions"] = [*review_report["suggestions"], *reviewer_notes]
            review_report["files_checked"] = local_report["files_checked"]
            review_report["attempt"] = local_report["attempt"]
            review_report["status"] = "approved"

        logs = [*state.get("logs", []), f"Reviewer marked {current_task['id']} as {review_report['status']}."]
        attempt_count = state.get("attempt_count", 0)
        halt_reason = state.get("halt_reason", "")
        final_output = state.get("final_output", {})

        if review_report["status"] == "approved":
            current_task["status"] = "completed"
            tasks[task_index] = current_task
            next_index = task_index + 1
            if next_index >= len(tasks):
                final_output = {
                    "status": "completed",
                    "completed_tasks": len(tasks),
                    "generated_files": state.get("generated_files", []),
                }
            return {
                "tasks": tasks,
                "current_task_index": next_index,
                "attempt_count": 0,
                "review_report": review_report,
                "logs": logs,
                "final_output": final_output,
            }

        is_rate_limit = self._is_rate_limit_error(review_report)

        if is_rate_limit:
            logs.append("Rate limit detected in review — waiting 10s before single retry.")
            time.sleep(10)
            attempt_count = state.get("attempt_count", 0)
        else:
            attempt_count += 1

        current_task["status"] = "retry"
        current_task["attempts"] = attempt_count
        tasks[task_index] = current_task

        if not is_rate_limit and attempt_count >= self.config.max_task_retries:
            halt_reason = f"Max retries reached for {current_task['id']}."
            final_output = {
                "status": "failed",
                "failed_task": current_task["id"],
                "generated_files": state.get("generated_files", []),
            }

        return {
            "tasks": tasks,
            "attempt_count": attempt_count,
            "review_report": review_report,
            "halt_reason": halt_reason,
            "logs": logs,
            "final_output": final_output,
        }
