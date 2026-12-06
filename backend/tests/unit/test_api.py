"""API contract: input validation, size limits, credential check, 404/409 semantics."""

from __future__ import annotations

import stat
import threading
import zipfile
from pathlib import Path

from app.llm.fake import FakeLLMClient
from tests.conftest import TEST_API_KEY, project_zip, sample_pdf
from tests.fake_responses import build_responses


def test_health(make_harness) -> None:
    harness = make_harness(build_responses())
    assert harness.client.get("/health").json()["status"] == "ok"


def _post(harness, *, zip_name="p.zip", zip_bytes=None, pdf_name="g.pdf", pdf_bytes=None, **form):
    data = {"migration_type": "Flask to FastAPI", "gemini_model": "gemini-2.5-pro", "gemini_api_key": TEST_API_KEY, **form}
    files = {
        "project_zip": (zip_name, zip_bytes if zip_bytes is not None else project_zip(harness.tmp).read_bytes(), "application/zip"),
        "technical_document": (pdf_name, pdf_bytes if pdf_bytes is not None else sample_pdf(), "application/pdf"),
    }
    return harness.client.post("/api/v1/migrations", data=data, files=files)


def test_rejects_wrong_file_types(make_harness) -> None:
    harness = make_harness(build_responses())
    assert _post(harness, zip_name="p.tar.gz").status_code == 400
    assert _post(harness, pdf_name="g.docx").status_code == 400
    resp = _post(harness, zip_bytes=b"not a zip at all")
    assert resp.status_code == 400 and "ZIP" in resp.json()["detail"]
    resp = _post(harness, pdf_bytes=b"%PDF-1.4 garbage")
    assert resp.status_code == 400 and "PDF" in resp.json()["detail"]
    assert _post(harness, pdf_bytes=b"").status_code == 400
    assert not list((harness.settings.jobs_dir).glob("*")) if harness.settings.jobs_dir.exists() else True


def test_size_limits(make_harness) -> None:
    harness = make_harness(build_responses(), max_zip_mb=1, max_pdf_mb=1)
    resp = _post(harness, zip_bytes=b"PK" + b"\0" * (2 * 1024 * 1024))
    assert resp.status_code == 413
    resp = _post(harness, pdf_bytes=b"%PDF-" + b"\0" * (2 * 1024 * 1024))
    assert resp.status_code == 413


def test_form_validation(make_harness) -> None:
    harness = make_harness(build_responses())
    assert _post(harness, max_repair_iterations="7").status_code == 422
    assert _post(harness, max_repair_iterations="-1").status_code == 422
    assert _post(harness, migration_type="  ").status_code == 400
    assert _post(harness, gemini_model="bad model name!").status_code == 400
    resp = harness.client.post("/api/v1/migrations", data={"migration_type": "x"})
    assert resp.status_code == 422
    assert TEST_API_KEY not in resp.text


def test_invalid_credentials_fail_fast_with_400(make_harness, tmp_path: Path) -> None:
    harness = make_harness(build_responses())
    harness.client.app.state  # noqa: B018 - ensure app is live

    from app.main import create_app
    from fastapi.testclient import TestClient

    def bad_factory(spec, settings):  # noqa: ANN001
        return FakeLLMClient({}, valid_credentials=False)

    with TestClient(create_app(settings=harness.settings, llm_factory=bad_factory)) as client:
        harness.client = client
        resp = _post(harness)
    assert resp.status_code == 400
    assert "Gemini key/model check failed" in resp.json()["detail"]
    assert TEST_API_KEY not in resp.text
    jobs = harness.settings.jobs_dir
    assert not jobs.exists() or not any(jobs.iterdir())


def test_fallback_model_used_when_primary_check_fails(make_harness) -> None:
    harness = make_harness(build_responses())
    from app.main import create_app
    from fastapi.testclient import TestClient

    def factory(spec, settings):  # noqa: ANN001
        return FakeLLMClient(build_responses(), model=spec.model, valid_credentials=spec.model != "gemini-2.5-pro")

    with TestClient(create_app(settings=harness.settings, llm_factory=factory)) as client:
        harness.client = client
        assert _post(harness, fallback_model="bad model!").status_code == 400
        resp = _post(harness, fallback_model="gemini-2.5-flash")
        assert resp.status_code == 202
        job = harness.settings.jobs_dir / resp.json()["job_id"]
        assert '"fallback_model": "gemini-2.5-flash"' in (job / "job.json").read_text(encoding="utf-8")
        resp = _post(harness)  # no fallback: the failing primary is rejected
        assert resp.status_code == 400


def test_fallback_with_its_own_api_key(make_harness) -> None:
    harness = make_harness(build_responses())
    from app.main import create_app
    from app.security import registry
    from fastapi.testclient import TestClient

    fallback_key = "AIzaFALLBACK-key-0123456789abcdef"
    used: list[tuple[str, str]] = []

    def factory(spec, settings):  # noqa: ANN001
        used.append((spec.model, spec.api_key))
        return FakeLLMClient(build_responses(), model=spec.model, valid_credentials=spec.api_key == fallback_key)

    with TestClient(create_app(settings=harness.settings, llm_factory=factory)) as client:
        harness.client = client
        # Same model, different key: the primary key is out of quota, the second key still works.
        resp = _post(harness, fallback_api_key=fallback_key)
        assert resp.status_code == 202
        assert used[-1] == ("gemini-2.5-pro", fallback_key)
        job_id = resp.json()["job_id"]
        harness.wait(job_id)
        for path in (harness.settings.jobs_dir / job_id).rglob("*"):
            if path.is_file() and path.suffix in {".json", ".md", ".log", ".txt"}:
                assert fallback_key not in path.read_text(encoding="utf-8", errors="ignore")
        resp = _post(harness, fallback_model="gemini-2.5-flash", fallback_api_key="x" * 513)
        assert resp.status_code == 400
    assert fallback_key not in registry._secrets  # released when the job ended


def test_unknown_job_and_invalid_ids(make_harness) -> None:
    harness = make_harness(build_responses())
    assert harness.client.get("/api/v1/migrations/" + "0" * 32).status_code == 404
    assert harness.client.get("/api/v1/migrations/..%2F..%2Fetc").status_code == 404
    assert harness.client.get("/api/v1/migrations/abc/report").status_code == 404


def test_report_and_download_409_while_running(make_harness) -> None:
    gate = threading.Event()
    responses = build_responses()
    original = responses["discovery"]

    def slow_discovery(prompt: str, meta: dict) -> dict:
        gate.wait(timeout=60)
        return original

    responses["discovery"] = slow_discovery
    harness = make_harness(responses)
    job_id = harness.submit().json()["job_id"]
    try:
        assert harness.client.get(f"/api/v1/migrations/{job_id}/report").status_code == 409
        assert harness.client.get(f"/api/v1/migrations/{job_id}/download").status_code == 409
        status = harness.client.get(f"/api/v1/migrations/{job_id}").json()
        assert status["status"] in ("queued", "running")
    finally:
        gate.set()
    harness.wait(job_id)


def test_traversal_zip_fails_job_with_partial_report(make_harness, tmp_path: Path) -> None:
    evil = tmp_path / "evil.zip"
    with zipfile.ZipFile(evil, "w") as zf:
        zf.writestr("app.py", "print(1)")
        zf.writestr("../../escape.txt", "pwned")
    harness = make_harness(build_responses())
    resp = harness.submit(zip_path=evil)
    assert resp.status_code == 202
    status = harness.wait(resp.json()["job_id"], timeout_s=60)
    assert status["status"] == "failed" and status["overall_status"] == "FAILED"
    assert any("path traversal" in e for e in status["errors"])
    assert not (harness.settings.data_dir.parent / "escape.txt").exists()
    report = harness.client.get(f"/api/v1/migrations/{resp.json()['job_id']}/report").json()
    assert report["overall_status"] == "FAILED"


def test_source_is_read_only_after_ingest(make_harness) -> None:
    responses = build_responses()
    responses["discovery"] = lambda prompt, meta: (_ for _ in ()).throw(RuntimeError("stop after ingest"))
    harness = make_harness(responses)
    job_id = harness.submit().json()["job_id"]
    harness.wait(job_id, timeout_s=60)
    src = harness.settings.jobs_dir / job_id / "work" / "source" / "app.py"
    assert src.exists()
    assert not src.stat().st_mode & stat.S_IWRITE
