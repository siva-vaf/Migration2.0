"""Command execution for untrusted projects.

``Executor`` is the interface; ``LocalExecutor`` runs commands as host
subprocesses. It is NOT a sandbox (see README). A future ``DockerExecutor`` can
implement the same interface.

Rules enforced by ``LocalExecutor``:
* ``shell=False`` only; commands are parsed with :func:`shlex.split`.
* argv[0] must be an allowlisted executable (bare name, or ``./gradlew``/``./mvnw``).
* shell operators (``&&``, ``|``, ``;``, redirects, substitutions) are rejected.
* minimal environment: no host secrets, HOME/TMP point to a per-workspace temp dir.
* per-command timeout; the whole process group/tree is killed on timeout.
* on Linux, ``resource.setrlimit`` caps CPU time, address space and file size.
* Python projects get an isolated venv (``.mig_venv``) first on PATH.
"""

from __future__ import annotations

import logging
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import time
from abc import ABC, abstractmethod
from collections.abc import Callable
from dataclasses import asdict, dataclass
from pathlib import Path

from app.security import redact

logger = logging.getLogger(__name__)

IS_WINDOWS = os.name == "nt"
IS_LINUX = sys.platform.startswith("linux")
VENV_DIR_NAME = ".mig_venv"

ALLOWED_EXECUTABLES = frozenset(
    {"python", "python3", "pip", "pip3", "pytest", "node", "npm", "npx", "yarn", "pnpm", "java", "javac",
     "mvn", "gradle", "./gradlew", "./mvnw", "go", "dotnet", "cargo", "make"}
)
_PYTHON_RE = re.compile(r"^python(\d+(\.\d+)?)?$")
_PIP_RE = re.compile(r"^pip(\d+(\.\d+)?)?$")
SHELL_OPERATORS = frozenset({"&&", "||", "|", ";", "&", ">", ">>", "<", "<<", "2>", "2>&1", "1>", "&>"})
_SUBSTITUTION_RE = re.compile(r"\$\(|`|\$\{")
_PASSTHROUGH_ENV = ("JAVA_HOME", "GOROOT", "DOTNET_ROOT", "M2_HOME", "MAVEN_HOME", "GRADLE_HOME", "LANG", "TZ")
_WINDOWS_ENV = ("SYSTEMROOT", "WINDIR", "COMSPEC", "PATHEXT", "SYSTEMDRIVE", "NUMBER_OF_PROCESSORS",
                "PROCESSOR_ARCHITECTURE", "OS", "PROGRAMFILES", "PROGRAMFILES(X86)", "PROGRAMDATA")
OUTPUT_TAIL_CHARS = 8000


class CommandRejected(ValueError):
    """Raised when a command violates the execution policy."""


@dataclass
class CommandResult:
    """Outcome of one command. ``exit_code`` is ``None`` if it never started."""

    cmd: str
    exit_code: int | None
    duration_s: float
    timed_out: bool = False
    rejected: bool = False
    reject_reason: str = ""
    not_found: bool = False
    output_tail: str = ""
    log_path: str = ""

    @property
    def ok(self) -> bool:
        return self.exit_code == 0 and not self.timed_out and not self.rejected

    def to_dict(self) -> dict:
        return asdict(self)


def executable_name(argv0: str) -> str | None:
    """Return the canonical allowlist name for ``argv0`` or ``None`` if not allowed."""
    if argv0 in ("./gradlew", "./mvnw"):
        return argv0
    if "/" in argv0 or "\\" in argv0 or not argv0:
        return None
    name = argv0.lower()
    for ext in (".exe", ".cmd", ".bat"):
        if name.endswith(ext):
            name = name[: -len(ext)]
    if _PYTHON_RE.match(name):
        return "python"
    if _PIP_RE.match(name):
        return "pip"
    return name if name in ALLOWED_EXECUTABLES else None


def parse_command(cmd: str) -> list[str]:
    """Parse and validate ``cmd`` against the policy, returning argv.

    Raises:
        CommandRejected: on parse errors, shell operators or non-allowlisted executables.
    """
    if not cmd or not cmd.strip():
        raise CommandRejected("empty command")
    if "\n" in cmd or "\r" in cmd:
        raise CommandRejected("multi-line commands are not allowed")
    try:
        argv = shlex.split(cmd, posix=True)
    except ValueError as exc:
        raise CommandRejected(f"cannot parse command: {exc}") from exc
    if not argv:
        raise CommandRejected("empty command")
    for token in argv:
        if token in SHELL_OPERATORS or _SUBSTITUTION_RE.search(token):
            raise CommandRejected(f"shell operators/substitution are not supported: {token!r}")
    if executable_name(argv[0]) is None:
        raise CommandRejected(f"executable not in allowlist: {argv[0]!r}")
    return argv


def check_allowed(cmd: str) -> tuple[bool, str]:
    """Non-raising policy check. Returns ``(allowed, reason)``."""
    try:
        parse_command(cmd)
        return True, ""
    except CommandRejected as exc:
        return False, str(exc)


class Executor(ABC):
    """Interface for running project commands inside a workspace."""

    workspace: Path

    @abstractmethod
    def prepare(self) -> CommandResult | None:
        """One-time environment preparation (e.g. venv creation). May return its result."""

    @abstractmethod
    def run(self, cmd: str, *, timeout_s: int | None = None, log_path: Path | None = None) -> CommandResult:
        """Run one command in the workspace and return its result (never raises for policy)."""


class LocalExecutor(Executor):
    """Runs allowlisted commands as host subprocesses with a minimal environment."""

    def __init__(
        self,
        workspace: Path,
        *,
        timeout_s: int = 600,
        python_venv: bool = False,
        venv_system_site_packages: bool = False,
        home_dir: Path | None = None,
        rlimits: dict[str, int] | None = None,
        redactor: Callable[[str], str] = redact,
    ) -> None:
        self.workspace = Path(workspace).resolve()
        self.timeout_s = timeout_s
        self.python_venv = python_venv
        self.venv_system_site_packages = venv_system_site_packages
        self.home_dir = Path(home_dir or self.workspace.parent / f".home-{self.workspace.name}").resolve()
        self.rlimits = rlimits or {}
        self.redactor = redactor

    # ------------------------------------------------------------------ env
    @property
    def venv_dir(self) -> Path:
        return self.workspace / VENV_DIR_NAME

    @property
    def venv_bin(self) -> Path:
        return self.venv_dir / ("Scripts" if IS_WINDOWS else "bin")

    def build_env(self) -> dict[str, str]:
        """Minimal environment: PATH, HOME, temp dirs and toolchain locations only."""
        tmp = self.home_dir / "tmp"
        tmp.mkdir(parents=True, exist_ok=True)
        path_parts = [p for p in os.environ.get("PATH", "").split(os.pathsep) if p]
        if self.python_venv:
            path_parts.insert(0, str(self.venv_bin))
        env = {
            "PATH": os.pathsep.join(path_parts),
            "HOME": str(self.home_dir),
            "TMPDIR": str(tmp), "TMP": str(tmp), "TEMP": str(tmp),
            "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1", "PYTHONDONTWRITEBYTECODE": "1",
            "PIP_DISABLE_PIP_VERSION_CHECK": "1", "PIP_NO_INPUT": "1",
            "CI": "1", "NO_COLOR": "1", "LC_ALL": "C.UTF-8" if not IS_WINDOWS else "",
        }
        for key in _PASSTHROUGH_ENV:
            if os.environ.get(key):
                env[key] = os.environ[key]
        if IS_WINDOWS:
            for key in _WINDOWS_ENV:
                if os.environ.get(key):
                    env[key] = os.environ[key]
            env["USERPROFILE"] = str(self.home_dir)
            env["APPDATA"] = str(self.home_dir / "AppData" / "Roaming")
            env["LOCALAPPDATA"] = str(self.home_dir / "AppData" / "Local")
        if self.python_venv:
            env["VIRTUAL_ENV"] = str(self.venv_dir)
        return {k: v for k, v in env.items() if v}

    def _resolve_executable(self, argv0: str, env_path: str) -> str | None:
        if argv0 in ("./gradlew", "./mvnw"):
            base = self.workspace / argv0[2:]
            candidates = [base, base.with_suffix(".bat"), base.with_suffix(".cmd")] if IS_WINDOWS else [base]
            return next((str(c) for c in candidates if c.is_file()), None)
        return shutil.which(argv0, path=env_path)

    # ------------------------------------------------------------------ limits
    def _preexec(self) -> Callable[[], None] | None:
        if not IS_LINUX:
            return None
        limits = dict(self.rlimits)

        def _apply() -> None:  # runs in the child before exec
            import resource

            os.setsid()
            if limits.get("cpu_s"):
                resource.setrlimit(resource.RLIMIT_CPU, (limits["cpu_s"], limits["cpu_s"]))
            if limits.get("memory_mb"):
                mem = limits["memory_mb"] * 1024 * 1024
                resource.setrlimit(resource.RLIMIT_AS, (mem, mem))
            if limits.get("fsize_mb"):
                size = limits["fsize_mb"] * 1024 * 1024
                resource.setrlimit(resource.RLIMIT_FSIZE, (size, size))

        return _apply

    @staticmethod
    def _kill_tree(proc: subprocess.Popen) -> None:
        """Kill the process and all of its children."""
        try:
            if IS_WINDOWS:
                subprocess.run(
                    ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False, timeout=30,
                )
            else:
                os.killpg(proc.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError, OSError, subprocess.SubprocessError):
            pass
        try:
            proc.kill()
        except OSError:
            pass

    # ------------------------------------------------------------------ run
    def _spawn(self, argv: list[str], display: str, timeout: int, log_path: Path | None) -> CommandResult:
        env = self.build_env()
        exe = self._resolve_executable(argv[0], env["PATH"])
        if exe is None:
            return CommandResult(cmd=display, exit_code=None, duration_s=0.0, not_found=True,
                                 output_tail=f"executable not found: {argv[0]}")
        log_path = log_path or (self.home_dir / "last_command.log")
        log_path.parent.mkdir(parents=True, exist_ok=True)
        kwargs: dict = {
            "cwd": str(self.workspace), "env": env, "stdin": subprocess.DEVNULL,
            "stderr": subprocess.STDOUT, "shell": False,
        }
        if IS_WINDOWS:
            kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
        elif IS_LINUX:
            kwargs["preexec_fn"] = self._preexec()
        else:
            kwargs["start_new_session"] = True
        started = time.monotonic()
        timed_out = False
        with open(log_path, "wb") as log_fh:
            log_fh.write(f"$ {display}\n".encode())
            log_fh.flush()
            try:
                proc = subprocess.Popen([exe, *argv[1:]], stdout=log_fh, **kwargs)
            except OSError as exc:
                return CommandResult(cmd=display, exit_code=None, duration_s=0.0, not_found=True,
                                     output_tail=self.redactor(f"failed to start: {exc}"), log_path=str(log_path))
            try:
                exit_code = proc.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                timed_out = True
                self._kill_tree(proc)
                try:
                    exit_code = proc.wait(timeout=30)
                except subprocess.TimeoutExpired:
                    exit_code = -9
        duration = round(time.monotonic() - started, 3)
        text = self.redactor(log_path.read_bytes().decode("utf-8", errors="replace"))
        if timed_out:
            text += f"\n[mig] command timed out after {timeout}s; process tree killed\n"
        log_path.write_text(text, encoding="utf-8")
        return CommandResult(cmd=display, exit_code=exit_code, duration_s=duration, timed_out=timed_out,
                             output_tail=text[-OUTPUT_TAIL_CHARS:], log_path=str(log_path))

    def prepare(self) -> CommandResult | None:
        """Create the isolated venv for Python projects (idempotent).

        A ``.mig_ready`` marker is written only after success; a failed or partial venv
        is deleted so it is never reused by a later run.
        """
        marker = self.venv_dir / ".mig_ready"
        if not self.python_venv or marker.exists():
            return None
        if self.venv_dir.exists():
            shutil.rmtree(self.venv_dir, ignore_errors=True)
        argv = [sys.executable, "-m", "venv"]
        if self.venv_system_site_packages:
            argv.append("--system-site-packages")
        argv.append(str(self.venv_dir))
        display = f"python -m venv {VENV_DIR_NAME}" + (" --system-site-packages" if self.venv_system_site_packages else "")
        # sys.executable is the server's own interpreter (trusted), so it bypasses the allowlist.
        result = self._spawn(argv, display, self.timeout_s, self.home_dir / "venv_create.log")
        if result.ok:
            if self.venv_system_site_packages and sys.prefix != sys.base_prefix:
                self._link_parent_site_packages()
            marker.write_text("ok", encoding="utf-8")
        else:
            shutil.rmtree(self.venv_dir, ignore_errors=True)
            if IS_WINDOWS and len(str(self.venv_dir)) > 120:
                hint = ("\n[mig] hint: venv creation can fail on Windows when paths exceed 260 characters; "
                        "use a short MIG_DATA_DIR or enable Win32 long paths.\n")
                result.output_tail += hint
                if result.log_path:
                    with open(result.log_path, "a", encoding="utf-8") as fh:
                        fh.write(hint)
        return result

    def _venv_site_packages(self) -> Path:
        if IS_WINDOWS:
            return self.venv_dir / "Lib" / "site-packages"
        return self.venv_dir / "lib" / f"python{sys.version_info.major}.{sys.version_info.minor}" / "site-packages"

    def _link_parent_site_packages(self) -> None:
        """``--system-site-packages`` only exposes the *base* interpreter. When the server itself
        runs in a venv, also expose that venv's packages via a ``.pth`` file (offline/dev mode only)."""
        import site

        site_dir = self._venv_site_packages()
        site_dir.mkdir(parents=True, exist_ok=True)
        (site_dir / "_mig_parent_env.pth").write_text("\n".join(site.getsitepackages()) + "\n", encoding="utf-8")

    def run(self, cmd: str, *, timeout_s: int | None = None, log_path: Path | None = None) -> CommandResult:
        """Validate and run ``cmd``. Policy violations return a ``rejected`` result."""
        try:
            argv = parse_command(cmd)
        except CommandRejected as exc:
            logger.warning("rejected command: %s (%s)", cmd, exc)
            return CommandResult(cmd=cmd, exit_code=None, duration_s=0.0, rejected=True, reject_reason=str(exc))
        return self._spawn(argv, cmd, timeout_s or self.timeout_s, log_path)
