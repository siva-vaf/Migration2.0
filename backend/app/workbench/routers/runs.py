"""Runs of the core pipeline: live status and events, then report, tests, files, diff and download."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import FileChange, Project, Run, RunArtifact, RunEvent, RunIteration, RunReport, TestResult, User
from app.tools.architecture_map import build_graph, language_of
from app.workbench.context import Workbench, current_user, get_session, get_workbench
from app.workbench.launcher import check_paused_models, resume_run, stop_run
from app.workbench.schemas import (
    FileChangeOut,
    FileDiffOut,
    RunEventOut,
    RunIterationOut,
    RunOut,
    RunReportOut,
    TestResultOut,
)

router = APIRouter(prefix="/api/runs", tags=["runs"])


def _run(session: Session, user: User, run_id: str) -> Run:
    run = session.scalar(select(Run).join(Project).where(Run.id == run_id, Project.owner_id == user.id))
    if run is None:
        raise HTTPException(404, "run not found")
    return run


@router.get("/{run_id}", response_model=RunOut)
def get_run(run_id: str, user: User = Depends(current_user), session: Session = Depends(get_session)) -> RunOut:
    return RunOut.model_validate(_run(session, user, run_id))


@router.post("/{run_id}/resume", response_model=RunOut)
async def resume(run_id: str, user: User = Depends(current_user), wb: Workbench = Depends(get_workbench),
                 session: Session = Depends(get_session)) -> RunOut:
    """Continue a paused run from where it stopped, with the current primary and fallback model."""
    return RunOut.model_validate(await resume_run(wb, session, user, _run(session, user, run_id)))


@router.post("/{run_id}/check-models", response_model=RunOut)
async def check_models(run_id: str, user: User = Depends(current_user), wb: Workbench = Depends(get_workbench),
                       session: Session = Depends(get_session)) -> RunOut:
    """Paused run: ask its models again (at most every 15 min) and return the updated pause status."""
    return RunOut.model_validate(await check_paused_models(wb, session, user, _run(session, user, run_id)))


@router.post("/{run_id}/stop", response_model=RunOut)
def stop(run_id: str, user: User = Depends(current_user), wb: Workbench = Depends(get_workbench),
         session: Session = Depends(get_session)) -> RunOut:
    """End a paused run and keep its partial results."""
    return RunOut.model_validate(stop_run(wb, session, _run(session, user, run_id)))


@router.get("/{run_id}/events", response_model=list[RunEventOut])
def events(run_id: str, after: int = Query(0, ge=0), limit: int = Query(500, ge=1, le=2000),
           user: User = Depends(current_user), session: Session = Depends(get_session)) -> list[RunEventOut]:
    _run(session, user, run_id)
    rows = session.scalars(select(RunEvent).where(RunEvent.run_id == run_id, RunEvent.id > after)
                           .order_by(RunEvent.id).limit(limit))
    return [RunEventOut.model_validate(r) for r in rows]


@router.get("/{run_id}/report", response_model=RunReportOut)
def report(run_id: str, user: User = Depends(current_user), session: Session = Depends(get_session)) -> RunReportOut:
    _run(session, user, run_id)
    row = session.get(RunReport, run_id)
    if row is None:
        raise HTTPException(404, "the report is not available yet")
    return RunReportOut(test_report=row.test_report, documents=sorted(row.documents))


@router.get("/{run_id}/documents/{name}")
def document(run_id: str, name: str, user: User = Depends(current_user),
             session: Session = Depends(get_session)) -> Response:
    _run(session, user, run_id)
    row = session.get(RunReport, run_id)
    if row is None or name not in row.documents:
        raise HTTPException(404, "document not found")
    media = "text/markdown" if name.endswith(".md") else "application/json" if name.endswith(".json") else "text/plain"
    return Response(row.documents[name], media_type=f"{media}; charset=utf-8")


@router.get("/{run_id}/iterations", response_model=list[RunIterationOut])
def iterations(run_id: str, user: User = Depends(current_user),
               session: Session = Depends(get_session)) -> list[RunIterationOut]:
    _run(session, user, run_id)
    rows = session.scalars(select(RunIteration).where(RunIteration.run_id == run_id).order_by(RunIteration.iteration))
    return [RunIterationOut.model_validate(r) for r in rows]


@router.get("/{run_id}/tests", response_model=list[TestResultOut])
def tests(run_id: str, user: User = Depends(current_user), session: Session = Depends(get_session)) -> list[TestResultOut]:
    _run(session, user, run_id)
    rows = session.scalars(select(TestResult).where(TestResult.run_id == run_id).order_by(TestResult.name))
    return [TestResultOut.model_validate(r) for r in rows]


@router.get("/{run_id}/files", response_model=list[FileChangeOut])
def files(run_id: str, user: User = Depends(current_user), session: Session = Depends(get_session)) -> list[FileChangeOut]:
    _run(session, user, run_id)
    cols = [FileChange.path, FileChange.change, FileChange.plan_action, FileChange.plan_status, FileChange.is_binary,
            FileChange.additions, FileChange.deletions]
    rows = session.execute(select(*cols).where(FileChange.run_id == run_id).order_by(FileChange.path)).all()
    return [FileChangeOut.model_validate(r._mapping) for r in rows]


@router.get("/{run_id}/architecture")
def architecture(run_id: str, user: User = Depends(current_user), session: Session = Depends(get_session)) -> dict:
    """Layers and imports of the migrated code, with each file's change, built from the stored files."""
    _run(session, user, run_id)
    rows = session.execute(select(FileChange.path, FileChange.change, FileChange.target_text)
                           .where(FileChange.run_id == run_id, FileChange.is_binary.is_(False))).all()
    files = {r.path: r.target_text or "" for r in rows if r.change != "deleted" and language_of(r.path)}
    graph = build_graph(files, {r.path: r.change for r in rows}).as_dict()
    graph["removed"] = sorted(r.path for r in rows if r.change == "deleted" and language_of(r.path))
    return graph


@router.get("/{run_id}/files/content", response_model=FileDiffOut)
def file_content(run_id: str, path: str, user: User = Depends(current_user),
                 session: Session = Depends(get_session)) -> FileDiffOut:
    _run(session, user, run_id)
    row = session.scalar(select(FileChange).where(FileChange.run_id == run_id, FileChange.path == path))
    if row is None:
        raise HTTPException(404, "file not found in this run")
    return FileDiffOut.model_validate(row)


@router.get("/{run_id}/download")
def download(run_id: str, user: User = Depends(current_user), session: Session = Depends(get_session)) -> Response:
    _run(session, user, run_id)
    art = session.scalar(select(RunArtifact).where(RunArtifact.run_id == run_id, RunArtifact.kind == "result_archive"))
    if art is None:
        raise HTTPException(404, "no result archive for this run yet")
    return Response(art.data, media_type="application/zip",
                    headers={"Content-Disposition": f'attachment; filename="{art.filename}"'})
