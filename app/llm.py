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
TEXT_MAX_TOKENS = 16000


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


# Chat models to try, best first. Groq retires models over time, so the
# program asks which ones the user's key can use and picks from this list.
PREFERRED_MODELS = (
    "openai/gpt-oss-120b",
    "qwen/qwen3.8-27b",
    "openai/gpt-oss-20b",
    "llama-3.3-70b-versatile",
    "llama-3.1-8b-instant",
)
_NOT_CHAT = ("whisper", "tts", "guard", "playai", "orpheus", "prompt-guard", "safeguard", "compound")


def list_models(api_key: str, timeout: float = 15.0) -> list[str] | None:
    """Chat model IDs available to this key, or None if Groq cannot be reached."""
    try:
        resp = httpx.get(GROQ_MODELS_URL, headers={"Authorization": f"Bearer {api_key.strip()}"}, timeout=timeout)
        resp.raise_for_status()
        data = resp.json().get("data", [])
    except (httpx.HTTPError, ValueError, AttributeError):
        return None
    ids = []
    for item in data:
        model_id = str(item.get("id", ""))
        if not model_id or item.get("active") is False:
            continue
        if any(marker in model_id.lower() for marker in _NOT_CHAT):
            continue
        ids.append(model_id)
    return sorted(ids)


def choose_model(current: str, available: list[str]) -> str:
    """Keep ``current`` if it is available, otherwise the best available one."""
    if not available or current in available:
        return current
    for model in PREFERRED_MODELS:
        if model in available:
            return model
    return available[0]


def _is_model_error(code: int, body: str) -> bool:
    lower = body.lower()
    return code == 404 or (
        code == 400 and any(m in lower for m in ("decommissioned", "model_not_found", "does not exist", "not supported"))
        and "model" in lower
    )


def _is_json_mode_error(code: int, body: str) -> bool:
    lower = body.lower()
    return code == 400 and ("response_format" in lower or "json_validate_failed" in lower or "json mode" in lower)


class GroqClient:
    """Minimal JSON-oriented wrapper for the Groq chat completions API."""

    def __init__(self, config: AppConfig) -> None:
        self.config = config

    def _call_api(self, payload: dict[str, Any], api_key: str) -> str:
        """Send request to Groq with retry on 429."""
        last_exc: Exception | None = None

        for attempt in range(1, MAX_RETRIES + 2):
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

                if _is_json_mode_error(code, error_body) and "response_format" in payload:
                    # Some models reject JSON mode or fail its validation:
                    # ask again without it, the prompt already demands JSON.
                    payload = {k: v for k, v in payload.items() if k != "response_format"}
                    last_exc = exc
                    continue
                if code == 401:
                    raise RuntimeError("Groq authentication failed: check GROQ_API_KEY.") from exc
                if _is_model_error(code, error_body):
                    raise RuntimeError(
                        f"Groq model not found: {self.config.groq_model}. Groq said: {error_body[:400]}"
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

    def generate_text(self, prompt: str, fallback: str, max_continuations: int = 2) -> str:
        """Plain text answer (used for code, which does not fit well inside JSON).

        When the answer is cut because it reached the length limit, the model
        is asked to continue from where it stopped, up to ``max_continuations``
        times, and the pieces are joined.
        """
        if self.config.use_mock_llm:
            return fallback

        api_key = self.config.api_key or os.getenv("GROQ_API_KEY", "")
        if not api_key:
            raise RuntimeError(
                "GROQ_API_KEY is not set. Export the variable or set GROQ_USE_MOCK=1 "
                "for deterministic local tests."
            )

        messages: list[dict[str, str]] = [
            {"role": "system", "content": "You are a senior Python developer. Follow the output format exactly."},
            {"role": "user", "content": prompt},
        ]
        parts: list[str] = []
        for _ in range(max_continuations + 1):
            payload = {
                "model": self.config.groq_model,
                "messages": messages,
                "temperature": 0.2,
                "max_tokens": TEXT_MAX_TOKENS,
            }
            raw_body = self._call_api(payload, api_key)
            try:
                choice = json.loads(raw_body)["choices"][0]
            except (json.JSONDecodeError, KeyError, IndexError, TypeError) as exc:
                raise RuntimeError("Groq returned an invalid response payload.") from exc
            content = (choice.get("message") or {}).get("content") or ""
            parts.append(content)
            if choice.get("finish_reason") != "length":
                break
            messages = [
                *messages,
                {"role": "assistant", "content": content},
                {"role": "user", "content": "Your answer was cut off. Continue exactly where you stopped, with no repetition and no comments."},
            ]
        return "".join(parts)


def is_fatal_service_error(message: str) -> bool:
    """Errors where trying again cannot help: the run must stop and tell the user."""
    lower = message.lower()
    return any(
        marker in lower
        for marker in ("authentication failed", "model not found", "not reachable", "retries exhausted", "groq_api_key is not set")
    )
