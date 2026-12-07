"""Job store that keeps the core's on-disk files AND mirrors status and events into PostgreSQL.

The core pipeline is unchanged: it still calls ``update_status`` / ``append_event`` on its store.
This subclass additionally writes ``migration.runs`` and ``migration.run_events``. The final
status is held back until the run's results are saved (see ``persist.py``), so the UI never shows
"completed" before the report exists in the database.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import update

from app.db.models import Run, RunEvent
from app.db.session import Database
from app.jobs.store import JobStore
from app.security import redact

logger = logging.getLogger(__name__)
FINAL = ("completed", "failed")


class DbMirroredJobStore(JobStore):
    def __init__(self, jobs_dir, db: Database, recent_events: int = 20) -> None:
        super().__init__(jobs_dir, recent_events)
        self.db = db

    def update_status(self, job_id: str, **fields: Any) -> dict:
        status = super().update_status(job_id, **fields)
        values: dict[str, Any] = {
            "phase": str(status.get("phase", ""))[:40],
            "progress": int(status.get("progress", 0)),
            "errors": list(status.get("errors") or []),
        }
        if status.get("status") == "running":
            values["status"] = "running"
            values["pause"] = None
        elif status.get("status") == "paused":
            values["status"] = "paused"
            values["pause"] = status.get("pause")
        elif status.get("status") in FINAL:
            # Final status is written by persist_run_results once everything is stored.
            values["phase"] = "saving_results" if status.get("phase") == "done" else values["phase"]
            values["progress"] = min(values["progress"], 99)
        try:
            with self.db.session() as session:
                if status.get("status") == "running":
                    session.execute(update(Run).where(Run.id == job_id, Run.started_at.is_(None))
                                    .values(started_at=datetime.now(timezone.utc)))
                session.execute(update(Run).where(Run.id == job_id).values(**values))
        except Exception:  # noqa: BLE001 - the database must never break a running migration
            logger.exception("run %s: could not mirror status to the database", job_id)
        return status

    def append_event(self, job_id: str, phase: str, message: str, level: str = "info") -> None:
        super().append_event(job_id, phase, message, level)
        try:
            with self.db.session() as session:
                session.add(RunEvent(run_id=job_id, phase=phase[:40], level=level[:10],
                                     message=redact(message)[:2000]))
        except Exception:  # noqa: BLE001
            logger.exception("run %s: could not mirror an event to the database", job_id)
