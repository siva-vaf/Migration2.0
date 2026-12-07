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
    with pytest.raises(LLMError, match="Gemini quota reached for gemini-x"):
        client.validate_credentials()
    assert len(calls) == 1  # no pointless retries

    # The key check keeps the reset time, so the pause screen can count down to it; the reason
    # loses "It resets in about …", which would go stale while the run waits.
    from app.llm.base import LLMUnavailable, model_status
    with pytest.raises(LLMUnavailable) as info:
        client.validate_credentials()
    assert info.value.retry_after_s == 74262.0
    status = model_status("primary", "gemini-x", info.value)
    assert status["available_at"] is not None
    assert "resets in" not in status["reason"] and status["reason"].startswith("Gemini quota reached")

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


def test_gemini_client_redacts_key_in_errors(monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
    pytest.importorskip("google.genai")
    from google.genai import errors

    from app.llm.base import LLMCredentialsError
    from app.llm.gemini import GeminiClient

    key = "AIzaSy-unit-test-key-should-not-leak-42"
    client = GeminiClient("gemini-x", key, token_budget=1000, max_retries=0)

    def boom(**_: object) -> None:
        raise errors.ClientError(400, {"error": {"message": f"API key not valid: {key}", "status": "INVALID_ARGUMENT"}})

    monkeypatch.setattr(client._client.models, "generate_content", boom)
    with caplog.at_level("WARNING", logger="app.llm.gemini"), pytest.raises(LLMCredentialsError) as info:
        client.validate_credentials()
    assert str(info.value) == "The API key is not valid. Check it in Settings → AI Models."
    assert key not in caplog.text  # the raw response is logged for debugging, redacted
    assert "REDACTED" in caplog.text


def test_quota_error_is_short_and_readable() -> None:
    pytest.importorskip("google.genai")
    from google.genai import errors

    from app.llm.gemini import describe_api_error

    # Shape of a real free-tier daily-quota response (trimmed).
    body = {"error": {
        "code": 429, "status": "RESOURCE_EXHAUSTED",
        "message": "You exceeded your current quota, please check your plan and billing details. "
                   "* Quota exceeded for metric: generativelanguage.googleapis.com/generate_content_free_tier_requests, "
                   "limit: 20, model: gemini-x. Please retry in 15h28m27.9s.",
        "details": [
            {"@type": "type.googleapis.com/google.rpc.Help", "links": [{"url": "https://ai.google.dev/gemini-api/docs/rate-limits"}]},
            {"@type": "type.googleapis.com/google.rpc.QuotaFailure", "violations": [{
                "quotaMetric": "generativelanguage.googleapis.com/generate_content_free_tier_requests",
                "quotaId": "GenerateRequestsPerDayPerProjectPerModel-FreeTier",
                "quotaDimensions": {"model": "gemini-x", "location": "global"}, "quotaValue": "20"}]},
            {"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": "55707s"},
        ]}}
    text = describe_api_error(errors.ClientError(429, body), "gemini-x")
    assert text.startswith("Gemini quota reached for gemini-x: daily limit of 20 requests (free tier). "
                           "It resets in about 15 h 28 min.")
    assert "googleapis" not in text and "{" not in text
    assert len(text) < 260


@pytest.mark.parametrize(
    ("code", "message", "expected"),
    [
        (429, "slow down", "Gemini rate limit reached for m (too many requests). Try again in a minute."),
        (403, "Permission denied", "The API key was rejected for m (permission denied). Check it in Settings → AI Models."),
        (404, "models/m is not found", 'Model "m" was not found or is not available for this API key.'),
        (503, "overloaded", "Gemini is temporarily unavailable (error 503). Try again later."),
    ],
)
def test_other_api_errors_are_readable(code: int, message: str, expected: str) -> None:
    pytest.importorskip("google.genai")
    from google.genai import errors

    from app.llm.gemini import describe_api_error

    exc_type = errors.ServerError if code >= 500 else errors.ClientError
    assert describe_api_error(exc_type(code, {"error": {"code": code, "message": message}}), "m") == expected


def test_both_models_failing_the_same_way_is_said_once() -> None:
    from app.llm.base import LLMCredentialsError, LLMError
    from app.llm.fake import FakeLLMClient
    from app.llm.fallback import FallbackLLMClient

    class Down(FakeLLMClient):
        def validate_credentials(self) -> None:
            raise LLMError("Gemini quota reached for m.")

    llm = FallbackLLMClient(Down({}, model="m"), Down({}, model="m"), token_budget=1000)
    with pytest.raises(LLMCredentialsError) as info:
        llm.validate_credentials()
    assert str(info.value) == "Primary and fallback model: Gemini quota reached for m."


def test_same_model_failing_the_same_way_during_a_run_is_said_once() -> None:
    from pydantic import BaseModel

    from app.llm.base import LLMError
    from app.llm.fake import FakeLLMClient
    from app.llm.fallback import FallbackLLMClient

    class Down(FakeLLMClient):
        def _generate(self, **_: object):
            raise LLMError("Gemini quota reached for m.")

    class Out(BaseModel):
        ok: bool

    llm = FallbackLLMClient(Down({}, model="m"), Down({}, model="m"), token_budget=1000)
    with pytest.raises(LLMError) as info:
        llm.generate_json(agent="discovery", system="s", prompt="p", schema=Out)
    assert str(info.value) == "Primary and fallback model: Gemini quota reached for m."
