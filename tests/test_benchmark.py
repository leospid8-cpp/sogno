from __future__ import annotations

import json
import shutil
import unittest
from pathlib import Path

from app.benchmark import (
    build_benchmark_summary,
    load_benchmark_cases,
    run_benchmark_case,
    write_benchmark_report,
)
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
            self.assertIn("quality_score", result)
            self.assertIn("main_function_present", result["quality_score"])
            self.assertIn("help_smoke_ok", result["quality_score"])
            self.assertIn("tests_ok", result["quality_score"])
            self.assertIn("expected_files_present", result["quality_score"])
            self.assertIsInstance(result["generated_files"], list)
        finally:
            if workspace_root.exists():
                shutil.rmtree(workspace_root)

    def test_benchmark_summary_contains_quality_rollup_fields(self) -> None:
        summary = build_benchmark_summary(
            [
                {"status": "completed", "duration_seconds": 1.2},
                {"status": "failed", "duration_seconds": 2.8},
            ],
            model_used="qwen2.5-coder:3b",
        )
        self.assertEqual(summary["total_completed"], 1)
        self.assertEqual(summary["total_failed"], 1)
        self.assertEqual(summary["average_duration_seconds"], 2.0)
        self.assertEqual(summary["model_used"], "qwen2.5-coder:3b")

    def test_benchmark_report_is_written(self) -> None:
        report = {
            "benchmark_name": "software-factory-beta-v2-minimal",
            "timestamp": "2026-03-15T10:00:00Z",
            "case_count": 1,
            "use_mock_llm": True,
            "model": "qwen2.5-coder:3b",
            "summary": {
                "total_completed": 1,
                "total_failed": 0,
                "average_duration_seconds": 0.5,
                "model_used": "qwen2.5-coder:3b",
            },
            "results": [
                {
                    "id": "sample_case",
                    "idea": "sample idea",
                    "status": "completed",
                    "halt_reason": "",
                    "generated_files": [],
                    "quality_score": {
                        "main_function_present": True,
                        "help_smoke_ok": True,
                        "tests_ok": True,
                        "expected_files_present": True,
                    },
                }
            ],
        }
        project_root = Path.cwd() / "workspace" / "test_benchmark_report"
        if project_root.exists():
            shutil.rmtree(project_root)

        try:
            report_path = write_benchmark_report(project_root, report)
            case_path = project_root / "workspace" / "benchmark_results" / "sample_case.json"
            history_dir = project_root / "workspace" / "benchmark_results" / "history"
            history_path = history_dir / "benchmark_20260315T100000Z.json"
            index_path = history_dir / "index.json"

            loaded = json.loads(report_path.read_text(encoding="utf-8"))
            self.assertEqual(loaded["benchmark_name"], report["benchmark_name"])
            self.assertEqual(loaded["timestamp"], report["timestamp"])
            self.assertEqual(loaded["model"], report["model"])
            self.assertEqual(loaded["summary"]["model_used"], report["summary"]["model_used"])
            self.assertTrue(case_path.exists())
            self.assertTrue(history_path.exists())
            self.assertTrue(index_path.exists())

            index = json.loads(index_path.read_text(encoding="utf-8"))
            self.assertIsInstance(index, list)
            self.assertGreaterEqual(len(index), 1)
            self.assertEqual(index[0]["timestamp"], report["timestamp"])
            self.assertEqual(index[0]["model"], report["model"])
            self.assertEqual(index[0]["history_file"], history_path.name)
        finally:
            if project_root.exists():
                shutil.rmtree(project_root)


if __name__ == "__main__":
    unittest.main()
