"""JSON parsing helpers."""

from __future__ import annotations

import json


def _strip_code_fences(text: str) -> str:
    cleaned = text.strip()
    if cleaned.startswith("```"):
        lines = cleaned.splitlines()
        if len(lines) >= 3:
            return "\n".join(lines[1:-1]).strip()
    return cleaned


def extract_json_payload(text: str) -> dict:
    """Extract a JSON object from raw model output."""

    cleaned = _strip_code_fences(text)
    if not cleaned:
        raise ValueError("Empty JSON payload.")

    try:
        parsed = json.loads(cleaned)
    except json.JSONDecodeError:
        start_candidates = [idx for idx in (cleaned.find("{"), cleaned.find("[")) if idx != -1]
        start = min(start_candidates, default=-1)
        if start == -1:
            raise ValueError("No JSON object found.") from None

        end = max(cleaned.rfind("}"), cleaned.rfind("]"))
        if end == -1 or end <= start:
            raise ValueError("Incomplete JSON object.") from None
        parsed = json.loads(cleaned[start : end + 1])

    if not isinstance(parsed, dict):
        raise ValueError("Expected a JSON object.")
    return parsed
