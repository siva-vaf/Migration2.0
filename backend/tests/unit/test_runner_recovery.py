"""Startup recovery only marks jobs whose owning server process is gone."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from app.jobs.runner import mark_interrupted_jobs, pid_alive
from app.jobs.store import JobStore, new_job_id


def test_pid_alive() -> None:
    assert pid_alive(os.getpid())
    proc = subprocess.Popen([sys.executable, "-c", "pass"])
    proc.wait()
    assert not pid_alive(proc.pid)
    assert not pid_alive(None)


def test_live_owner_job_is_not_marked_interrupted(tmp_path: Path) -> None:
    store = JobStore(tmp_path / "jobs")
    live, dead = new_job_id(), new_job_id()
    store.create(live, {"migration_type": "x"})
    store.update_status(live, status="running")
    store.create(dead, {"migration_type": "x"})
    proc = subprocess.Popen([sys.executable, "-c", "pass"])
    proc.wait()
    store.update_status(dead, status="running", owner_pid=proc.pid)

    mark_interrupted_jobs(store)

    assert store.get_status(live)["status"] == "running"
    assert store.get_status(live)["errors"] == []
    gone = store.get_status(dead)
    assert gone["status"] == "failed" and gone["overall_status"] == "FAILED"
