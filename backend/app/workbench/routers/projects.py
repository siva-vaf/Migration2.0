"""Projects: create (code from an uploaded ZIP or a connected GitHub repository, plus an optional technical PDF
and extra test files), list, browse source, start runs."""

from __future__ import annotations

import hashlib
import io
import os
import tempfile
import uuid
import zipfile
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, Response, UploadFile
from fastapi.concurrency import run_in_threadpool
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app.config import MB
from app.db.models import Project, ProjectAsset, Run, User
from app.tools.architecture_map import build_graph, language_of
from app.tools.pdf_text import InvalidPdfError, validate_pdf
from app.tools.zip_safe import UnsafeArchiveError
from app.workbench import github
from app.workbench.context import Workbench, current_user, get_session, get_workbench
from app.workbench.launcher import ACTIVE, BUSY, discard_paused, start_run
from app.workbench.project_files import remove_project_files, save_project_files
from app.workbench.routers import github as github_routes
from app.workbench.source_archive import merge_tests, read_tests
from app.workbench.schemas import (
    AssetOut,
    DashboardStatsOut,
    FileContentOut,
    ProjectOut,
    ProjectPatchIn,
    RunCreateIn,
    RunSummaryOut,
    SourceFileOut,
)

router = APIRouter(prefix="/api/projects", tags=["projects"])
MAX_PREVIEW_BYTES = 512 * 1024


def _project(session: Session, user: User, project_id: uuid.UUID) -> Project:
    project = session.scalar(select(Project).options(selectinload(Project.assets))
                             .where(Project.id == project_id, Project.owner_id == user.id))
    if project is None:
        raise HTTPException(404, "project not found")
    return project


def _out(session: Session, project: Project) -> ProjectOut:
    latest = session.scalar(select(Run).where(Run.project_id == project.id).order_by(Run.created_at.desc()).limit(1))
    count = session.scalar(select(func.count()).select_from(Run).where(Run.project_id == project.id)) or 0
    out = ProjectOut.model_validate(project, from_attributes=True)
    out.assets = [AssetOut.model_validate(a) for a in project.assets]
    out.latest_run = RunSummaryOut.model_validate(latest) if latest else None
    out.run_count = count
    return out


async def _read(upload: UploadFile, limit_mb: int, label: str) -> bytes:
    data = await upload.read(limit_mb * MB + 1)
    if len(data) > limit_mb * MB:
        raise HTTPException(413, f"{label} exceeds the size limit of {limit_mb} MB")
    if not data:
        raise HTTPException(400, f"{label} is empty")
    return data


def _asset(kind: str, filename: str, data: bytes, content_type: str) -> ProjectAsset:
    name = (filename or kind).replace("\\", "/").rsplit("/", 1)[-1][:255]
    return ProjectAsset(kind=kind, filename=name, content_type=content_type, size_bytes=len(data),
                        sha256=hashlib.sha256(data).hexdigest(), data=data)


def _validate_pdf(data: bytes) -> None:
    fd, name = tempfile.mkstemp(suffix=".pdf")
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        validate_pdf(Path(name))
    finally:
        os.unlink(name)


def _zip(project: Project) -> zipfile.ZipFile:
    asset = next((a for a in project.assets if a.kind == "source_archive"), None)
    if asset is None:
        raise HTTPException(404, "the project has no source archive")
    return zipfile.ZipFile(io.BytesIO(asset.data))


@router.get("/stats", response_model=DashboardStatsOut)
def stats(user: User = Depends(current_user), session: Session = Depends(get_session)) -> DashboardStatsOut:
    projects = session.scalar(select(func.count()).select_from(Project).where(Project.owner_id == user.id)) or 0
    rows = session.execute(select(Run.status, Run.overall_status, func.count()).join(Project)
                           .where(Project.owner_id == user.id).group_by(Run.status, Run.overall_status)).all()
    total = sum(n for *_, n in rows)
    running = sum(n for status, _, n in rows if status in BUSY)  # paused runs are not finished
    by_outcome = {}
    for status, outcome, n in rows:
        if status not in BUSY:
            by_outcome[outcome or "FAILED"] = by_outcome.get(outcome or "FAILED", 0) + n
    return DashboardStatsOut(projects=projects, runs=total, running=running, passed=by_outcome.get("PASSED", 0),
                             partially_verified=by_outcome.get("PARTIALLY_VERIFIED", 0),
                             failed=by_outcome.get("FAILED", 0))


@router.get("", response_model=list[ProjectOut])
def list_projects(user: User = Depends(current_user), session: Session = Depends(get_session)) -> list[ProjectOut]:
    projects = session.scalars(select(Project).options(selectinload(Project.assets))
                               .where(Project.owner_id == user.id).order_by(Project.updated_at.desc()))
    return [_out(session, p) for p in projects]


async def _from_github(session: Session, user: User, wb: Workbench, repo: str, branch: str) -> tuple[bytes, str, str]:
    """Download ``repo`` at the commit ``branch`` points to now. Returns the ZIP, its file name and the commit."""
    github_routes.require_enabled(wb)
    if not github.valid_repo(repo):
        raise HTTPException(422, "choose a repository")
    if not branch or len(branch) > 255:
        raise HTTPException(422, "choose a branch")
    token = github_routes.token_of(session, user, wb)
    try:
        commit = await run_in_threadpool(github.resolve_commit, token, repo, branch)
        data = await run_in_threadpool(github.download_zip, token, repo, commit, wb.settings.max_zip_mb * MB)
    except github.GitHubError as exc:
        github_routes.raise_for(exc, session, user)
    if not zipfile.is_zipfile(io.BytesIO(data)):
        raise HTTPException(502, "GitHub did not return a valid ZIP of the repository")
    safe_branch = "".join(c if c.isalnum() or c in "-_." else "-" for c in branch)[:80]
    return data, f"{repo.split('/', 1)[1]}-{safe_branch}.zip", commit


async def _with_tests(wb: Workbench, code: bytes, tests_upload: UploadFile) -> tuple[bytes, ProjectAsset]:
    """Add the extra test files to the code archive; returns it and the test archive as uploaded."""
    if not (tests_upload.filename or "").lower().endswith(".zip"):
        raise HTTPException(400, "the test files must be a .zip file")
    data = await _read(tests_upload, wb.settings.max_zip_mb, "test archive")
    limit = wb.settings.max_uncompressed_mb * MB
    try:
        files = read_tests(data, max_entries=wb.settings.max_zip_entries, max_total_bytes=limit)
        merged, _ = merge_tests(code, files, max_total_bytes=limit)
    except UnsafeArchiveError as exc:
        raise HTTPException(400, str(exc)) from None
    return merged, _asset("test_archive", tests_upload.filename or "tests.zip", data, "application/zip")


@router.post("", response_model=ProjectOut, status_code=201)
async def create_project(
    name: str = Form(..., min_length=1, max_length=100),
    migration_type: str = Form(..., min_length=1, max_length=300),
    description: str = Form("", max_length=4000),
    source_stack: str = Form("", max_length=300),
    target_stack: str = Form("", max_length=300),
    source_archive: UploadFile | None = File(None, description="Project archive (.zip), or give github_repo"),
    github_repo: str = Form("", max_length=201, description="owner/name of a repository on the connected GitHub"),
    github_branch: str = Form("", max_length=255),
    technical_document: UploadFile | None = File(None, description="Optional technical guidance (.pdf)"),
    test_archive: UploadFile | None = File(None, description="Optional extra test files (.zip), merged into the code"),
    user: User = Depends(current_user),
    wb: Workbench = Depends(get_workbench),
    session: Session = Depends(get_session),
) -> ProjectOut:
    uploaded = source_archive is not None and bool(source_archive.filename)
    repo = github_repo.strip()
    if uploaded == bool(repo):
        raise HTTPException(400, "give either the project archive or a GitHub repository")
    if uploaded:
        if not (source_archive.filename or "").lower().endswith(".zip"):
            raise HTTPException(400, "the source archive must be a .zip file")
        zip_data = await _read(source_archive, wb.settings.max_zip_mb, "source archive")
        if not zipfile.is_zipfile(io.BytesIO(zip_data)):
            raise HTTPException(400, "the source archive is not a valid ZIP")
        zip_name, source = source_archive.filename or "source.zip", {"source_kind": "upload"}
    else:
        branch = github_branch.strip()
        zip_data, zip_name, commit = await _from_github(session, user, wb, repo, branch)
        source = {"source_kind": "github", "source_repo": repo, "source_branch": branch, "source_commit": commit}

    assets = []
    if test_archive is not None and test_archive.filename:
        zip_data, tests_asset = await _with_tests(wb, zip_data, test_archive)
        assets.append(tests_asset)
    assets.insert(0, _asset("source_archive", zip_name, zip_data, "application/zip"))
    if technical_document is not None and technical_document.filename:
        if not technical_document.filename.lower().endswith(".pdf"):
            raise HTTPException(400, "the technical document must be a .pdf file")
        pdf_data = await _read(technical_document, wb.settings.max_pdf_mb, "technical document")
        try:
            _validate_pdf(pdf_data)
        except InvalidPdfError as exc:
            raise HTTPException(400, f"the technical document is not a valid PDF: {exc}") from None
        assets.append(_asset("technical_document", technical_document.filename, pdf_data, "application/pdf"))

    project = Project(owner_id=user.id, name=name.strip(), description=description.strip(),
                      migration_type=migration_type.strip(), source_stack=source_stack.strip(),
                      target_stack=target_stack.strip(), assets=assets, **source)
    session.add(project)
    try:
        session.flush()
    except IntegrityError:
        raise HTTPException(409, "you already have a project with this name") from None
    session.refresh(project)
    save_project_files(wb.settings.projects_dir, project)
    return _out(session, project)


@router.get("/{project_id}", response_model=ProjectOut)
def get_project(project_id: uuid.UUID, user: User = Depends(current_user),
                session: Session = Depends(get_session)) -> ProjectOut:
    return _out(session, _project(session, user, project_id))


@router.patch("/{project_id}", response_model=ProjectOut)
def update_project(project_id: uuid.UUID, body: ProjectPatchIn, user: User = Depends(current_user),
                   session: Session = Depends(get_session)) -> ProjectOut:
    project = _project(session, user, project_id)
    for field, value in body.model_dump(exclude_none=True).items():
        setattr(project, field, value.strip())
    try:
        session.flush()
    except IntegrityError:
        raise HTTPException(409, "you already have a project with this name") from None
    session.refresh(project)
    return _out(session, project)


@router.delete("/{project_id}", status_code=204)
def delete_project(project_id: uuid.UUID, user: User = Depends(current_user),
                   wb: Workbench = Depends(get_workbench), session: Session = Depends(get_session)) -> None:
    project = _project(session, user, project_id)
    if session.scalar(select(Run.id).where(Run.project_id == project.id, Run.status.in_(ACTIVE))):
        raise HTTPException(409, "wait for the running migration to finish before deleting the project")
    paused = list(session.scalars(select(Run.id).where(Run.project_id == project.id, Run.status == "paused")))
    session.delete(project)
    session.flush()
    remove_project_files(wb.settings.projects_dir, project_id)
    discard_paused(wb, paused)  # their saved state (checkpoint, workspace) is no longer needed


@router.get("/{project_id}/source-files", response_model=list[SourceFileOut])
def source_files(project_id: uuid.UUID, user: User = Depends(current_user),
                 session: Session = Depends(get_session)) -> list[SourceFileOut]:
    with _zip(_project(session, user, project_id)) as zf:
        return [SourceFileOut(path=i.filename, size=i.file_size) for i in zf.infolist()
                if not i.is_dir() and "__MACOSX/" not in i.filename][:20_000]


@router.get("/{project_id}/source-files/content", response_model=FileContentOut)
def source_file_content(project_id: uuid.UUID, path: str, user: User = Depends(current_user),
                        session: Session = Depends(get_session)) -> FileContentOut:
    with _zip(_project(session, user, project_id)) as zf:
        try:
            info = zf.getinfo(path)
        except KeyError:
            raise HTTPException(404, "file not found in the archive") from None
        with zf.open(info) as fh:
            data = fh.read(MAX_PREVIEW_BYTES + 1)
    truncated = len(data) > MAX_PREVIEW_BYTES
    data = data[:MAX_PREVIEW_BYTES]
    if b"\x00" in data[:8192]:
        return FileContentOut(path=path, text=None, is_binary=True)
    return FileContentOut(path=path, text=data.decode("utf-8", "replace"), truncated=truncated)


@router.get("/{project_id}/architecture")
def architecture(project_id: uuid.UUID, user: User = Depends(current_user),
                 session: Session = Depends(get_session)) -> dict:
    """Layers and imports of the uploaded (original) code."""
    files: dict[str, str] = {}
    with _zip(_project(session, user, project_id)) as zf:
        for info in zf.infolist():
            if info.is_dir() or "__MACOSX/" in info.filename or not language_of(info.filename):
                continue
            if info.file_size > MAX_PREVIEW_BYTES or len(files) >= 5000:
                files[info.filename] = ""  # still shown, imports not read
                continue
            files[info.filename] = zf.read(info).decode("utf-8", "replace")
    return build_graph(files).as_dict()


@router.get("/{project_id}/assets/{kind}")
def download_asset(project_id: uuid.UUID, kind: str, user: User = Depends(current_user),
                   session: Session = Depends(get_session)) -> Response:
    asset = next((a for a in _project(session, user, project_id).assets if a.kind == kind), None)
    if asset is None:
        raise HTTPException(404, "file not found")
    return Response(asset.data, media_type=asset.content_type,
                    headers={"Content-Disposition": f'attachment; filename="{asset.filename}"'})


@router.get("/{project_id}/runs", response_model=list[RunSummaryOut])
def list_runs(project_id: uuid.UUID, user: User = Depends(current_user),
              session: Session = Depends(get_session)) -> list[RunSummaryOut]:
    project = _project(session, user, project_id)
    runs = session.scalars(select(Run).where(Run.project_id == project.id).order_by(Run.created_at.desc()))
    return [RunSummaryOut.model_validate(r) for r in runs]


@router.post("/{project_id}/runs", response_model=RunSummaryOut, status_code=202)
async def create_run(project_id: uuid.UUID, body: RunCreateIn, user: User = Depends(current_user),
                     wb: Workbench = Depends(get_workbench), session: Session = Depends(get_session)) -> RunSummaryOut:
    project = _project(session, user, project_id)
    run = await start_run(wb, session, user, project, model_slot=body.model_slot, use_fallback=body.use_fallback,
                          max_repair_iterations=body.max_repair_iterations)
    return RunSummaryOut.model_validate(run)
