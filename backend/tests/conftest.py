"""Shared fixtures: an app wired to a FakeLLMClient and a temporary data directory."""

from __future__ import annotations

import time
import zipfile
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.llm.fake import FakeLLMClient
from app.main import create_app
from tests.helpers import make_pdf, zip_directory

FIXTURE_APP = Path(__file__).parent / "fixtures" / "sample_flask_app"
TEST_API_KEY = "AIzaSy-TEST-ONLY-very-secret-key-0123456789"


@dataclass
class Harness:
    client: TestClient
    settings: Settings
    llms: list[FakeLLMClient] = field(default_factory=list)
    tmp: Path = Path(".")

    def submit(self, *, zip_path: Path | None = None, pdf: bytes | None = None, **form: str) -> object:
        zip_path = zip_path or project_zip(self.tmp)
        data = {"migration_type": "Flask to FastAPI", "gemini_model": "gemini-2.5-pro", "gemini_api_key": TEST_API_KEY,
                "target_stack": "Python 3.12 / FastAPI", **form}
        with open(zip_path, "rb") as fh:
            files = {
                "project_zip": (zip_path.name, fh.read(), "application/zip"),
                "technical_document": ("guide.pdf", pdf if pdf is not None else sample_pdf(), "application/pdf"),
            }
        return self.client.post("/api/v1/migrations", data=data, files=files)

    def wait(self, job_id: str, timeout_s: float = 900) -> dict:
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            status = self.client.get(f"/api/v1/migrations/{job_id}").json()
            if status["status"] in ("completed", "failed"):
                return status
            time.sleep(0.5)
        raise AssertionError(f"job {job_id} did not finish in {timeout_s}s: {status}")


def sample_pdf() -> bytes:
    return make_pdf([
        "Flask to FastAPI migration guideline.",
        "Keep every route, status code and JSON payload identical.",
        "Use fastapi.testclient.TestClient in tests. Return 204 with an empty body for DELETE.",
    ])


def project_zip(tmp: Path) -> Path:
    dest = tmp / "sample_flask_app.zip"
    if not dest.exists():
        zip_directory(FIXTURE_APP, dest)
    return dest


@pytest.fixture()
def make_harness(tmp_path: Path) -> Iterator[Callable[..., Harness]]:
    """Factory: ``make_harness(responses, **settings_overrides)``."""
    clients: list[TestClient] = []

    def _make(responses: dict | Callable[[], dict], **overrides: object) -> Harness:
        options = {"data_dir": tmp_path / "data", "venv_system_site_packages": True, "command_timeout_s": 300,
                   "max_concurrent_jobs": 2, **overrides}
        settings = Settings(_env_file=None, **options)
        harness = Harness(client=None, settings=settings, tmp=tmp_path)  # type: ignore[arg-type]

        def factory(spec, _settings: Settings) -> FakeLLMClient:  # noqa: ANN001
            llm = FakeLLMClient(responses() if callable(responses) else responses, model=spec.model)
            harness.llms.append(llm)
            return llm

        client = TestClient(create_app(settings=settings, llm_factory=factory))
        client.__enter__()
        clients.append(client)
        harness.client = client
        return harness

    yield _make
    for client in clients:
        client.__exit__(None, None, None)


def assert_secret_absent(root: Path, secret: str = TEST_API_KEY) -> None:
    """Fail if ``secret`` appears in any file under ``root`` or inside any ZIP under it."""
    needle = secret.encode()
    for path in root.rglob("*"):
        if not path.is_file():
            continue
        data = path.read_bytes()
        assert needle not in data, f"API key leaked into {path}"
        if path.suffix == ".zip" and zipfile.is_zipfile(path):
            with zipfile.ZipFile(path) as zf:
                for name in zf.namelist():
                    assert needle not in zf.read(name), f"API key leaked into {path}!{name}"
