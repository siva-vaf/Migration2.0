"""Primary -> fallback model switching."""

from __future__ import annotations

import pytest
from pydantic import BaseModel

from app.llm.base import LLMCredentialsError, LLMError
from app.llm.fake import FakeLLMClient
from app.llm.fallback import FallbackLLMClient


class Answer(BaseModel):
    value: str


def _quota(prompt: str, meta: dict) -> dict:
    raise LLMError("quota exhausted (server asks to retry in 3600s)")


def _wrap(primary: FakeLLMClient, fallback: FakeLLMClient) -> FallbackLLMClient:
    return FallbackLLMClient(primary, fallback, token_budget=1_000_000)


def _ask(llm: FallbackLLMClient) -> str:
    return llm.generate_json(agent="a", system="s", prompt="p", schema=Answer).value


def test_primary_used_while_it_works() -> None:
    llm = _wrap(FakeLLMClient({"a": {"value": "primary"}}, model="m1"), FakeLLMClient({"a": {"value": "fb"}}, model="m2"))
    assert _ask(llm) == "primary"
    assert llm.models_used == ["m1"] and not llm.notices


def test_quota_error_switches_to_fallback_for_the_rest_of_the_job() -> None:
    primary = FakeLLMClient({"a": _quota}, model="m1")
    fallback = FakeLLMClient({"a": {"value": "fb"}}, model="m2")
    llm = _wrap(primary, fallback)
    seen: list[str] = []
    llm.set_notice_handler(seen.append)

    assert _ask(llm) == "fb"
    assert _ask(llm) == "fb"
    assert len(primary.calls) == 1  # never retried on the primary after the switch
    assert len(fallback.calls) == 2
    assert llm.model == "m2" and llm.models_used == ["m1", "m2"]
    assert len(seen) == 1 and "switched to fallback model m2" in seen[0]
    assert llm.usage.calls == 2  # counted once per answered call


def test_same_model_with_second_key_is_described_as_a_key_switch() -> None:
    llm = _wrap(FakeLLMClient({"a": _quota}, model="m1"), FakeLLMClient({"a": {"value": "fb"}}, model="m1"))
    assert _ask(llm) == "fb"
    assert "switched to the fallback API key (same model m1)" in llm.notices[0]
    assert llm.models_used == ["m1 (primary key)", "m1 (fallback key)"]


def test_unavailable_reason_is_set_on_failure_and_cleared_on_success() -> None:
    state = {"fail": True}

    def flaky(prompt: str, meta: dict) -> dict:
        if state["fail"]:
            raise LLMError("quota exhausted")
        return {"value": "ok"}

    llm = FakeLLMClient({"a": flaky})
    with pytest.raises(LLMError):
        llm.generate_json(agent="a", system="s", prompt="p", schema=Answer)
    assert llm.unavailable_reason == "quota exhausted"
    state["fail"] = False
    llm.generate_json(agent="a", system="s", prompt="p", schema=Answer)
    assert llm.unavailable_reason == ""


def test_both_failing_raises_with_both_reasons() -> None:
    llm = _wrap(FakeLLMClient({"a": _quota}, model="m1"), FakeLLMClient({"a": _quota}, model="m2"))
    with pytest.raises(LLMError, match="fallback model m2 also failed"):
        _ask(llm)


def test_submit_check_starts_on_fallback_when_primary_is_unusable() -> None:
    llm = _wrap(FakeLLMClient({}, model="m1", valid_credentials=False), FakeLLMClient({"a": {"value": "fb"}}, model="m2"))
    llm.validate_credentials()
    assert llm.switched and _ask(llm) == "fb"


def test_submit_check_fails_when_both_are_unusable() -> None:
    llm = _wrap(FakeLLMClient({}, model="m1", valid_credentials=False),
                FakeLLMClient({}, model="m2", valid_credentials=False))
    with pytest.raises(LLMCredentialsError, match="primary model m1.*fallback model m2"):
        llm.validate_credentials()


def test_unusable_fallback_does_not_block_a_working_primary() -> None:
    primary = FakeLLMClient({"a": _quota}, model="m1")
    llm = _wrap(primary, FakeLLMClient({}, model="m2", valid_credentials=False))
    llm.validate_credentials()
    assert not llm.fallback_available and "without a fallback" in llm.notices[0]
    with pytest.raises(LLMError, match="quota exhausted"):
        _ask(llm)
