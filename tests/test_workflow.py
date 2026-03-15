"""Minimal workflow tests."""

from __future__ import annotations

import shutil
import unittest
from pathlib import Path

from app.agents.builder_agent import (
    _contains_out_of_scope_persistence,
    _apply_known_main_fixes,
    _is_main_contract_valid,
    _is_test_contract_valid,
    _main_file_content,
)
from app.agents.planner_agent import build_fallback_tasks, normalize_planner_tasks
from app.agents.spec_agent import normalize_spec
from app.config import AppConfig
from app.graph.workflow import build_workflow
from app.state import create_initial_state


class WorkflowTests(unittest.TestCase):
    def test_persistence_markers_are_flagged_as_out_of_scope(self) -> None:
        content = 'TASKS_FILE = "tasks.txt"\nprint("saved to file")\n'
        self.assertTrue(_contains_out_of_scope_persistence(content))

    def test_known_argparse_fix_rewrites_add_subparser(self) -> None:
        raw = 'books_parser = subparsers.add_subparser("books", help="Books command")'
        fixed = _apply_known_main_fixes(raw)
        self.assertIn('add_parser("books"', fixed)
        self.assertNotIn("add_subparser", fixed)

    def test_domain_fallback_main_for_books_is_stable_and_domain_specific(self) -> None:
        content = _main_file_content("create a small cli to manage books", include_help_text=True)
        self.assertTrue(_is_main_contract_valid(content))
        self.assertIn('add_parser("add"', content)
        self.assertIn('add_parser("list"', content)
        self.assertIn('add_parser("remove"', content)
        self.assertIn("book", content.lower())

    def test_test_contract_validator_rejects_domain_stateful_tests(self) -> None:
        content = """import subprocess
import sys
import unittest
import main as generated_main

class MainTests(unittest.TestCase):
    def test_complete_task(self) -> None:
        generated_main.main(["complete", "Write report"])
"""
        self.assertFalse(_is_test_contract_valid(content))

    def test_spec_normalization_restricts_unsupported_scope(self) -> None:
        raw_spec = {
            "project_name": "book_manager",
            "goal": "Build a CLI with pip install, sqlite storage and web dashboard",
            "target_user": "Power users",
            "project_type": "python_cli",
            "core_features": [
                "Add books from the command line",
                "Store books in a database",
                "Expose a web admin panel",
            ],
            "constraints": [
                "Ship as a pip package",
                "Use sqlite for persistence",
            ],
            "out_of_scope": [
                "none",
            ],
            "acceptance_summary": [
                "Users can install it via pip",
                "Database persists all records",
            ],
        }

        normalized = normalize_spec(raw_spec, "create a small books cli")
        self.assertEqual(normalized["project_type"], "python_cli")
        self.assertIn("No packaging or install workflow is required", normalized["constraints"])
        self.assertIn("External databases", normalized["out_of_scope"])
        self.assertTrue(all("database" not in item.lower() for item in normalized["core_features"]))
        self.assertTrue(all("pip" not in item.lower() for item in normalized["acceptance_summary"]))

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
