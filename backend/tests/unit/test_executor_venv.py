"""Venv preparation: created once, put first on PATH, and a failed venv is never reused."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from app.tools.executor import IS_WINDOWS, LocalExecutor


def test_venv_created_once_and_first_on_path(tmp_path: Path) -> None:
    ws = tmp_path / "ws"
    ws.mkdir()
    ex = LocalExecutor(ws, timeout_s=300, python_venv=True)
    first = ex.prepare()
    assert first is not None and first.ok, first.output_tail if first else ""
    assert (ex.venv_dir / ".mig_ready").exists()
    assert ex.prepare() is None  # idempotent
    result = ex.run('python -c "import sys; print(sys.prefix)"')
    assert result.exit_code == 0
    assert ".mig_venv" in result.output_tail


def test_failed_venv_is_removed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    ws = tmp_path / "ws"
    ws.mkdir()
    ex = LocalExecutor(ws, timeout_s=60, python_venv=True)
    ex.venv_bin.mkdir(parents=True)
    (ex.venv_bin / ("python.exe" if IS_WINDOWS else "python")).write_text("broken")

    def fake_spawn(argv, display, timeout, log_path):  # noqa: ANN001
        from app.tools.executor import CommandResult

        return CommandResult(cmd=display, exit_code=1, duration_s=0.1, output_tail="ensurepip failed")

    monkeypatch.setattr(ex, "_spawn", fake_spawn)
    result = ex.prepare()
    assert result is not None and not result.ok
    assert not ex.venv_dir.exists()


def test_subprocess_module_unused_shell() -> None:
    """Guard: the executor module never passes shell=True."""
    source = Path(__file__).resolve().parents[2].joinpath("app", "tools", "executor.py").read_text()
    assert "shell=True" not in source
    assert subprocess  # imported for clarity
