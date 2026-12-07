"""Building a project's source archive: the code (uploaded ZIP or GitHub download) plus optional extra test files.

The extra tests keep their paths from their own archive, relative to the project root (``tests/test_api.py``
lands at ``<project>/tests/test_api.py``). When the code archive has a single top-level folder (a GitHub
download always does), the tests are placed inside it so the folder is still stripped at extraction.
A test file with the same path as a file in the code replaces it.
"""

from __future__ import annotations

import io
import zipfile
from pathlib import PurePosixPath

from app.tools.zip_safe import UnsafeArchiveError, _common_root, _is_symlink, normalize_member_name

_CHUNK = 64 * 1024


def _files(zf: zipfile.ZipFile) -> list[zipfile.ZipInfo]:
    return [i for i in zf.infolist() if not i.is_dir() and not i.filename.startswith("__MACOSX/")]


def _read_limited(zf: zipfile.ZipFile, info: zipfile.ZipInfo, budget: int) -> bytes:
    """Read one entry, counting the real decompressed bytes (headers can lie)."""
    out = bytearray()
    with zf.open(info) as fh:
        while chunk := fh.read(_CHUNK):
            out += chunk
            if len(out) > budget:
                raise UnsafeArchiveError("the archive expands beyond the size limit")
    return bytes(out)


def read_tests(data: bytes, *, max_entries: int, max_total_bytes: int) -> dict[str, bytes]:
    """The files of a test archive, by safe relative path. Raises :class:`UnsafeArchiveError`."""
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        raise UnsafeArchiveError("the test archive is not a valid ZIP") from None
    with zf:
        infos = _files(zf)
        if not infos:
            raise UnsafeArchiveError("the test archive contains no files")
        if len(infos) > max_entries:
            raise UnsafeArchiveError(f"the test archive has too many files ({len(infos)})")
        files: dict[str, bytes] = {}
        left = max_total_bytes
        for info in infos:
            if info.flag_bits & 0x1:
                raise UnsafeArchiveError("the test archive is password protected")
            if _is_symlink(info):
                raise UnsafeArchiveError(f"symbolic link in the test archive: {info.filename!r}")
            rel = normalize_member_name(info.filename)
            if rel == PurePosixPath("."):
                continue
            content = _read_limited(zf, info, left)
            left -= len(content)
            files[rel.as_posix()] = content
        return files


def merge_tests(source: bytes, tests: dict[str, bytes], *, max_total_bytes: int) -> tuple[bytes, list[str]]:
    """The code archive with the test files added. Returns the new archive and the paths that replaced code files."""
    with zipfile.ZipFile(io.BytesIO(source)) as src:
        infos = _files(src)
        root = _common_root([PurePosixPath(i.filename.replace("\\", "/")) for i in infos])
        prefix = f"{root}/" if root else ""
        targets = {f"{prefix}{path}": content for path, content in tests.items()}
        replaced: list[str] = []
        left = max_total_bytes
        out = io.BytesIO()
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as dst:
            for info in src.infolist():
                name = info.filename.replace("\\", "/")
                if name in targets:
                    replaced.append(name[len(prefix):])
                    continue
                if info.is_dir():
                    dst.writestr(info, b"")
                    continue
                content = _read_limited(src, info, left)
                left -= len(content)
                dst.writestr(info, content)
            for name, content in targets.items():
                dst.writestr(name, content)
    return out.getvalue(), sorted(replaced)
