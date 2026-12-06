"""Workbench API against a real PostgreSQL test database, with the core pipeline and a fake LLM.

Uses the connection settings of backend/.env but the database ``<LOCAL_DB_NAME>_test`` (created if
missing, schemas rebuilt for every test session). Skipped when PostgreSQL is not reachable.
"""

from __future__ import annotations

import io
import time
import uuid
import zipfile
from collections.abc import Iterator
from pathlib import Path

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.config import Settings
from app.db.session import Database
from app.llm.fake import FakeLLMClient
from app.main import create_app
from tests.conftest import TEST_API_KEY, assert_secret_absent, project_zip, sample_pdf
from tests.fake_responses import build_responses

pytestmark = [pytest.mark.e2e, pytest.mark.db]
SECOND_KEY = "AIzaSy-SECOND-test-only-key-9876543210"


def _test_settings(tmp: Path) -> Settings:
    env = Settings()  # reads backend/.env for the connection only
    if not env.db_name:
        pytest.skip("LOCAL_DB_NAME is not set in backend/.env")
    return Settings(
        _env_file=None, db_user=env.db_user, db_password=env.db_password, db_host=env.db_host, db_port=env.db_port,
        db_name=f"{env.db_name}_test", jwt_secret="t" * 48, secrets_key=Fernet.generate_key().decode(),
        data_dir=tmp / "data", venv_system_site_packages=True, command_timeout_s=300, max_concurrent_jobs=2,
    )


def _ensure_database(settings: Settings) -> None:
    import psycopg
    from psycopg import sql

    try:
        conn = psycopg.connect(host=settings.db_host, port=settings.db_port, user=settings.db_user,
                               password=settings.db_password, dbname="postgres", autocommit=True, connect_timeout=3)
    except psycopg.OperationalError as exc:
        pytest.skip(f"PostgreSQL is not reachable: {type(exc).__name__}")
    with conn:
        if not conn.execute("SELECT 1 FROM pg_database WHERE datname = %s", (settings.db_name,)).fetchone():
            conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(settings.db_name)))


@pytest.fixture(scope="module")
def harness(tmp_path_factory: pytest.TempPathFactory) -> Iterator[tuple[TestClient, Settings, Path]]:
    tmp = tmp_path_factory.mktemp("workbench")
    settings = _test_settings(tmp)
    _ensure_database(settings)
    db = Database(settings)
    with db.engine.begin() as conn:  # fresh schemas for every session
        for schema in ("migration", "workspace", "settings", "identity"):
            conn.execute(text(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE'))
        conn.execute(text("DROP TABLE IF EXISTS public.alembic_version"))
    db.dispose()

    def factory(spec, _settings: Settings) -> FakeLLMClient:  # noqa: ANN001
        return FakeLLMClient(build_responses("good"), model=spec.model)

    with TestClient(create_app(settings=settings, llm_factory=factory)) as client:
        yield client, settings, tmp


def _register(client: TestClient, email: str) -> dict:
    resp = client.post("/api/auth/register", json={"email": email, "password": "correct-horse-1", "full_name": "Test"})
    assert resp.status_code == 201, resp.text
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


def _wait(client: TestClient, headers: dict, run_id: str, timeout_s: float = 900) -> dict:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        run = client.get(f"/api/runs/{run_id}", headers=headers).json()
        if run["status"] in ("completed", "failed"):
            return run
        time.sleep(0.5)
    raise AssertionError(f"run {run_id} did not finish: {run}")


def test_auth_flow(harness) -> None:
    client, _, _ = harness
    assert client.get("/api/auth/providers").json() == {"password": True, "github": False}
    headers = _register(client, "alice@example.com")
    assert client.post("/api/auth/register", json={"email": "ALICE@example.com", "password": "another-pass-1"}).status_code == 409
    assert client.post("/api/auth/login", json={"email": "alice@example.com", "password": "wrong-pass"}).status_code == 401
    login = client.post("/api/auth/login", json={"email": "Alice@Example.com", "password": "correct-horse-1"})
    assert login.status_code == 200 and login.json()["user"]["has_password"] is True
    assert client.get("/api/auth/me").status_code == 401
    assert client.get("/api/auth/me", headers={"Authorization": "Bearer nonsense"}).status_code == 401
    me = client.patch("/api/auth/me", headers=headers, json={"full_name": "Alice A", "role": "Engineer"}).json()
    assert me["full_name"] == "Alice A" and me["role"] == "Engineer"
    assert client.post("/api/auth/change-password", headers=headers,
                       json={"current_password": "bad", "new_password": "new-password-1"}).status_code == 400
    assert client.post("/api/auth/change-password", headers=headers,
                       json={"current_password": "correct-horse-1", "new_password": "new-password-1"}).status_code == 204
    assert client.post("/api/auth/login", json={"email": "alice@example.com", "password": "new-password-1"}).status_code == 200
    assert client.get("/api/auth/github/login", follow_redirects=False).status_code == 404  # not configured


def test_models_are_stored_encrypted(harness) -> None:
    client, settings, _ = harness
    headers = _register(client, "keys@example.com")
    gemini = {"name": "Gemini Pro", "location": "cloud", "provider": "gemini", "model": "gemini-2.5-pro"}
    assert client.post("/api/settings/models", headers=headers, json=gemini).status_code == 422  # key required
    out = client.post("/api/settings/models", headers=headers, json={**gemini, "api_key": TEST_API_KEY}).json()
    assert out["api_key_hint"] == "••••" + TEST_API_KEY[-4:] and TEST_API_KEY not in str(out)
    assert out["role"] == "primary"  # the first model becomes the primary
    assert client.post("/api/settings/models", headers=headers,
                       json={**gemini, "api_key": TEST_API_KEY}).status_code == 409  # names are unique
    # Changing only the model keeps the stored key.
    out = client.put(f"/api/settings/models/{out['id']}", headers=headers,
                     json={**gemini, "model": "gemini-2.5-flash"}).json()
    assert out["model"] == "gemini-2.5-flash" and out["api_key_hint"].endswith(TEST_API_KEY[-4:])
    assert client.post(f"/api/settings/models/{out['id']}/test", headers=headers).json()["ok"] is True

    # Own server: no key needed; the URL is checked.
    own = {"name": "Qwen local", "location": "self_hosted", "provider": "openai_compatible",
           "model": "Qwen2.5-32B-Instruct-AWQ"}
    assert client.post("/api/settings/models", headers=headers, json=own).status_code == 422  # URL required
    assert client.post("/api/settings/models", headers=headers,
                       json={**own, "base_url": "ftp://x"}).status_code == 422
    local = client.post("/api/settings/models", headers=headers,
                        json={**own, "base_url": "http://192.168.0.100:8001/v1/"}).json()
    assert local["base_url"] == "http://192.168.0.100:8001/v1" and local["api_key_hint"] == "" and local["role"] is None
    assert client.post("/api/settings/models", headers=headers,
                       json={**own, "name": "x", "location": "cloud", "base_url": "http://h"}).status_code == 422

    # Any model can be primary or fallback, but not both.
    roles = {"primary_id": local["id"], "fallback_id": out["id"]}
    vault = client.put("/api/settings/models-roles", headers=headers, json=roles).json()
    assert vault["primary_id"] == local["id"] and vault["fallback_id"] == out["id"]
    assert {m["name"]: m["role"] for m in vault["models"]} == {"Gemini Pro": "fallback", "Qwen local": "primary"}
    assert client.put("/api/settings/models-roles", headers=headers,
                      json={"primary_id": out["id"], "fallback_id": out["id"]}).status_code == 422
    other = _register(client, "other@example.com")
    assert client.put("/api/settings/models-roles", headers=other, json={"primary_id": out["id"]}).status_code == 404
    assert client.delete(f"/api/settings/models/{out['id']}", headers=other).status_code == 404

    db = Database(settings)
    with db.engine.connect() as conn:
        blobs = [bytes(r[0]) for r in conn.execute(text(
            "SELECT api_key_encrypted FROM settings.model_configurations WHERE api_key_encrypted IS NOT NULL"))]
    db.dispose()
    assert blobs and all(TEST_API_KEY.encode() not in b for b in blobs)
    assert client.delete(f"/api/settings/models/{out['id']}", headers=headers).status_code == 204
    assert client.get("/api/settings/models", headers=headers).json()["fallback_id"] is None
    # Deleting the primary makes the fallback the new primary.
    gem = client.post("/api/settings/models", headers=headers, json={**gemini, "api_key": TEST_API_KEY}).json()
    client.put("/api/settings/models-roles", headers=headers, json={"primary_id": local["id"], "fallback_id": gem["id"]})
    assert client.delete(f"/api/settings/models/{local['id']}", headers=headers).status_code == 204
    vault = client.get("/api/settings/models", headers=headers).json()
    assert vault["primary_id"] == gem["id"] and vault["fallback_id"] is None
    prefs = client.put("/api/settings/preferences", headers=headers,
                       json={"theme": "dark", "editor_font_size": 14, "editor_word_wrap": True,
                             "default_max_repair_iterations": 2}).json()
    assert prefs["theme"] == "dark"
    assert client.get("/api/settings/preferences", headers=headers).json()["editor_font_size"] == 14


def test_project_run_is_stored_in_database(harness) -> None:
    client, settings, tmp = harness
    headers = _register(client, "runner@example.com")
    ids = [client.post("/api/settings/models", headers=headers,
                       json={"name": name, "model": "gemini-2.5-pro", "api_key": key}).json()["id"]
           for name, key in (("Gemini Pro", TEST_API_KEY), ("Gemini Pro (2nd key)", SECOND_KEY))]
    assert client.put("/api/settings/models-roles", headers=headers,
                      json={"primary_id": ids[0], "fallback_id": ids[1]}).status_code == 200

    zip_path = project_zip(tmp)
    files = {"source_archive": (zip_path.name, zip_path.read_bytes(), "application/zip"),
             "technical_document": ("guide.pdf", sample_pdf(), "application/pdf")}
    data = {"name": "Orders API", "migration_type": "Flask to FastAPI", "target_stack": "Python 3.12 / FastAPI"}
    resp = client.post("/api/projects", headers=headers, data=data, files=files)
    assert resp.status_code == 201, resp.text
    project = resp.json()
    assert {a["kind"] for a in project["assets"]} == {"source_archive", "technical_document"}
    folder = settings.projects_dir / project["id"]  # readable copies, kept until the project is deleted
    assert (folder / zip_path.name).read_bytes() == zip_path.read_bytes()
    assert (folder / "guide.pdf").read_bytes() == sample_pdf()
    assert client.post("/api/projects", headers=headers, data=data, files=files).status_code == 409

    listing = client.get(f"/api/projects/{project['id']}/source-files", headers=headers).json()
    assert "app.py" in {f["path"] for f in listing}
    content = client.get(f"/api/projects/{project['id']}/source-files/content", headers=headers,
                         params={"path": "app.py"}).json()
    assert "flask" in content["text"].lower()

    other = _register(client, "mallory@example.com")
    assert client.get(f"/api/projects/{project['id']}", headers=other).status_code == 404

    started = client.post(f"/api/projects/{project['id']}/runs", headers=headers, json={"model_slot": "primary"})
    assert started.status_code == 202, started.text
    run_id = started.json()["id"]
    assert client.post(f"/api/projects/{project['id']}/runs", headers=headers, json={}).status_code == 409
    assert client.get(f"/api/runs/{run_id}", headers=other).status_code == 404

    run = _wait(client, headers, run_id)
    assert run["status"] == "completed" and run["overall_status"] == "PASSED", run
    assert run["progress"] == 100 and run["phase"] == "done" and run["finished_at"]
    assert run["primary_model"] == "gemini-2.5-pro" and run["fallback_model"] == "gemini-2.5-pro"

    events = client.get(f"/api/runs/{run_id}/events", headers=headers).json()
    assert any(e["phase"] == "ingest" for e in events)
    later = client.get(f"/api/runs/{run_id}/events", headers=headers, params={"after": events[-2]["id"]}).json()
    assert [e["id"] for e in later] == [events[-1]["id"]]

    report = client.get(f"/api/runs/{run_id}/report", headers=headers).json()
    assert report["test_report"]["overall_status"] == "PASSED"
    assert {"migration_report.md", "test_report.md", "diff.patch"} <= set(report["documents"])
    doc = client.get(f"/api/runs/{run_id}/documents/migration_report.md", headers=headers)
    assert doc.status_code == 200 and doc.text

    tests = client.get(f"/api/runs/{run_id}/tests", headers=headers).json()
    assert len(tests) == 7 and all(t["target_result"] == "passed" for t in tests)
    iterations = client.get(f"/api/runs/{run_id}/iterations", headers=headers).json()
    assert iterations and iterations[0]["kind"] == "initial"

    changes = {f["path"]: f for f in client.get(f"/api/runs/{run_id}/files", headers=headers).json()}
    assert changes["app.py"]["change"] == "modified" and changes["app.py"]["additions"] > 0
    assert changes["static/logo.png"]["is_binary"]
    diff = client.get(f"/api/runs/{run_id}/files/content", headers=headers, params={"path": "app.py"}).json()
    assert "flask" in diff["source_text"].lower() and "FastAPI" in diff["target_text"]

    download = client.get(f"/api/runs/{run_id}/download", headers=headers)
    assert download.status_code == 200
    assert "migrated_project/app.py" in zipfile.ZipFile(io.BytesIO(download.content)).namelist()

    stats = client.get("/api/projects/stats", headers=headers).json()
    assert stats == {"projects": 1, "runs": 1, "running": 0, "passed": 1, "partially_verified": 0, "failed": 0}
    assert client.get("/api/projects", headers=headers).json()[0]["latest_run"]["id"] == run_id

    # Results live in the database: the job folder is gone and no key leaked anywhere.
    assert not (settings.jobs_dir / run_id).exists()
    assert_secret_absent(tmp)
    db = Database(settings)
    with db.engine.connect() as conn:
        dump = " ".join(str(r) for r in conn.execute(text(
            "SELECT message FROM migration.run_events UNION ALL SELECT documents::text FROM migration.run_reports "
            "UNION ALL SELECT coalesce(target_text, '') FROM migration.file_changes")))
    db.dispose()
    assert TEST_API_KEY not in dump and SECOND_KEY not in dump

    # A server start restores missing copies from the database and drops folders of deleted projects.
    from app.workbench.setup import sync_files

    stray = settings.projects_dir / str(uuid.uuid4())
    stray.mkdir()
    (folder / "guide.pdf").unlink()
    sync_files(client.app.state.workbench)
    assert (folder / "guide.pdf").read_bytes() == sample_pdf()
    assert not stray.exists()

    assert client.delete(f"/api/projects/{project['id']}", headers=headers).status_code == 204
    assert not folder.exists()
    assert client.get(f"/api/runs/{run_id}", headers=headers).status_code == 404
