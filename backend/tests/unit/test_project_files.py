"""Uploaded files mirrored to data/projects/<id>/."""

import uuid
from types import SimpleNamespace

from app.workbench.project_files import remove_project_files, safe_file_name, save_project_files


def test_safe_file_name() -> None:
    assert safe_file_name("guide.pdf", "technical_document") == "guide.pdf"
    assert safe_file_name("../../etc/passwd", "source_archive") == "passwd"
    assert safe_file_name(r"C:\Users\me\proj:v2?.zip", "source_archive") == "proj_v2_.zip"
    assert safe_file_name("CON.zip", "source_archive") == "source.zip"
    assert safe_file_name("...", "technical_document") == "technical_document.pdf"


def test_save_replace_and_remove(tmp_path) -> None:
    pid = uuid.uuid4()
    asset = lambda kind, name, data: SimpleNamespace(kind=kind, filename=name, data=data)  # noqa: E731
    project = SimpleNamespace(id=pid, assets=[asset("source_archive", "app.zip", b"zip"),
                                              asset("technical_document", "app.zip", b"pdf")])
    save_project_files(tmp_path, project)
    folder = tmp_path / str(pid)
    assert (folder / "app.zip").read_bytes() == b"zip"
    assert (folder / "technical_document_app.zip").read_bytes() == b"pdf"

    project.assets = [asset("source_archive", "new.zip", b"zip2")]
    save_project_files(tmp_path, project)
    assert sorted(p.name for p in folder.iterdir()) == ["new.zip"]

    remove_project_files(tmp_path, pid)
    assert not folder.exists()
