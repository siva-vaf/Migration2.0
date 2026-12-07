"""Requests that are too long for the model (timeout / 504, answer cut off) are split, not paused."""

from __future__ import annotations

import pytest

from app.agents.migration import MIN_SPLIT_CHARS, MigrationContext, migrate_file
from app.llm.base import LLMOutputTruncated, LLMTimeout, ModelsUnavailable
from app.llm.fake import FakeLLMClient
from app.llm.fallback import FallbackLLMClient
from app.schemas import PlanTask

CTX = MigrationContext("Flask to FastAPI", "Flask", "FastAPI", {"summary": "s"})
TASK = PlanTask(id="t1", action="migrate", source_path="big.py", target_path="big.py")


def _source(lines: int) -> str:
    return "".join(f"value_{i:05d} = {i}  # some padding to make the line longer\n" for i in range(lines))


def _migrator(limit: int, error: type[Exception] = LLMTimeout) -> tuple[FakeLLMClient, list[int]]:
    """Fake model that does not finish a source part over ``limit`` characters; otherwise echoes it."""
    sizes: list[int] = []

    def handler(prompt: str, meta: dict) -> dict:
        source = "".join(line + "\n" for line in prompt.splitlines() if line.startswith("value_"))
        sizes.append(len(source))
        if len(source) > limit:
            raise error("did not finish in time (error 504)")
        return {"content": source, "rationale": "ok"}

    return FakeLLMClient({"migration": handler}), sizes


@pytest.mark.parametrize("error", [LLMTimeout, LLMOutputTruncated])
def test_a_part_the_model_does_not_finish_is_split_and_the_file_stays_whole(error: type[Exception]) -> None:
    source = _source(800)  # ~48 000 characters
    llm, sizes = _migrator(limit=12_000, error=error)
    llm.pause_when_unavailable = True  # a workbench run: still no pause, the parts get smaller
    messages: list[str] = []
    result = migrate_file(llm, task=TASK, context=CTX, source_content=source, dependency_outlines={},
                          doc_excerpts=[], max_chars=30_000, on_split=messages.append)
    assert result.content == source  # every line once, in order
    assert sizes[0] > 12_000  # the first part was too long ...
    assert sum(s for s in sizes if s <= 12_000) == len(source)  # ... and the smaller parts cover the file once
    assert messages and "smaller parts" in messages[0]


def test_a_small_part_that_still_times_out_pauses_the_run() -> None:
    source = _source(20)  # under MIN_SPLIT_CHARS: nothing left to split
    assert len(source) < MIN_SPLIT_CHARS
    llm, _ = _migrator(limit=0)
    llm.pause_when_unavailable = True
    with pytest.raises(ModelsUnavailable):
        migrate_file(llm, task=TASK, context=CTX, source_content=source, dependency_outlines={},
                     doc_excerpts=[], max_chars=30_000)


def test_the_fallback_is_not_used_for_a_request_that_is_only_too_long() -> None:
    primary, _ = _migrator(limit=12_000)
    fallback, fallback_sizes = _migrator(limit=1_000_000)
    llm = FallbackLLMClient(primary, fallback, token_budget=10_000_000)
    source = _source(400)
    result = migrate_file(llm, task=TASK, context=CTX, source_content=source, dependency_outlines={},
                          doc_excerpts=[], max_chars=30_000)
    assert result.content == source
    assert not llm.switched and fallback_sizes == []  # the primary model was fine, the request was too long


def test_dependency_outlines_are_capped() -> None:
    prompts: list[str] = []

    def handler(prompt: str, meta: dict) -> dict:
        prompts.append(prompt)
        return {"content": "x = 1\n", "rationale": ""}

    deps = {f"mod_{i}.py": "def f():\n    ...\n" * 300 for i in range(20)}
    migrate_file(FakeLLMClient({"migration": handler}), task=TASK, context=CTX, source_content="x = 1\n",
                 dependency_outlines=deps, doc_excerpts=[], max_chars=30_000)
    assert "more dependencies left out" in prompts[0]
    assert prompts[0].count("outline:mod_") < 20


def test_gemini_504_is_a_timeout_after_one_retry(monkeypatch: pytest.MonkeyPatch) -> None:
    pytest.importorskip("google.genai")
    from google.genai import errors

    from app.llm.gemini import GeminiClient

    client = GeminiClient("gemini-x", "AIzaSy-unit-test-key-deadline-01", token_budget=1000, max_retries=5,
                          backoff_base_s=0.0)
    calls = []

    def deadline(**_: object) -> None:
        calls.append(1)
        raise errors.ServerError(504, {"error": {"code": 504, "message": "Deadline expired before operation could "
                                                 "complete.", "status": "DEADLINE_EXCEEDED"}})

    monkeypatch.setattr(client._client.models, "generate_content", deadline)
    with pytest.raises(LLMTimeout, match="did not finish in time"):
        client._call("x", None)
    assert len(calls) == 2  # not 6: the same long request mostly times out again

    calls.clear()
    from app.schemas import DocSummary
    with pytest.raises(LLMTimeout):
        client._generate(system="", prompt="p", schema=DocSummary, meta={"splittable": True})
    assert len(calls) == 1  # a caller that can split wants the timeout at once
