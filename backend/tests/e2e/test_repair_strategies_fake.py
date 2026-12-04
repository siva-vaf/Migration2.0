"""Repair strategies end-to-end (offline): best-snapshot rollback, static check first,
whole-project multi-file repair, circle detection with one re-migration, per-iteration scores/tokens."""

from __future__ import annotations

import io
import zipfile

import pytest

from app.schemas import TestReport
from tests.fake_responses import DEFECTIVE_APP, FASTAPI_APP, build_responses

pytestmark = pytest.mark.e2e


def _run(harness, **form) -> tuple[TestReport, zipfile.ZipFile]:
    resp = harness.submit(**form)
    assert resp.status_code == 202, resp.text
    job_id = resp.json()["job_id"]
    harness.wait(job_id)
    report = TestReport.model_validate(harness.client.get(f"/api/v1/migrations/{job_id}/report").json())
    zf = zipfile.ZipFile(io.BytesIO(harness.client.get(f"/api/v1/migrations/{job_id}/download").content))
    return report, zf


def test_regressing_repair_is_rolled_back_and_best_snapshot_is_shipped(make_harness) -> None:
    harness = make_harness(build_responses("regress"))
    report, zf = _run(harness, max_repair_iterations="1")

    assert [(it.iteration, it.kind, it.passed, it.rolled_back) for it in report.iterations] == [
        (0, "initial", 6, False), (1, "repair", 5, True)]
    assert report.best_iteration == 0
    assert [it.is_best for it in report.iterations] == [True, False]
    assert report.repair_iterations[0].rolled_back
    # The ZIP and the report describe the best version, not the last attempt.
    assert zf.read("migrated_project/app.py").decode() == DEFECTIVE_APP
    assert report.target.totals.passed == 6
    health = next(t for t in report.per_test if t.name.endswith("::test_health"))
    assert health.target_result == "passed"
    assert report.overall_status == "FAILED"
    assert any("best snapshot (iteration 0)" in lim for lim in report.limitations)
    md = zf.read("reports/test_report.md").decode()
    assert "## Score per iteration" in md and "rolled back" in md


def test_static_check_catches_undefined_name_before_tests(make_harness) -> None:
    responses = build_responses("static")
    harness = make_harness(responses)
    report, zf = _run(harness, max_repair_iterations="2")

    first, second = report.iterations
    # JSONResponse is used in 5 places: 5 issues, but ONE error group (same message)
    assert first.static_ok is False and first.static_issues == 5 and first.error_groups == 1
    assert first.total == 0  # tests were skipped
    assert second.static_ok is True and second.passed == 7
    assert report.overall_status == "PASSED", report.status_reasons
    names = zf.namelist()
    assert "reports/logs/target_iter0/static_check.log" in names
    assert "reports/logs/target_iter0/test_0.log" not in names  # no full test run on static errors
    assert "JSONResponse" in zf.read("reports/logs/target_iter0/static_check.log").decode()
    llm = harness.llms[0]
    assert llm.calls_for("root_cause") == []  # static errors are classified without the model
    repair_meta = llm.calls_for("repair")[0]["meta"]
    assert repair_meta["whole_project"] is True
    assert {"app.py", "store.py", "tests/test_app.py", "requirements.txt"} <= set(repair_meta["files"])
    assert any(c.phase == "target_iter1:static" and c.exit_code == 0 for c in report.commands_executed)


def test_contract_mismatch_goes_to_repair_before_tests(make_harness) -> None:
    from tests.fake_responses import CONTRACT_VIOLATING_APP

    assert CONTRACT_VIOLATING_APP != FASTAPI_APP
    harness = make_harness(build_responses("contract"))
    report, zf = _run(harness, max_repair_iterations="2")

    first, second = report.iterations
    assert first.static_ok is False and first.total == 0  # contract mismatch blocked the test run
    log = zf.read("reports/logs/target_iter0/static_check.log").decode()
    assert "contract function 'create_app'" in log and "requires (store)" in log
    assert "reports/logs/target_iter0/test_0.log" not in zf.namelist()
    assert second.static_ok and second.passed == 7
    assert report.overall_status == "PASSED", report.status_reasons
    assert harness.llms[0].calls_for("root_cause") == []


def test_circle_detection_triggers_one_remigration(make_harness) -> None:
    responses = build_responses("circle")
    harness = make_harness(responses)
    report, zf = _run(harness, max_repair_iterations="4")

    kinds = [(it.kind, it.passed) for it in report.iterations]
    assert kinds == [("initial", 6), ("repair", 6), ("repair", 6), ("remigration", 7)], kinds
    assert report.overall_status == "PASSED", report.status_reasons
    llm = harness.llms[0]
    assert len(llm.calls_for("remigration")) == 1 and len(llm.calls_for("repair")) == 2
    assert "BINDING SHARED CONTRACT" in responses["_seen_prompts"]["remigration"][0]
    assert report.repair_iterations[-1].kind == "remigration"
    assert zf.read("migrated_project/app.py").decode() == FASTAPI_APP


def test_report_has_tokens_and_scores_per_iteration_and_contract(make_harness) -> None:
    responses = build_responses("defect_fixed")
    harness = make_harness(responses)
    report, zf = _run(harness, max_repair_iterations="3")

    assert len(report.iterations) == 2
    assert report.iterations[0].tokens_used > 0 and report.iterations[1].tokens_used > 0
    assert report.iterations[1].tokens_cumulative == report.iterations[0].tokens_cumulative + report.iterations[1].tokens_used
    assert report.iterations[0].error_groups == 1 and report.iterations[1].error_groups == 0
    assert report.best_iteration == 1
    # Every file migration prompt carried the binding contract.
    migration_prompts = responses["_seen_prompts"]["migration"]
    assert migration_prompts and all("BINDING SHARED CONTRACT" in p and "app:create_app" in p for p in migration_prompts)
    assert "Shared interfaces contract" in zf.read("reports/migration_report.md").decode()
