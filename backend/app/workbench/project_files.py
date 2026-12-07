"""Uploaded files on disk: ``data/projects/<project id>/<original file name>``.

The database (``workspace.project_assets``) stays the source of truth; this folder is a readable copy
that exists for as long as the project does. It is written when a project is created, removed when the
project is deleted, and brought back in line with the database at every server start.
"""

from __future__ import annotations

import logging
import os
import re
import shutil
import uuid
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Project, ProjectAsset

logger = logging.getLogger(__name__)

_UNSAFE = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_RESERVED = {"con", "prn", "aux", "nul", *(f"com{i}" for i in range(1, 10)), *(f"lpt{i}" for i in range(1, 10))}
_DEFAULT_NAME = {"source_archive": "source.zip", "technical_document": "technical_document.pdf",
                 "test_archive": "tests.zip"}


def safe_file_name(name: str, kind: str) -> str:
    """The uploaded name, made safe as a single file name on Windows and Linux."""
    clean = _UNSAFE.sub("_", name.replace("\\", "/").rsplit("/", 1)[-1]).strip(" .")[:200]
    if not clean or clean.split(".")[0].lower() in _RESERVED:
        return _DEFAULT_NAME.get(kind, kind)
    return clean


def project_dir(root: Path, project_id: uuid.UUID | str) -> Path:
    return root / str(uuid.UUID(str(project_id)))


def _write(path: Path, data: bytes) -> None:
    tmp = path.with_name(path.name + ".part")
    tmp.write_bytes(data)
    os.replace(tmp, path)


def save_project_files(root: Path, project: Project) -> None:
    """Write every uploaded file of ``project``, replacing the folder's previous contents."""
    folder = project_dir(root, project.id)
    folder.mkdir(parents=True, exist_ok=True)
    names = set()
    for asset in project.assets:
        name = safe_file_name(asset.filename, asset.kind)
        if name in names:  # same name for the ZIP and the PDF: keep both
            name = f"{asset.kind}_{name}"
        names.add(name)
        _write(folder / name, asset.data)
    for old in folder.iterdir():
        if old.is_file() and old.name not in names:
            old.unlink()


def remove_project_files(root: Path, project_id: uuid.UUID | str) -> None:
    shutil.rmtree(project_dir(root, project_id), ignore_errors=True)


def sync_project_files(root: Path, session: Session) -> None:
    """Make ``root`` match the database: add missing files, drop folders of deleted projects."""
    root.mkdir(parents=True, exist_ok=True)
    rows = session.execute(select(ProjectAsset.project_id, ProjectAsset.kind, ProjectAsset.filename,
                                  ProjectAsset.size_bytes)).all()
    expected: dict[str, list] = {}
    for project_id, kind, filename, size in rows:
        expected.setdefault(str(project_id), []).append((kind, filename, size))
    for project_id in session.scalars(select(Project.id)):
        expected.setdefault(str(project_id), [])

    for pid, assets in expected.items():
        folder = root / pid
        names = [safe_file_name(f, k) for k, f, _ in assets]
        complete = folder.is_dir() and len(set(names)) == len(names) and all(
            (folder / n).is_file() and (folder / n).stat().st_size == size
            for n, (_, _, size) in zip(names, assets))
        if complete:
            continue
        project = session.get(Project, uuid.UUID(pid))
        if project is not None:
            save_project_files(root, project)
            session.expunge_all()  # free the file data before the next project

    for folder in root.iterdir():
        try:
            known = str(uuid.UUID(folder.name)) in expected
        except ValueError:
            continue  # not one of ours
        if folder.is_dir() and not known:
            shutil.rmtree(folder, ignore_errors=True)
    logger.info("project files in sync for %d project(s) in %s", len(expected), root)
