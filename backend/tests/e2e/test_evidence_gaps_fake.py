"""Evidence gaps must never produce PASSED: missing baseline, generated-only tests."""

from __future__ import annotations

import io
import shutil
import zipfile
from pathlib import Path

import pytest

from app.schemas import TestReport
from tests.conftest import FIXTURE_APP
from tests.fake_responses import FASTAPI_TESTS, build_responses
from tests.helpers import zip_directory

pytestmark = pytest.mark.e2e


def test_missing_baseline_interpreter_is_partially_verified(make_harness) -> None:
    responses = build_responses("good")
    responses["discovery"] = {
        **responses["discovery"],
        "source_stack": "Python 2.7 / Flask",
        # An interpreter that does not exist on the host -> baseline unavailable (never fabricated).
        "runbook": {"setup": [], "build": [], "test": ["python9.9 -m pytest -q"], "junit_globs": []},
    }
    harness = make_harness(responses)
    job_id = harness.submit().json()["job_id"]
    status = harness.wait(job_id)
    report = TestReport.model_validate(harness.client.get(f"/api/v1/migrations/{job_id}/report").json())
    assert status["status"] == "completed"
    assert report.overall_status == "PARTIALLY_VERIFIED", report.status_reasons
    assert not report.baseline.available
    assert "python9.9" in report.baseline.reason
    assert report.target.totals.passed == 7
    assert all(t.baseline_result == "not_run" for t in report.per_test)


def test_generated_tests_only_is_partially_verified(make_harness, tmp_path: Path) -> None:
    project = tmp_path / "no_tests_app"
    shutil.copytree(FIXTURE_APP, project, ignore=shutil.ignore_patterns("tests", "__pycache__", ".pytest_cache"))
    archive = zip_directory(project, tmp_path / "no_tests.zip")

    responses = build_responses("good")
    responses["planning"] = {
        **responses["planning"],
        "tasks": [t for t in responses["planning"]["tasks"] if t["id"] != "t3"],
    }
    responses["test_generation"] = {"files": [
        {"path": "tests/generated/test_api_behaviour.py", "content": FASTAPI_TESTS, "rationale": "Derived from Flask routes."},
        {"path": "../../escape_test.py", "content": "x = 1", "rationale": "unsafe path must be dropped"},
    ], "notes": []}
    harness = make_harness(responses)
    job_id = harness.submit(zip_path=archive).json()["job_id"]
    status = harness.wait(job_id)
    report = TestReport.model_validate(harness.client.get(f"/api/v1/migrations/{job_id}/report").json())

    assert status["status"] == "completed"
    assert report.overall_status == "PARTIALLY_VERIFIED", report.status_reasons
    assert report.generated_tests == ["tests/generated/test_api_behaviour.py"]
    assert report.per_test and all(t.generated for t in report.per_test)
    assert all(t.target_result == "passed" for t in report.per_test)
    assert any("generated" in r.lower() for r in report.status_reasons)
    zf = zipfile.ZipFile(io.BytesIO(harness.client.get(f"/api/v1/migrations/{job_id}/download").content))
    assert "migrated_project/tests/generated/test_api_behaviour.py" in zf.namelist()
    assert not any("escape_test" in n for n in zf.namelist())
