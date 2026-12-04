"""Copies a finished core run from its job folder into PostgreSQL.

Runs in the job's worker thread right after the core pipeline has finished (``JobRunner.submit``'s
``after`` hook). It reads only what the core already produced (status.json, state.json,
test_report.json and result.zip) and writes:

* ``migration.run_reports``   - the test report (JSON) and every report document (Markdown, diff)
* ``migration.run_iterations`` - one row per build-and-test round
* ``migration.test_results``  - per-test baseline vs target outcome
* ``migration.file_changes``  - every source/target file with both texts, for the explorer and diff
* ``migration.run_artifacts``  - result.zip (bytea)

and finally the run's final status. Files inside result.zip were already redacted by the packager.
"""

from __future__ import annotations

import difflib
import hashlib
import json
import logging
import zipfile
from datetime import datetime
from pathlib import Path

from sqlalchemy import delete, update

from app.db.models import FileChange, Run, RunArtifact, RunIteration, RunReport, TestResult
from app.db.session import Database
from app.jobs.store import JobStore
from app.security import redact
from app.tools.inventory import iter_files

logger = logging.getLogger(__name__)

PROJECT_PREFIX = "migrated_project/"
REPORTS_PREFIX = "reports/"
MAX_TEXT_BYTES = 512 * 1024  # bigger files are listed but their text is not stored
_SKIP_DIRS = frozenset({".git", "node_modules", "__pycache__", ".venv", "venv", ".mig_venv", ".pytest_cache"})


def _ts(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def _load_json(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    except (OSError, ValueError):
        return {}


def _as_text(data: bytes | None) -> tuple[str | None, bool]:
    """(text, is_binary). Large files: (None, False); binary files: (None, True)."""
    if data is None:
        return None, False
    if b"\x00" in data[:8192]:
        return None, True
    if len(data) > MAX_TEXT_BYTES:
        return None, False
    try:
        return data.decode("utf-8"), False
    except UnicodeDecodeError:
        return None, True


def _line_stats(before: str | None, after: str | None) -> tuple[int, int]:
    a = (before or "").splitlines()
    b = (after or "").splitlines()
    adds = dels = 0
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if tag in ("replace", "delete"):
            dels += i2 - i1
        if tag in ("replace", "insert"):
            adds += j2 - j1
    return adds, dels


def _file_changes(run_id: str, source_dir: Path, archive: zipfile.ZipFile | None, records: list[dict]) -> list[FileChange]:
    plan: dict[str, dict] = {}
    for rec in records:
        for key in ("target_path", "source_path"):
            if rec.get(key):
                plan.setdefault(rec[key], rec)

    source: dict[str, Path] = {}
    if source_dir.is_dir():
        for rel in iter_files(source_dir, _SKIP_DIRS):
            source[rel] = source_dir / rel
    target: dict[str, bytes] = {}
    if archive is not None:
        for info in archive.infolist():
            if info.filename.startswith(PROJECT_PREFIX) and not info.is_dir():
                target[info.filename[len(PROJECT_PREFIX):]] = archive.read(info)

    rows: list[FileChange] = []
    for rel in sorted(set(source) | set(target)):
        src_bytes = source[rel].read_bytes() if rel in source else None
        tgt_bytes = target.get(rel)
        src_text, src_bin = _as_text(src_bytes)
        tgt_text, tgt_bin = _as_text(tgt_bytes)
        if src_bytes is None:
            change = "added"
        elif tgt_bytes is None:
            change = "deleted"
        else:
            change = "unchanged" if src_bytes == tgt_bytes else "modified"
        adds, dels = (0, 0) if change == "unchanged" else _line_stats(src_text, tgt_text)
        rec = plan.get(rel, {})
        rows.append(FileChange(
            run_id=run_id, path=rel[:1000], change=change, plan_action=str(rec.get("action", ""))[:30],
            plan_status=str(rec.get("status", ""))[:30], is_binary=src_bin or tgt_bin, additions=adds,
            deletions=dels, source_text=src_text, target_text=redact(tgt_text) if tgt_text is not None else None,
        ))
    return rows


def persist_run_results(db: Database, store: JobStore, run_id: str) -> bool:
    """Store everything the core produced for ``run_id`` and set its final status. Never raises."""
    paths = store.paths(run_id)
    try:
        status = store.get_status(run_id)
        state = _load_json(paths.state)
        report = _load_json(paths.report_json)
        archive_bytes = paths.result_zip.read_bytes() if paths.result_zip.is_file() else None
        archive = zipfile.ZipFile(paths.result_zip) if archive_bytes else None
        try:
            documents: dict[str, str] = {}
            if archive is not None:
                for info in archive.infolist():
                    name = info.filename
                    if name.startswith(REPORTS_PREFIX) and "/" not in name[len(REPORTS_PREFIX):] and not info.is_dir():
                        documents[name[len(REPORTS_PREFIX):]] = archive.read(info).decode("utf-8", "replace")
            changes = _file_changes(run_id, paths.source, archive, list(state.get("migration_records") or []))
        finally:
            if archive is not None:
                archive.close()

        explanations = {c.get("test_name"): c.get("explanation", "") for c in state.get("root_causes") or []
                        if isinstance(c, dict)}
        with db.session() as session:
            for model in (RunIteration, TestResult, FileChange, RunReport, RunArtifact):
                session.execute(delete(model).where(model.run_id == run_id))
            if report:
                session.add(RunReport(run_id=run_id, test_report=report, documents=documents))
            for it in report.get("iterations") or []:
                session.add(RunIteration(run_id=run_id, iteration=int(it.get("iteration", 0)),
                                         kind=str(it.get("kind", ""))[:20], is_best=bool(it.get("is_best")), detail=it))
            seen: set[str] = set()
            for t in report.get("per_test") or []:
                name = str(t.get("name", ""))[:500]
                if not name or name in seen:
                    continue
                seen.add(name)
                session.add(TestResult(run_id=run_id, name=name, baseline_result=str(t.get("baseline_result", ""))[:20],
                                       target_result=str(t.get("target_result", ""))[:20],
                                       generated=bool(t.get("generated")),
                                       message=redact(explanations.get(t.get("name"), "") or "")[:4000]))
            session.add_all(changes)
            if archive_bytes:
                session.add(RunArtifact(run_id=run_id, kind="result_archive", filename=f"migration_{run_id}.zip",
                                        size_bytes=len(archive_bytes), sha256=hashlib.sha256(archive_bytes).hexdigest(),
                                        data=archive_bytes))
            session.execute(update(Run).where(Run.id == run_id).values(
                status=status.get("status", "failed") if status.get("status") in ("completed", "failed") else "failed",
                phase="done", progress=100,
                overall_status=report.get("overall_status") or status.get("overall_status") or "FAILED",
                status_reasons=list(report.get("status_reasons") or []),
                models_used=list(report.get("models_used") or []),
                token_usage=dict(report.get("token_usage") or {}),
                limitations=list(report.get("limitations") or []),
                errors=list(status.get("errors") or []),
                finished_at=_ts(report.get("finished_at") or status.get("updated_at")),
            ))
        logger.info("run %s: results stored in the database (%d files)", run_id, len(changes))
        return True
    except Exception as exc:  # noqa: BLE001
        logger.exception("run %s: storing results failed", run_id)
        try:
            with db.session() as session:
                session.execute(update(Run).where(Run.id == run_id).values(
                    status="failed", phase="done", progress=100, overall_status="FAILED",
                    errors=[f"results could not be saved to the database: {redact(str(exc))[:500]}"]))
        except Exception:  # noqa: BLE001
            logger.exception("run %s: could not even mark the run as failed", run_id)
        return False
