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
TEXT_MAX_TOKENS = 6000
JSON_MAX_TOKENS = 1024
RATE_LIMIT_WAITS = 8
LOW_BUDGET_TOKENS = 3000
CONTINUATION_TAIL_CHARS = 1200
# Free-plan tokens-per-minute limit assumed until Groq tells the real one.
DEFAULT_TOKEN_LIMIT = 8000
MIN_ANSWER_TOKENS = 256


def _duration_seconds(text: str) -> float | None:
    match = re.search(r"(?:(\d+)h)?(?:(\d+)m(?!s))?(?:(\d+(?:\.\d+)?)s)?", text.strip())
    if not match or not any(match.groups()):
        return None
    hours, minutes, seconds = match.groups()
    return int(hours or 0) * 3600 + int(minutes or 0) * 60 + float(seconds or 0)


def _parse_retry_seconds(error_body: str, headers: Any = None) -> float:
    """Seconds to wait, from Groq's 'try again in 10m45.8s' or the retry-after header."""
    match = re.search(r"try again in ([0-9hms.]+)", error_body, re.IGNORECASE)
    if match:
        value = _duration_seconds(match.group(1))
        if value is not None:
            return value
    if headers is not None:
        try:
            return float(headers.get("retry-after"))
        except (TypeError, ValueError):
            pass
    return 5.0


# Shared by every client in the program: which key and model pair is out of
# quota until when, and when to pause before the next request.
_exhausted_until: dict[tuple[str, str], float] = {}
_NO_REASONING_PARAM: set[str] = set()
_pause_until: dict[tuple[str, str], float] = {}


def _key_id(key: str) -> str:
    """A short id for a key, so the key itself is never kept in these tables."""
    import hashlib

    return hashlib.sha256(key.encode("utf-8")).hexdigest()[:12]


def _remember_budget(key: str, model: str, headers: Any) -> None:
    """Groq says in the headers how many tokens are left this minute: when few
    are left, the next request waits for the reset instead of failing."""
    try:
        remaining = int(headers.get("x-ratelimit-remaining-tokens"))
    except (TypeError, ValueError):
        return
    if remaining >= LOW_BUDGET_TOKENS:
        return
    reset = _duration_seconds(str(headers.get("x-ratelimit-reset-tokens") or "")) or 10.0
    _pause_until[(_key_id(key), model)] = time.time() + min(reset, 65.0)


def _respect_pause(key: str, model: str) -> None:
    wait = _pause_until.pop((_key_id(key), model), 0) - time.time()
    if wait > 0.5:
        notify(f"Rallento per non superare il limite al minuto di Groq: aspetto {wait:.0f} secondi.")
        time.sleep(wait)


def _print_notice(message: str) -> None:
    print(message)


# The interface replaces this to show waits and switches in the diary.
notify = _print_notice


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
    "openai/gpt-oss-20b",
    "qwen/qwen3.8-27b",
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
        text = f"{message} ({code})" if code else message
    except (ValueError, AttributeError):
        text = body[:300]
    return _without_account_data(text)


def _without_account_data(text: str) -> str:
    """Remove organization ids and account links from a Groq message."""
    text = re.sub(r"\s*(in|for)\s+organization\s+`?[\w-]+`?", "", text, flags=re.IGNORECASE)
    text = re.sub(r"\borg_[A-Za-z0-9]+\b", "", text)
    text = re.sub(r"\s*service tier `?[\w-]+`?", "", text, flags=re.IGNORECASE)
    text = re.sub(r"Need more tokens\?.*$", "", text, flags=re.IGNORECASE | re.DOTALL)
    text = re.sub(r"https?://\S+", "", text)
    return re.sub(r"\s{2,}", " ", text).strip()


def parse_token_limit(body: str) -> tuple[int, int] | None:
    """(limit, requested) from a Groq 'tokens per minute' error, if present."""
    match = re.search(r"Limit\s+(\d+),\s*Requested\s+(\d+)", body)
    return (int(match.group(1)), int(match.group(2))) if match else None


def estimate_tokens(payload: dict) -> int:
    """Rough token count of the messages (about 3.2 characters per token for code)."""
    chars = sum(len(str(m.get("content", ""))) for m in payload.get("messages", []))
    return int(chars / 3.2) + 50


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

    # model -> tokens per minute allowed for one request, learned from errors.
    # On the free plan Groq counts the prompt plus max_tokens against it.
    token_limits: dict[str, int] = {}
    # model -> output tokens per minute (some free models allow only 1000).
    output_limits: dict[str, int] = {}

    def __init__(self, config: AppConfig) -> None:
        self.config = config

    @staticmethod
    def _light_reasoning(payload: dict[str, Any]) -> dict[str, Any]:
        """gpt-oss models think before answering and the thinking counts as
        tokens: ask for short thinking to save quota (dropped if refused)."""
        if str(payload.get("model", "")).startswith("openai/gpt-oss"):
            return {**payload, "reasoning_effort": "low"}
        return payload

    def _fit_to_limit(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Lower max_tokens so prompt + answer stay under the known limit."""
        model = str(payload.get("model"))
        if "reasoning_effort" not in payload and model not in _NO_REASONING_PARAM:
            payload = self._light_reasoning(payload)
        elif not model.startswith("openai/gpt-oss"):
            payload = {k: v for k, v in payload.items() if k != "reasoning_effort"}
        limit = self.token_limits.get(model, DEFAULT_TOKEN_LIMIT)
        if not limit or "max_tokens" not in payload:
            return payload
        room = limit - estimate_tokens(payload) - 300
        answer = max(MIN_ANSWER_TOKENS, min(payload["max_tokens"], room))
        if model in self.output_limits:
            answer = min(answer, self.output_limits[model] - 20)
        return {**payload, "max_tokens": answer}

    def _routes(self, first_key: str, model: str) -> list[tuple[str, str]]:
        """Key and model pairs to try, in order: the main key, then the backup
        key, then the same keys on the backup models (each model on Groq has
        its own daily quota)."""
        keys = [first_key, *[k for k in self.config.api_keys if k and k != first_key]]
        models = [model, *[m for m in self.config.fallback_models if m != model]]
        return [(k, m) for m in models for k in keys]

    def _call_api(self, payload: dict[str, Any], api_key: str) -> str:
        """Send a request to Groq. On a per-minute limit it waits and tries
        again; on a daily limit it moves to the backup key or model.

        Every failure ends in a RuntimeError whose text says what happened
        (rate limit, request too large, timeout, HTTP error with Groq's own
        message), so the interface can show the real reason.
        """
        routes = self._routes(api_key, str(payload.get("model")))
        route = 0
        rate_limited = 0
        adjustments = 0
        while True:
            key, model = routes[route]
            if _exhausted_until.get((_key_id(key), model), 0) > time.time():
                route += 1
                if route >= len(routes):
                    raise RuntimeError("Groq rate limit: retries exhausted. Daily quota used on every key and model.")
                continue
            if payload.get("model") != model:
                payload = self._fit_to_limit({**payload, "model": model})
                self.config.groq_model = model
            _respect_pause(key, model)
            try:
                resp = httpx.post(
                    GROQ_API_URL,
                    json=payload,
                    headers={"Authorization": f"Bearer {key}"},
                    timeout=self.config.request_timeout,
                )
                resp.raise_for_status()
                _remember_budget(key, model, resp.headers)
                return resp.text
            except httpx.HTTPStatusError as exc:
                code = exc.response.status_code
                error_body = exc.response.text
                reason = groq_error_message(error_body)

                too_large = code == 413 or "request too large" in error_body.lower()
                limits = parse_token_limit(error_body)
                output_limit = "output tokens per minute" in error_body.lower()
                if limits and too_large:
                    if output_limit:
                        self.output_limits[model] = limits[0]
                    else:
                        self.token_limits[model] = limits[0]
                if too_large and adjustments < 4:
                    smaller = self._shrink_answer(payload, limits, output_limit)
                    if smaller is not None:
                        # Ask for a shorter answer: the rest comes with continuation.
                        payload = smaller
                        adjustments += 1
                        continue
                if code == 429:
                    wait = _parse_retry_seconds(error_body, exc.response.headers)
                    daily = "per day" in error_body.lower() or wait > 90
                    if daily:
                        # This key has used today's quota for this model: next route.
                        _exhausted_until[(_key_id(key), model)] = time.time() + max(wait, 60)
                        route += 1
                        rate_limited = 0
                        if route >= len(routes):
                            raise RuntimeError(f"Groq rate limit: retries exhausted. Groq said: {reason}") from exc
                        next_key, next_model = routes[route]
                        what = "la chiave di riserva" if next_key != key else f"il modello {next_model}"
                        notify(f"Quota giornaliera di Groq finita per {model}: passo a {what}.")
                        continue
                    if rate_limited < RATE_LIMIT_WAITS:
                        rate_limited += 1
                        wait = min(wait + 1.0, 65.0)
                        notify(f"Limite al minuto di Groq: aspetto {wait:.0f} secondi e riprovo.")
                        time.sleep(wait)
                        continue
                    raise RuntimeError(f"Groq rate limit: retries exhausted. Groq said: {reason}") from exc
                if code == 400 and "reasoning_effort" in error_body and "reasoning_effort" in payload:
                    _NO_REASONING_PARAM.add(model)
                    payload = {k: v for k, v in payload.items() if k != "reasoning_effort"}
                    continue
                if _is_json_mode_error(code, error_body) and "response_format" in payload and adjustments < 3:
                    # Some models reject JSON mode or fail its validation:
                    # ask again without it, the prompt already demands JSON.
                    payload = {k: v for k, v in payload.items() if k != "response_format"}
                    adjustments += 1
                    continue
                if code == 401:
                    if route + 1 < len(routes) and routes[route + 1][0] != key:
                        route += 1
                        notify("La chiave principale non è valida: uso la chiave di riserva.")
                        continue
                    raise RuntimeError("Groq authentication failed: check GROQ_API_KEY.") from exc
                if _is_model_error(code, error_body):
                    raise RuntimeError(f"Groq model not found: {model}. Groq said: {reason}") from exc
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

    def _shrink_answer(
        self, payload: dict[str, Any], limits: tuple[int, int] | None, output_limit: bool = False
    ) -> dict[str, Any] | None:
        current = int(payload.get("max_tokens") or JSON_MAX_TOKENS)
        if limits and output_limit:
            target = limits[0] - 20
        elif limits:
            target = current - (limits[1] - limits[0]) - 300
        else:
            target = current // 2
        if target < MIN_ANSWER_TOKENS:
            return None
        return {**payload, "max_tokens": target}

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
            "max_tokens": JSON_MAX_TOKENS,
            "response_format": {"type": "json_object"},
        }
        payload = self._fit_to_limit(payload)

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

    def generate_text(self, prompt: str, fallback: str, max_continuations: int = 4) -> str:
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
        pieces = 0
        while True:
            if self.output_limits.get(self.config.groq_model, 99999) < 4000:
                max_continuations = max(max_continuations, 15)
            if pieces > max_continuations:
                break
            pieces += 1
            payload = {
                "model": self.config.groq_model,
                "messages": messages,
                "temperature": 0.2,
                "max_tokens": TEXT_MAX_TOKENS,
            }
            payload = self._fit_to_limit(payload)
            raw_body = self._call_api(payload, api_key)
            try:
                choice = json.loads(raw_body)["choices"][0]
            except (json.JSONDecodeError, KeyError, IndexError, TypeError) as exc:
                raise RuntimeError("Groq returned an invalid response payload.") from exc
            content = (choice.get("message") or {}).get("content") or ""
            parts.append(_without_overlap("".join(parts), content) if parts else content)
            if not content.strip() and choice.get("finish_reason") != "length":
                raise RuntimeError(f"Groq returned an empty answer (finish_reason: {choice.get('finish_reason')}).")
            if choice.get("finish_reason") != "length":
                break
            # Only the end of what was written goes back to the model: sending
            # the whole partial answer again would break the tokens-per-minute
            # limit of the free plan.
            tail = "".join(parts)[-CONTINUATION_TAIL_CHARS:]
            messages = [
                messages[0],
                messages[1],
                {
                    "role": "user",
                    "content": (
                        "Your previous answer was cut off because it was too long. These are its last characters:\n"
                        f"<<<\n{tail}\n>>>\n"
                        "Continue the text exactly after those characters, in the same format, "
                        "with no repetition and no comments."
                    ),
                },
            ]
        return "".join(parts)


def is_fatal_service_error(message: str) -> bool:
    """Errors where trying again cannot help: the run must stop and tell the user."""
    lower = message.lower()
    return any(
        marker in lower
        for marker in ("authentication failed", "model not found", "not reachable", "retries exhausted", "groq_api_key is not set", "too large")
    )


def _without_overlap(previous: str, piece: str, window: int = 400) -> str:
    """A continuation often repeats the last characters it was shown: drop the
    repeated part so the joined code has no duplicated or broken lines."""
    tail = previous[-window:]
    for size in range(min(len(tail), len(piece)), 8, -1):
        if piece[:size].strip() and len(piece[:size].strip()) >= 8 and tail.endswith(piece[:size]):
            return piece[size:]
    stripped = piece.lstrip("\n")
    if previous.endswith("\n") or not stripped:
        return stripped
    return piece
