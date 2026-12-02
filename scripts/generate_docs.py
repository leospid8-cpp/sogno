"""Generate the Mermaid architecture diagram inside README.md.

Scans app/agents/ for agent modules, builds a flowchart that shows the
spec -> planner -> builder -> reviewer pipeline with the retry loop,
and injects it between the <!-- DIAGRAM_START --> / <!-- DIAGRAM_END -->
markers in README.md.
"""

from __future__ import annotations

import re
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
AGENTS_DIR = PROJECT_ROOT / "app" / "agents"
README_PATH = PROJECT_ROOT / "README.md"

START_MARKER = "<!-- DIAGRAM_START -->"
END_MARKER = "<!-- DIAGRAM_END -->"

# Agents that participate in the main workflow pipeline, in order.
PIPELINE_AGENTS = [
    "spec_agent",
    "planner_agent",
    "builder_agent",
    "reviewer_agent",
]

# Agent that starts a second cycle when the user asks for changes.
REFINE_AGENT = "refiner_agent"

# Future agents to show as TODO placeholders.
TODO_AGENTS: list[str] = []


def discover_agent_files() -> list[str]:
    """Return sorted stem names of every *_agent.py in app/agents/."""
    return sorted(
        p.stem
        for p in AGENTS_DIR.glob("*_agent.py")
        if p.stem != "__init__"
    )


def _label(stem: str) -> str:
    """spec_agent -> SpecAgent."""
    return stem.replace("_agent", "").title() + "Agent"


def _file(stem: str) -> str:
    """spec_agent -> app/agents/spec_agent.py."""
    return f"app/agents/{stem}.py"


def build_mermaid(discovered: list[str]) -> str:
    """Build the full Mermaid flowchart source."""
    lines: list[str] = ["```mermaid", "flowchart TD"]

    # -- node definitions ------------------------------------------------
    lines.append("    START([idea utente])")
    for stem in PIPELINE_AGENTS:
        label = _label(stem)
        path = _file(stem)
        present = stem in discovered
        status = "" if present else " -- TODO"
        lines.append(f'    {stem}["{label}<br/><small>{path}</small>{status}"]')

    for stem in TODO_AGENTS:
        label = _label(stem)
        path = _file(stem)
        lines.append(f'    {stem}["{label}<br/><small>{path}</small> -- TODO"]:::todo')

    lines.append(f'    {REFINE_AGENT}["{_label(REFINE_AGENT)}<br/><small>{_file(REFINE_AGENT)}</small>"]')
    lines.append("    FEEDBACK([modifica richiesta])")
    lines.append("    END_OK([completato])")
    lines.append("    END_FAIL([halt: max retry])")

    # -- pipeline edges --------------------------------------------------
    lines.append("")
    lines.append("    START --> spec_agent")
    lines.append("    spec_agent --> planner_agent")
    lines.append("    planner_agent --> builder_agent")
    lines.append("    builder_agent --> reviewer_agent")

    # -- reviewer decision -----------------------------------------------
    lines.append("")
    lines.append('    reviewer_agent -- "approved" --> CHECK{altri task?}')
    lines.append('    CHECK -- "si" --> builder_agent')
    lines.append('    CHECK -- "no" --> END_OK')
    lines.append('    reviewer_agent -- "retry < 3" --> builder_agent')
    lines.append('    reviewer_agent -- "retry >= 3" --> END_FAIL')

    # -- refinement cycle -------------------------------------------------
    lines.append("")
    lines.append("    END_OK -.-> FEEDBACK")
    lines.append(f"    FEEDBACK --> {REFINE_AGENT}")
    lines.append(f"    {REFINE_AGENT} --> builder_agent")

    # -- extra discovered agents not in the pipeline ---------------------
    known = {*PIPELINE_AGENTS, *TODO_AGENTS, REFINE_AGENT}
    extras = [s for s in discovered if s not in known]
    for stem in extras:
        label = _label(stem)
        path = _file(stem)
        lines.append(f'    {stem}["{label}<br/><small>{path}</small>"]:::extra')

    # -- styles ----------------------------------------------------------
    lines.append("")
    lines.append("    classDef todo stroke-dasharray: 5 5,stroke:#999,color:#999;")
    lines.append("    classDef extra fill:#f0f0f0,stroke:#aaa;")
    lines.append("```")

    return "\n".join(lines)


def inject_diagram(readme_text: str, diagram: str) -> str:
    """Replace content between the two markers, or append a new section."""
    block = f"{START_MARKER}\n\n{diagram}\n\n{END_MARKER}"

    pattern = re.compile(
        re.escape(START_MARKER) + r".*?" + re.escape(END_MARKER),
        re.DOTALL,
    )

    if pattern.search(readme_text):
        return pattern.sub(block, readme_text)

    # Markers not yet present -- insert before "## Stack usata" if found,
    # otherwise append at the end.
    section = "\n\n## Diagramma architettura\n\n" + block + "\n"
    anchor = "## Stack usata"
    if anchor in readme_text:
        return readme_text.replace(anchor, section + "\n" + anchor)
    return readme_text.rstrip() + "\n" + section


def main() -> None:
    discovered = discover_agent_files()
    diagram = build_mermaid(discovered)
    readme = README_PATH.read_text(encoding="utf-8")
    updated = inject_diagram(readme, diagram)
    README_PATH.write_text(updated, encoding="utf-8")

    agent_list = ", ".join(discovered + TODO_AGENTS)
    print(f"Diagram updated in README.md with agents: {agent_list}")


if __name__ == "__main__":
    main()
