"""Runtime configuration."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(slots=True)
class AppConfig:
    """Runtime settings for the local beta."""

    project_root: Path
    ollama_base_url: str = "http://127.0.0.1:11434"
    ollama_model: str = "qwen2.5-coder:3b"
    request_timeout: int = 120
    max_task_retries: int = 3
    workspace_root: Path | None = None
    generated_project_name: str = "generated_project"
    use_mock_llm: bool = False

    def __post_init__(self) -> None:
        self.project_root = Path(self.project_root)
        if self.workspace_root is None:
            self.workspace_root = self.project_root / "workspace"
        else:
            self.workspace_root = Path(self.workspace_root)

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
        use_mock = os.getenv("OLLAMA_USE_MOCK", "0").lower() in {"1", "true", "yes"}
        return cls(
            project_root=project_root,
            ollama_base_url=os.getenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434"),
            ollama_model=os.getenv("OLLAMA_MODEL", "qwen2.5-coder:3b"),
            request_timeout=int(os.getenv("OLLAMA_TIMEOUT", "120")),
            max_task_retries=int(os.getenv("MAX_TASK_RETRIES", "3")),
            use_mock_llm=use_mock,
        )
