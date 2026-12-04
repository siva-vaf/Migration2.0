"""Optional: run the sample Flask app through REAL Gemini. Skipped unless GEMINI_API_KEY is set.

    GEMINI_API_KEY=... GEMINI_MODEL=gemini-2.5-flash pytest tests/e2e/test_real_gemini.py -s

The outcome depends on the model, so only the contract is asserted (finished job,
valid report schema, no key leakage, PASSED only with full evidence).
"""

from __future__ import annotations

import io
import os
import time
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.schemas import TestReport
from tests.conftest import assert_secret_absent, project_zip, sample_pdf

API_KEY = os.environ.get("GEMINI_API_KEY", "")
MODEL = os.environ.get("GEMINI_MODEL", "gemini-2.5-flash")

pytestmark = [
    pytest.mark.e2e,
    pytest.mark.real_gemini,
    pytest.mark.skipif(not API_KEY, reason="GEMINI_API_KEY not set"),
]


def test_sample_flask_app_with_real_gemini(tmp_path: Path) -> None:
    settings = Settings(_env_file=None, data_dir=tmp_path / "data", venv_system_site_packages=True,
                        command_timeout_s=600, token_budget=1_500_000)
    with TestClient(create_app(settings=settings)) as client:
        with open(project_zip(tmp_path), "rb") as fh:
            resp = client.post(
                "/api/v1/migrations",
                data={"migration_type": "Flask 3 to FastAPI", "target_stack": "Python 3.12 / FastAPI",
                      "gemini_model": MODEL, "gemini_api_key": API_KEY, "max_repair_iterations": "2"},
                files={"project_zip": ("sample_flask_app.zip", fh.read(), "application/zip"),
                       "technical_document": ("guide.pdf", sample_pdf(), "application/pdf")},
            )
        assert resp.status_code == 202, resp.text
        job_id = resp.json()["job_id"]
        deadline = time.monotonic() + 1800
        while time.monotonic() < deadline:
            status = client.get(f"/api/v1/migrations/{job_id}").json()
            if status["status"] in ("completed", "failed"):
                break
            time.sleep(3)
        else:
            pytest.fail("real Gemini job did not finish in 30 minutes")
        print(f"\nstatus={status['status']} overall={status['overall_status']} errors={status['errors']}")
        report = TestReport.model_validate(client.get(f"/api/v1/migrations/{job_id}/report").json())
        print("reasons:", report.status_reasons)
        if report.overall_status == "PASSED":
            assert report.baseline.available and report.target.build_ok
            assert report.per_test and all(t.target_result == "passed" for t in report.per_test)
        zf = zipfile.ZipFile(io.BytesIO(client.get(f"/api/v1/migrations/{job_id}/download").content))
        assert "reports/test_report.json" in zf.namelist()
    assert_secret_absent(settings.data_dir, API_KEY)
