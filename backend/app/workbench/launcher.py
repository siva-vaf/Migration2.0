"""Starts a core pipeline run for a project, exactly like the original submit endpoint does.

The inputs (source archive, optional technical document) are copied from the database into the
job folder the core expects; the API keys are decrypted from ``settings.model_configurations``
into memory only, registered for redaction, and handed to the core's LLM clients.

A run whose models are all unavailable is paused (``app/jobs/runner.py``). :func:`resume_run`
continues it from its LangGraph checkpoint with the user's *current* primary and fallback model
(keys decrypted again); :func:`stop_run` ends it and keeps the partial results.
"""

from __future__ import annotations

import logging
import shutil
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException
from fastapi.concurrency import run_in_threadpool
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.db.models import ModelConfiguration, Project, Run, User
from app.workbench import model_vault
from app.graph.nodes import remove_tree
from app.graph.state import JobContext, JobInputs
from app.jobs.store import new_job_id
from app.graph.checkpoint import has_checkpoint
from app.llm.base import PAUSING_ERRORS, LLMClient, LLMError, NoModelClient, model_status
from app.llm.fallback import FallbackLLMClient
from app.security import redact, registry
from app.tools.zip_safe import is_zip_file
from app.workbench.context import Workbench
from app.workbench.persist import persist_run_results

logger = logging.getLogger(__name__)
ACTIVE = ("queued", "running")
BUSY = (*ACTIVE, "paused")  # a project has at most one run that is not finished
PAUSED_CHECK_INTERVAL = timedelta(minutes=15)  # how often a paused run's models are asked again


def after_run(wb: Workbench, run_id: str) -> None:
    """Post-run hook: store results in PostgreSQL, then drop the job folder (unless configured to keep it).

    A paused run keeps its folder (checkpoint, workspace, answer journal) until it is resumed or stopped.
    """
    try:
        if wb.store.get_status(run_id).get("status") == "paused":
            return
    except (OSError, ValueError, KeyError):
        pass
    if persist_run_results(wb.db, wb.store, run_id) and not wb.settings.keep_job_files:
        try:
            remove_tree(wb.store.paths(run_id).root)
        except OSError:
            logger.warning("run %s: job folder could not be removed", run_id)


class Models:
    """The LLM client of a run (primary, optionally wrapped with its fallback) and the secrets it holds."""

    def __init__(self, llm: LLMClient, primary: str, fallback: str, secrets: tuple[str, ...]) -> None:
        self.llm, self.primary, self.fallback, self.secrets = llm, primary, fallback, secrets


def _models(wb: Workbench, session: Session, user: User, model_slot: str, use_fallback: bool) -> Models:
    """Build the run's model client from the user's model roles (keys decrypted into memory only).

    The caller must register ``secrets`` for redaction before any call is made.
    """
    settings = wb.settings
    roles = model_vault.roles(session, user)
    by_role = {"primary": roles.primary_id, "secondary": roles.fallback_id}
    chosen = session.get(ModelConfiguration, by_role[model_slot]) if by_role.get(model_slot) else None
    if chosen is None:
        which = "primary" if model_slot == "primary" else "fallback"
        raise HTTPException(400, f"choose a {which} model in Settings → AI Models first")
    other_id = by_role["secondary" if model_slot == "primary" else "primary"] if use_fallback else None
    other = session.get(ModelConfiguration, other_id) if other_id else None
    spec = model_vault.spec_of(chosen, wb.vault, settings)
    fallback_spec = model_vault.spec_of(other, wb.vault, settings) if other else None
    if fallback_spec == spec:
        fallback_spec = None  # same model, endpoint and key: nothing to fall back to
    secrets = tuple(dict.fromkeys(k for k in (spec.api_key, fallback_spec.api_key if fallback_spec else "") if k))
    llm = wb.make_llm(spec, settings)
    if fallback_spec:
        llm = FallbackLLMClient(llm, wb.make_llm(fallback_spec, settings),
                                token_budget=settings.token_budget, json_retries=settings.llm_json_retries)
    llm.pause_when_unavailable = True  # all models out: pause the run instead of failing it
    return Models(llm, chosen.model, fallback_spec.model if fallback_spec else "", secrets)


def _attach_notices(ctx: JobContext) -> None:
    if isinstance(ctx.llm, FallbackLLMClient):
        ctx.llm.set_notice_handler(lambda message: ctx.event("llm", message, "warning"))


async def start_run(wb: Workbench, session: Session, user: User, project: Project, *, model_slot: str,
                    use_fallback: bool, max_repair_iterations: int | None) -> Run:
    settings = wb.settings
    busy = session.scalar(select(Run.status).where(Run.project_id == project.id, Run.status.in_(BUSY)))
    if busy == "paused":
        raise HTTPException(409, "a run of this project is paused: resume it or stop it on the Pipeline tab first")
    if busy:
        raise HTTPException(409, "a run of this project is already in progress")
    assets = {a.kind: a for a in project.assets}
    if "source_archive" not in assets:
        raise HTTPException(400, "the project has no source archive")
    repairs = settings.default_max_repair_iterations if max_repair_iterations is None else max_repair_iterations
    if not 0 <= repairs <= settings.max_repair_iterations_cap:
        raise HTTPException(422, f"max_repair_iterations must be between 0 and {settings.max_repair_iterations_cap}")

    models = _models(wb, session, user, model_slot, use_fallback)
    secrets, fallback_model = models.secrets, models.fallback
    chosen_model = models.primary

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
        llm = models.llm
        if settings.validate_llm_on_submit:
            try:
                await run_in_threadpool(llm.validate_credentials)
            except LLMError as exc:
                raise HTTPException(400, f"Model check failed. {redact(str(exc), *secrets)}") from None

        run = Run(id=run_id, project_id=project.id, started_by=user.id, status="queued", phase="queued",
                  primary_model=chosen_model, fallback_model=fallback_model, max_repair_iterations=repairs)
        session.add(run)
        session.commit()  # the row must exist before the worker mirrors status into it
        committed = True

        meta = {"migration_type": project.migration_type, "source_stack": project.source_stack,
                "target_stack": project.target_stack, "model": chosen_model, "fallback_model": fallback_model,
                "max_repair_iterations": repairs, "project_id": str(project.id),
                "project_zip_name": assets["source_archive"].filename,
                "technical_document_name": assets["technical_document"].filename
                if "technical_document" in assets else "", "resumable": True}
        wb.store.create(run_id, meta)
        ctx = JobContext(
            job_id=run_id, settings=settings, store=wb.store, llm=llm,
            inputs=JobInputs(migration_type=project.migration_type, source_stack=project.source_stack,
                             target_stack=project.target_stack, model=chosen_model,
                             max_repair_iterations=repairs, fallback_model=fallback_model),
            executor_factory=wb.make_executor, secrets=secrets, created_at=wb.store.read_job(run_id)["created_at"],
        )
        _attach_notices(ctx)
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


def _paused_job(wb: Workbench, run: Run) -> dict:
    if run.status != "paused":
        raise HTTPException(409, f"the run is {run.status}, not paused")
    if not wb.store.exists(run.id) or not has_checkpoint(wb.store.paths(run.id).checkpoint):
        raise HTTPException(409, "the saved state of this paused run is missing; stop it and start a new run")
    return wb.store.read_job(run.id)


def _context(wb: Workbench, run: Run, job: dict, llm: LLMClient, secrets: tuple[str, ...]) -> JobContext:
    return JobContext(
        job_id=run.id, settings=wb.settings, store=wb.store, llm=llm,
        inputs=JobInputs(migration_type=job.get("migration_type", ""), source_stack=job.get("source_stack", ""),
                         target_stack=job.get("target_stack", ""), model=llm.model,
                         max_repair_iterations=int(job.get("max_repair_iterations", run.max_repair_iterations)),
                         fallback_model=job.get("fallback_model", "")),
        executor_factory=wb.make_executor, secrets=secrets, created_at=job.get("created_at", ""),
    )


def _claim(wb: Workbench, session: Session, run: Run) -> None:
    """paused -> queued in one statement, so a double click cannot resume (or stop) the run twice."""
    claimed = session.execute(update(Run).where(Run.id == run.id, Run.status == "paused")
                              .values(status="queued")).rowcount
    session.commit()
    if not claimed:
        raise HTTPException(409, "the run is no longer paused")
    wb.store.update_status(run.id, status="queued")


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _record_pause(wb: Workbench, session: Session, run: Run, **changes: object) -> None:
    run.pause = {**(run.pause or {}), **changes, "checked_at": _now_iso()}
    wb.store.update_status(run.id, pause=run.pause)
    session.commit()


def _record_unavailable(wb: Workbench, session: Session, run: Run, models: Models, exc: LLMError) -> None:
    """Store why each model is out and when it is expected back, as the pause screen shows it."""
    status = [{**m, "reason": redact(m["reason"], *models.secrets)} for m in models.llm.unavailable_models(exc)]
    times = sorted(m["available_at"] for m in status if m.get("available_at"))
    _record_pause(wb, session, run, models=status, available_at=times[0] if times else None)


async def check_paused_models(wb: Workbench, session: Session, user: User, run: Run) -> Run:
    """Ask the run's models again whether they answer, and store the result on the paused run.

    At most once per ``PAUSED_CHECK_INTERVAL`` per run (several open tabs share one check), so the
    pause screen stays current without spending the provider's quota. The run stays paused either way.
    """
    if run.status != "paused" or (run.pause or {}).get("kind") != "models":
        return run
    last =(run.pause or {}).get("checked_at") or (run.pause or {}).get("paused_at")
    try:
        if last and datetime.now(timezone.utc) - datetime.fromisoformat(last) < PAUSED_CHECK_INTERVAL - timedelta(minutes=1):
            # (a minute of slack: the page's 15-minute timer must not just miss the window)
            return run
    except ValueError:
        pass
    try:
        models = _models(wb, session, user, "primary", use_fallback=True)
    except HTTPException:  # no model chosen in Settings: nothing to check
        return run
    for secret in models.secrets:
        registry.register(secret)
    try:
        await run_in_threadpool(models.llm.validate_credentials)
    except PAUSING_ERRORS as exc:
        _record_unavailable(wb, session, run, models, exc)
    except LLMError:
        _record_pause(wb, session, run)
    else:
        now = _now_iso()
        ready = {"reason": "Answered the last check: ready to resume.", "available_at": now}
        primary_error = getattr(models.llm, "primary_error", None)  # the fallback client answered instead
        if primary_error is None:
            back = [{"role": "primary", "model": models.primary, **ready}]
        else:
            out = model_status("primary", models.primary, primary_error)
            back = [{**out, "reason": redact(out["reason"], *models.secrets)},
                    {"role": "fallback", "model": models.fallback, **ready}]
        _record_pause(wb, session, run, models=back, available_at=now)
    finally:
        for secret in models.secrets:
            registry.unregister(secret)
    session.refresh(run)
    return run


async def resume_run(wb: Workbench, session: Session, user: User, run: Run) -> Run:
    """Continue a paused run from its checkpoint with the user's current primary (+ fallback) model.

    The models are checked first: if they are still unavailable, the run stays paused, its model
    times are refreshed, and the answer says why.
    """
    job = _paused_job(wb, run)
    models = _models(wb, session, user, "primary", use_fallback=True)
    for secret in models.secrets:
        registry.register(secret)
    submitted = False
    try:
        try:
            await run_in_threadpool(models.llm.validate_credentials)
        except LLMError as exc:
            detail = redact(str(exc), *models.secrets)
            if isinstance(exc, PAUSING_ERRORS):
                _record_unavailable(wb, session, run, models, exc)
            raise HTTPException(409, f"Still not available, so the run stays paused. {detail}") from None
        _claim(wb, session, run)
        run.primary_model, run.fallback_model = models.primary, models.fallback
        session.commit()
        ctx = _context(wb, run, job, models.llm, models.secrets)
        _attach_notices(ctx)
        wb.runner.submit(ctx, after=lambda job_id: after_run(wb, job_id), resume=True)
        submitted = True  # the job now owns the key registration
        session.refresh(run)
        return run
    finally:
        if not submitted:
            for secret in models.secrets:
                registry.unregister(secret)


def stop_run(wb: Workbench, session: Session, run: Run) -> Run:
    """End a paused run: the remaining steps are skipped; the partial results are packaged and saved."""
    job = _paused_job(wb, run)
    _claim(wb, session, run)
    llm = NoModelClient(job.get("model", ""), token_budget=wb.settings.token_budget)
    ctx = _context(wb, run, job, llm, ())
    wb.runner.submit(ctx, after=lambda job_id: after_run(wb, job_id), resume=True,
                     stop_reason="Stopped by the user while paused; the results are partial.")
    session.refresh(run)
    return run


def discard_paused(wb: Workbench, run_ids: list[str]) -> None:
    """Remove the job folders of paused runs (their project is being deleted)."""
    for run_id in run_ids:
        if wb.store.exists(run_id):
            remove_tree(wb.store.paths(run_id).root)
