"""Starts a core pipeline run for a project, exactly like the original submit endpoint does.

The inputs (source archive, optional technical document) are copied from the database into the
job folder the core expects; the API keys are decrypted from ``settings.model_configurations``
into memory only, registered for redaction, and handed to the core's LLM clients.
"""

from __future__ import annotations

import logging
import shutil

from fastapi import HTTPException
from fastapi.concurrency import run_in_threadpool
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import ModelConfiguration, Project, Run, User
from app.workbench import model_vault
from app.graph.nodes import remove_tree
from app.graph.state import JobContext, JobInputs
from app.jobs.store import new_job_id
from app.llm.base import LLMError
from app.llm.fallback import FallbackLLMClient
from app.security import redact, registry
from app.tools.zip_safe import is_zip_file
from app.workbench.context import Workbench
from app.workbench.persist import persist_run_results

logger = logging.getLogger(__name__)
ACTIVE = ("queued", "running")


def after_run(wb: Workbench, run_id: str) -> None:
    """Post-run hook: store results in PostgreSQL, then drop the job folder (unless configured to keep it)."""
    if persist_run_results(wb.db, wb.store, run_id) and not wb.settings.keep_job_files:
        try:
            remove_tree(wb.store.paths(run_id).root)
        except OSError:
            logger.warning("run %s: job folder could not be removed", run_id)


async def start_run(wb: Workbench, session: Session, user: User, project: Project, *, model_slot: str,
                    use_fallback: bool, max_repair_iterations: int | None) -> Run:
    settings = wb.settings
    if session.scalar(select(Run.id).where(Run.project_id == project.id, Run.status.in_(ACTIVE))):
        raise HTTPException(409, "a run of this project is already in progress")
    roles = model_vault.roles(session, user)
    by_role = {"primary": roles.primary_id, "secondary": roles.fallback_id}
    chosen = session.get(ModelConfiguration, by_role[model_slot]) if by_role.get(model_slot) else None
    if chosen is None:
        which = "primary" if model_slot == "primary" else "fallback"
        raise HTTPException(400, f"choose a {which} model in Settings → AI Models first")
    other_id = by_role["secondary" if model_slot == "primary" else "primary"] if use_fallback else None
    other = session.get(ModelConfiguration, other_id) if other_id else None
    assets = {a.kind: a for a in project.assets}
    if "source_archive" not in assets:
        raise HTTPException(400, "the project has no source archive")
    repairs = settings.default_max_repair_iterations if max_repair_iterations is None else max_repair_iterations
    if not 0 <= repairs <= settings.max_repair_iterations_cap:
        raise HTTPException(422, f"max_repair_iterations must be between 0 and {settings.max_repair_iterations_cap}")

    spec = model_vault.spec_of(chosen, wb.vault, settings)
    fallback_spec = model_vault.spec_of(other, wb.vault, settings) if other else None
    if fallback_spec == spec:
        fallback_spec = None  # same model, endpoint and key: nothing to fall back to
    fallback_model = fallback_spec.model if fallback_spec else ""
    secrets = tuple(dict.fromkeys(k for k in (spec.api_key, fallback_spec.api_key if fallback_spec else "") if k))

    run_id = new_job_id()
    paths = wb.store.paths(run_id)
    registered = committed = False
    try:
        paths.input_dir.mkdir(parents=True, exist_ok=True)
        paths.project_zip.write_bytes(assets["source_archive"].data)
        if "technical_document" in assets:
            paths.tech_pdf.write_bytes(assets["technical_document"].data)
        if not is_zip_file(paths.project_zip):
            raise HTTPException(400, "the stored source archive is not a valid ZIP")

        for secret in secrets:
            registry.register(secret)
        registered = True
        llm = wb.make_llm(spec, settings)
        if fallback_spec:
            llm = FallbackLLMClient(llm, wb.make_llm(fallback_spec, settings),
                                    token_budget=settings.token_budget, json_retries=settings.llm_json_retries)
        if settings.validate_llm_on_submit:
            try:
                await run_in_threadpool(llm.validate_credentials)
            except LLMError as exc:
                raise HTTPException(400, f"Model check failed. {redact(str(exc), *secrets)}") from None

        run = Run(id=run_id, project_id=project.id, started_by=user.id, status="queued", phase="queued",
                  primary_model=chosen.model, fallback_model=fallback_model, max_repair_iterations=repairs)
        session.add(run)
        session.commit()  # the row must exist before the worker mirrors status into it
        committed = True

        meta = {"migration_type": project.migration_type, "source_stack": project.source_stack,
                "target_stack": project.target_stack, "model": chosen.model, "fallback_model": fallback_model,
                "max_repair_iterations": repairs, "project_id": str(project.id),
                "project_zip_name": assets["source_archive"].filename,
                "technical_document_name": assets["technical_document"].filename
                if "technical_document" in assets else ""}
        wb.store.create(run_id, meta)
        ctx = JobContext(
            job_id=run_id, settings=settings, store=wb.store, llm=llm,
            inputs=JobInputs(migration_type=project.migration_type, source_stack=project.source_stack,
                             target_stack=project.target_stack, model=chosen.model,
                             max_repair_iterations=repairs, fallback_model=fallback_model),
            executor_factory=wb.make_executor, secrets=secrets, created_at=wb.store.read_job(run_id)["created_at"],
        )
        if isinstance(llm, FallbackLLMClient):
            llm.set_notice_handler(lambda message: ctx.event("llm", message, "warning"))
        wb.runner.submit(ctx, after=lambda job_id: after_run(wb, job_id))
        registered = False  # the job now owns the registration
        return run
    except BaseException as exc:
        shutil.rmtree(paths.root, ignore_errors=True)
        if committed:
            run.status, run.phase, run.overall_status = "failed", "done", "FAILED"
            run.errors = [f"the run could not be started: {redact(str(exc), *secrets)[:300]}"]
            session.commit()
        raise
    finally:
        if registered:
            for secret in secrets:
                registry.unregister(secret)
