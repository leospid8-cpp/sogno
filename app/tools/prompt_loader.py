"""Prompt loading helpers."""

from __future__ import annotations

import json
from pathlib import Path

from app.tools.text import read_text_file

PROMPTS_DIR = Path(__file__).resolve().parent.parent / "prompts"


def render_prompt(prompt_name: str, **values: object) -> str:
    """Load a prompt file and replace simple template tokens."""

    template = read_text_file(PROMPTS_DIR / prompt_name)
    for key, value in values.items():
        token = "{{" + key + "}}"
        if isinstance(value, (dict, list)):
            replacement = json.dumps(value, indent=2, ensure_ascii=True)
        else:
            replacement = str(value)
        template = template.replace(token, replacement)
    return template
