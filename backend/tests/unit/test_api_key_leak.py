"""The Gemini API key never reaches disk (job JSON, state, events, logs, reports) or the output ZIP."""

from __future__ import annotations

import io
import zipfile

from app.llm.base import LLMError
from app.security import registry
from tests.conftest import TEST_API_KEY, assert_secret_absent
from tests.fake_responses import build_responses


def _responses_with_leaky_error() -> dict:
    responses = build_responses("good")

    def discovery(prompt: str, meta: dict) -> dict:
        # Simulates an SDK error whose message embeds the key.
        raise LLMError(f"403 PERMISSION_DENIED for key {TEST_API_KEY} on model gemini-2.5-pro")

    responses["discovery"] = discovery
    return responses


def test_api_key_not_persisted_even_when_errors_contain_it(make_harness) -> None:
    harness = make_harness(_responses_with_leaky_error())
    resp = harness.submit()
    assert resp.status_code == 202
    job_id = resp.json()["job_id"]
    status = harness.wait(job_id, timeout_s=120)

    assert status["status"] == "failed"
    assert status["overall_status"] == "FAILED"
    assert status["errors"] and "***REDACTED***" in status["errors"][0]
    assert all(TEST_API_KEY not in e for e in status["errors"])

    # A partial report and ZIP are still produced by the fail node.
    report = harness.client.get(f"/api/v1/migrations/{job_id}/report").json()
    assert report["overall_status"] == "FAILED"
    assert any("Pipeline error" in r for r in report["status_reasons"])
    zf = zipfile.ZipFile(io.BytesIO(harness.client.get(f"/api/v1/migrations/{job_id}/download").content))
    assert "reports/test_report.json" in zf.namelist() and "manifest.json" in zf.namelist()

    # Nothing under data/jobs (including the ZIP contents) contains the key.
    assert_secret_absent(harness.settings.data_dir)
    for body in (harness.client.get(f"/api/v1/migrations/{job_id}").text,
                 harness.client.get(f"/api/v1/migrations/{job_id}/report").text):
        assert TEST_API_KEY not in body
    # The key is released from memory-side redaction tracking once the job ends.
    assert TEST_API_KEY not in registry.secrets()


def test_api_key_not_persisted_on_successful_job(make_harness) -> None:
    harness = make_harness(build_responses("good"))
    job_id = harness.submit().json()["job_id"]
    status = harness.wait(job_id)
    assert status["status"] == "completed"
    assert_secret_absent(harness.settings.data_dir)
