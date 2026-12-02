"""Groq chat completions for the explanation stage.

Groq limits tokens per minute. Every response (and every 429) carries
``x-ratelimit-*`` headers; ``TokenPacer`` remembers the last ones and waits
before a call that would not fit the refilling budget, so a 40-test report
paces itself instead of collecting 429s. ``retry_after_seconds`` exposes the
server's own wait for the caller's retry loop.
"""
from __future__ import annotations

import os
import re
import time
from dataclasses import dataclass
from typing import Any, Callable, Mapping

from dotenv import load_dotenv
from groq import Groq

load_dotenv()

DEFAULT_MODEL = "llama-3.3-70b-versatile"
MAX_PACING_SECONDS = 60.0
MAX_RETRY_AFTER_SECONDS = 90.0
_CHARS_PER_TOKEN = 4


def get_groq_client() -> Groq:
    api_key = os.getenv("GROQ_API_KEY")

    if not api_key:
        raise RuntimeError(
            "GROQ_API_KEY is missing. "
            "Add it to your project's .env file."
        )

    return Groq(api_key=api_key)


def is_reasoning_model(model: str) -> bool:
    """gpt-oss models spend completion tokens on hidden reasoning first."""
    return model.rsplit("/", 1)[-1].lower().startswith("gpt-oss")


# ---------------------------------------------------------------------------
# Rate-limit pacing
# ---------------------------------------------------------------------------

_DURATION_PART = re.compile(r"(\d+(?:\.\d+)?)(ms|h|m|s)")
_DURATION_SECONDS = {"ms": 0.001, "s": 1.0, "m": 60.0, "h": 3600.0}


def parse_duration(value: Any) -> float | None:
    """Groq reset durations: "7.66s", "1m2.5s", "250ms", or plain seconds."""
    text = str(value or "").strip().lower()
    if not text:
        return None
    try:
        return float(text)
    except ValueError:
        pass
    parts = _DURATION_PART.findall(text)
    if not parts:
        return None
    return sum(float(number) * _DURATION_SECONDS[unit] for number, unit in parts)


def _number(value: Any) -> float | None:
    try:
        return float(str(value).strip())
    except (TypeError, ValueError):
        return None


def _headers(source: Any) -> Mapping[str, Any]:
    """Headers of a raw response or of an API error (its ``response``)."""
    headers = getattr(source, "headers", None)
    if headers is None:
        headers = getattr(getattr(source, "response", None), "headers", None)
    return headers if headers is not None else {}


@dataclass(frozen=True)
class _TokenWindow:
    remaining: float
    limit: float | None
    reset_seconds: float
    observed_at: float


class TokenPacer:
    """Waits until the per-minute token budget can hold the next request.

    The bucket refills linearly from ``remaining`` to ``limit`` within
    ``reset_seconds`` of the last observation.
    """

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._window: _TokenWindow | None = None

    def observe(self, headers: Mapping[str, Any]) -> None:
        remaining = _number(headers.get("x-ratelimit-remaining-tokens"))
        reset = parse_duration(headers.get("x-ratelimit-reset-tokens"))
        if remaining is None or reset is None:
            return
        limit = _number(headers.get("x-ratelimit-limit-tokens"))
        self._window = _TokenWindow(remaining, limit, reset, self._clock())

    def delay_for(self, needed_tokens: float) -> float:
        window = self._window
        if window is None:
            return 0.0
        elapsed = self._clock() - window.observed_at
        if elapsed >= window.reset_seconds:
            return 0.0
        if window.limit and window.limit > window.remaining and window.reset_seconds > 0:
            rate = (window.limit - window.remaining) / window.reset_seconds
            needed = min(needed_tokens, window.limit)
            available = window.remaining + rate * elapsed
            return max(0.0, (needed - available) / rate)
        return window.reset_seconds - elapsed if window.remaining < needed_tokens else 0.0

    def wait(self, needed_tokens: float) -> float:
        delay = min(self.delay_for(needed_tokens), MAX_PACING_SECONDS)
        if delay > 0:
            time.sleep(delay)
        return delay


PACER = TokenPacer()


def estimate_tokens(system_prompt: str, user_prompt: str, max_tokens: int) -> int:
    """Prompt estimate plus the full completion budget (conservative)."""
    return (len(system_prompt) + len(user_prompt)) // _CHARS_PER_TOKEN + max_tokens


def retry_after_seconds(exc: Exception) -> float | None:
    """Server-requested wait on a 429 (``retry-after``), capped."""
    seconds = parse_duration(_headers(exc).get("retry-after"))
    return min(seconds, MAX_RETRY_AFTER_SECONDS) if seconds is not None else None


def is_json_validation_error(exc: Exception) -> bool:
    """Groq JSON mode rejected the model's output (HTTP 400 json_validate_failed)."""
    return getattr(exc, "status_code", None) == 400 and "json_validate_failed" in str(exc)


# ---------------------------------------------------------------------------
# Completion
# ---------------------------------------------------------------------------

def generate_completion(
    system_prompt: str,
    user_prompt: str,
    temperature: float = 0.2,
    max_tokens: int = 1500,
    *,
    json_mode: bool = False,
) -> str:
    model = os.getenv("GROQ_MODEL", DEFAULT_MODEL)
    request: dict[str, Any] = {
        "model": model,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        "temperature": temperature,
        "max_tokens": max_tokens,
    }
    if json_mode:
        request["response_format"] = {"type": "json_object"}
    if is_reasoning_model(model):
        # CEO 2026-12-01: with default effort, reasoning eats a small budget and
        # gpt-oss returns empty content; "low" keeps the answer and cuts tokens.
        request["reasoning_effort"] = "low"

    client = get_groq_client()
    PACER.wait(estimate_tokens(system_prompt, user_prompt, max_tokens))
    try:
        raw = client.chat.completions.with_raw_response.create(**request)
    except Exception as exc:
        PACER.observe(_headers(exc))
        raise
    PACER.observe(_headers(raw))
    response = raw.parse()

    answer = response.choices[0].message.content

    if not answer:
        raise RuntimeError("Groq returned an empty response.")

    return answer.strip()
