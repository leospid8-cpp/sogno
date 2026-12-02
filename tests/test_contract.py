"""Tests for the main.py contract, the reviewer's real checks and the step runner."""

from __future__ import annotations

import shutil
import tempfile
import unittest
from pathlib import Path

from app.agents.reviewer_agent import ReviewerAgent
from app.config import AppConfig
from app.llm import GroqClient
from app.runner import run_steps
from app.state import create_initial_state
from app.tools.contract import find_contract_issues
from app.tools.fallbacks import fallback_content
from app.tools.filesystem import project_files, read_project_snapshot

GOOD_CLI = '''import argparse


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="demo")
    parser.parse_args(argv)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
'''


class ContractTests(unittest.TestCase):
    def test_good_cli_has_no_issues(self) -> None:
        self.assertEqual(find_contract_issues(GOOD_CLI, "none"), [])

    def test_hello_world_is_rejected(self) -> None:
        issues = find_contract_issues('print("Hello")\n', "none")
        joined = " ".join(issues)
        self.assertIn("main()", joined)
        self.assertIn("argparse", joined)
        self.assertIn("__main__", joined)

    def test_main_without_argv_is_rejected(self) -> None:
        code = GOOD_CLI.replace("def main(argv=None)", "def main()").replace("parse_args(argv)", "parse_args()")
        self.assertTrue(any("argv" in issue for issue in find_contract_issues(code, "none")))

    def test_syntax_error_is_reported(self) -> None:
        self.assertIn("Syntax error", find_contract_issues("def (:\n", "none")[0])

    def test_gui_needs_framework_import_not_argparse(self) -> None:
        code = 'import tkinter as tk\n\n\ndef main():\n    return 0\n\n\nif __name__ == "__main__":\n    main()\n'
        self.assertEqual(find_contract_issues(code, "tkinter"), [])
        self.assertTrue(find_contract_issues(code, "pygame"))

    def test_fallback_mains_respect_the_contract(self) -> None:
        for framework in ("none", "tkinter", "pygame"):
            spec = {"goal": 'A "quoted" goal \\ with backslash', "framework": framework}
            self.assertEqual(find_contract_issues(fallback_content("main.py", spec), framework), [], framework)


class ReviewerChecksTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp())
        self.config = AppConfig(project_root=Path.cwd(), workspace_root=self.tmp, use_mock_llm=True)
        self.config.ensure_directories()
        self.root = self.config.generated_project_dir
        self.reviewer = ReviewerAgent(GroqClient(self.config), self.config)

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _review(self, files: dict[str, str]) -> dict:
        for name, content in files.items():
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8")
        task = {"id": "task-1", "files": list(files)}
        return self.reviewer._local_validation(task, {}, {"framework": "none"})

    def test_contract_breaking_main_is_sent_back(self) -> None:
        report = self._review({"main.py": 'print("Hello")\n'})
        self.assertEqual(report["status"], "retry")

    def test_failing_generated_test_is_sent_back(self) -> None:
        failing = "import unittest\n\n\nclass T(unittest.TestCase):\n    def test_x(self):\n        self.assertEqual(1, 2)\n"
        report = self._review({"main.py": GOOD_CLI, "tests/test_main.py": failing})
        self.assertEqual(report["status"], "retry")
        self.assertTrue(any("tests failed" in issue for issue in report["issues"]))

    def test_good_project_is_approved(self) -> None:
        passing = "import unittest\n\nimport main\n\n\nclass T(unittest.TestCase):\n    def test_run(self):\n        self.assertEqual(main.main([]), 0)\n"
        report = self._review({"main.py": GOOD_CLI, "tests/test_main.py": passing})
        self.assertEqual(report["status"], "approved", report["issues"])

    def test_model_retry_with_issues_is_respected_until_last_attempt(self) -> None:
        local = {"task_id": "task-1", "status": "approved", "summary": "ok", "issues": [], "warnings": [], "suggestions": [], "files_checked": [], "attempt": 1}
        self.reviewer.llm.generate_json = lambda prompt, fallback: {"status": "retry", "issues": ["The delete command is missing."]}
        report = self.reviewer._model_review({"id": "task-1"}, {}, dict(local))
        self.assertEqual(report["status"], "retry")
        self.assertIn("delete command", report["issues"][0])

        local["attempt"] = self.config.max_task_retries
        report = self.reviewer._model_review({"id": "task-1"}, {}, dict(local))
        self.assertEqual(report["status"], "approved")
        self.assertTrue(report["suggestions"])
        self.assertEqual(report["concerns"], ["The delete command is missing."])

    def test_snapshot_skips_environment_folders(self) -> None:
        (self.root / ".venv" / "Lib").mkdir(parents=True)
        (self.root / ".venv" / "Lib" / "x.py").write_text("x = 1\n", encoding="utf-8")
        (self.root / "main.py").write_text(GOOD_CLI, encoding="utf-8")
        self.assertEqual([p.name for p in project_files(self.root)], ["main.py"])
        self.assertEqual([item["path"] for item in read_project_snapshot(self.root)], ["main.py"])


class RunnerTests(unittest.TestCase):
    def test_steps_arrive_in_order_and_finish(self) -> None:
        tmp = Path(tempfile.mkdtemp())
        try:
            config = AppConfig(project_root=Path.cwd(), workspace_root=tmp, use_mock_llm=True)
            names = [name for name, _ in run_steps(config, create_initial_state("A tiny CLI that greets", config))]
            self.assertEqual(names[:3], ["spec", "planner", "builder"])
            self.assertEqual(names[-1], "done")
            self.assertEqual(names.count("reviewer"), 3)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_stop_request_ends_the_run(self) -> None:
        tmp = Path(tempfile.mkdtemp())
        try:
            config = AppConfig(project_root=Path.cwd(), workspace_root=tmp, use_mock_llm=True)
            steps = list(run_steps(config, create_initial_state("A tiny CLI", config), should_stop=lambda: True))
            self.assertEqual([name for name, _ in steps], ["spec", "stopped"])
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class ModelChoiceTests(unittest.TestCase):
    def test_keeps_available_model(self) -> None:
        from app.llm import choose_model

        self.assertEqual(choose_model("qwen/qwen3.8-27b", ["openai/gpt-oss-120b", "qwen/qwen3.8-27b"]), "qwen/qwen3.8-27b")

    def test_replaces_retired_model(self) -> None:
        from app.llm import choose_model

        self.assertEqual(choose_model("llama-3.3-70b-versatile", ["openai/gpt-oss-20b", "openai/gpt-oss-120b"]), "openai/gpt-oss-120b")

    def test_model_errors_are_recognised(self) -> None:
        from app.llm import _is_json_mode_error, _is_model_error

        self.assertTrue(_is_model_error(404, "{}"))
        self.assertTrue(_is_model_error(400, '{"error":{"message":"The model `x` has been decommissioned","code":"model_decommissioned"}}'))
        self.assertFalse(_is_model_error(400, '{"error":{"message":"bad request"}}'))
        self.assertTrue(_is_json_mode_error(400, '{"error":{"code":"json_validate_failed"}}'))


class GameCheckTests(unittest.TestCase):
    def test_chess_symbols_are_reported(self) -> None:
        from app.tools.contract import find_symbol_issues

        self.assertTrue(find_symbol_issues('PIECES = {"K": "\u2654"}\n', "main.py"))
        # The escape written in the source, not the symbol itself.
        self.assertTrue(find_symbol_issues('PIECES = {"K": "\\u265a"}\n', "main.py"))
        self.assertEqual(find_symbol_issues('label = "Re bianco: K"  # \u2654 in a comment\n', "main.py"), [])

    def test_game_crash_at_start_is_caught(self) -> None:
        tmp = Path(tempfile.mkdtemp())
        try:
            config = AppConfig(project_root=Path.cwd(), workspace_root=tmp, use_mock_llm=True)
            config.ensure_directories()
            root = config.generated_project_dir
            (root / "main.py").write_text("raise RuntimeError('boom at start')\n", encoding="utf-8")
            reviewer = ReviewerAgent(GroqClient(config), config)
            issues = reviewer._run_game_smoke(root, seconds=10)
            self.assertTrue(issues and "boom at start" in issues[0])
            (root / "main.py").write_text("import time\ntime.sleep(30)\n", encoding="utf-8")
            self.assertEqual(reviewer._run_game_smoke(root, seconds=1.5), [])
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
