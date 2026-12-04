"""Static check: syntax + undefined names in-process; import smoke check via the executor."""

from __future__ import annotations

from pathlib import Path

from app.tools.executor import LocalExecutor
from app.tools.static_check import (
    check_python_sources,
    entry_spec,
    import_issue_from_output,
    pyflakes_available,
    write_import_check,
)


def _project(tmp_path: Path, files: dict[str, str]) -> Path:
    root = tmp_path / "ws"
    for rel, text in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    return root


def test_syntax_and_undefined_names_detected_without_execution(tmp_path: Path) -> None:
    assert pyflakes_available()
    root = _project(tmp_path, {
        "ok.py": "import os\n\ndef f():\n    return os.sep\n",
        "broken.py": "def f(:\n    pass\n",
        "undef.py": "def handler():\n    return JSONResponse({'a': 1})\n",
        "side_effect.py": "open('PWNED', 'w').write('x')\n",
    })
    issues = check_python_sources(root, ["ok.py", "broken.py", "undef.py", "side_effect.py"])
    kinds = {(i.file, i.kind) for i in issues}
    assert kinds == {("broken.py", "syntax"), ("undef.py", "undefined_name")}
    undef = next(i for i in issues if i.kind == "undefined_name")
    assert "JSONResponse" in undef.message and undef.line == 2
    assert not (root / "PWNED").exists()  # static analysis never runs code


def test_entry_spec() -> None:
    # contract entry is used only if that module exists in THIS project
    assert entry_spec("app:create_app", ["app.py"]) == "app:create_app"
    assert entry_spec("service.main:build", ["service/main.py", "service/__init__.py"]) == "service.main:build"
    assert entry_spec("app:create_app", ["customer_api/__init__.py"]) == "customer_api"
    assert entry_spec("app:create_app", []) is None
    # fallback: single top-level non-test package
    assert entry_spec("", ["app/__init__.py", "app/routes.py", "tests/__init__.py"]) == "app"
    assert entry_spec("", ["a/__init__.py", "b/__init__.py"]) is None
    assert entry_spec("rm -rf /", ["app/__init__.py"]) == "app"


def test_import_check_runs_factory_and_reports_failures(tmp_path: Path) -> None:
    root = _project(tmp_path, {
        "app/__init__.py": "from .config import load\n\ndef create_app():\n    cfg = load()\n    return cfg['API_TOKEN']\n",
        "app/config.py": "class Config:\n    API_TOKEN = 'x'\n\ndef load():\n    return Config()\n",
    })
    ex = LocalExecutor(root, timeout_s=60)
    script = write_import_check(root)
    bad = ex.run(f"python {script} app:create_app strict")
    assert bad.exit_code == 3
    issue = import_issue_from_output(bad.output_tail, root)
    assert issue.kind == "import"
    assert "not subscriptable" in issue.message
    assert issue.file == "app/__init__.py" and issue.line == 5

    (root / "app" / "config.py").write_text("def load():\n    return {'API_TOKEN': 'x'}\n")
    good = ex.run(f"python {script} app:create_app strict")
    assert good.exit_code == 0 and "MIG_IMPORT_OK" in good.output_tail

    missing = ex.run(f"python {script} app:make_app strict")
    assert missing.exit_code == 3
    lenient = ex.run(f"python {script} app:make_app lenient")
    assert lenient.exit_code == 0
