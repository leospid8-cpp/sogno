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
TEXT_MAX_TOKENS = 8000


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


def groq_error_message(body: str) -> str:
    """The human-readable message inside a Groq error body (without failed_generation)."""
    try:
        error = json.loads(body).get("error", {})
        message = str(error.get("message") or body)
        code = error.get("code")
        return f"{message} ({code})" if code else message
    except (ValueError, AttributeError):
        return body[:300]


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
        """Send a request to Groq, waiting and retrying on rate limits.

        Every failure ends in a RuntimeError whose text says what happened
        (rate limit, request too large, timeout, HTTP error with Groq's own
        message), so the interface can show the real reason.
        """
        rate_limited = 0
        adjustments = 0
        while True:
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
                reason = groq_error_message(error_body)

                too_large = code == 413 or "request too large" in error_body.lower()
                if too_large and payload.get("max_tokens", 0) > 2000 and adjustments < 3:
                    # On the free plan max_tokens counts towards the tokens-per-minute
                    # limit: ask for less and rely on continuation.
                    payload = {**payload, "max_tokens": payload["max_tokens"] // 2}
                    adjustments += 1
                    continue
                if code == 429 and rate_limited < MAX_RETRIES:
                    rate_limited += 1
                    wait = min(_parse_retry_seconds(error_body) + 1.0, 60.0)
                    print(f"Rate limit raggiunto, attendo {wait:.0f}s... (tentativo {rate_limited}/{MAX_RETRIES})")
                    time.sleep(wait)
                    continue
                if code == 429:
                    raise RuntimeError(f"Groq rate limit: retries exhausted. Groq said: {reason}") from exc
                if _is_json_mode_error(code, error_body) and "response_format" in payload and adjustments < 3:
                    # Some models reject JSON mode or fail its validation:
                    # ask again without it, the prompt already demands JSON.
                    payload = {k: v for k, v in payload.items() if k != "response_format"}
                    adjustments += 1
                    continue
                if code == 401:
                    raise RuntimeError("Groq authentication failed: check GROQ_API_KEY.") from exc
                if _is_model_error(code, error_body):
                    raise RuntimeError(f"Groq model not found: {self.config.groq_model}. Groq said: {reason}") from exc
                if too_large:
                    raise RuntimeError(f"Groq request too large for the plan limits. Groq said: {reason}") from exc
                raise RuntimeError(f"Groq returned HTTP {code}: {reason}") from exc
            except httpx.TimeoutException as exc:
                raise RuntimeError(
                    f"Groq did not answer within {self.config.request_timeout} seconds (timeout)."
                ) from exc
            except httpx.ConnectError as exc:
                raise RuntimeError(
                    "Groq API is not reachable. Check your network or set GROQ_USE_MOCK=1 "
                    "for deterministic local tests."
                ) from exc
            except httpx.HTTPError as exc:
                raise RuntimeError(f"Groq request failed: {exc.__class__.__name__}.") from exc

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
            if not content.strip() and choice.get("finish_reason") != "length":
                raise RuntimeError(f"Groq returned an empty answer (finish_reason: {choice.get('finish_reason')}).")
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
        for marker in ("authentication failed", "model not found", "not reachable", "retries exhausted", "groq_api_key is not set", "too large")
    )
