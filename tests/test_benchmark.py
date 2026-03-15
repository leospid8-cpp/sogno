from __future__ import annotations

import json
import shutil
import unittest
from pathlib import Path

from app.benchmark import load_benchmark_cases, run_benchmark_case, write_benchmark_report
from app.config import AppConfig


class BenchmarkTests(unittest.TestCase):
    def test_benchmark_dataset_contains_at_least_five_cases(self) -> None:
        cases = load_benchmark_cases(Path.cwd())
        self.assertGreaterEqual(len(cases), 5)

    def test_benchmark_case_collects_required_fields(self) -> None:
        case_id = "benchmark_test_case"
        workspace_root = Path.cwd() / "workspace" / "benchmark_runs" / case_id
        if workspace_root.exists():
            shutil.rmtree(workspace_root)

        try:
            config = AppConfig(
                project_root=Path.cwd(),
                workspace_root=Path.cwd() / "workspace",
                use_mock_llm=True,
            )
            result = run_benchmark_case(
                config,
                case_id=case_id,
                idea="crea un piccolo CLI per registrare spese e mostrare il totale",
            )
            self.assertIn("status", result)
            self.assertIn("halt_reason", result)
            self.assertIn("generated_files", result)
            self.assertIn("spec", result)
            self.assertIn("tasks", result)
            self.assertIn("review_report", result)
            self.assertIn("final_output", result)
            self.assertIn("logs", result)
            self.assertIn("current_task_index", result)
            self.assertIn("last_builder_output", result)
            self.assertIn("reviewer_issues", result)
            self.assertIn("failed_task", result)
            self.assertIsInstance(result["generated_files"], list)
        finally:
            if workspace_root.exists():
                shutil.rmtree(workspace_root)

    def test_benchmark_report_is_written(self) -> None:
        report = {
            "benchmark_name": "software-factory-beta-v2-minimal",
            "case_count": 1,
            "use_mock_llm": True,
            "model": "qwen2.5-coder:3b",
            "results": [
                {
                    "id": "sample_case",
                    "idea": "sample idea",
                    "status": "completed",
                    "halt_reason": "",
                    "generated_files": [],
                }
            ],
        }
        report_path = write_benchmark_report(Path.cwd(), report)
        case_path = Path.cwd() / "workspace" / "benchmark_results" / "sample_case.json"
        try:
            loaded = json.loads(report_path.read_text(encoding="utf-8"))
            self.assertEqual(loaded["benchmark_name"], report["benchmark_name"])
            self.assertEqual(loaded["model"], report["model"])
            self.assertTrue(case_path.exists())
        finally:
            if report_path.exists():
                report_path.unlink()
            if case_path.exists():
                case_path.unlink()


if __name__ == "__main__":
    unittest.main()
