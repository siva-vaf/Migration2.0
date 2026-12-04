"""AST contract checker: definitions, signatures and call sites vs. the shared contract."""

from __future__ import annotations

from pathlib import Path

from app.tools.contract_check import check_python_contract, params_from_signature


def _proj(tmp_path: Path, files: dict[str, str]) -> tuple[Path, list[str]]:
    for rel, text in files.items():
        path = tmp_path / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    return tmp_path, sorted(files)


CONTRACT = {"entry_point": "app:create_app", "items": [
    {"kind": "function", "name": "get_db", "file": "app/db.py", "signature": "get_db() -> Iterator[Connection]"},
    {"kind": "function", "name": "require_token", "file": "app/auth.py", "signature": "require_token(request: Request) -> None"},
    {"kind": "class", "name": "ApiError", "file": "app/errors.py", "signature": "ApiError(status: int, code: str, message: str)"},
    {"kind": "config", "name": "DEFAULTS", "file": "app/config.py", "signature": "dict"},
    {"kind": "route", "name": "GET /customers", "file": "app/routes.py"},
    {"kind": "module", "name": "app.health", "file": "app/health.py"},
]}


def test_params_from_signature() -> None:
    spec = params_from_signature("f(self, a: int, b: dict[str, int] = {}, *args, c, d=1, **kw) -> X")
    assert spec.required == ["a"] and spec.optional == ["b"] and spec.kwonly_required == ["c"]
    assert spec.varargs and spec.varkw
    assert params_from_signature("dict with keys A, B") is None


def test_class_signature_uses_init_not_base_classes(tmp_path: Path) -> None:
    # Regression: "(Exception)" was read as the required parameter list.
    sig = "class ApiError(Exception): def __init__(self, status: int, code: str, message: str)"
    assert params_from_signature(sig).required == ["status", "code", "message"]
    assert params_from_signature("class ApiError(Exception)") is None
    contract = {"items": [{"kind": "class", "name": "ApiError", "file": "app/errors.py", "signature": sig}]}
    root, files = _proj(tmp_path, {
        "app/errors.py": "class ApiError(Exception):\n    def __init__(self, status, code, message):\n        pass\n",
    })
    assert check_python_contract(root, files, contract) == []


def test_clean_project_has_no_issues(tmp_path: Path) -> None:
    root, files = _proj(tmp_path, {
        "app/db.py": "def get_db():\n    yield 1\n",
        "app/auth.py": "def require_token(request):\n    return None\n",
        "app/errors.py": "class ApiError(Exception):\n    def __init__(self, status, code, message):\n        pass\n",
        "app/config.py": "DEFAULTS = {}\n",
        "app/routes.py": "from app.errors import ApiError\nfrom app import db\n\ndef f(r):\n    db.get_db()\n    raise ApiError(404, 'NF', message='x')\n",
        "app/health.py": "",
    })
    assert check_python_contract(root, files, CONTRACT) == []


def test_detects_definition_and_call_site_mismatches(tmp_path: Path) -> None:
    root, files = _proj(tmp_path, {
        # definition drifted from the contract (the real customer_api failure)
        "app/db.py": "def get_db(request):\n    yield 1\n",
        # require_token defined in the wrong file
        "app/security.py": "def require_token(request):\n    return None\n",
        "app/errors.py": "class ApiError(Exception):\n    def __init__(self, status, code, message):\n        pass\n",
        "app/config.py": "class Config:\n    pass\n",  # DEFAULTS missing
        "app/routes.py": (
            "from app.errors import ApiError\n\n"
            "def f():\n"
            "    raise ApiError(404, 'NF')\n"           # missing 'message'
            "def g():\n"
            "    raise ApiError(1, 2, 3, 4)\n"          # too many
            "def h():\n"
            "    raise ApiError(1, 2, msg='x')\n"       # unknown keyword + missing
        ),
    })
    issues = check_python_contract(root, files, CONTRACT)
    text = "\n".join(f"{i.file}:{i.line} {i.message}" for i in issues)
    assert all(i.kind == "contract" for i in issues)
    assert "app/db.py:1 contract function 'get_db': definition requires (request)" in text
    assert "'require_token': not defined in app/auth.py" in text or "contract file app/auth.py does not exist" in text
    assert "'DEFAULTS' does not appear in app/config.py" in text
    assert "app/routes.py:4 call to contract class 'ApiError' missing required argument(s): message" in text
    assert "app/routes.py:6 call to contract class 'ApiError' passes 4 positional" in text
    assert "unexpected keyword argument(s): msg" in text
    assert "module 'app.health': file app/health.py does not exist" in text


def test_runtime_config_is_not_a_false_positive(tmp_path: Path) -> None:
    root, files = _proj(tmp_path, {"app/__init__.py": "def create_app():\n    app = object()\n    app.config = {}\n    return app\n"})
    contract = {"items": [{"kind": "config", "name": "config", "file": "app/__init__.py", "signature": "dict on app.config"}]}
    assert check_python_contract(root, files, contract) == []


def test_local_shadowing_and_star_calls_are_not_flagged(tmp_path: Path) -> None:
    root, files = _proj(tmp_path, {
        "app/db.py": "def get_db():\n    yield 1\n",
        "app/other.py": "def get_db(x):\n    return x\n\nget_db(1)\n",   # its own local get_db
        "app/use.py": "from app.db import get_db\nargs = []\nget_db(*args)\n",
    })
    contract = {"items": [CONTRACT["items"][0]]}
    assert check_python_contract(root, files, contract) == []
