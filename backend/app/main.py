"""FastAPI application: async migration jobs (submit, status, report, download).

Run with ``uvicorn app.main:app``.
"""

from __future__ import annotations

import json
import logging
import re
import shutil
from collections.abc import Callable
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse

from app.config import MB, Settings, get_settings
from app.graph.state import ExecutorFactory, JobContext, JobInputs
from app.jobs.runner import JobRunner, local_executor_factory, mark_interrupted_jobs
from app.jobs.store import JobStore, new_job_id, utcnow
from app.llm.base import LLMClient, LLMError
from app.llm.fallback import FallbackLLMClient
from app.llm.spec import ModelSpec
from app.schemas import JobStatusResponse, SubmitResponse
from app.security import configure_logging, redact, registry
from app.tools.pdf_text import InvalidPdfError, validate_pdf
from app.tools.zip_safe import is_zip_file

logger = logging.getLogger(__name__)
API = "/api/v1/migrations"
LLMFactory = Callable[[ModelSpec, Settings], LLMClient]
_MODEL_RE = re.compile(r"^[A-Za-z0-9._\-/:]{1,120}$")
_CHUNK = 1024 * 1024
FINISHED = frozenset({"completed", "failed"})


def model_factory(spec: ModelSpec, settings: Settings) -> LLMClient:
    """Default LLM factory: the client for ``spec.provider``, bound to the user's key (in memory only)."""
    common = dict(token_budget=settings.token_budget, json_retries=settings.llm_json_retries,
                  max_retries=settings.llm_max_retries, request_timeout_s=settings.llm_request_timeout_s,
                  validate_timeout_s=settings.llm_validate_timeout_s)
    if spec.provider == "gemini":
        from app.llm.gemini import GeminiClient

        return GeminiClient(spec.model, spec.api_key, temperature=settings.llm_temperature,
                            backoff_base_s=settings.llm_backoff_base_s, **common)
    if spec.provider == "anthropic":
        from app.llm.anthropic_client import AnthropicClient

        return AnthropicClient(spec, **common)
    if spec.provider in ("openai", "azure_openai", "openai_compatible"):
        from app.llm.openai_compat import OpenAICompatibleClient

        return OpenAICompatibleClient(spec, temperature=settings.llm_temperature,
                                      backoff_base_s=settings.llm_backoff_base_s, **common)
    raise LLMError(f"unknown model provider: {spec.provider}")


gemini_factory = model_factory  # older name


def _links(job_id: str) -> dict[str, str]:
    return {"self": f"{API}/{job_id}", "report": f"{API}/{job_id}/report", "download": f"{API}/{job_id}/download"}


def _save_upload(upload: UploadFile, dest: Path, limit_bytes: int, label: str) -> int:
    """Stream an upload to disk, enforcing a size limit (413 when exceeded)."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    size = 0
    with open(dest, "wb") as out:
        while chunk := upload.file.read(_CHUNK):
            size += len(chunk)
            if size > limit_bytes:
                raise HTTPException(413, f"{label} exceeds the size limit of {limit_bytes // MB} MB")
            out.write(chunk)
    if size == 0:
        raise HTTPException(400, f"{label} is empty")
    return size


def create_app(
    settings: Settings | None = None,
    llm_factory: LLMFactory | None = None,
    executor_factory: ExecutorFactory | None = None,
) -> FastAPI:
    """Application factory (tests inject a fake LLM factory and temporary data dir)."""
    settings = settings or get_settings()
    store = JobStore(settings.jobs_dir, settings.recent_events)
    runner = JobRunner(settings)
    make_llm = llm_factory or model_factory
    make_executor = executor_factory or local_executor_factory(settings)
    workbench = None
    if settings.db_enabled:
        from app.workbench.setup import build_workbench

        workbench = build_workbench(settings, runner, make_llm, make_executor)

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        configure_logging()
        if workbench is not None and settings.db_auto_migrate:
            workbench.db.upgrade()
        mark_interrupted_jobs(store)
        if workbench is not None:
            from app.workbench.setup import recover_runs, sync_catalog, sync_files

            recover_runs(workbench)
            sync_files(workbench)
            sync_catalog(workbench)
        yield
        runner.shutdown(wait=False)
        if workbench is not None:
            workbench.db.dispose()

    app = FastAPI(title="StackShift AI", version="2.0.0", lifespan=lifespan)
    app.state.settings, app.state.store, app.state.runner = settings, store, runner
    app.state.workbench = workbench
    if settings.cors_origin_list:
        app.add_middleware(
            CORSMiddleware, allow_origins=settings.cors_origin_list,
            allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"], allow_headers=["*"],
        )
    if workbench is not None:
        from app.workbench.setup import include_routers

        include_routers(app)

    @app.exception_handler(RequestValidationError)
    async def validation_handler(_: Request, exc: RequestValidationError) -> JSONResponse:
        # Never echo submitted values (they could include the API key).
        errors = [{"loc": e.get("loc"), "msg": e.get("msg"), "type": e.get("type")} for e in exc.errors()]
        return JSONResponse(status_code=422, content={"detail": errors})

    @app.get("/health")
    def health() -> dict:
        return {"status": "ok", "version": app.version, "time": utcnow()}

    @app.post(API, status_code=202, response_model=SubmitResponse)
    def submit(
        project_zip: UploadFile = File(..., description="Project archive (.zip)"),
        technical_document: UploadFile = File(..., description="Technical guidance (.pdf)"),
        migration_type: str = Form(...),
        gemini_model: str = Form(..., description="Primary model, e.g. gemini-2.5-pro."),
        gemini_api_key: str = Form(..., description="API key for the primary model (kept in memory only)."),
        source_stack: str = Form(""),
        target_stack: str = Form(""),
        max_repair_iterations: int | None = Form(None),
        fallback_model: str = Form(
            "", description="Secondary model, used if the primary fails (quota, outage ...). "
                            "Empty = MIG_FALLBACK_MODEL, or the primary model when only fallback_api_key is given."),
        fallback_api_key: str = Form(
            "", description="API key for the secondary model. Empty = use gemini_api_key (kept in memory only)."),
    ) -> SubmitResponse:
        migration_type, gemini_model, api_key = migration_type.strip(), gemini_model.strip(), gemini_api_key.strip()
        source_stack, target_stack = source_stack.strip()[:300], target_stack.strip()[:300]
        fallback_key = fallback_api_key.strip() or api_key
        fallback_model = (fallback_model.strip() or settings.fallback_model.strip()
                          or (gemini_model if fallback_key != api_key else ""))
        if not migration_type or len(migration_type) > 300:
            raise HTTPException(400, "migration_type is required (max 300 characters)")
        if not _MODEL_RE.match(gemini_model):
            raise HTTPException(400, "gemini_model is invalid")
        if fallback_model and not _MODEL_RE.match(fallback_model):
            raise HTTPException(400, "fallback_model is invalid")
        if not api_key or len(api_key) > 512:
            raise HTTPException(400, "gemini_api_key is required")
        if len(fallback_key) > 512:
            raise HTTPException(400, "fallback_api_key is too long")
        if fallback_model == gemini_model and fallback_key == api_key:
            fallback_model = ""  # same model and key: nothing to fall back to
        secrets = (api_key,) if fallback_key == api_key or not fallback_model else (api_key, fallback_key)
        repairs = settings.default_max_repair_iterations if max_repair_iterations is None else max_repair_iterations
        if not 0 <= repairs <= settings.max_repair_iterations_cap:
            raise HTTPException(422, f"max_repair_iterations must be between 0 and {settings.max_repair_iterations_cap}")
        if not (project_zip.filename or "").lower().endswith(".zip"):
            raise HTTPException(400, "project_zip must be a .zip file")
        if not (technical_document.filename or "").lower().endswith(".pdf"):
            raise HTTPException(400, "technical_document must be a .pdf file")

        job_id = new_job_id()
        paths = store.paths(job_id)
        registered = False
        try:
            _save_upload(project_zip, paths.project_zip, settings.max_zip_mb * MB, "project_zip")
            _save_upload(technical_document, paths.tech_pdf, settings.max_pdf_mb * MB, "technical_document")
            if not is_zip_file(paths.project_zip):
                raise HTTPException(400, "project_zip is not a valid ZIP archive")
            try:
                validate_pdf(paths.tech_pdf)
            except InvalidPdfError as exc:
                raise HTTPException(400, f"technical_document is not a valid PDF: {exc}") from None

            for secret in secrets:
                registry.register(secret)
            registered = True
            llm = make_llm(ModelSpec("gemini", gemini_model, api_key), settings)
            if fallback_model:
                llm = FallbackLLMClient(llm, make_llm(ModelSpec("gemini", fallback_model, fallback_key), settings),
                                        token_budget=settings.token_budget, json_retries=settings.llm_json_retries)
            if settings.validate_llm_on_submit:
                try:
                    llm.validate_credentials()
                except LLMError as exc:
                    raise HTTPException(400, f"Gemini key/model check failed: {redact(str(exc), *secrets)}") from None

            meta = {"migration_type": migration_type, "source_stack": source_stack, "target_stack": target_stack,
                    "model": gemini_model, "fallback_model": fallback_model, "max_repair_iterations": repairs,
                    "project_zip_name": Path(project_zip.filename or "").name[:200],
                    "technical_document_name": Path(technical_document.filename or "").name[:200]}
            store.create(job_id, meta)
            ctx = JobContext(
                job_id=job_id, settings=settings, store=store, llm=llm,
                inputs=JobInputs(migration_type=migration_type, source_stack=source_stack, target_stack=target_stack,
                                 model=gemini_model, max_repair_iterations=repairs, fallback_model=fallback_model),
                executor_factory=make_executor, secrets=secrets, created_at=store.read_job(job_id)["created_at"],
            )
            if isinstance(llm, FallbackLLMClient):
                llm.set_notice_handler(lambda message: ctx.event("llm", message, "warning"))
            runner.submit(ctx)
            registered = False  # ownership of the registration passes to the job
        except BaseException:
            shutil.rmtree(paths.root, ignore_errors=True)
            raise
        finally:
            if registered:
                for secret in secrets:
                    registry.unregister(secret)
        return SubmitResponse(job_id=job_id, status="queued", links=_links(job_id))

    def _require_job(job_id: str) -> dict:
        if not store.exists(job_id):
            raise HTTPException(404, "job not found")
        return store.get_status(job_id)

    @app.get(f"{API}/{{job_id}}", response_model=JobStatusResponse)
    def status(job_id: str) -> JobStatusResponse:
        data = _require_job(job_id)
        return JobStatusResponse(
            job_id=job_id, status=data["status"], phase=data.get("phase", ""), progress=int(data.get("progress", 0)),
            overall_status=data.get("overall_status"), migration_type=data.get("migration_type", ""),
            created_at=data.get("created_at", ""), updated_at=data.get("updated_at", ""),
            errors=data.get("errors", []), recent_events=data.get("recent_events", []), links=_links(job_id),
        )

    @app.get(f"{API}/{{job_id}}/report")
    def report(job_id: str) -> JSONResponse:
        data = _require_job(job_id)
        if data["status"] not in FINISHED:
            raise HTTPException(409, f"job is not finished (status: {data['status']})")
        path = store.paths(job_id).report_json
        if not path.is_file():
            raise HTTPException(404, "no report was produced for this job")
        return JSONResponse(json.loads(path.read_text(encoding="utf-8")))

    @app.get(f"{API}/{{job_id}}/download")
    def download(job_id: str) -> FileResponse:
        data = _require_job(job_id)
        if data["status"] not in FINISHED:
            raise HTTPException(409, f"job is not finished (status: {data['status']})")
        path = store.paths(job_id).result_zip
        if not path.is_file():
            raise HTTPException(404, "no result archive was produced for this job")
        return FileResponse(path, media_type="application/zip", filename=f"migration_{job_id}.zip")

    return app


app = create_app()
