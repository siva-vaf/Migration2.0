"""ZIP extraction safety: traversal, absolute paths, symlinks, zip bombs, skip lists."""

from __future__ import annotations

import stat
import zipfile
from pathlib import Path

import pytest

from app.tools.zip_safe import ExtractionLimits, UnsafeArchiveError, normalize_member_name, safe_extract

LIMITS = ExtractionLimits(max_total_bytes=1024 * 1024, max_entries=100, max_file_bytes=1024 * 1024)


def _zip(path: Path, entries: dict[str, bytes]) -> Path:
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name, data in entries.items():
            zf.writestr(name, data)
    return path


@pytest.mark.parametrize("name", ["../evil.txt", "a/../../evil.txt", "/etc/passwd", "C:/Windows/x.txt", "..\\evil.txt", "\\abs.txt"])
def test_traversal_and_absolute_paths_rejected(tmp_path: Path, name: str) -> None:
    archive = _zip(tmp_path / "bad.zip", {"ok.txt": b"fine", name: b"pwned"})
    dest = tmp_path / "out"
    with pytest.raises(UnsafeArchiveError):
        safe_extract(archive, dest, LIMITS)
    assert not (tmp_path / "evil.txt").exists()
    assert not dest.exists()


def test_symlink_entry_rejected(tmp_path: Path) -> None:
    archive = tmp_path / "link.zip"
    with zipfile.ZipFile(archive, "w") as zf:
        info = zipfile.ZipInfo("link")
        info.external_attr = (stat.S_IFLNK | 0o777) << 16
        zf.writestr(info, "/etc/passwd")
    with pytest.raises(UnsafeArchiveError, match="symlink"):
        safe_extract(archive, tmp_path / "out", LIMITS)


def test_zip_bomb_declared_size_rejected(tmp_path: Path) -> None:
    archive = _zip(tmp_path / "bomb.zip", {"zeros.bin": b"\0" * (5 * 1024 * 1024)})
    assert archive.stat().st_size < 50 * 1024  # highly compressed
    with pytest.raises(UnsafeArchiveError, match="size"):
        safe_extract(archive, tmp_path / "out", LIMITS)


def test_total_uncompressed_limit_across_many_files(tmp_path: Path) -> None:
    """Each file is under the per-file limit but together they exceed the total limit."""
    archive = _zip(tmp_path / "bomb.zip", {"a.txt": b"A" * 400_000, "b.txt": b"B" * 400_000, "c.txt": b"C" * 400_000})
    lying = ExtractionLimits(max_total_bytes=1_000_000, max_entries=100, max_file_bytes=1_000_000)
    with zipfile.ZipFile(archive) as zf:  # sanity: declared total exceeds the limit
        assert sum(i.file_size for i in zf.infolist()) > lying.max_total_bytes
    with pytest.raises(UnsafeArchiveError):
        safe_extract(archive, tmp_path / "out", lying)


def test_too_many_entries_rejected(tmp_path: Path) -> None:
    archive = _zip(tmp_path / "many.zip", {f"f{i}.txt": b"x" for i in range(101)})
    with pytest.raises(UnsafeArchiveError, match="too many entries"):
        safe_extract(archive, tmp_path / "out", LIMITS)


def test_not_a_zip_rejected(tmp_path: Path) -> None:
    fake = tmp_path / "fake.zip"
    fake.write_bytes(b"this is not a zip")
    with pytest.raises(UnsafeArchiveError):
        safe_extract(fake, tmp_path / "out", LIMITS)


def test_safe_extract_skips_vendor_dirs_and_strips_single_root(tmp_path: Path) -> None:
    archive = _zip(
        tmp_path / "ok.zip",
        {
            "proj/app.py": b"print('hi')",
            "proj/pkg/mod.py": b"x = 1",
            "proj/.git/config": b"[core]",
            "proj/node_modules/x/index.js": b"",
            "proj/pkg/__pycache__/mod.cpython-312.pyc": b"\0",
            "proj/.venv/bin/python": b"",
        },
    )
    result = safe_extract(archive, tmp_path / "out", LIMITS)
    assert sorted(result.files) == ["app.py", "pkg/mod.py"]
    assert result.stripped_root == "proj"
    assert (tmp_path / "out" / "app.py").read_text() == "print('hi')"
    assert not (tmp_path / "out" / ".git").exists()


def test_normalize_member_name() -> None:
    assert normalize_member_name("a/./b\\c.txt").as_posix() == "a/b/c.txt"
