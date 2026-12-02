"""Minimal workflow tests."""

from __future__ import annotations

import shutil
import unittest
from pathlib import Path

from app.agents.builder_agent import (
    _apply_known_main_fixes,
    _validate_python_syntax,
)
from app.agents.planner_agent import build_fallback_tasks, normalize_planner_tasks
from app.agents.spec_agent import normalize_spec
from app.config import AppConfig
from app.graph.workflow import build_workflow
from app.state import create_initial_state


class WorkflowTests(unittest.TestCase):
    def test_known_argparse_fix_rewrites_add_subparser(self) -> None:
        raw = 'books_parser = subparsers.add_subparser("books", help="Books command")'
        fixed = _apply_known_main_fixes(raw)
        self.assertIn('add_parser("books"', fixed)
        self.assertNotIn("add_subparser", fixed)

    def test_validate_python_syntax_accepts_valid_code(self) -> None:
        self.assertTrue(_validate_python_syntax("x = 1\n", "test.py"))

    def test_validate_python_syntax_rejects_invalid_code(self) -> None:
        self.assertFalse(_validate_python_syntax("def (:\n", "test.py"))

    def test_spec_normalization_preserves_features_and_infers_fields(self) -> None:
        raw_spec = {
            "project_name": "book_manager",
            "goal": "Build a CLI with sqlite storage and web dashboard",
            "target_user": "Power users",
            "language": "python",
            "framework": "flask",
            "file_structure": ["main.py", "models.py", "templates/index.html"],
            "core_features": [
                "Add books from the command line",
                "Store books in a database",
                "Expose a web admin panel",
            ],
            "constraints": [
                "Use sqlite for persistence",
            ],
            "out_of_scope": [],
            "acceptance_summary": [
                "Database persists all records",
            ],
        }

        normalized = normalize_spec(raw_spec, "create a books cli with web dashboard")
        self.assertEqual(normalized["language"], "python")
        # The beta only builds what it can verify: Flask becomes a command line tool.
        self.assertEqual(normalized["framework"], "none")
        self.assertTrue(any("flask" in item for item in normalized["out_of_scope"]))
        self.assertNotIn("templates/index.html", normalized["file_structure"])
        self.assertIn("tests/test_main.py", normalized["file_structure"])
        self.assertEqual(len(normalized["core_features"]), 3)
        self.assertIn("Store books in a database", normalized["core_features"])
        self.assertIn("Expose a web admin panel", normalized["core_features"])
        self.assertIn("main.py", normalized["file_structure"])
        self.assertIn("language", normalized)
        self.assertIn("framework", normalized)
        self.assertIn("file_structure", normalized)

    def test_planner_normalization_uses_fallback_for_empty_tasks(self) -> None:
        self.assertEqual(normalize_planner_tasks([]), build_fallback_tasks())
        self.assertEqual(normalize_planner_tasks("invalid"), build_fallback_tasks())

    def test_planner_distributes_file_structure(self) -> None:
        file_structure = ["main.py", "requirements.txt", "game.py", "player.py", "README.md"]
        tasks = build_fallback_tasks(file_structure)
        self.assertEqual(tasks[0]["files"], ["main.py", "game.py", "player.py", "requirements.txt"])
        self.assertEqual(tasks[1]["files"], ["game.py", "player.py", "main.py"])
        self.assertIn("README.md", tasks[2]["files"])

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
            self.assertEqual(result["review_report"]["status"], "approved")
            self.assertEqual(result["final_output"]["status"], "completed")
            self.assertGreaterEqual(len(result["tasks"]), 3)
            self.assertIn("main.py", result["generated_files"])
        finally:
            if workspace_root.exists():
                shutil.rmtree(workspace_root)


if __name__ == "__main__":
    unittest.main()
