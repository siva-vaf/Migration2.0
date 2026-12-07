"""Workbench API against a real PostgreSQL test database, with the core pipeline and a fake LLM.

Uses the connection settings of backend/.env but the database ``<LOCAL_DB_NAME>_test`` (created if
missing, schemas rebuilt for every test session). Skipped when PostgreSQL is not reachable.
"""

from __future__ import annotations

import io
import time
import uuid
import zipfile
from datetime import timedelta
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


def _catalog_sql(settings: Settings, statement: str, **params) -> None:  # noqa: ANN003
    """Models are added to the catalog directly in the database (there is no API for it)."""
    db = Database(settings)
    with db.engine.begin() as conn:
        conn.execute(text(statement), params)
    db.dispose()


ADD_TO_CATALOG = ("INSERT INTO settings.model_catalog (id, provider, model, label) "
                  "VALUES (gen_random_uuid(), :provider, :model, :label)")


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

    # Only models from the catalog can be chosen; they are added in the database.
    own = {"name": "Qwen local", "location": "self_hosted", "provider": "openai_compatible",
           "model": "Qwen2.5-32B-Instruct-AWQ", "base_url": "http://192.168.0.100:8001/v1"}
    unlisted = client.post("/api/settings/models", headers=headers, json=own)
    assert unlisted.status_code == 422 and "not in the model list" in unlisted.json()["detail"]
    _catalog_sql(settings, ADD_TO_CATALOG, provider="openai_compatible", model="Qwen2.5-32B-Instruct-AWQ",
                 label="Qwen 2.5 32B (AWQ)")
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

        # The pause screen asks the models again every 15 minutes; a recent check is not repeated.
        checked = client.post(f"/api/runs/{run['id']}/check-models", headers=headers).json()
        assert checked["status"] == "paused" and checked["pause"]["checked_at"]
        assert all(m["available_at"] for m in checked["pause"]["models"])
        from app.workbench import launcher
        interval = launcher.PAUSED_CHECK_INTERVAL
        launcher.PAUSED_CHECK_INTERVAL = timedelta(minutes=1)  # minus the slack: check every time
        try:
            OUTAGE["validate"] = False
            ready = client.post(f"/api/runs/{run['id']}/check-models", headers=headers).json()
            assert ready["status"] == "paused" and ready["pause"]["checked_at"] > checked["pause"]["checked_at"]
            assert [m["role"] for m in ready["pause"]["models"]] == ["primary"]
            assert "ready to resume" in ready["pause"]["models"][0]["reason"]
        finally:
            launcher.PAUSED_CHECK_INTERVAL = interval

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


def test_model_catalog_is_read_only_for_users(harness) -> None:
    client, settings, _ = harness
    headers = _register(client, "catalog@example.com")
    listed = client.get("/api/settings/model-catalog", headers=headers).json()
    assert {"claude-opus-5-5", "gpt-4.1", "gemini-2.5-pro"} <= {m["model"] for m in listed}
    # No API changes the catalog.
    assert client.post("/api/settings/model-catalog", headers=headers, json={}).status_code == 405
    assert client.post("/api/admin/model-catalog", headers=headers, json={}).status_code == 404

    claude = {"name": "Fable", "provider": "anthropic", "model": "claude-fable-5-2", "api_key": "sk-ant-test-0000111122"}
    assert client.post("/api/settings/models", headers=headers, json=claude).status_code == 422  # not listed yet
    _catalog_sql(settings, ADD_TO_CATALOG, provider="anthropic", model="claude-fable-5-2", label="Claude Fable 5.2")
    mine = client.post("/api/settings/models", headers=headers, json=claude)
    assert mine.status_code == 201, mine.text

    # Hidden from the list: cannot be added again, but the existing entry still saves.
    _catalog_sql(settings, "UPDATE settings.model_catalog SET is_active = false WHERE model = :model",
                 model="claude-fable-5-2")
    assert "claude-fable-5-2" not in {m["model"] for m in client.get("/api/settings/model-catalog", headers=headers).json()}
    assert client.post("/api/settings/models", headers=headers, json={**claude, "name": "Again"}).status_code == 422
    assert client.put(f"/api/settings/models/{mine.json()['id']}", headers=headers,
                      json={**claude, "name": "Fable renamed"}).status_code == 200


# ------------------------------------------------------------------ GitHub as the code source
GH_TOKEN = "gho_" + "T" * 36
GH_SHA = "a" * 40


def _zip_bytes(files: dict[str, str]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, content in files.items():
            zf.writestr(name, content)
    return buf.getvalue()


def _github_api(state: dict):  # noqa: ANN202
    """A fake github.com / api.github.com for the connection, repositories, branches and the download."""
    import httpx

    def handle(request: httpx.Request) -> httpx.Response:
        path, auth = request.url.path, request.headers.get("authorization", "")
        if request.url.host == "github.com" and path == "/login/oauth/access_token":
            return httpx.Response(200, json={"access_token": GH_TOKEN, "scope": "repo,read:user,user:email"})
        if path.startswith("/applications/"):
            state["revoked"] = True
            return httpx.Response(204)
        if state.get("revoked") or auth != f"Bearer {GH_TOKEN}":
            return httpx.Response(401, json={"message": "Bad credentials"})
        if path == "/user":
            return httpx.Response(200, json={"id": 4242, "login": "octo", "name": "Octo Cat", "email": "octo@example.com",
                                             "avatar_url": "https://avatars.example/octo"})
        if path == "/user/repos":
            return httpx.Response(200, json=[{"full_name": "octo/shop", "name": "shop", "owner": {"login": "octo"},
                                              "description": "Flask shop", "private": True, "default_branch": "main",
                                              "language": "Python", "pushed_at": "2026-12-01T10:00:00Z"}])
        if path == "/repos/octo/shop/branches":
            return httpx.Response(200, json=[{"name": "main"}, {"name": "feature/x"}])
        if path == "/repos/octo/shop/commits/main":
            return httpx.Response(200, text=GH_SHA)
        if path == f"/repos/octo/shop/zipball/{GH_SHA}":
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w") as zf:
                zf.writestr(f"octo-shop-{GH_SHA[:7]}/app.py", "print('hi')\n")
                zf.writestr(f"octo-shop-{GH_SHA[:7]}/tests/test_old.py", "def test_old():\n    assert True\n")
            return httpx.Response(200, content=buf.getvalue())
        return httpx.Response(404, json={"message": "Not Found"})

    return httpx.MockTransport(handle)


def test_project_from_a_connected_github_repository(harness, monkeypatch) -> None:
    from urllib.parse import parse_qs, urlparse

    from app.workbench import github

    client, settings, _ = harness
    headers = _register(client, "octo@example.com")
    assert client.get("/api/github/status", headers=headers).json()["enabled"] is False
    fake: dict = {}
    monkeypatch.setattr(github, "transport", _github_api(fake))
    monkeypatch.setattr(settings, "github_client_id", "client-id-test")
    monkeypatch.setattr(settings, "github_client_secret", "client-secret-test")
    assert client.get("/api/github/status", headers=headers).json() == {
        "enabled": True, "connected": False, "login": None, "name": None, "email": None, "avatar_url": None,
        "can_read_private": False}
    assert client.get("/api/github/repos", headers=headers).status_code == 409  # not connected yet

    # Connect: GitHub's page, then the callback stores the token and returns to the wizard.
    url = client.post("/api/github/connect", headers=headers, json={"return_to": "https://evil.example/"}).json()["url"]
    query = parse_qs(urlparse(url).query)
    assert query["scope"] == ["repo read:user user:email"] and query["client_id"] == ["client-id-test"]
    back = client.get("/api/auth/github/callback", params={"code": "c0de", "state": query["state"][0]},
                      follow_redirects=False)
    assert back.status_code == 302 and back.headers["location"].endswith("/projects/new?github=connected")
    status = client.get("/api/github/status", headers=headers).json()
    assert status["connected"] and status["login"] == "octo" and status["can_read_private"]
    db = Database(settings)
    with db.engine.connect() as conn:
        stored = conn.execute(text("SELECT token_encrypted FROM identity.github_connections")).scalar_one()
    db.dispose()
    assert GH_TOKEN.encode() not in bytes(stored)

    repos = client.get("/api/github/repos", headers=headers).json()
    assert [r["full_name"] for r in repos] == ["octo/shop"] and repos[0]["private"] is True
    assert client.get("/api/github/repos/octo/shop/branches", headers=headers).json() == {"branches": ["main", "feature/x"]}

    form = {"name": "Shop from GitHub", "migration_type": "Flask to FastAPI", "github_repo": "octo/shop",
            "github_branch": "main"}
    files = {"technical_document": ("guide.pdf", sample_pdf(), "application/pdf")}
    both = client.post("/api/projects", headers=headers, data=form,
                       files={**files, "source_archive": ("p.zip", _zip_bytes({"a.py": "x"}), "application/zip")})
    assert both.status_code == 400
    created = client.post("/api/projects", headers=headers, data=form, files=files)
    assert created.status_code == 201, created.text
    project = created.json()
    assert (project["source_kind"], project["source_repo"], project["source_branch"], project["source_commit"]) == (
        "github", "octo/shop", "main", GH_SHA)
    assert {a["kind"] for a in project["assets"]} == {"source_archive", "technical_document"}
    paths = {f["path"] for f in client.get(f"/api/projects/{project['id']}/source-files", headers=headers).json()}
    root = f"octo-shop-{GH_SHA[:7]}/"  # GitHub's top folder; extraction strips it
    assert {f"{root}app.py", f"{root}tests/test_old.py"} == paths

    # The token stops working at GitHub: the connection ends and the user is asked to connect again.
    fake["revoked"] = True
    gone = client.get("/api/github/repos", headers=headers)
    assert gone.status_code == 409 and "connect GitHub again" in gone.json()["detail"]
    assert client.get("/api/github/status", headers=headers).json()["connected"] is False
    assert client.delete("/api/github/connection", headers=headers).status_code == 204

    # Signing in with GitHub asks for the same access, so the repositories are listed straight away.
    fake["revoked"] = False
    login = client.get("/api/auth/github/login", follow_redirects=False)
    query = parse_qs(urlparse(login.headers["location"]).query)
    assert query["scope"] == ["repo read:user user:email"]
    signed_in = client.get("/api/auth/github/callback", params={"code": "c0de", "state": query["state"][0]},
                           follow_redirects=False)
    fragment = parse_qs(urlparse(signed_in.headers["location"]).fragment)
    github_headers = {"Authorization": f"Bearer {fragment['token'][0]}"}
    assert client.get("/api/auth/me", headers=github_headers).json()["email"] == "octo@example.com"  # same account
    assert client.get("/api/github/status", headers=github_headers).json()["connected"] is True
    assert [r["full_name"] for r in client.get("/api/github/repos", headers=github_headers).json()] == ["octo/shop"]
