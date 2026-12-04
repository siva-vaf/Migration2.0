"""Executor policy: allowlist, shell operators, minimal env, timeouts."""

from __future__ import annotations

import os
import time
from pathlib import Path

import pytest

from app.tools.executor import LocalExecutor, check_allowed, executable_name, parse_command


@pytest.mark.parametrize(
    "cmd",
    [
        "rm -rf /",
        "bash -c 'echo hi'",
        "sh script.sh",
        "curl http://example.com",
        "/usr/bin/python -V",
        "C:\\Windows\\System32\\cmd.exe /c dir",
        "powershell -Command Get-Process",
        "pip install x && rm -rf /",
        "python -m pytest | tee out.txt",
        "python -c 1 ; whoami",
        "echo $(whoami)",
        "pytest > out.txt",
        "./evil.sh",
        "",
    ],
)
def test_non_allowlisted_or_shell_commands_are_refused(cmd: str) -> None:
    allowed, reason = check_allowed(cmd)
    assert not allowed
    assert reason


@pytest.mark.parametrize(
    "cmd",
    ["python -m pytest -q", "python3 -V", "python3.12 -V", "pip install -r requirements.txt", "npm test",
     "mvn -q test", "./gradlew test", "go test ./...", "dotnet test", "cargo test", "make test", "pytest -x"],
)
def test_allowlisted_commands_are_accepted(cmd: str) -> None:
    allowed, reason = check_allowed(cmd)
    assert allowed, reason


def test_executable_name_normalisation() -> None:
    assert executable_name("python.exe") == "python"
    assert executable_name("npm.cmd") == "npm"
    assert executable_name("bash") is None
    assert parse_command("python -m pytest -k 'a and b'") == ["python", "-m", "pytest", "-k", "a and b"]


def test_rejected_command_is_reported_not_run(tmp_path: Path) -> None:
    ex = LocalExecutor(tmp_path / "ws", timeout_s=10)
    (tmp_path / "ws").mkdir()
    result = ex.run("bash -c 'touch pwned'")
    assert result.rejected
    assert result.exit_code is None
    assert not (tmp_path / "ws" / "pwned").exists()


def test_minimal_env_hides_host_secrets(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "super-secret-host-key-123")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "aws-secret-value-456")
    ws = tmp_path / "ws"
    ws.mkdir()
    ex = LocalExecutor(ws, timeout_s=60)
    code = "import os,json;print(json.dumps(sorted(os.environ)));print(os.environ.get('HOME'))"
    result = ex.run(f'python -c "{code}"', log_path=tmp_path / "env.log")
    assert result.exit_code == 0, result.output_tail
    assert "GEMINI_API_KEY" not in result.output_tail
    assert "AWS_SECRET_ACCESS_KEY" not in result.output_tail
    assert "super-secret-host-key-123" not in result.output_tail
    assert str(ex.home_dir) in result.output_tail
    env = ex.build_env()
    assert "GEMINI_API_KEY" not in env and env["HOME"] == str(ex.home_dir)


def test_timeout_kills_process(tmp_path: Path) -> None:
    ws = tmp_path / "ws"
    ws.mkdir()
    ex = LocalExecutor(ws, timeout_s=60)
    started = time.monotonic()
    result = ex.run('python -c "import time; time.sleep(60)"', timeout_s=2)
    assert result.timed_out
    assert result.exit_code != 0
    assert time.monotonic() - started < 30


def test_cwd_is_workspace_and_output_logged(tmp_path: Path) -> None:
    ws = tmp_path / "ws"
    ws.mkdir()
    log = tmp_path / "logs" / "cwd.log"
    ex = LocalExecutor(ws, timeout_s=60)
    result = ex.run('python -c "import os; print(os.getcwd())"', log_path=log)
    assert result.exit_code == 0
    assert os.path.normcase(str(ws.resolve())) in os.path.normcase(log.read_text())


def test_missing_executable_reports_not_found(tmp_path: Path) -> None:
    ws = tmp_path / "ws"
    ws.mkdir()
    ex = LocalExecutor(ws, timeout_s=10)
    result = ex.run("./gradlew test")
    assert result.not_found and result.exit_code is None
