"""Offline end-to-end tests through the real FastAPI routes with a FakeLLMClient.

The pipeline really extracts, runs the Flask baseline tests, writes the FastAPI
migration, runs the target tests with pytest in a per-workspace venv, and packages.
"""

from __future__ import annotations

import io
import json
import zipfile

import pytest

from app.schemas import TestReport
from tests.conftest import TEST_API_KEY, assert_secret_absent
from tests.fake_responses import build_responses

pytestmark = pytest.mark.e2e

EXPECTED_REPORTS = {
    "reports/test_report.json", "reports/test_report.md", "reports/migration_report.md",
    "reports/architecture_comparison.md", "reports/dependency_changes.md", "reports/unresolved_issues.md",
    "reports/diff.patch",
}


def _download(harness, job_id: str) -> zipfile.ZipFile:
    resp = harness.client.get(f"/api/v1/migrations/{job_id}/download")
    assert resp.status_code == 200
    assert resp.headers["content-type"] == "application/zip"
    return zipfile.ZipFile(io.BytesIO(resp.content))


def test_flask_to_fastapi_happy_path(make_harness) -> None:
    harness = make_harness(build_responses("good"))
    resp = harness.submit()
    assert resp.status_code == 202, resp.text
    body = resp.json()
    job_id = body["job_id"]
    assert body["status"] == "queued" and body["links"]["download"].endswith("/download")

    status = harness.wait(job_id)
    assert status["status"] == "completed", status
    assert status["progress"] == 100
    assert status["overall_status"] == "PASSED", status
    assert status["recent_events"]

    report = TestReport.model_validate(harness.client.get(f"/api/v1/migrations/{job_id}/report").json())
    assert report.overall_status == "PASSED", report.status_reasons
    assert report.baseline.available and report.baseline.totals.passed == 7
    assert report.target.build_ok and report.target.totals.passed == 7 and report.target.totals.failed == 0
    assert len(report.per_test) == 7
    assert all(t.baseline_result == "passed" and t.target_result == "passed" and not t.generated for t in report.per_test)
    assert report.model == "gemini-2.5-pro"
    assert any(c.phase.startswith("baseline:test") and c.exit_code == 0 for c in report.commands_executed)
    assert any(c.phase.startswith("target_iter0:test") and c.exit_code == 0 for c in report.commands_executed)
    assert report.repair_iterations == []
    assert [m.path for m in report.test_modifications] == ["tests/test_app.py"]
    assert report.token_usage.calls > 0

    zf = _download(harness, job_id)
    names = set(zf.namelist())
    assert EXPECTED_REPORTS <= names
    assert {"migrated_project/app.py", "migrated_project/store.py", "migrated_project/tests/test_app.py",
            "migrated_project/requirements.txt", "migrated_project/README.md", "migrated_project/static/logo.png",
            "manifest.json"} <= names
    assert not any(".mig_venv" in n or "__pycache__" in n or ".mig_reports" in n for n in names)
    assert any(n.startswith("reports/logs/baseline/") for n in names)
    assert any(n.startswith("reports/logs/target_iter0/") for n in names)
    assert "FastAPI" in zf.read("migrated_project/app.py").decode()
    assert "flask" not in zf.read("migrated_project/requirements.txt").decode().lower()
    TestReport.model_validate(json.loads(zf.read("reports/test_report.json")))
    patch = zf.read("reports/diff.patch").decode()
    assert "--- a/app.py" in patch and "+from fastapi import" in patch
    manifest = json.loads(zf.read("manifest.json"))
    assert manifest["model"] == "gemini-2.5-pro" and manifest["overall_status"] == "PASSED"
    listed = {f["path"]: f["sha256"] for f in manifest["files"]}
    assert "migrated_project/app.py" in listed and len(listed["migrated_project/app.py"]) == 64
    deps = zf.read("reports/dependency_changes.md").decode()
    assert "fastapi" in deps and "flask" in deps

    # The API key never reaches disk or the ZIP.
    assert_secret_absent(harness.settings.data_dir)
    for name in names:
        assert TEST_API_KEY.encode() not in zf.read(name)
    # Source stays immutable: target edits do not touch work/source.
    source_app = harness.settings.jobs_dir / job_id / "work" / "source" / "app.py"
    assert "from flask import" in source_app.read_text()


def test_repair_loop_stops_at_limit_and_never_passes(make_harness) -> None:
    harness = make_harness(build_responses("defect_unfixed"))
    resp = harness.submit(max_repair_iterations="2")
    assert resp.status_code == 202, resp.text
    job_id = resp.json()["job_id"]
    status = harness.wait(job_id)
    assert status["status"] == "completed"

    report = TestReport.model_validate(harness.client.get(f"/api/v1/migrations/{job_id}/report").json())
    assert report.overall_status in ("FAILED", "PARTIALLY_VERIFIED")
    assert report.overall_status != "PASSED"
    assert report.overall_status == "FAILED"
    assert [r.iteration for r in report.repair_iterations] == [1, 2]
    assert len(harness.llms[0].calls_for("repair")) == 2
    # The attempted test weakening was rejected and never applied.
    assert all(any("tests/test_app.py" in p and "assertion" in p for p in r.rejected_patches) for r in report.repair_iterations)
    assert not any(m.phase.startswith("repair") for m in report.test_modifications)
    delete = next(t for t in report.per_test if t.name.endswith("::test_delete"))
    assert delete.baseline_result == "passed" and delete.target_result == "failed"
    assert any("Repair budget exhausted after 2" in limitation for limitation in report.limitations)

    zf = _download(harness, job_id)
    assert "assert resp.status_code == 204" in zf.read("migrated_project/tests/test_app.py").decode()
    assert any(n.startswith("reports/logs/target_iter2/") for n in zf.namelist())
    assert "test_delete" in zf.read("reports/unresolved_issues.md").decode()


def test_parent_pytest_config_does_not_leak_into_workspaces(make_harness, tmp_path) -> None:
    """Regression: a pytest.ini above data/ (e.g. this repo's) made pytest pick a rootdir outside
    the workspace, so test names contained the job path and baseline/target never matched."""
    (tmp_path / "pytest.ini").write_text("[pytest]\naddopts = -p no:doesnotexist_plugin_xyz\n")
    harness = make_harness(build_responses("good"))
    job_id = harness.submit().json()["job_id"]
    harness.wait(job_id)
    report = TestReport.model_validate(harness.client.get(f"/api/v1/migrations/{job_id}/report").json())
    assert report.overall_status == "PASSED", report.status_reasons
    assert len(report.per_test) == 7
    assert all(t.name.startswith("tests.test_app::") for t in report.per_test)


def test_repair_loop_fixes_migration_defect(make_harness) -> None:
    harness = make_harness(build_responses("defect_fixed"))
    resp = harness.submit(max_repair_iterations="3")
    job_id = resp.json()["job_id"]
    status = harness.wait(job_id)
    report = TestReport.model_validate(harness.client.get(f"/api/v1/migrations/{job_id}/report").json())
    assert status["overall_status"] == report.overall_status == "PASSED", report.status_reasons
    assert len(report.repair_iterations) == 1
    assert report.repair_iterations[0].files_changed == ["app.py"]
    assert all(t.target_result == "passed" for t in report.per_test)
