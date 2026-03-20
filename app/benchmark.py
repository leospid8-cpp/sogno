"""Local benchmark runner for the v2 minimal benchmark phase."""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import time
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.agents.builder_agent import _validate_python_syntax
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


def _expected_files_present(project_root: Path) -> bool:
    expected = ("main.py", "README.md", "tests/test_main.py")
    return all((project_root / relative_path).exists() for relative_path in expected)


def _main_function_present(project_root: Path) -> bool:
    main_path = project_root / "main.py"
    if not main_path.exists():
        return False
    return _validate_python_syntax(read_text_file(main_path), str(main_path))


def _help_smoke_ok(project_root: Path) -> bool:
    main_path = project_root / "main.py"
    if not main_path.exists():
        return False

    try:
        completed = subprocess.run(
            [sys.executable, "main.py", "--help"],
            cwd=project_root,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=20,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False

    output = f"{completed.stdout}\n{completed.stderr}".lower()
    return completed.returncode == 0 and "usage" in output


def _tests_ok(project_root: Path) -> bool:
    tests_path = project_root / "tests" / "test_main.py"
    if not tests_path.exists():
        return False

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
    except (OSError, subprocess.TimeoutExpired):
        return False

    return completed.returncode == 0


def build_quality_score(project_root: Path) -> dict[str, bool]:
    """Compute a small deterministic quality score for one benchmark case."""

    return {
        "main_function_present": _main_function_present(project_root),
        "help_smoke_ok": _help_smoke_ok(project_root),
        "tests_ok": _tests_ok(project_root),
        "expected_files_present": _expected_files_present(project_root),
    }


def build_benchmark_summary(results: list[dict[str, Any]], model_used: str) -> dict[str, Any]:
    """Aggregate a lightweight final benchmark summary."""

    total_completed = sum(1 for item in results if item.get("status") == "completed")
    total_failed = sum(1 for item in results if item.get("status") != "completed")
    durations = [float(item.get("duration_seconds", 0.0)) for item in results]
    average_duration_seconds = round(sum(durations) / len(durations), 3) if durations else 0.0
    return {
        "total_completed": total_completed,
        "total_failed": total_failed,
        "average_duration_seconds": average_duration_seconds,
        "model_used": model_used,
    }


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
    quality_score = build_quality_score(case_config.generated_project_dir)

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
        "quality_score": quality_score,
        "workspace_dir": str(case_config.generated_project_dir),
        "duration_seconds": duration_seconds,
        "error": error,
    }


def _benchmark_results_dir(project_root: Path) -> Path:
    """Return the benchmark results directory."""

    results_dir = project_root / "workspace" / "benchmark_results"
    results_dir.mkdir(parents=True, exist_ok=True)
    return results_dir


def _benchmark_history_dir(project_root: Path) -> Path:
    """Return the benchmark history directory."""

    history_dir = _benchmark_results_dir(project_root) / "history"
    history_dir.mkdir(parents=True, exist_ok=True)
    return history_dir


def _build_report_timestamp() -> str:
    """Return an ISO-8601 UTC timestamp for benchmark reports."""

    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _build_history_filename(timestamp: str) -> str:
    """Convert an ISO timestamp into a filesystem-safe benchmark report name."""

    safe_timestamp = timestamp.replace(":", "").replace("-", "")
    safe_timestamp = safe_timestamp.replace(".000000", "").replace("T", "T")
    return f"benchmark_{safe_timestamp}.json"


def _prepare_report(report: dict[str, Any]) -> dict[str, Any]:
    """Ensure the benchmark report includes stable metadata required by the history log."""

    prepared = dict(report)
    prepared.setdefault("timestamp", _build_report_timestamp())
    prepared.setdefault("summary", {})
    return prepared


def write_benchmark_case_report(project_root: Path, case_report: dict[str, Any]) -> Path:
    """Persist one detailed benchmark case report."""

    results_dir = _benchmark_results_dir(project_root)
    case_id = str(case_report.get("id", "benchmark_case"))
    case_path = results_dir / f"{case_id}.json"
    case_path.write_text(json.dumps(case_report, indent=2, ensure_ascii=True), encoding="utf-8")
    return case_path


def _write_history_index(history_dir: Path, report: dict[str, Any], history_path: Path) -> Path:
    """Append a compact entry to the benchmark history index."""

    index_path = history_dir / "index.json"
    if index_path.exists():
        raw_entries = json.loads(index_path.read_text(encoding="utf-8"))
        entries = raw_entries if isinstance(raw_entries, list) else []
    else:
        entries = []

    entry = {
        "timestamp": report.get("timestamp", ""),
        "model": report.get("model", ""),
        "summary": report.get("summary", {}),
        "case_count": report.get("case_count", 0),
        "history_file": history_path.name,
    }
    entries.insert(0, entry)
    index_path.write_text(json.dumps(entries, indent=2, ensure_ascii=True), encoding="utf-8")
    return index_path


def write_benchmark_report(project_root: Path, report: dict[str, Any]) -> Path:
    """Persist latest, historical, and per-case benchmark reports under workspace."""

    prepared_report = _prepare_report(report)
    results_dir = _benchmark_results_dir(project_root)
    for case_report in prepared_report.get("results", []):
        if isinstance(case_report, dict):
            write_benchmark_case_report(project_root, case_report)

    report_path = results_dir / "latest.json"
    report_path.write_text(json.dumps(prepared_report, indent=2, ensure_ascii=True), encoding="utf-8")

    history_dir = _benchmark_history_dir(project_root)
    history_path = history_dir / _build_history_filename(str(prepared_report.get("timestamp", "")))
    history_path.write_text(json.dumps(prepared_report, indent=2, ensure_ascii=True), encoding="utf-8")
    _write_history_index(history_dir, prepared_report, history_path)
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
        "timestamp": _build_report_timestamp(),
        "case_count": len(results),
        "use_mock_llm": base_config.use_mock_llm,
        "model": base_config.groq_model,
        "summary": build_benchmark_summary(results, base_config.groq_model),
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
