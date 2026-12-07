"""File-based job store: ``data/jobs/{job_id}/`` with job.json, status.json, state.json, events.jsonl.

Nothing written here may contain the Gemini API key; every write passes through redaction.
"""

from __future__ import annotations

import json
import os
import re
import threading
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.security import redact

JOB_ID_RE = re.compile(r"^[a-f0-9]{32}$")
PHASE_PROGRESS = {
    "queued": 0, "ingest": 5, "discovery": 12, "baseline": 22, "architecture": 30, "planning": 38,
    "migration": 60, "test_generation": 68, "build_and_test": 78, "root_cause": 82, "repair": 86, "remigrate": 86,
    "quality_gate": 92, "report_and_package": 100, "fail": 100,
}


def utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def new_job_id() -> str:
    return uuid.uuid4().hex


def atomic_write_text(path: Path, text: str) -> None:
    """Write via temp file + replace (retries briefly on Windows sharing violations)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{uuid.uuid4().hex[:8]}.tmp")
    tmp.write_text(text, encoding="utf-8")
    for attempt in range(20):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            time.sleep(0.05 * (attempt + 1))
    os.replace(tmp, path)


def _read_json(path: Path, retries: int = 10) -> dict:
    for attempt in range(retries):
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (PermissionError, json.JSONDecodeError):
            time.sleep(0.02 * (attempt + 1))
    return json.loads(path.read_text(encoding="utf-8"))


@dataclass(frozen=True)
class JobPaths:
    """All filesystem locations of one job."""

    root: Path

    @property
    def input_dir(self) -> Path: return self.root / "input"
    @property
    def project_zip(self) -> Path: return self.input_dir / "project.zip"
    @property
    def tech_pdf(self) -> Path: return self.input_dir / "technical_document.pdf"
    @property
    def work(self) -> Path: return self.root / "work"
    @property
    def source(self) -> Path: return self.work / "source"
    @property
    def baseline(self) -> Path: return self.work / "baseline"
    @property
    def target(self) -> Path: return self.work / "target"
    @property
    def logs(self) -> Path: return self.root / "logs"
    @property
    def output(self) -> Path: return self.root / "output"
    @property
    def result_zip(self) -> Path: return self.output / "result.zip"
    @property
    def report_json(self) -> Path: return self.output / "test_report.json"
    @property
    def doc_chunks(self) -> Path: return self.work / "doc_chunks.json"
    @property
    def job(self) -> Path: return self.root / "job.json"
    @property
    def status(self) -> Path: return self.root / "status.json"
    @property
    def state(self) -> Path: return self.root / "state.json"
    @property
    def events(self) -> Path: return self.root / "events.jsonl"
    @property
    def checkpoint(self) -> Path: return self.root / "checkpoint.json"  # LangGraph checkpoint (pause/resume)
    @property
    def journal(self) -> Path: return self.root / "llm_journal.jsonl"  # answers of the running node


class JobStore:
    """Thread-safe JSON-file store for job metadata, status, checkpoints and events."""

    def __init__(self, jobs_dir: Path, recent_events: int = 20) -> None:
        self.jobs_dir = Path(jobs_dir)
        self.recent_events = recent_events
        self._lock = threading.RLock()

    def paths(self, job_id: str) -> JobPaths:
        if not JOB_ID_RE.match(job_id):
            raise KeyError(job_id)
        return JobPaths(self.jobs_dir / job_id)

    def exists(self, job_id: str) -> bool:
        return bool(JOB_ID_RE.match(job_id)) and (self.jobs_dir / job_id / "status.json").is_file()

    def _write_json(self, path: Path, data: Any) -> None:
        atomic_write_text(path, redact(json.dumps(data, indent=2, default=str)))

    def create(self, job_id: str, meta: dict) -> None:
        """Create job.json and an initial ``queued`` status. ``meta`` must not contain secrets."""
        paths = self.paths(job_id)
        paths.root.mkdir(parents=True, exist_ok=True)
        now = utcnow()
        self._write_json(paths.job, {**meta, "job_id": job_id, "created_at": now})
        self._write_json(paths.status, {
            "job_id": job_id, "status": "queued", "phase": "queued", "progress": 0, "overall_status": None,
            "migration_type": meta.get("migration_type", ""), "created_at": now, "updated_at": now, "errors": [],
            "owner_pid": os.getpid(),
        })
        self.append_event(job_id, "queued", "job created")

    def read_job(self, job_id: str) -> dict:
        return _read_json(self.paths(job_id).job)

    def get_status(self, job_id: str) -> dict:
        with self._lock:
            status = _read_json(self.paths(job_id).status)
        status["recent_events"] = self.tail_events(job_id, self.recent_events)
        return status

    def update_status(self, job_id: str, **fields: Any) -> dict:
        """Merge ``fields`` into status.json. ``errors`` given as ``add_error`` are appended."""
        with self._lock:
            path = self.paths(job_id).status
            status = _read_json(path)
            add_error = fields.pop("add_error", None)
            if add_error:
                status.setdefault("errors", []).append(redact(str(add_error))[:4000])
            status.update(fields)
            if "phase" in fields and "progress" not in fields:
                status["progress"] = max(status.get("progress", 0), PHASE_PROGRESS.get(fields["phase"], 0))
            status["updated_at"] = utcnow()
            self._write_json(path, status)
            return status

    def append_event(self, job_id: str, phase: str, message: str, level: str = "info") -> None:
        event = {"ts": utcnow(), "phase": phase, "level": level, "message": redact(message)[:2000]}
        with self._lock:
            path = self.paths(job_id).events
            path.parent.mkdir(parents=True, exist_ok=True)
            with open(path, "a", encoding="utf-8") as fh:
                fh.write(json.dumps(event) + "\n")

    def tail_events(self, job_id: str, count: int) -> list[dict]:
        path = self.paths(job_id).events
        if not path.exists():
            return []
        with self._lock:
            lines = path.read_text(encoding="utf-8").splitlines()
        return [json.loads(line) for line in lines[-count:] if line.strip()]

    def save_state(self, job_id: str, state: dict) -> None:
        """Checkpoint the graph state (secrets are redacted defensively)."""
        with self._lock:
            self._write_json(self.paths(job_id).state, state)

    def list_job_ids(self) -> list[str]:
        if not self.jobs_dir.exists():
            return []
        return sorted(p.name for p in self.jobs_dir.iterdir() if p.is_dir() and JOB_ID_RE.match(p.name))
