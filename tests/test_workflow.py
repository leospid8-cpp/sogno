"""Minimal workflow tests."""

from __future__ import annotations

import shutil
import unittest
from pathlib import Path

from app.agents.builder_agent import _is_main_contract_valid, _is_test_contract_valid
from app.agents.planner_agent import build_fallback_tasks, normalize_planner_tasks
from app.config import AppConfig
from app.graph.workflow import build_workflow
from app.state import create_initial_state


class WorkflowTests(unittest.TestCase):
    def test_main_contract_validator_accepts_stable_contract(self) -> None:
        content = """import argparse

def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.parse_args(argv)
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
"""
        self.assertTrue(_is_main_contract_valid(content))

    def test_test_contract_validator_rejects_legacy_helper_contract(self) -> None:
        content = """import unittest
from main import build_message, main
"""
        self.assertFalse(_is_test_contract_valid(content))

    def test_planner_normalization_replaces_unsupported_files_with_fallback(self) -> None:
        raw_tasks = [
            {
                "id": "task-1",
                "title": "Create library modules",
                "description": "Split the project into multiple files.",
                "acceptance_criteria": ["libro.py exists"],
                "files": ["libro.py", "biblioteca.py"],
                "status": "pending",
                "attempts": 0,
            }
        ]

        self.assertEqual(normalize_planner_tasks(raw_tasks), build_fallback_tasks())

    def test_end_to_end_mock_workflow_generates_files_and_review(self) -> None:
        workspace_root = Path.cwd() / "workspace" / "test_run_workflow"
        if workspace_root.exists():
            shutil.rmtree(workspace_root)

        try:
            config = AppConfig(
                project_root=Path.cwd(),
                workspace_root=workspace_root,
                use_mock_llm=True,
            )
            app = build_workflow(config)

            result = app.invoke(
                create_initial_state("Create a tiny CLI to print tagged notes", config)
            )

            generated_root = workspace_root / "generated_project"
            self.assertTrue((generated_root / "main.py").exists())
            self.assertTrue((generated_root / "README.md").exists())
            self.assertTrue((generated_root / "tests" / "test_main.py").exists())
            self.assertEqual(result["review_report"]["status"], "approved")
            self.assertEqual(result["final_output"]["status"], "completed")
            self.assertGreaterEqual(len(result["tasks"]), 3)
            self.assertIn("main.py", result["generated_files"])
        finally:
            if workspace_root.exists():
                shutil.rmtree(workspace_root)


if __name__ == "__main__":
    unittest.main()
