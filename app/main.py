"""CLI entrypoint."""

from __future__ import annotations

import argparse
import json
import sys

from app.config import AppConfig
from app.graph.workflow import build_workflow
from app.state import create_initial_state


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run the local software-factory-beta workflow.")
    parser.add_argument("idea", help="Software idea to transform into spec, tasks, code and review.")
    parser.add_argument(
        "--mock",
        action="store_true",
        help="Use a deterministic mock LLM instead of Ollama.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    config = AppConfig.from_env()
    if args.mock:
        config.use_mock_llm = True

    app = build_workflow(config)
    initial_state = create_initial_state(args.idea, config)

    try:
        result = app.invoke(initial_state)
    except Exception as exc:
        print(f"Workflow execution failed: {exc}", file=sys.stderr)
        return 1

    output = {
        "spec": result.get("spec", {}),
        "tasks": result.get("tasks", []),
        "review_report": result.get("review_report", {}),
        "generated_files": result.get("generated_files", []),
        "workspace_dir": result.get("workspace_dir", ""),
        "halt_reason": result.get("halt_reason", ""),
        "final_output": result.get("final_output", {}),
    }
    print(json.dumps(output, indent=2, ensure_ascii=True))
    return 0 if not result.get("halt_reason") else 1


if __name__ == "__main__":
    raise SystemExit(main())
