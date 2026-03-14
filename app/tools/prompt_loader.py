"""Prompt loading helpers."""

from __future__ import annotations

import json

from app.config import AppConfig
from app.tools.text import read_text_file


def render_prompt(prompt_name: str, **values: object) -> str:
    """Load a prompt file and replace simple template tokens."""

    config = AppConfig.from_env()
    template = read_text_file(config.prompts_dir / prompt_name)
    for key, value in values.items():
        token = "{{" + key + "}}"
        if isinstance(value, (dict, list)):
            replacement = json.dumps(value, indent=2, ensure_ascii=True)
        else:
            replacement = str(value)
        template = template.replace(token, replacement)
    return template
