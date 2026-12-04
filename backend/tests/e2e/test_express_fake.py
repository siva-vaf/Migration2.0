"""Second stack, to prove nothing is Flask/Python specific: Express 4 -> Express 5 with Jest.

Runs the real pipeline offline from the LLM's point of view (FakeLLMClient), but really executes
`npm install`, `node --check` and `jest` in both the baseline and the target workspace.
Requires Node.js/npm on PATH and access to the npm registry (or a warm npm cache).
"""

from __future__ import annotations

import io
import shutil
import zipfile
from pathlib import Path

import pytest

from app.schemas import TestReport
from tests.fake_responses_express import EXPRESS5_APP, FIXTURE, build_express_responses
from tests.helpers import zip_directory

pytestmark = [
    pytest.mark.e2e,
    pytest.mark.skipif(not (shutil.which("node") and shutil.which("npm")), reason="Node.js/npm not installed"),
]

FORM = {"migration_type": "Express 4 to Express 5", "source_stack": "Node.js / Express 4 / Jest",
        "target_stack": "Node.js 22 / Express 5 / Jest"}


def _run(make_harness, tmp_path: Path, variant: str):
    responses = build_express_responses(variant)
    harness = make_harness(responses, command_timeout_s=600)
    archive = zip_directory(FIXTURE, tmp_path / "express_app.zip")
    resp = harness.submit(zip_path=archive, max_repair_iterations="2", **FORM)
    assert resp.status_code == 202, resp.text
    job_id = resp.json()["job_id"]
    status = harness.wait(job_id, timeout_s=1200)
    report = TestReport.model_validate(harness.client.get(f"/api/v1/migrations/{job_id}/report").json())
    zf = zipfile.ZipFile(io.BytesIO(harness.client.get(f"/api/v1/migrations/{job_id}/download").content))
    return status, report, zf, responses, harness


def test_express4_to_express5_passes(make_harness, tmp_path: Path) -> None:
    status, report, zf, responses, harness = _run(make_harness, tmp_path, "good")
    assert status["status"] == "completed", status
    assert report.overall_status == "PASSED", report.status_reasons

    # Baseline really ran Jest on Express 4 and the target on Express 5, matched per test.
    assert report.baseline.available and report.baseline.totals.passed == 7
    assert report.target.totals.passed == 7
    assert len(report.per_test) == 7
    assert all(t.name.startswith("tests/app.test.js::items API > ") for t in report.per_test)
    assert all(t.baseline_result == "passed" and t.target_result == "passed" for t in report.per_test)

    phases = [(c.phase, c.cmd) for c in report.commands_executed]
    assert ("target_iter0:static", "node --check src/app.js") in phases
    assert any(p == "target_iter0:test" and "--json --outputFile=.mig_reports/jest_0.json" in c for p, c in phases)
    assert not any(c.startswith("python") for _, c in phases)  # nothing Python-specific ran
    assert not any("prepare" in p for p, _ in phases)            # no venv for a Node project

    # Non-Python contract check went through the LLM checker.
    assert responses["_seen"]["contract_check"]
    assert report.iterations[0].static_ok and report.iterations[0].passed == 7

    names = zf.namelist()
    assert "migrated_project/src/app.js" in names and "migrated_project/package.json" in names
    assert not any("node_modules" in n for n in names)
    assert '"express": "^5.1.0"' in zf.read("migrated_project/package.json").decode()
    assert "app.delete(" in zf.read("migrated_project/src/app.js").decode()
    migration_md = zf.read("reports/migration_report.md").decode()
    assert "| route | `DELETE /items/:id` |" in migration_md
    deps = zf.read("reports/dependency_changes.md").decode()
    assert "express" in deps and "^5.1.0" in deps


def test_express_syntax_error_caught_by_runbook_static_check(make_harness, tmp_path: Path) -> None:
    status, report, zf, responses, harness = _run(make_harness, tmp_path, "syntax")
    first, second = report.iterations[:2]
    assert first.static_ok is False and first.total == 0          # node --check failed; Jest not run
    assert second.static_ok is True and second.passed == 7
    assert report.overall_status == "PASSED", report.status_reasons
    log = zf.read("reports/logs/target_iter0/static_check.log").decode()
    assert "src/app.js" in log and "node --check src/app.js" in log
    assert "reports/logs/target_iter0/test_0.log" not in zf.namelist()
    assert harness.llms[0].calls_for("root_cause") == []           # static issues classified deterministically
    assert zf.read("migrated_project/src/app.js").decode() == EXPRESS5_APP
