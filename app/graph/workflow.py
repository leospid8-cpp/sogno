"""LangGraph workflow."""

from __future__ import annotations

from typing import Any

from app.agents import BuilderAgent, PlannerAgent, RefinerAgent, ReviewerAgent, SpecAgent
from app.config import AppConfig
from app.llm import GroqClient
from app.state import WorkflowState
from app.tools.filesystem import reset_project_directory

try:
    from langgraph.graph import END, START, StateGraph

    HAS_LANGGRAPH = True
except ImportError:
    END = "__end__"
    START = "__start__"
    HAS_LANGGRAPH = False


class _SimpleCompiledWorkflow:
    """Small fallback executor used only when LangGraph is not installed."""

    def __init__(self, workflow: "SoftwareFactoryWorkflow") -> None:
        self.workflow = workflow

    def invoke(self, state: WorkflowState) -> WorkflowState:
        result = dict(state)
        result.update(self.workflow.run_spec(result))
        result.update(self.workflow.run_planner(result))

        while result.get("current_task_index", 0) < len(result.get("tasks", [])):
            result.update(self.workflow.run_builder(result))
            result.update(self.workflow.run_reviewer(result))
            route = self.workflow.route_after_review(result)
            if route == "end":
                break

        if not result.get("final_output"):
            result["final_output"] = {
                "status": "completed",
                "completed_tasks": len(result.get("tasks", [])),
                "generated_files": result.get("generated_files", []),
            }
        return result

    def invoke_refine(self, state: WorkflowState) -> WorkflowState:
        """Run a refinement cycle: refiner -> builder -> reviewer loop."""
        result = dict(state)
        result.update(self.workflow.run_refiner(result))

        while result.get("current_task_index", 0) < len(result.get("tasks", [])):
            result.update(self.workflow.run_builder(result))
            result.update(self.workflow.run_reviewer(result))
            route = self.workflow.route_after_review(result)
            if route == "end":
                break

        if not result.get("final_output"):
            result["final_output"] = {
                "status": "completed",
                "completed_tasks": len(result.get("tasks", [])),
                "generated_files": result.get("generated_files", []),
            }
        result["user_feedback"] = ""
        return result


class SoftwareFactoryWorkflow:
    """Composable workflow for the local software factory beta."""

    def __init__(self, config: AppConfig) -> None:
        self.config = config
        self.llm = GroqClient(config)
        self.spec_agent = SpecAgent(self.llm)
        self.planner_agent = PlannerAgent(self.llm)
        self.builder_agent = BuilderAgent(self.llm, config)
        self.reviewer_agent = ReviewerAgent(self.llm, config)
        self.refiner_agent = RefinerAgent(self.llm, check_tests=self.reviewer_agent.failing_tests)

    def run_spec(self, state: WorkflowState) -> dict[str, Any]:
        return self.spec_agent.run(state)

    def run_planner(self, state: WorkflowState) -> dict[str, Any]:
        return self.planner_agent.run(state)

    def run_builder(self, state: WorkflowState) -> dict[str, Any]:
        return self.builder_agent.run(state)

    def run_reviewer(self, state: WorkflowState) -> dict[str, Any]:
        return self.reviewer_agent.run(state)

    def run_refiner(self, state: WorkflowState) -> dict[str, Any]:
        return self.refiner_agent.run(state)

    def route_after_review(self, state: WorkflowState) -> str:
        if state.get("halt_reason"):
            return "end"
        if state.get("review_report", {}).get("status") == "retry":
            return "builder"
        if state.get("current_task_index", 0) >= len(state.get("tasks", [])):
            return "end"
        return "builder"

    def compile(self) -> Any:
        if not HAS_LANGGRAPH:
            return _SimpleCompiledWorkflow(self)

        graph = StateGraph(WorkflowState)
        graph.add_node("spec", self.run_spec)
        graph.add_node("planner", self.run_planner)
        graph.add_node("builder", self.run_builder)
        graph.add_node("reviewer", self.run_reviewer)

        graph.add_edge(START, "spec")
        graph.add_edge("spec", "planner")
        graph.add_edge("planner", "builder")
        graph.add_edge("builder", "reviewer")
        graph.add_conditional_edges(
            "reviewer",
            self.route_after_review,
            {"builder": "builder", "end": END},
        )
        return graph.compile()


def build_workflow(config: AppConfig) -> Any:
    """Build the compiled workflow application."""

    config.ensure_directories()
    reset_project_directory(config.generated_project_dir)
    return SoftwareFactoryWorkflow(config).compile()


def build_refine_workflow(config: AppConfig) -> Any:
    """Build a compiled workflow for refinement (no project reset)."""

    config.ensure_directories()
    workflow = SoftwareFactoryWorkflow(config)
    if not HAS_LANGGRAPH:
        return _SimpleCompiledWorkflow(workflow)

    graph = StateGraph(WorkflowState)
    graph.add_node("refiner", workflow.run_refiner)
    graph.add_node("builder", workflow.run_builder)
    graph.add_node("reviewer", workflow.run_reviewer)

    graph.add_edge(START, "refiner")
    graph.add_edge("refiner", "builder")
    graph.add_edge("builder", "reviewer")
    graph.add_conditional_edges(
        "reviewer",
        workflow.route_after_review,
        {"builder": "builder", "end": END},
    )
    return graph.compile()
