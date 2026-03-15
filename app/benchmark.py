"""Local benchmark runner for the v2 minimal benchmark phase."""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from dataclasses import replace
from pathlib import Path
from typing import Any

from app.config import AppConfig
from app.graph.workflow import build_workflow
from app.state import create_initial_state
from app.tools.text import read_text_file


def _slugify(value: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9]+", "_", value.strip().lower()).strip("_")
    return cleaned or "benchmark_case"


def load_benchmark_cases(project_root: Path) -> list[dict[str, str]]:
    """Load benchmark ideas from the local benchmark dataset."""

    path = project_root / "app" / "benchmarks" / "cases.json"
    raw = json.loads(read_text_file(path))
    if not isinstance(raw, list):
        raise ValueError("Benchmark dataset must be a JSON list.")

    cases: list[dict[str, str]] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        idea = str(item.get("idea", "")).strip()
        case_id = str(item.get("id", "")).strip() or _slugify(idea)
        if not idea:
            continue
        cases.append({"id": case_id, "idea": idea})
    return cases


def run_benchmark_case(base_config: AppConfig, case_id: str, idea: str) -> dict[str, Any]:
    """Run one benchmark case in an isolated workspace."""

    workspace_root = base_config.project_root / "workspace" / "benchmark_runs" / case_id
    case_config = replace(base_config, workspace_root=workspace_root)
    app = build_workflow(case_config)
    state = create_initial_state(idea, case_config)

    started = time.perf_counter()
    try:
        result = app.invoke(state)
        error = ""
    except Exception as exc:
        result = {}
        error = str(exc)
    duration_seconds = round(time.perf_counter() - started, 3)

    final_output = result.get("final_output", {}) if result else {}
    status = (
        final_output.get("status")
        or ("failed" if error else "unknown")
    )
    halt_reason = result.get("halt_reason", "") if result else ""
    if error and not halt_reason:
        halt_reason = error
    tasks = result.get("tasks", []) if result else []
    current_task_index = result.get("current_task_index", 0) if result else 0
    failed_task = final_output.get("failed_task", "") if final_output else ""
    if not failed_task and tasks and current_task_index < len(tasks) and halt_reason:
        task = tasks[current_task_index]
        if isinstance(task, dict):
            failed_task = str(task.get("id", ""))
    review_report = result.get("review_report", {}) if result else {}

    return {
        "id": case_id,
        "idea": idea,
        "status": status,
        "spec": result.get("spec", {}) if result else {},
        "tasks": tasks,
        "review_report": review_report,
        "final_output": final_output,
        "logs": result.get("logs", []) if result else [],
        "current_task_index": current_task_index,
        "halt_reason": halt_reason,
        "generated_files": result.get("generated_files", []) if result else [],
        "last_builder_output": result.get("last_builder_output", {}) if result else {},
        "reviewer_issues": review_report.get("issues", []) if isinstance(review_report, dict) else [],
        "failed_task": failed_task,
        "workspace_dir": str(case_config.generated_project_dir),
        "duration_seconds": duration_seconds,
        "error": error,
    }


def _benchmark_results_dir(project_root: Path) -> Path:
    """Return the benchmark results directory."""

    results_dir = project_root / "workspace" / "benchmark_results"
    results_dir.mkdir(parents=True, exist_ok=True)
    return results_dir


def write_benchmark_case_report(project_root: Path, case_report: dict[str, Any]) -> Path:
    """Persist one detailed benchmark case report."""

    results_dir = _benchmark_results_dir(project_root)
    case_id = str(case_report.get("id", "benchmark_case"))
    case_path = results_dir / f"{case_id}.json"
    case_path.write_text(json.dumps(case_report, indent=2, ensure_ascii=True), encoding="utf-8")
    return case_path


def write_benchmark_report(project_root: Path, report: dict[str, Any]) -> Path:
    """Persist the latest benchmark report and per-case reports under workspace."""

    results_dir = _benchmark_results_dir(project_root)
    for case_report in report.get("results", []):
        if isinstance(case_report, dict):
            write_benchmark_case_report(project_root, case_report)
    results_dir = project_root / "workspace" / "benchmark_results"
    report_path = results_dir / "latest.json"
    report_path.write_text(json.dumps(report, indent=2, ensure_ascii=True), encoding="utf-8")
    return report_path


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run the local software-factory-beta benchmark suite.")
    parser.add_argument(
        "--mock",
        action="store_true",
        help="Use the deterministic mock LLM for all benchmark cases.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    base_config = AppConfig.from_env()
    if args.mock:
        base_config.use_mock_llm = True

    cases = load_benchmark_cases(base_config.project_root)
    results = [run_benchmark_case(base_config, case["id"], case["idea"]) for case in cases]
    report = {
        "benchmark_name": "software-factory-beta-v2-minimal",
        "case_count": len(results),
        "use_mock_llm": base_config.use_mock_llm,
        "model": base_config.ollama_model,
        "results": results,
    }
    report_path = write_benchmark_report(base_config.project_root, report)
    output = {**report, "report_path": str(report_path)}
    print(json.dumps(output, indent=2, ensure_ascii=True))

    if any(item["status"] != "completed" for item in results):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
