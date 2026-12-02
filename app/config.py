"""Runtime configuration."""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass, field
from pathlib import Path

# Groq shut down llama-3.3-70b-versatile for free accounts on 16 August 2026
# and suggests openai/gpt-oss-120b (console.groq.com/docs/deprecations).
DEFAULT_MODEL = "openai/gpt-oss-120b"


def _load_dotenv() -> None:
    """Load .env file from project root into os.environ (no external deps)."""
    env_path = Path(__file__).resolve().parent.parent / ".env"
    if not env_path.is_file():
        return
    with open(env_path, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, value = line.partition("=")
            key, value = key.strip(), value.strip()
            if value and value[0] == value[-1] and value[0] in ("'", '"'):
                value = value[1:-1]
            os.environ.setdefault(key, value)


_load_dotenv()


@dataclass(slots=True)
class AppConfig:
    """Runtime settings for the local beta."""

    project_root: Path
    groq_model: str = DEFAULT_MODEL
    request_timeout: int = 240
    max_task_retries: int = 3
    workspace_root: Path | None = None
    generated_project_name: str = "generated_project"
    use_mock_llm: bool = False
    api_key: str = ""
    api_keys: list[str] = field(default_factory=list)  # backup keys, tried in order
    fallback_models: list[str] = field(default_factory=list)  # models with their own daily quota
    python_cmd: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.project_root = Path(self.project_root)
        if self.workspace_root is None:
            self.workspace_root = self.project_root / "workspace"
        else:
            self.workspace_root = Path(self.workspace_root)
        if not self.python_cmd:
            from app.tools.python_env import find_python

            self.python_cmd = find_python() or [sys.executable]

    @property
    def prompts_dir(self) -> Path:
        return self.project_root / "app" / "prompts"

    @property
    def generated_project_dir(self) -> Path:
        return self.workspace_root / self.generated_project_name

    def ensure_directories(self) -> None:
        self.workspace_root.mkdir(parents=True, exist_ok=True)
        self.generated_project_dir.mkdir(parents=True, exist_ok=True)

    @classmethod
    def from_env(cls) -> "AppConfig":
        project_root = Path(__file__).resolve().parent.parent
        use_mock = os.getenv("GROQ_USE_MOCK", "0").lower() in {"1", "true", "yes"}
        return cls(
            project_root=project_root,
            groq_model=os.getenv("GROQ_MODEL", DEFAULT_MODEL),
            request_timeout=int(os.getenv("GROQ_TIMEOUT", "240")),
            max_task_retries=int(os.getenv("MAX_TASK_RETRIES", "3")),
            use_mock_llm=use_mock,
        )
