"""Groq client: gpt-oss reasoning effort, JSON mode, rate-limit pacing (no network)."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.services.smart_report.generation import llm_client


class FakeGroq:
    def __init__(self, headers=None):
        self.requests = []
        self.headers = headers or {}
        self.chat = SimpleNamespace(completions=SimpleNamespace(
            with_raw_response=SimpleNamespace(create=self.create)))

    def create(self, **request):
        self.requests.append(request)
        message = SimpleNamespace(content='{"intro": "ok [1]."}')
        parsed = SimpleNamespace(choices=[SimpleNamespace(message=message)])
        return SimpleNamespace(headers=self.headers, parse=lambda: parsed)


@pytest.mark.parametrize(("model", "effort"), [("openai/gpt-oss-120b", "low"), ("llama-3.3-70b-versatile", None)])
def test_reasoning_effort_is_low_only_for_gpt_oss_models(monkeypatch, model, effort):
    fake = FakeGroq()
    monkeypatch.setenv("GROQ_MODEL", model)
    monkeypatch.setattr(llm_client, "get_groq_client", lambda: fake)
    monkeypatch.setattr(llm_client, "PACER", llm_client.TokenPacer())

    llm_client.generate_completion("system", "user", max_tokens=1000, json_mode=True)

    request = fake.requests[0]
    assert request.get("reasoning_effort") == effort
    assert request["response_format"] == {"type": "json_object"}


def test_pacer_waits_for_the_refilling_token_budget():
    now = [100.0]
    pacer = llm_client.TokenPacer(clock=lambda: now[0])
    # 6000 tokens used of 8000; the bucket is full again in 30 s (200 tokens/s).
    pacer.observe({"x-ratelimit-remaining-tokens": "2000", "x-ratelimit-limit-tokens": "8000",
                   "x-ratelimit-reset-tokens": "30s"})

    assert pacer.delay_for(1500) == 0.0
    assert pacer.delay_for(3000) == pytest.approx(5.0)
    now[0] += 5.0
    assert pacer.delay_for(3000) == pytest.approx(0.0)


def test_retry_after_header_and_durations_are_read():
    error = SimpleNamespace(response=SimpleNamespace(headers={"retry-after": "12"}))

    assert llm_client.retry_after_seconds(error) == 12.0
    assert llm_client.parse_duration("1m2.5s") == pytest.approx(62.5)
    assert llm_client.parse_duration("250ms") == pytest.approx(0.25)
