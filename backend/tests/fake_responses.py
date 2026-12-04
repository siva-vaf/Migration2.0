"""Canned FakeLLMClient responses for migrating tests/fixtures/sample_flask_app to FastAPI.

Variants:
* ``good``            – correct migration -> should be PASSED.
* ``defect_unfixed``  – app.py DELETE returns 200; repair never fixes it and also tries to
                        weaken the test (must be rejected) -> loop stops at the limit, FAILED.
* ``defect_fixed``    – same defect; the first repair restores correct behaviour -> PASSED.
"""

from __future__ import annotations

import json
import re

FASTAPI_APP = '''"""FastAPI REST API for items (migrated from Flask)."""
from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse

from store import ItemStore


async def _json_body(request: Request) -> dict:
    try:
        data = await request.json()
    except Exception:
        return {}
    return data if isinstance(data, dict) else {}


def create_app(store: ItemStore | None = None) -> FastAPI:
    app = FastAPI()
    items = store or ItemStore()

    @app.get("/health")
    def health():
        return {"status": "ok"}

    @app.get("/items")
    def list_items():
        return items.list()

    @app.post("/items", status_code=201)
    async def create_item(request: Request):
        data = await _json_body(request)
        try:
            return items.create(data.get("name"), data.get("price", 0))
        except ValueError as exc:
            return JSONResponse({"error": str(exc)}, status_code=400)

    @app.get("/items/{item_id}")
    def get_item(item_id: int):
        item = items.get(item_id)
        if item is None:
            return JSONResponse({"error": "not found"}, status_code=404)
        return item

    @app.put("/items/{item_id}")
    async def update_item(item_id: int, request: Request):
        data = await _json_body(request)
        try:
            item = items.update(item_id, data)
        except ValueError as exc:
            return JSONResponse({"error": str(exc)}, status_code=400)
        if item is None:
            return JSONResponse({"error": "not found"}, status_code=404)
        return item

    @app.delete("/items/{item_id}")
    def delete_item(item_id: int):
        if not items.delete(item_id):
            return JSONResponse({"error": "not found"}, status_code=404)
        return Response(status_code=204)

    return app


app = create_app()
'''

DEFECTIVE_APP = FASTAPI_APP.replace(
    "        return Response(status_code=204)\n",
    "        return {\"deleted\": True}\n",
)
DEFECTIVE_APP_V2 = DEFECTIVE_APP.replace('"""FastAPI REST API', '"""Repair attempt: FastAPI REST API')

FASTAPI_TESTS = '''import pytest
from fastapi.testclient import TestClient

from app import create_app


@pytest.fixture()
def client():
    return TestClient(create_app())


def test_health(client):
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}


def test_create_and_get(client):
    resp = client.post("/items", json={"name": "pen", "price": 1.5})
    assert resp.status_code == 201
    item = resp.json()
    assert item == {"id": 1, "name": "pen", "price": 1.5}
    resp = client.get("/items/1")
    assert resp.status_code == 200
    assert resp.json()["name"] == "pen"


def test_list(client):
    client.post("/items", json={"name": "a"})
    client.post("/items", json={"name": "b", "price": 2})
    resp = client.get("/items")
    assert resp.status_code == 200
    assert [i["name"] for i in resp.json()] == ["a", "b"]


def test_create_invalid(client):
    resp = client.post("/items", json={"price": 3})
    assert resp.status_code == 400
    assert resp.json() == {"error": "name is required"}
    resp = client.post("/items", json={"name": "x", "price": -1})
    assert resp.status_code == 400


def test_update(client):
    client.post("/items", json={"name": "pen", "price": 1})
    resp = client.put("/items/1", json={"price": 2})
    assert resp.status_code == 200
    assert resp.json() == {"id": 1, "name": "pen", "price": 2.0}
    assert client.put("/items/99", json={"price": 2}).status_code == 404


def test_delete(client):
    client.post("/items", json={"name": "pen"})
    resp = client.delete("/items/1")
    assert resp.status_code == 204
    assert client.get("/items/1").status_code == 404


def test_get_missing(client):
    resp = client.get("/items/42")
    assert resp.status_code == 404
    assert resp.json() == {"error": "not found"}
'''

# A "repair" that tries to make test_delete pass by deleting its assertion (must be rejected).
WEAKENED_TESTS = FASTAPI_TESTS.replace("    assert resp.status_code == 204\n", "")

FASTAPI_REQUIREMENTS = "fastapi\nhttpx\npytest\n"

# Worse than DEFECTIVE_APP: /health is also broken (5/7 instead of 6/7) -> must be rolled back.
REGRESSED_APP = DEFECTIVE_APP.replace('return {"status": "ok"}', 'return {"status": "broken"}')

# Undefined name (JSONResponse used but never imported) -> caught by the static check.
UNDEFINED_NAME_APP = FASTAPI_APP.replace("from fastapi.responses import JSONResponse\n", "")

# Violates the contract: create_app must accept no required arguments (tests call create_app()).
CONTRACT_VIOLATING_APP = FASTAPI_APP.replace(
    "def create_app(store: ItemStore | None = None) -> FastAPI:", "def create_app(store: ItemStore) -> FastAPI:"
).replace("app = create_app()\n", "app = create_app(ItemStore())\n")

CONTRACT = {
    "entry_point": "app:create_app",
    "items": [
        {"kind": "function", "name": "create_app", "file": "app.py",
         "signature": "create_app(store: ItemStore | None = None) -> FastAPI", "usage_rule": "tests call create_app()"},
        {"kind": "class", "name": "ItemStore", "file": "store.py", "signature": "ItemStore()",
         "usage_rule": "in-memory store; methods list/get/create/update/delete"},
        {"kind": "route", "name": "DELETE /items/{item_id}", "file": "app.py", "signature": "204 empty | 404 {error}",
         "usage_rule": "return Response(status_code=204)"},
    ],
    "conventions": ["Errors are returned as JSONResponse({'error': msg}, status_code)"],
}

RUNBOOK = {
    "setup": ["pip install -r requirements.txt"],
    "build": ["python -m compileall -q app.py store.py"],
    "test": ["python -m pytest -q -p no:cacheprovider"],
    "junit_globs": [],
}


def _store_source() -> str:
    from pathlib import Path

    return (Path(__file__).parent / "fixtures" / "sample_flask_app" / "store.py").read_text(encoding="utf-8")


def _failure_names(prompt: str) -> list[str]:
    return re.findall(r'"name":\s*"([^"]+)"', prompt)


def build_responses(variant: str = "good") -> dict:
    """Return the ``responses`` mapping for :class:`FakeLLMClient`."""
    app_content = {"good": FASTAPI_APP, "static": UNDEFINED_NAME_APP,
                   "contract": CONTRACT_VIOLATING_APP}.get(variant, DEFECTIVE_APP)
    seen_prompts: dict[str, list[str]] = {}
    contents = {
        "store.py": _store_source(),
        "app.py": app_content,
        "tests/test_app.py": FASTAPI_TESTS,
        "requirements.txt": FASTAPI_REQUIREMENTS,
    }

    def migration(prompt: str, meta: dict) -> dict:
        seen_prompts.setdefault("migration", []).append(prompt)
        return {"content": contents[meta["target_path"]], "rationale": f"Migrated {meta['target_path']} to FastAPI.", "notes": []}

    def root_cause(prompt: str, meta: dict) -> dict:
        return {"items": [
            {"test_name": name, "category": "migration_defect", "explanation": "DELETE handler returns the wrong status code.",
             "suspected_files": ["app.py"]}
            for name in _failure_names(prompt)
        ]}

    def repair(prompt: str, meta: dict) -> dict:
        seen_prompts.setdefault("repair", []).append(prompt)
        if variant == "regress":
            return {"patches": [{"path": "app.py", "content": REGRESSED_APP, "rationale": "makes it worse"}], "notes": []}
        if variant == "circle":
            return {"patches": [{"path": "app.py", "content": DEFECTIVE_APP_V2 if meta.get("iteration", 1) % 2 else DEFECTIVE_APP,
                                 "rationale": "no real progress"}], "notes": []}
        if variant in ("defect_fixed", "static", "contract"):
            return {"patches": [{"path": "app.py", "content": FASTAPI_APP, "rationale": "Return 204 No Content from DELETE."}], "notes": []}
        return {"patches": [
            {"path": "tests/test_app.py", "content": WEAKENED_TESTS, "rationale": "drop flaky assertion"},
            {"path": "app.py", "content": DEFECTIVE_APP_V2 if meta.get("iteration", 1) % 2 else DEFECTIVE_APP,
             "rationale": "Attempted fix (still wrong)."},
        ], "notes": ["attempt"]}

    def remigration(prompt: str, meta: dict) -> dict:
        seen_prompts.setdefault("remigration", []).append(prompt)
        return {"patches": [{"path": "app.py", "content": FASTAPI_APP, "rationale": "consistent re-migration"}], "notes": []}

    return {
        "_seen_prompts": seen_prompts,
        "remigration": remigration,
        "doc_summary": {"summary": "Use FastAPI.", "key_points": []},
        "discovery": {
            "source_stack": "Python / Flask 3 / pytest", "languages": ["Python"], "frameworks": ["Flask"],
            "entry_points": ["app.py"], "runbook": RUNBOOK, "notes": [],
        },
        "architecture": {
            "target_stack": "Python 3.12 / FastAPI / pytest",
            "source_blueprint": {"summary": "Flask app factory with in-memory ItemStore.", "modules": ["app.py", "store.py"],
                                 "api_contracts": ["GET /health", "GET/POST /items", "GET/PUT/DELETE /items/{id}"]},
            "target_blueprint": {"summary": "FastAPI app factory with the same ItemStore and identical contracts.",
                                 "modules": ["app.py", "store.py"],
                                 "api_contracts": ["GET /health", "GET/POST /items", "GET/PUT/DELETE /items/{id} (DELETE -> 204)"]},
            "risks": [{"title": "Status-code parity", "severity": "medium", "description": "FastAPI defaults differ from Flask.",
                       "mitigation": "Return explicit JSONResponse/Response objects."}],
        },
        "planning": {
            "tasks": [
                {"id": "t1", "action": "migrate", "source_path": "store.py", "target_path": "store.py", "depends_on": [],
                 "description": "Framework-agnostic store; keep as is.", "acceptance_criteria": ["Same behaviour"]},
                {"id": "t2", "action": "migrate", "source_path": "app.py", "target_path": "app.py", "depends_on": ["t1"],
                 "description": "Flask routes to FastAPI.", "acceptance_criteria": ["Same routes and status codes"]},
                {"id": "t3", "action": "migrate", "source_path": "tests/test_app.py", "target_path": "tests/test_app.py",
                 "depends_on": ["t2"], "description": "Use FastAPI TestClient.", "acceptance_criteria": ["All tests kept"]},
                {"id": "t4", "action": "migrate", "source_path": "requirements.txt", "target_path": "requirements.txt",
                 "depends_on": [], "description": "Swap Flask for FastAPI + httpx."},
                {"id": "t5", "action": "copy_unchanged", "source_path": "README.md", "target_path": "README.md"},
            ],
            "target_runbook": RUNBOOK,
            "shared_interfaces": CONTRACT,
            "dependency_changes": [
                {"name": "flask", "change": "replaced", "from_version": "", "to_version": "", "note": "replaced by fastapi"},
                {"name": "httpx", "change": "added", "note": "needed by TestClient"},
            ],
            "notes": [],
        },
        "migration": migration,
        "test_generation": {"files": [], "notes": []},
        "root_cause": root_cause,
        "repair": repair,
    }


def dumps(value: object) -> str:
    return json.dumps(value)
