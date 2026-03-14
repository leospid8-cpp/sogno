"""Local Ollama client wrapper."""

from __future__ import annotations

import json
from typing import Any
from urllib import error, request

from app.config import AppConfig
from app.tools.json_utils import extract_json_payload


class OllamaClient:
    """Minimal JSON-oriented wrapper for the Ollama generate API."""

    def __init__(self, config: AppConfig) -> None:
        self.config = config

    def generate_json(self, prompt: str, fallback: dict[str, Any]) -> dict[str, Any]:
        if self.config.use_mock_llm:
            return dict(fallback)

        payload = {
            "model": self.config.ollama_model,
            "prompt": prompt,
            "stream": False,
            "format": "json",
            "options": {"temperature": 0.2},
        }
        body = json.dumps(payload).encode("utf-8")
        req = request.Request(
            url=f"{self.config.ollama_base_url.rstrip('/')}/api/generate",
            data=body,
            headers={"Content-Type": "application/json"},
            method="POST",
        )

        try:
            with request.urlopen(req, timeout=self.config.request_timeout) as response:
                raw_body = response.read().decode("utf-8")
        except error.HTTPError as exc:
            error_body = exc.read().decode("utf-8", errors="replace")
            lowered = error_body.lower()
            if exc.code == 404 and "model" in lowered and "not found" in lowered:
                raise RuntimeError(
                    f"Ollama model not found: {self.config.ollama_model}. "
                    f"Run `ollama pull {self.config.ollama_model}`."
                ) from exc
            raise RuntimeError(
                f"Ollama returned HTTP {exc.code}: {error_body or exc.reason}"
            ) from exc
        except error.URLError as exc:
            raise RuntimeError(
                "Ollama is not reachable. Start `ollama serve` or set `OLLAMA_USE_MOCK=1` "
                "for deterministic local tests."
            ) from exc
        except UnicodeDecodeError as exc:
            raise RuntimeError("Ollama returned a non-UTF-8 HTTP response.") from exc
        except Exception as exc:
            raise RuntimeError("Ollama request failed before a valid response was received.") from exc

        try:
            raw = json.loads(raw_body)
        except json.JSONDecodeError as exc:
            raise RuntimeError("Ollama returned a non-JSON HTTP response.") from exc

        response_text = raw.get("response")
        if not isinstance(response_text, str):
            raise RuntimeError("Ollama returned an invalid response payload: missing `response` text.")

        try:
            return extract_json_payload(response_text)
        except ValueError as exc:
            raise RuntimeError(
                "Ollama returned an invalid model response: expected JSON text in `response`."
            ) from exc
