"""A wrong GENERATED test must not push the repair loop into changing correct product code.

Recreates a real run: the project had no tests, the generated test expected a response key the
original API never returned, and repair "fixed" a file the plan kept unchanged to satisfy it.
"""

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

GENERATED = "tests/generated/test_api_behaviour.py"
WRONG_TEST = '''

def test_create_reports_currency(client):
    resp = client.post("/items", json={"name": "pen", "price": 1.5})
    assert resp.status_code == 201
    assert resp.json()["currency"] == "EUR"
'''
CORRECTED_TEST = '''

def test_create_reports_currency(client):
    resp = client.post("/items", json={"name": "pen", "price": 1.5})
    assert resp.status_code == 201
    assert "currency" not in resp.json()
'''
STORE_WITH_CURRENCY = 'CURRENCY = "EUR"  # added only to satisfy a wrong generated test\n'


def _run(make_harness, tmp_path: Path, category: str) -> tuple[TestReport, zipfile.ZipFile, dict]:
    project = tmp_path / "no_tests_app"
    shutil.copytree(FIXTURE_APP, project, ignore=shutil.ignore_patterns("tests", "__pycache__", ".pytest_cache"))
    archive = zip_directory(project, tmp_path / "no_tests.zip")
    original_store = (project / "store.py").read_text(encoding="utf-8")
    seen: dict = {"root_cause": [], "repair": []}

    responses = build_responses("good")
    tasks = [t for t in responses["planning"]["tasks"] if t["id"] != "t3"]
    for task in tasks:  # the plan keeps the framework-independent store as it is
        if task["source_path"] == "store.py":
            task.update(action="copy_unchanged", depends_on=[])
    responses["planning"] = {**responses["planning"], "tasks": tasks}
    responses["test_generation"] = {"files": [
        {"path": GENERATED, "content": FASTAPI_TESTS + WRONG_TEST, "rationale": "Derived from the routes."}], "notes": []}

    def root_cause(prompt: str, meta: dict) -> dict:
        seen["root_cause"].append(prompt)
        names = __import__("re").findall(r'"name":\s*"([^"]+)"', prompt)
        return {"items": [{"test_name": n, "category": category, "explanation": "expects a currency key",
                           "suspected_files": ["store.py"]} for n in names]}

    def repair(prompt: str, meta: dict) -> dict:
        seen["repair"].append(prompt)
        patches = [{"path": "store.py", "content": STORE_WITH_CURRENCY + original_store, "rationale": "add currency"}]
        if category == "test_defect":
            patches.append({"path": GENERATED, "content": FASTAPI_TESTS + CORRECTED_TEST,
                            "rationale": "the original API never returns a currency key"})
        return {"patches": patches, "notes": []}

    responses["root_cause"], responses["repair"] = root_cause, repair
    harness = make_harness(responses)
    job_id = harness.submit(zip_path=archive, max_repair_iterations="1").json()["job_id"]
    assert harness.wait(job_id)["status"] == "completed"
    report = TestReport.model_validate(harness.client.get(f"/api/v1/migrations/{job_id}/report").json())
    zf = zipfile.ZipFile(io.BytesIO(harness.client.get(f"/api/v1/migrations/{job_id}/download").content))
    assert zf.read("migrated_project/store.py").decode("utf-8") == original_store, "planned-unchanged file was modified"
    seen["original_store"] = original_store
    return report, zf, seen


def test_repair_cannot_change_planned_unchanged_file_for_generated_tests(make_harness, tmp_path: Path) -> None:
    report, _, seen = _run(make_harness, tmp_path, "migration_defect")
    rejected = [r for it in report.repair_iterations for r in it.rejected_patches]
    assert any(r.startswith("store.py: planned unchanged") for r in rejected), rejected
    assert "patches to them WILL BE REJECTED" in seen["repair"][0]
    assert report.overall_status == "FAILED"  # the wrong generated test still fails, but the code stayed correct


def test_wrong_generated_test_is_corrected_instead_of_the_code(make_harness, tmp_path: Path) -> None:
    report, zf, seen = _run(make_harness, tmp_path, "test_defect")
    prompt = seen["root_cause"][0]
    assert '"generated_only": true' in prompt and "original_source:store.py" in prompt
    assert '"category": "test_defect"' in seen["repair"][0]
    assert report.overall_status == "PARTIALLY_VERIFIED", report.status_reasons  # generated tests only: never PASSED
    assert report.per_test and all(t.target_result == "passed" and t.generated for t in report.per_test)
    assert any(m.path == GENERATED for m in report.test_modifications)
    assert '"currency" not in resp.json()' in zf.read(f"migrated_project/{GENERATED}").decode("utf-8")
