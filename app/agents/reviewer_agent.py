"""Reviewer agent.

The reviewer runs real checks on the generated project first (syntax, the
main.py contract, a run of the program, the generated tests). Only when they
all pass does it ask the model for a second opinion, and a "retry" from the
model with concrete issues sends the task back to the builder.
"""

from __future__ import annotations

import hashlib
import os
import subprocess
import time
from pathlib import Path
from typing import Any

from app.config import AppConfig
from app.llm import GroqClient
from app.state import ReviewReport, Task, WorkflowState
from app.tools.contract import GUI_FRAMEWORKS, find_contract_issues, find_gui_test_issues, find_symbol_issues
from app.tools.prompt_loader import render_prompt
from app.tools.python_env import NO_WINDOW, project_python, requirements_packages, venv_python
from app.tools.text import read_text_file

OUTPUT_LIMIT = 1500


def _tail(text: str, limit: int = OUTPUT_LIMIT) -> str:
    text = text.strip()
    return text if len(text) <= limit else "..." + text[-limit:]


def _child_env() -> dict[str, str]:
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env.pop("PYTHONHOME", None)
    env.pop("PYTHONPATH", None)
    # Checks and tests run without a screen or sound card: Pygame must not
    # open a window, and its banner must not hide the real test output.
    env["SDL_VIDEODRIVER"] = "dummy"
    env["SDL_AUDIODRIVER"] = "dummy"
    env["PYGAME_HIDE_SUPPORT_PROMPT"] = "1"
    return env


class ReviewerAgent:
    """Reviews the most recent build result and controls retries."""

    def __init__(self, llm: GroqClient, config: AppConfig) -> None:
        self.llm = llm
        self.config = config

    # -- helpers ---------------------------------------------------------

    def _run(self, args: list[str], cwd: Path, timeout: int, stdin: str = "") -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            args,
            cwd=cwd,
            capture_output=True,
            input=stdin,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
            env=_child_env(),
            creationflags=NO_WINDOW,
        )

    def _validate_python_file(self, path: Path) -> list[str]:
        try:
            compile(read_text_file(path), str(path), "exec")
        except SyntaxError as exc:
            return [f"Syntax error in {path.name}: {exc.msg} (line {exc.lineno})."]
        return []

    def _normalize_text_list(self, value: Any) -> list[str]:
        if not isinstance(value, list):
            return []
        normalized: list[str] = []
        for item in value:
            if isinstance(item, str) and item.strip():
                normalized.append(item.strip())
            elif isinstance(item, dict):
                message = item.get("message")
                if isinstance(message, str) and message.strip():
                    normalized.append(message.strip())
        return normalized

    def _prepare_environment(self, project_root: Path) -> list[str]:
        """Create .venv and install requirements when the project needs packages.

        The packages go into the project's own environment, never into the
        Python installed on the computer. Returns non-blocking warnings.
        """
        packages = requirements_packages(project_root)
        if not packages:
            return []

        venv_dir = project_root / ".venv"
        marker = venv_dir / ".requirements.sha256"
        digest = hashlib.sha256("\n".join(sorted(packages)).encode("utf-8")).hexdigest()
        if marker.is_file() and marker.read_text(encoding="utf-8").strip() == digest:
            return []

        try:
            if not venv_python(venv_dir).is_file():
                created = self._run([*self.config.python_cmd, "-m", "venv", str(venv_dir)], project_root, 180)
                if created.returncode != 0:
                    return [f"Could not create the project environment: {_tail(created.stderr)}"]
            installed = self._run(
                [str(venv_python(venv_dir)), "-m", "pip", "install", "--disable-pip-version-check", "-q", "-r", "requirements.txt"],
                project_root,
                300,
            )
        except subprocess.TimeoutExpired:
            return ["Installing the requirements took too long (non-blocking)."]
        except OSError as exc:
            return [f"Installing the requirements could not run (non-blocking): {exc}"]

        if installed.returncode != 0:
            return [f"pip install failed (non-blocking): {_tail(installed.stderr) or 'unknown error'}"]
        marker.write_text(digest, encoding="utf-8")
        return []

    def _python(self, project_root: Path) -> list[str]:
        return project_python(project_root, self.config.python_cmd)

    def _run_cli_help(self, project_root: Path) -> list[str]:
        """`python main.py --help` must print usage and exit with code 0."""
        try:
            completed = self._run([*self._python(project_root), "main.py", "--help"], project_root, 20)
        except subprocess.TimeoutExpired:
            return ["`python main.py --help` did not finish within 20 seconds (is it waiting for input?)."]
        except OSError as exc:
            return [f"The generated program could not be started: {exc}"]

        if completed.returncode != 0:
            return [f"`python main.py --help` exited with code {completed.returncode}: {_tail(completed.stderr) or 'no error output'}"]
        if "usage" not in completed.stdout.lower():
            return ["`python main.py --help` must print the argparse usage text."]
        return []

    def _run_import_check(self, project_root: Path) -> list[str]:
        """For windows and games: importing main.py must work and must not open the window."""
        try:
            completed = self._run(
                [*self._python(project_root), "-c", "import main; assert callable(main.main)"],
                project_root,
                20,
            )
        except subprocess.TimeoutExpired:
            return ["Importing main.py did not finish within 20 seconds: startup code must be inside main()."]
        except OSError as exc:
            return [f"The generated program could not be started: {exc}"]

        if completed.returncode != 0:
            return [f"Importing main.py failed: {_tail(completed.stderr) or 'no error output'}"]
        return []

    def _run_game_smoke(self, project_root: Path, seconds: float = 4.0) -> list[str]:
        """Pygame only: start the game without a screen for a few seconds.

        A crash at startup (a wrong font call, a typo in the drawing code)
        shows up here; a game still running after the wait is fine.
        """
        try:
            process = subprocess.Popen(
                [*self._python(project_root), "main.py"],
                cwd=project_root,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                stdin=subprocess.DEVNULL,
                env=_child_env(),
                creationflags=NO_WINDOW,
            )
        except OSError as exc:
            return [f"The game could not be started: {exc}"]
        try:
            _out, err = process.communicate(timeout=seconds)
        except subprocess.TimeoutExpired:
            process.kill()
            process.communicate()
            return []
        if process.returncode != 0:
            text = err.decode("utf-8", errors="replace")
            return [f"The game crashed right after starting: {_tail(text) or 'no error output'}"]
        return []

    def failing_tests(self, project_root: Path) -> list[str]:
        """The test failures of an existing project (empty when they pass)."""
        if not (project_root / "tests").is_dir():
            return []
        self._prepare_environment(project_root)
        return self._run_generated_tests(project_root)

    def _run_generated_tests(self, project_root: Path) -> list[str]:
        if not (project_root / "tests").is_dir():
            return []
        try:
            completed = self._run(
                [*self._python(project_root), "-m", "unittest", "discover", "-s", "tests"],
                project_root,
                60,
            )
        except subprocess.TimeoutExpired:
            return [
                "The generated tests did not finish within 60 seconds: a test is probably waiting for input "
                "or running the program loop; test plain functions only."
            ]
        except OSError as exc:
            return [f"The generated tests could not be started: {exc}"]

        output = f"{completed.stdout}\n{completed.stderr}"
        if completed.returncode != 0:
            return [f"Generated tests failed: {_tail(output) or 'no test output'}"]
        if "Ran 0 tests" in output:
            return ["tests/ contains no runnable test."]
        return []

    @staticmethod
    def _is_rate_limit_error(report: dict[str, Any]) -> bool:
        """Check if a review report failure was caused by a rate limit."""
        markers = ("429", "rate_limit_exceeded", "rate limit", "Rate limit")
        for issue in report.get("issues", []):
            if any(m in str(issue) for m in markers):
                return True
        summary = str(report.get("summary", ""))
        return any(m in summary for m in markers)

    # -- checks ----------------------------------------------------------

    def _local_validation(self, task: Task, builder_output: dict[str, Any], spec: dict[str, Any]) -> dict[str, Any]:
        issues: list[str] = []
        warnings: list[str] = []
        checked: list[str] = []
        project_root = self.config.generated_project_dir
        framework = str(spec.get("framework", "none")).lower()
        is_gui = framework in GUI_FRAMEWORKS

        if builder_output.get("builder_error"):
            if builder_output.get("service_error"):
                issues.append(f"AI service error, not a code problem: {builder_output['builder_error']}")
            else:
                issues.append(f"Builder error: {builder_output['builder_error']}")

        for relative_path in task.get("files", []):
            file_path = project_root / relative_path
            checked.append(relative_path)
            if not file_path.exists():
                issues.append(f"Missing expected file: {relative_path}")
            elif file_path.suffix == ".py" and relative_path != "main.py":
                issues.extend(self._validate_python_file(file_path))

        main_path = project_root / "main.py"
        if not main_path.exists():
            issues.append("Missing main.py.")
        else:
            checked.append("main.py")
            issues.extend(find_contract_issues(read_text_file(main_path), framework))
        if is_gui:
            for path in sorted(project_root.glob('*.py')):
                issues.extend(find_symbol_issues(read_text_file(path), path.name))

        # Running anything only makes sense once the code is valid.
        if not issues:
            warnings.extend(self._prepare_environment(project_root))
            if is_gui:
                issues.extend(self._run_import_check(project_root))
                if not issues and framework == "pygame":
                    issues.extend(self._run_game_smoke(project_root))
            else:
                issues.extend(self._run_cli_help(project_root))
            if not issues and (project_root / "tests").is_dir():
                checked.append("tests/")
                if is_gui:
                    for test_file in sorted((project_root / "tests").glob("*.py")):
                        issues.extend(find_gui_test_issues(read_text_file(test_file), f"tests/{test_file.name}"))
                if not issues:
                    issues.extend(self._run_generated_tests(project_root))

        status = "approved" if not issues else "retry"
        if issues:
            summary = "Il passo va rifatto."
        elif is_gui:
            summary = "Il codice è valido, main.py rispetta le regole, si carica senza errori e i test passano."
        else:
            summary = "Il codice è valido, main.py rispetta le regole, --help funziona e i test passano."
        return {
            "task_id": task["id"],
            "status": status,
            "summary": summary,
            "issues": issues,
            "warnings": warnings,
            "suggestions": [],
            "files_checked": list(dict.fromkeys(checked)),
        }

    def _model_review(self, task: Task, state: WorkflowState, local_report: dict[str, Any]) -> ReviewReport:
        prompt = render_prompt(
            "reviewer.txt",
            task_json=task,
            builder_output_json=state.get("last_builder_output", {}),
            validation_json=local_report,
            snapshot_json=self._snapshot(task),
        )
        answer = self.llm.generate_json(prompt, local_report)
        model_status = str(answer.get("status", "approved")).lower()
        model_issues = self._normalize_text_list(answer.get("issues"))
        suggestions = self._normalize_text_list(answer.get("suggestions"))

        report: ReviewReport = dict(local_report)  # type: ignore[assignment]
        report["summary"] = str(answer.get("summary") or local_report["summary"])
        report["suggestions"] = suggestions

        # The model's "retry" counts when it names concrete problems. On the
        # last attempt a project that passes every real check is approved and
        # the model's remarks are kept as suggestions, so an over-strict
        # opinion alone cannot make a working project fail.
        last_attempt = local_report["attempt"] >= self.config.max_task_retries
        if model_status == "retry" and model_issues and not last_attempt:
            report["status"] = "retry"
            report["issues"] = [f"Reviewer: {issue}" for issue in model_issues]
        else:
            report["status"] = "approved"
            report["suggestions"] = [*suggestions, *model_issues]
            if model_status == "retry" and model_issues:
                # Approved only because the attempts ran out: say so clearly.
                report["concerns"] = model_issues
        return report

    def _snapshot(self, task: Task) -> str:
        from app.tools.file_blocks import format_file_blocks
        from app.tools.filesystem import project_context

        # The files of this step whole (a cut file made the model believe the
        # code ended halfway), the others as an outline to save tokens.
        return format_file_blocks(project_context(self.config.generated_project_dir, list(task.get("files", []))))

    # -- node ------------------------------------------------------------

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

        # The scaffold and the docs step are judged by the real checks only:
        # asking the model there spends tokens for little gain.
        if local_report["status"] == "approved" and current_task.get("id") in ("task-1", "task-3"):
            review_report = local_report  # type: ignore[assignment]
        elif local_report["status"] == "retry":
            review_report: ReviewReport = local_report  # type: ignore[assignment]
        else:
            try:
                review_report = self._model_review(current_task, state, local_report)
            except RuntimeError as exc:
                review_report = dict(local_report)  # type: ignore[assignment]
                review_report["suggestions"] = [f"Model review unavailable: {exc}"]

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

        is_rate_limit = False

        if is_rate_limit:
            logs.append("Rate limit detected in review: waiting 10s before a single retry.")
            time.sleep(10)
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
