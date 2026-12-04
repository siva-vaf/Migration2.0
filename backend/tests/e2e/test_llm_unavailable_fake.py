"""When the AI model becomes unavailable (quota exhausted), the job must stop repairing and say why."""

from __future__ import annotations

import pytest

from app.llm.base import LLMError
from app.schemas import TestReport
from tests.fake_responses import build_responses

pytestmark = pytest.mark.e2e


def test_quota_exhausted_stops_repair_and_is_the_first_reason(make_harness) -> None:
    responses = build_responses("defect")
    calls: list[int] = []

    def repair(prompt: str, meta: dict) -> dict:
        calls.append(1)
        raise LLMError("quota exhausted (server asks to retry in 6000s): 429 RESOURCE_EXHAUSTED")

    responses["repair"] = repair
    harness = make_harness(responses)
    job_id = harness.submit(max_repair_iterations="3").json()["job_id"]
    assert harness.wait(job_id)["status"] == "completed"
    report = TestReport.model_validate(harness.client.get(f"/api/v1/migrations/{job_id}/report").json())

    assert len(calls) == 1, "no further repair rounds once the model is unreachable"
    assert report.overall_status == "FAILED"
    assert report.status_reasons[0].startswith("The AI model became unavailable (quota exhausted")
    assert "repair was skipped" in report.status_reasons[0]
    assert any("The AI model became unavailable" in item for item in report.limitations)
    assert not any("Repair budget exhausted" in item for item in report.limitations)
