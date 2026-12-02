"""Groq cloud client wrapper."""

from __future__ import annotations

import json
import os
import re
import time
from typing import Any

import httpx

from app.config import AppConfig
from app.tools.json_utils import extract_json_payload

GROQ_API_URL = "https://api.groq.com/openai/v1/chat/completions"
MAX_RETRIES = 3


def _parse_retry_seconds(error_body: str) -> float:
    """Extract wait seconds from a Groq 429 message like 'try again in 4.88s'."""
    match = re.search(r"try again in (\d+(?:\.\d+)?)s", error_body, re.IGNORECASE)
    if match:
        return float(match.group(1))
    return 5.0


GROQ_MODELS_URL = "https://api.groq.com/openai/v1/models"


def check_api_key(api_key: str, timeout: float = 15.0) -> tuple[bool, str]:
    """Ask Groq for the model list to see whether the key works.

    Returns (ok, reason) where reason is "ok", "invalid", "network" or "error".
    """
    try:
        resp = httpx.get(
            GROQ_MODELS_URL,
            headers={"Authorization": f"Bearer {api_key.strip()}"},
            timeout=timeout,
        )
    except httpx.HTTPError:
        return False, "network"
    if resp.status_code == 200:
        return True, "ok"
    if resp.status_code in (401, 403):
        return False, "invalid"
    return False, "error"


class GroqClient:
    """Minimal JSON-oriented wrapper for the Groq chat completions API."""

    def __init__(self, config: AppConfig) -> None:
        self.config = config

    def _call_api(self, payload: dict[str, Any], api_key: str) -> str:
        """Send request to Groq with retry on 429."""
        last_exc: Exception | None = None

        for attempt in range(1, MAX_RETRIES + 1):
            try:
                resp = httpx.post(
                    GROQ_API_URL,
                    json=payload,
                    headers={"Authorization": f"Bearer {api_key}"},
                    timeout=self.config.request_timeout,
                )
                resp.raise_for_status()
                return resp.text
            except httpx.HTTPStatusError as exc:
                code = exc.response.status_code
                error_body = exc.response.text

                if code == 429 and attempt < MAX_RETRIES:
                    wait = _parse_retry_seconds(error_body) + 1.0
                    print(f"Rate limit raggiunto, attendo {wait:.0f}s... (tentativo {attempt}/{MAX_RETRIES})")
                    time.sleep(wait)
                    last_exc = exc
                    continue

                if code == 401:
                    raise RuntimeError("Groq authentication failed: check GROQ_API_KEY.") from exc
                if code == 404:
                    raise RuntimeError(
                        f"Groq model not found: {self.config.groq_model}."
                    ) from exc
                raise RuntimeError(
                    f"Groq returned HTTP {code}: {error_body}"
                ) from exc
            except httpx.ConnectError as exc:
                raise RuntimeError(
                    "Groq API is not reachable. Check your network or set GROQ_USE_MOCK=1 "
                    "for deterministic local tests."
                ) from exc
            except Exception as exc:
                raise RuntimeError("Groq request failed before a valid response was received.") from exc

        raise RuntimeError(
            f"Groq rate limit: max {MAX_RETRIES} retries exhausted."
        ) from last_exc

    def generate_json(self, prompt: str, fallback: dict[str, Any]) -> dict[str, Any]:
        if self.config.use_mock_llm:
            return dict(fallback)

        api_key = self.config.api_key or os.getenv("GROQ_API_KEY", "")
        if not api_key:
            raise RuntimeError(
                "GROQ_API_KEY is not set. Export the variable or set GROQ_USE_MOCK=1 "
                "for deterministic local tests."
            )

        payload = {
            "model": self.config.groq_model,
            "messages": [
                {
                    "role": "system",
                    "content": "You are a JSON-only assistant. Always respond with valid JSON, no markdown.",
                },
                {"role": "user", "content": prompt},
            ],
            "temperature": 0.2,
            "response_format": {"type": "json_object"},
        }

        raw_body = self._call_api(payload, api_key)

        try:
            raw = json.loads(raw_body)
        except json.JSONDecodeError as exc:
            raise RuntimeError("Groq returned a non-JSON HTTP response.") from exc

        choices = raw.get("choices")
        if not isinstance(choices, list) or not choices:
            raise RuntimeError("Groq returned an invalid response payload: missing choices.")

        message = choices[0].get("message", {})
        response_text = message.get("content")
        if not isinstance(response_text, str):
            raise RuntimeError("Groq returned an invalid response payload: missing message content.")

        try:
            return extract_json_payload(response_text)
        except ValueError as exc:
            raise RuntimeError(
                "Groq returned an invalid model response: expected JSON text in message content."
            ) from exc
