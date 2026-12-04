"""Background job execution on a bounded ThreadPoolExecutor.

The API key exists only inside the job's :class:`LLMClient` (in memory) and in the
secret registry used for redaction; both references are dropped when the job ends.
"""

from __future__ import annotations

import json
import logging
import os
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path

from app.config import Settings
from app.graph.build_graph import build_graph
from app.graph.nodes import Nodes
from app.graph.state import ExecutorFactory, JobContext
from app.jobs.store import JobStore, utcnow
from app.security import redact, registry
from app.tools.executor import Executor, LocalExecutor

logger = logging.getLogger(__name__)
RECURSION_LIMIT = 200


def local_executor_factory(settings: Settings) -> ExecutorFactory:
    """Factory producing a :class:`LocalExecutor` per workspace (swap for a DockerExecutor later)."""

    def make(workspace: Path, python_venv: bool) -> Executor:
        return LocalExecutor(
            workspace,
            timeout_s=settings.command_timeout_s,
            python_venv=python_venv,
            venv_system_site_packages=settings.venv_system_site_packages,
            rlimits={"cpu_s": settings.rlimit_cpu_s, "memory_mb": settings.rlimit_memory_mb,
                     "fsize_mb": settings.rlimit_fsize_mb},
        )

    return make


def initial_state(ctx: JobContext) -> dict:
    """Graph input built from the (secret-free) job inputs."""
    i = ctx.inputs
    return {
        "job_id": ctx.job_id, "migration_type": i.migration_type, "user_source_stack": i.source_stack,
        "user_target_stack": i.target_stack, "source_stack": i.source_stack, "target_stack": i.target_stack,
        "model": i.model, "fallback_model": i.fallback_model, "max_repair_iterations": i.max_repair_iterations, "phase": "queued", "error": None,
        "created_at": ctx.created_at, "started_at": utcnow(), "repair_iteration": 0, "limitations": [],
        "commands_executed": [], "rejected_commands": [], "test_modifications": [], "repair_iterations": [],
    }


def _cleanup(ctx: JobContext) -> None:
    try:
        Nodes(ctx).cleanup()
    except Exception:  # noqa: BLE001
        logger.warning("job %s: cleanup failed", ctx.job_id)


def run_job(ctx: JobContext) -> dict:
    """Execute the whole graph for one job and record the final status. Never raises."""
    store = ctx.store
    final: dict = {}
    try:
        store.update_status(ctx.job_id, status="running", phase="ingest")
        state = initial_state(ctx)
        graph = build_graph(ctx)
        final = graph.invoke(state, {"recursion_limit": RECURSION_LIMIT})
        quality = final.get("quality") or {}
        status = "failed" if final.get("error") else "completed"
        _cleanup(ctx)  # finish all file work BEFORE reporting the job as finished
        store.update_status(ctx.job_id, status=status, phase="done", progress=100,
                            overall_status=quality.get("status", "FAILED"))
    except Exception as exc:  # noqa: BLE001 - e.g. recursion limit; still produce a partial result
        message = redact(f"job crashed: {type(exc).__name__}: {exc}", *ctx.secrets)[:4000]
        logger.error("job %s: %s", ctx.job_id, message)
        store.update_status(ctx.job_id, add_error=message)
        try:
            checkpoint = json.loads(ctx.paths.state.read_text(encoding="utf-8")) if ctx.paths.state.exists() else {}
            Nodes(ctx).fail({**initial_state(ctx), **checkpoint, "error": message})
        except Exception as inner:  # noqa: BLE001
            store.update_status(ctx.job_id, add_error=redact(f"partial packaging failed: {inner}", *ctx.secrets))
        _cleanup(ctx)
        store.update_status(ctx.job_id, status="failed", phase="done", progress=100, overall_status="FAILED")
    finally:
        for secret in ctx.secrets:
            registry.unregister(secret)
        ctx.secrets = ()
        ctx.llm = None  # type: ignore[assignment] - drop the only reference to the API key
    return final


class JobRunner:
    """Runs jobs in the background with a configurable concurrency limit."""

    def __init__(self, settings: Settings) -> None:
        self.pool = ThreadPoolExecutor(max_workers=max(1, settings.max_concurrent_jobs), thread_name_prefix="mig-job")
        self.futures: dict[str, Future] = {}

    def submit(self, ctx: JobContext, after: Callable[[str], None] | None = None) -> Future:
        """Run the job; ``after(job_id)`` (if given) runs in the same worker once the job has finished."""

        def work() -> dict:
            final = run_job(ctx)
            if after is not None:
                try:
                    after(ctx.job_id)
                except Exception:  # noqa: BLE001
                    logger.exception("job %s: post-run hook failed", ctx.job_id)
            return final

        future = self.pool.submit(work)
        self.futures[ctx.job_id] = future
        return future

    def shutdown(self, wait: bool = False) -> None:
        self.pool.shutdown(wait=wait, cancel_futures=True)


def pid_alive(pid: int | None) -> bool:
    """True if a process with ``pid`` is still running (Windows and POSIX)."""
    if not pid or pid <= 0:
        return False
    if os.name == "nt":
        import ctypes

        kernel32 = ctypes.windll.kernel32
        handle = kernel32.OpenProcess(0x1000, False, int(pid))  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return False
        try:
            code = ctypes.c_ulong()
            ok = kernel32.GetExitCodeProcess(handle, ctypes.byref(code))
            return bool(ok) and code.value == 259  # STILL_ACTIVE
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def mark_interrupted_jobs(store: JobStore) -> None:
    """Jobs left queued/running by a process that no longer exists cannot resume (their key is gone).

    Jobs owned by another live server process sharing the same data dir are left alone.
    """
    for job_id in store.list_job_ids():
        try:
            status = store.get_status(job_id)
        except (OSError, ValueError, KeyError):
            continue
        if status.get("status") in ("queued", "running") and not pid_alive(status.get("owner_pid")):
            store.update_status(job_id, status="failed", phase="done", overall_status="FAILED",
                                add_error="Job interrupted by a server restart; resubmit it (API keys are never persisted).")
