"""Graph state (JSON-serialisable, checkpointed) and the in-memory job context.

``MigrationState`` is saved to ``state.json`` after every node, so it must never
hold secrets or live objects. Live objects (LLM client with the API key,
executor factory, store) live in :class:`JobContext`, which is never persisted.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import TypedDict

from app.config import Settings
from app.jobs.store import JobPaths, JobStore
from app.llm.base import LLMClient
from app.tools.executor import Executor


class MigrationState(TypedDict, total=False):
    job_id: str
    migration_type: str
    user_source_stack: str
    user_target_stack: str
    source_stack: str
    target_stack: str
    model: str
    fallback_model: str
    max_repair_iterations: int
    phase: str
    error: str | None
    created_at: str
    started_at: str
    finished_at: str

    ingest_info: dict
    doc_digest: str
    inventory: dict
    discovery_result: dict
    source_runbook: dict
    baseline_run: dict
    architecture_result: dict
    plan: dict
    migration_records: list[dict]
    target_files: list[str]
    generated_tests: list[str]
    target_run: dict
    target_runs: list[dict]
    root_causes: list[dict]
    repair_iteration: int
    repair_iterations: list[dict]
    test_modifications: list[dict]
    commands_executed: list[dict]
    rejected_commands: list[dict]
    limitations: list[str]
    per_test: list[dict]
    quality: dict
    token_usage: dict
    iterations: list[dict]
    history: list[dict]
    best: dict
    circle_reason: str
    remigrated: bool
    next_kind: str
    import_check: dict


ExecutorFactory = Callable[[Path, bool], Executor]


@dataclass
class JobInputs:
    """User-supplied job parameters (no secrets)."""

    migration_type: str
    source_stack: str
    target_stack: str
    model: str
    max_repair_iterations: int
    fallback_model: str = ""


@dataclass
class JobContext:
    """Per-job runtime context. Held in memory only; never serialised."""

    job_id: str
    settings: Settings
    store: JobStore
    llm: LLMClient
    inputs: JobInputs
    executor_factory: ExecutorFactory
    secrets: tuple[str, ...] = ()
    created_at: str = ""
    started_monotonic: float = field(default_factory=time.monotonic)
    doc_chunks: list[str] = field(default_factory=list)

    @property
    def paths(self) -> JobPaths:
        return self.store.paths(self.job_id)

    def event(self, phase: str, message: str, level: str = "info") -> None:
        """Append a job event (redacted by the store)."""
        self.store.append_event(self.job_id, phase, message, level)

    def elapsed_s(self) -> float:
        return time.monotonic() - self.started_monotonic

    def time_budget_left(self) -> bool:
        return self.elapsed_s() < self.settings.job_time_budget_s
