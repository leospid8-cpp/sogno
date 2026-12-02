"""Run the workflow one step at a time, for interfaces that show progress."""

from __future__ import annotations

from typing import Any, Callable, Iterator

from app.config import AppConfig
from app.graph.workflow import build_refine_workflow, build_workflow
from app.state import WorkflowState

RECURSION_LIMIT = 100


def _steps_without_langgraph(app: Any, state: dict[str, Any], refine: bool) -> Iterator[tuple[str, dict[str, Any]]]:
    workflow = app.workflow
    first = [("refiner", workflow.run_refiner)] if refine else [("spec", workflow.run_spec), ("planner", workflow.run_planner)]
    for name, node in first:
        update = node(state)
        state.update(update)
        yield name, update
    while state.get("current_task_index", 0) < len(state.get("tasks", [])):
        for name, node in (("builder", workflow.run_builder), ("reviewer", workflow.run_reviewer)):
            update = node(state)
            state.update(update)
            yield name, update
        if workflow.route_after_review(state) == "end":
            break


def run_steps(
    config: AppConfig,
    state: WorkflowState,
    refine: bool = False,
    should_stop: Callable[[], bool] | None = None,
) -> Iterator[tuple[str, dict[str, Any]]]:
    """Yield (node_name, full_state) after every agent step.

    ``refine=False`` starts a new project (the folder is emptied first);
    ``refine=True`` applies ``state["user_feedback"]`` to the existing project.
    The run stops between two steps when ``should_stop()`` returns True.
    """
    app = build_refine_workflow(config) if refine else build_workflow(config)
    current: dict[str, Any] = dict(state)

    if hasattr(app, "stream"):
        updates = (
            (name, update)
            for chunk in app.stream(current, {"recursion_limit": RECURSION_LIMIT}, stream_mode="updates")
            for name, update in chunk.items()
        )
    else:
        updates = _steps_without_langgraph(app, dict(current), refine)

    for name, update in updates:
        current.update(update or {})
        yield name, dict(current)
        if should_stop and should_stop():
            current["halt_reason"] = "Stopped by the user."
            yield "stopped", dict(current)
            return

    if not current.get("final_output") and not current.get("halt_reason"):
        current["final_output"] = {
            "status": "completed",
            "completed_tasks": len(current.get("tasks", [])),
            "generated_files": current.get("generated_files", []),
        }
    if refine:
        current["user_feedback"] = ""
    yield "done", dict(current)
