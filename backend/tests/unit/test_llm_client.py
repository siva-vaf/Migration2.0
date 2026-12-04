"""LLM client base behaviour: JSON validation retries, budget, redaction in Gemini errors."""

from __future__ import annotations

import pytest

from app.llm.base import LLMResponseInvalid, TokenBudgetExceeded
from app.llm.fake import FakeLLMClient
from app.schemas import DocSummary


def test_retries_on_invalid_json_then_succeeds() -> None:
    llm = FakeLLMClient({"doc_summary": ["not json", '{"wrong": 1}', {"summary": "ok"}]})
    result = llm.generate_json(agent="doc_summary", system="s", prompt="p", schema=DocSummary)
    assert result.summary == "ok"
    assert len(llm.calls_for("doc_summary")) == 3
    assert llm.usage.calls == 3


def test_gives_up_after_two_retries() -> None:
    llm = FakeLLMClient({"doc_summary": "nope"})
    with pytest.raises(LLMResponseInvalid):
        llm.generate_json(agent="doc_summary", system="s", prompt="p", schema=DocSummary)
    assert len(llm.calls_for("doc_summary")) == 3


def test_code_fences_are_tolerated() -> None:
    llm = FakeLLMClient({"doc_summary": '```json\n{"summary": "fenced"}\n```'})
    assert llm.generate_json(agent="doc_summary", system="", prompt="", schema=DocSummary).summary == "fenced"


def test_token_budget_enforced() -> None:
    llm = FakeLLMClient({"doc_summary": {"summary": "x" * 400}}, token_budget=50)
    llm.generate_json(agent="doc_summary", system="", prompt="p" * 100, schema=DocSummary)
    with pytest.raises(TokenBudgetExceeded):
        llm.generate_json(agent="doc_summary", system="", prompt="p", schema=DocSummary)


def test_gemini_daily_quota_429_fails_fast_but_short_429_retries(monkeypatch: pytest.MonkeyPatch) -> None:
    pytest.importorskip("google.genai")
    from google.genai import errors

    from app.llm.base import LLMError
    from app.llm.gemini import GeminiClient, server_retry_delay_s

    client = GeminiClient("gemini-x", "AIzaSy-unit-test-key-quota-0001", token_budget=1000, max_retries=3,
                          backoff_base_s=0.0)
    daily = {"error": {"code": 429, "message": "Quota exceeded per day", "status": "RESOURCE_EXHAUSTED",
                       "details": [{"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": "74262s"}]}}
    assert server_retry_delay_s(errors.ClientError(429, daily)) == 74262.0
    calls = []

    def daily_quota(**_: object) -> None:
        calls.append(1)
        raise errors.ClientError(429, daily)

    monkeypatch.setattr(client._client.models, "generate_content", daily_quota)
    with pytest.raises(LLMError, match="quota exhausted"):
        client.validate_credentials()
    assert len(calls) == 1  # no pointless retries

    short = {"error": {"code": 429, "message": "slow down", "status": "RESOURCE_EXHAUSTED",
                       "details": [{"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": "2s"}]}}
    calls.clear()

    def rate_limited(**_: object) -> None:
        calls.append(1)
        raise errors.ClientError(429, short)

    monkeypatch.setattr(client._client.models, "generate_content", rate_limited)
    with pytest.raises(LLMError):
        client._call("x", None)  # job calls use the full backoff
    assert len(calls) == 4  # 1 + 3 retries

    calls.clear()
    with pytest.raises(LLMError):
        client.validate_credentials()  # the key check runs while the user waits: one retry only
    assert len(calls) == 2


def test_gemini_key_check_has_a_short_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    pytest.importorskip("google.genai")
    from app.llm.gemini import GeminiClient

    client = GeminiClient("gemini-x", "AIzaSy-unit-test-key-timeout-01", token_budget=1000, validate_timeout_s=7)
    seen = {}

    def fake(**kw: object) -> object:
        seen["timeout"] = kw["config"].http_options.timeout
        return type("R", (), {"usage_metadata": None})()

    monkeypatch.setattr(client._client.models, "generate_content", fake)
    client.validate_credentials()
    assert seen["timeout"] == 7000


def test_gemini_client_redacts_key_in_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    pytest.importorskip("google.genai")
    from google.genai import errors

    from app.llm.base import LLMCredentialsError
    from app.llm.gemini import GeminiClient

    key = "AIzaSy-unit-test-key-should-not-leak-42"
    client = GeminiClient("gemini-x", key, token_budget=1000, max_retries=0)

    def boom(**_: object) -> None:
        raise errors.ClientError(400, {"error": {"message": f"API key not valid: {key}", "status": "INVALID_ARGUMENT"}})

    monkeypatch.setattr(client._client.models, "generate_content", boom)
    with pytest.raises(LLMCredentialsError) as info:
        client.validate_credentials()
    assert key not in str(info.value)
    assert "REDACTED" in str(info.value)
