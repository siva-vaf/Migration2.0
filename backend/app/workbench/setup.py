"""Builds the workbench (database, auth, encrypted keys) and adds its routers to the FastAPI app."""

from __future__ import annotations

import logging

from fastapi import FastAPI
from sqlalchemy import select

from app.config import Settings
from app.db.models import Run
from app.db.session import Database
from app.graph.state import ExecutorFactory
from app.jobs.runner import JobRunner
from app.workbench.context import LLMFactory, Workbench
from app.workbench.launcher import ACTIVE, after_run
from app.workbench.routers import admin, auth, projects, runs
from app.workbench.routers import settings as settings_router
from app.workbench.security import KeyVault, TokenService
from app.workbench.store import DbMirroredJobStore

logger = logging.getLogger(__name__)


def build_workbench(settings: Settings, runner: JobRunner, make_llm: LLMFactory,
                    make_executor: ExecutorFactory, db: Database | None = None) -> Workbench:
    db = db or Database(settings)
    return Workbench(
        settings=settings, db=db, tokens=TokenService(settings.jwt_secret, settings.jwt_expire_minutes),
        vault=KeyVault(settings.secrets_key), store=DbMirroredJobStore(settings.jobs_dir, db, settings.recent_events),
        runner=runner, make_llm=make_llm, make_executor=make_executor,
    )


def include_routers(app: FastAPI) -> None:
    for module in (auth, settings_router, projects, runs, admin):
        app.include_router(module.router)


def sync_files(wb: Workbench) -> None:
    """Bring data/projects in line with the uploads stored in the database (never stops the server)."""
    from app.workbench.project_files import sync_project_files

    try:
        with wb.db.session() as session:
            sync_project_files(wb.settings.projects_dir, session)
    except Exception:  # noqa: BLE001 - a disk problem must not keep the API down
        logger.exception("could not sync project files to %s", wb.settings.projects_dir)


def recover_runs(wb: Workbench) -> None:
    """Runs left queued/running by a previous server process.

    The core already marked their job folders: paused when the run has a checkpoint (the user can
    resume it), failed otherwise (then whatever partial results exist are stored).
    """
    with wb.db.session() as session:
        ids = list(session.scalars(select(Run.id).where(Run.status.in_(ACTIVE))))
    for run_id in ids:
        if wb.store.exists(run_id):
            status = wb.store.get_status(run_id)
            if status.get("status") in ACTIVE:
                continue  # owned by another live server process
            if status.get("status") == "paused":
                with wb.db.session() as session:
                    run = session.get(Run, run_id)
                    if run is not None:
                        run.status, run.pause = "paused", status.get("pause")
                logger.info("run %s: paused by a server restart", run_id)
                continue
            after_run(wb, run_id)
        else:
            with wb.db.session() as session:
                run = session.get(Run, run_id)
                if run is not None:
                    run.status, run.phase, run.overall_status = "failed", "done", "FAILED"
                    run.errors = [*run.errors, "Run interrupted by a server restart; start it again."]
        logger.info("run %s: recovered after restart", run_id)


def sync_catalog(wb: Workbench) -> None:
    """Make sure the server's own model (VLLM_MODEL) is in the model catalog."""
    from app.workbench.model_vault import add_preset_to_catalog

    try:
        with wb.db.session() as session:
            add_preset_to_catalog(session, wb.settings)
    except Exception:  # noqa: BLE001
        logger.exception("could not add the self-hosted preset model to the catalog")
