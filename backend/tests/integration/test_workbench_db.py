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
from app.llm.base import LLMUnavailable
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
        admin_api_token=ADMIN_TOKEN,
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
        return OutageLLM(build_responses("good"), model=spec.model)

    with TestClient(create_app(settings=settings, llm_factory=factory)) as client:
        yield client, settings, tmp


ADMIN_TOKEN = "admin-test-token-" + "x" * 24
ADMIN = {"X-Admin-Token": ADMIN_TOKEN}


# Simulated provider outage: after ``after`` successful migration answers, every model reports its
# quota as used up for an hour; ``validate`` makes the start/resume check fail too.
OUTAGE: dict = {"after": None, "count": 0, "validate": False}


class OutageLLM(FakeLLMClient):
    def _generate(self, *, system, prompt, schema, meta):  # noqa: ANN001
        if OUTAGE["after"] is not None and meta.get("agent") == "migration":
            with self._lock:
                OUTAGE["count"] += 1
                out = OUTAGE["count"] > OUTAGE["after"]
            if out:
                raise LLMUnavailable(f"Gemini quota reached for {self.model}.", 3600)
        return super()._generate(system=system, prompt=prompt, schema=schema, meta=meta)

    def validate_credentials(self) -> None:
        if OUTAGE["validate"]:
            raise LLMUnavailable(f"Gemini quota reached for {self.model}.", 1800)
        super().validate_credentials()


def _register(client: TestClient, email: str) -> dict:
    resp = client.post("/api/auth/register", json={"email": email, "password": "correct-horse-1", "full_name": "Test"})
    assert resp.status_code == 201, resp.text
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


def _wait(client: TestClient, headers: dict, run_id: str, timeout_s: float = 900,
          until: tuple[str, ...] = ("completed", "failed")) -> dict:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        run = client.get(f"/api/runs/{run_id}", headers=headers).json()
        if run["status"] in until:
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

    # Only models from the catalog can be chosen; the admin API adds them.
    own = {"name": "Qwen local", "location": "self_hosted", "provider": "openai_compatible",
           "model": "Qwen2.5-32B-Instruct-AWQ", "base_url": "http://192.168.0.100:8001/v1"}
    unlisted = client.post("/api/settings/models", headers=headers, json=own)
    assert unlisted.status_code == 422 and "not in the model list" in unlisted.json()["detail"]
    added = client.post("/api/admin/model-catalog", headers=ADMIN, json={
        "provider": "openai_compatible", "model": "Qwen2.5-32B-Instruct-AWQ", "label": "Qwen 2.5 32B (AWQ)"})
    assert added.status_code == 201, added.text
    own.pop("base_url")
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


def test_run_pauses_when_every_model_is_out_and_resumes_where_it_stopped(harness) -> None:
    client, settings, tmp = harness
    headers = _register(client, "pause@example.com")
    ids = [client.post("/api/settings/models", headers=headers,
                       json={"name": name, "model": "gemini-2.5-pro", "api_key": key}).json()["id"]
           for name, key in (("Gemini A", TEST_API_KEY), ("Gemini B", "AIzaSy-second-pause-key-000999"))]
    client.put("/api/settings/models-roles", headers=headers, json={"primary_id": ids[0], "fallback_id": ids[1]})
    zip_path = project_zip(tmp)

    def project(name: str) -> str:
        resp = client.post("/api/projects", headers=headers, files={
            "source_archive": (zip_path.name, zip_path.read_bytes(), "application/zip")},
            data={"name": name, "migration_type": "Flask to FastAPI", "target_stack": "Python 3.12 / FastAPI"})
        assert resp.status_code == 201, resp.text
        return resp.json()["id"]

    def start_paused(project_id: str) -> dict:
        OUTAGE.update(after=1, count=0, validate=False)
        started = client.post(f"/api/projects/{project_id}/runs", headers=headers, json={"model_slot": "primary"})
        assert started.status_code == 202, started.text
        return _wait(client, headers, started.json()["id"], until=("paused", "completed", "failed"))

    try:
        pid = project("Paused API")
        run = start_paused(pid)
        assert run["status"] == "paused", run
        pause = run["pause"]
        assert pause["kind"] == "models" and pause["phase"] == "migration" and pause["available_at"]
        assert [m["role"] for m in pause["models"]] == ["primary", "fallback"]
        assert all(m["available_at"] for m in pause["models"]) and "quota" in pause["models"][0]["reason"]
        job = settings.jobs_dir / run["id"]
        assert (job / "checkpoint.json").is_file() and (job / "llm_journal.jsonl").is_file()
        assert TEST_API_KEY not in (job / "checkpoint.json").read_text(encoding="utf-8")
        conflict = client.post(f"/api/projects/{pid}/runs", headers=headers, json={})
        assert conflict.status_code == 409 and "paused" in conflict.json()["detail"]

        OUTAGE["validate"] = True  # still out: stays paused, with fresh times
        still = client.post(f"/api/runs/{run['id']}/resume", headers=headers)
        assert still.status_code == 409 and "Still not available" in still.json()["detail"]
        assert client.get(f"/api/runs/{run['id']}", headers=headers).json()["status"] == "paused"

        OUTAGE.update(after=None, validate=False)  # the models are back
        resumed = client.post(f"/api/runs/{run['id']}/resume", headers=headers)
        assert resumed.status_code == 200, resumed.text
        assert client.post(f"/api/runs/{run['id']}/resume", headers=headers).status_code == 409  # not twice
        done = _wait(client, headers, run["id"])
        assert done["status"] == "completed" and done["overall_status"] == "PASSED" and done["pause"] is None, done
        messages = [e["message"] for e in client.get(f"/api/runs/{run['id']}/events", headers=headers).json()]
        assert any(m.startswith("Paused:") for m in messages)
        assert any(m.startswith("resumed at migration") for m in messages)
        assert any("reused" in m and "saved before the pause" in m for m in messages)  # no second payment
        assert not job.exists()  # stored in the database, folder removed

        # Stop a paused run instead: partial results are kept.
        run2 = start_paused(pid)
        assert run2["status"] == "paused"
        assert client.post(f"/api/runs/{run2['id']}/stop", headers=headers).status_code == 200
        stopped = _wait(client, headers, run2["id"])
        assert stopped["status"] == "failed" and stopped["overall_status"] == "FAILED"
        assert any("Stopped by the user" in e for e in stopped["errors"])
        assert client.get(f"/api/runs/{run2['id']}/report", headers=headers).status_code == 200

        # Deleting a project removes the saved state of its paused run.
        pid3 = project("Paused then deleted")
        run3 = start_paused(pid3)
        assert run3["status"] == "paused" and (settings.jobs_dir / run3["id"]).is_dir()
        assert client.delete(f"/api/projects/{pid3}", headers=headers).status_code == 204
        assert not (settings.jobs_dir / run3["id"]).exists()
    finally:
        OUTAGE.update(after=None, count=0, validate=False)


def test_model_catalog_is_managed_by_the_admin_api_only(harness) -> None:
    client, _, _ = harness
    headers = _register(client, "catalog@example.com")
    listed = client.get("/api/settings/model-catalog", headers=headers).json()
    assert {"claude-opus-5-5", "gpt-4.1", "gemini-2.5-pro"} <= {m["model"] for m in listed}

    # No token, a wrong token, or a user's login token: refused.
    body = {"provider": "anthropic", "model": "claude-fable-5-2", "label": "Claude Fable 5.2"}
    assert client.post("/api/admin/model-catalog", json=body).status_code == 401
    assert client.post("/api/admin/model-catalog", headers={"X-Admin-Token": "wrong"}, json=body).status_code == 401
    assert client.post("/api/admin/model-catalog", headers=headers, json=body).status_code == 401

    entry = client.post("/api/admin/model-catalog", headers=ADMIN, json=body).json()
    assert client.post("/api/admin/model-catalog", headers=ADMIN, json=body).status_code == 409
    claude = {"name": "Fable", "provider": "anthropic", "model": "claude-fable-5-2", "api_key": "sk-ant-test-0000111122"}
    mine = client.post("/api/settings/models", headers=headers, json=claude)
    assert mine.status_code == 201, mine.text

    # Retired: hidden from users and cannot be added again, but the existing entry still saves.
    retired = client.patch(f"/api/admin/model-catalog/{entry['id']}", headers=ADMIN, json={"is_active": False}).json()
    assert retired["is_active"] is False
    assert "claude-fable-5-2" not in {m["model"] for m in client.get("/api/settings/model-catalog", headers=headers).json()}
    assert client.post("/api/settings/models", headers=headers, json={**claude, "name": "Again"}).status_code == 422
    assert client.put(f"/api/settings/models/{mine.json()['id']}", headers=headers,
                      json={**claude, "name": "Fable renamed"}).status_code == 200
    assert any(m["model"] == "claude-fable-5-2" and not m["is_active"]
               for m in client.get("/api/admin/model-catalog", headers=ADMIN).json())
    assert client.delete(f"/api/admin/model-catalog/{entry['id']}", headers=ADMIN).status_code == 204
