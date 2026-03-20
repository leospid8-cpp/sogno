"""Workflow state definitions."""

from __future__ import annotations

from typing import Any, TypedDict

from app.config import AppConfig


class Task(TypedDict, total=False):
    id: str
    title: str
    description: str
    acceptance_criteria: list[str]
    files: list[str]
    status: str
    attempts: int


class ReviewReport(TypedDict, total=False):
    task_id: str
    status: str
    attempt: int
    summary: str
    issues: list[str]
    suggestions: list[str]
    files_checked: list[str]


class WorkflowState(TypedDict, total=False):
    idea: str
    spec: dict[str, Any]
    tasks: list[Task]
    current_task_index: int
    attempt_count: int
    generated_files: list[str]
    workspace_dir: str
    logs: list[str]
    last_builder_output: dict[str, Any]
    review_report: ReviewReport
    halt_reason: str
    final_output: dict[str, Any]
    user_feedback: str


def create_initial_state(idea: str, config: AppConfig) -> WorkflowState:
    """Create the initial workflow payload."""

    return WorkflowState(
        idea=idea.strip(),
        spec={},
        tasks=[],
        current_task_index=0,
        attempt_count=0,
        generated_files=[],
        workspace_dir=str(config.generated_project_dir),
        logs=[],
        last_builder_output={},
        review_report={},
        halt_reason="",
        final_output={},
        user_feedback="",
    )
