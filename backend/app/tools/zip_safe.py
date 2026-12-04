"""Safe ZIP extraction for untrusted uploads.

Protections:
* path traversal (``..``, absolute POSIX/Windows paths, drive letters)
* symlink entries
* encrypted entries
* zip bombs: entry-count limit, declared-size limit and a *streaming* byte counter
  (headers can lie, so the actual decompressed bytes are counted)
* skips VCS folders, dependency folders, caches and common build output
"""

from __future__ import annotations

import re
import shutil
import stat
import zipfile
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

SKIP_DIR_NAMES = frozenset(
    {
        ".git", ".hg", ".svn", "node_modules", "__pycache__", ".venv", "venv", ".mig_venv",
        ".pytest_cache", ".mypy_cache", ".tox", ".gradle", ".idea", ".vscode",
        "build", "dist", "target", "out", ".next", ".nuxt", "coverage", ".mig_reports",
    }
)
SKIP_SUFFIXES = frozenset({".pyc", ".pyo", ".class", ".o", ".obj", ".so", ".dll", ".dylib", ".exe"})
_DRIVE_RE = re.compile(r"^[A-Za-z]:")
_CHUNK = 64 * 1024


class UnsafeArchiveError(ValueError):
    """Raised when an archive violates a safety rule. The whole archive is rejected."""


@dataclass(frozen=True)
class ExtractionLimits:
    max_total_bytes: int
    max_entries: int
    max_file_bytes: int


@dataclass
class ExtractionResult:
    files: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    total_bytes: int = 0
    stripped_root: str = ""


def is_zip_file(path: Path) -> bool:
    """True if ``path`` is a readable ZIP archive."""
    try:
        return zipfile.is_zipfile(path)
    except OSError:
        return False


def normalize_member_name(name: str) -> PurePosixPath:
    """Validate a member name and return it as a relative POSIX path.

    Raises:
        UnsafeArchiveError: for absolute paths, drive letters or ``..`` components.
    """
    raw = name.replace("\\", "/")
    if raw.startswith("/") or _DRIVE_RE.match(raw):
        raise UnsafeArchiveError(f"absolute path in archive: {name!r}")
    parts = [p for p in raw.split("/") if p not in ("", ".")]
    if any(p == ".." for p in parts):
        raise UnsafeArchiveError(f"path traversal in archive: {name!r}")
    if any(":" in p for p in parts):
        raise UnsafeArchiveError(f"illegal character in archive path: {name!r}")
    return PurePosixPath(*parts) if parts else PurePosixPath(".")


def _is_symlink(info: zipfile.ZipInfo) -> bool:
    mode = (info.external_attr >> 16) & 0xFFFF
    return stat.S_ISLNK(mode)


def _should_skip(rel: PurePosixPath) -> bool:
    if any(part in SKIP_DIR_NAMES or part.endswith(".egg-info") for part in rel.parts[:-1]):
        return True
    return rel.suffix.lower() in SKIP_SUFFIXES


def _common_root(paths: list[PurePosixPath]) -> str:
    """Return the single top-level folder shared by all files, if any."""
    if not paths or any(len(p.parts) < 2 for p in paths):
        return ""
    first = {p.parts[0] for p in paths}
    return first.pop() if len(first) == 1 else ""


def safe_extract(zip_path: Path, dest: Path, limits: ExtractionLimits) -> ExtractionResult:
    """Extract ``zip_path`` into ``dest`` after validating every entry.

    All entries are validated before anything is written. On any violation the
    destination is removed and :class:`UnsafeArchiveError` is raised.
    """
    dest = Path(dest)
    dest.mkdir(parents=True, exist_ok=True)
    dest_resolved = dest.resolve()
    try:
        with zipfile.ZipFile(zip_path) as zf:
            infos = zf.infolist()
            if len(infos) > limits.max_entries:
                raise UnsafeArchiveError(f"too many entries: {len(infos)} > {limits.max_entries}")
            declared = sum(i.file_size for i in infos)
            if declared > limits.max_total_bytes:
                raise UnsafeArchiveError(
                    f"declared uncompressed size {declared} exceeds limit {limits.max_total_bytes}"
                )
            entries: list[tuple[zipfile.ZipInfo, PurePosixPath]] = []
            for info in infos:
                rel = normalize_member_name(info.filename)
                if _is_symlink(info):
                    raise UnsafeArchiveError(f"symlink entries are not allowed: {info.filename!r}")
                if info.flag_bits & 0x1:
                    raise UnsafeArchiveError(f"encrypted entries are not supported: {info.filename!r}")
                if info.is_dir() or str(rel) == ".":
                    continue
                if info.file_size > limits.max_file_bytes:
                    raise UnsafeArchiveError(f"entry too large: {info.filename!r}")
                entries.append((info, rel))

            result = ExtractionResult()
            root = _common_root([rel for _, rel in entries])
            result.stripped_root = root
            total = 0
            for info, rel in entries:
                if root:
                    rel = PurePosixPath(*rel.parts[1:])
                if _should_skip(rel):
                    result.skipped.append(str(rel))
                    continue
                target = (dest / Path(*rel.parts)).resolve()
                if not target.is_relative_to(dest_resolved):
                    raise UnsafeArchiveError(f"entry escapes destination: {info.filename!r}")
                target.parent.mkdir(parents=True, exist_ok=True)
                written = 0
                with zf.open(info) as src, open(target, "wb") as out:
                    while chunk := src.read(_CHUNK):
                        written += len(chunk)
                        total += len(chunk)
                        if written > limits.max_file_bytes or total > limits.max_total_bytes:
                            raise UnsafeArchiveError("uncompressed size limit exceeded (possible zip bomb)")
                        out.write(chunk)
                result.files.append(rel.as_posix())
            result.total_bytes = total
            return result
    except UnsafeArchiveError:
        shutil.rmtree(dest, ignore_errors=True)
        raise
    except (zipfile.BadZipFile, zipfile.LargeZipFile, NotImplementedError, EOFError) as exc:
        shutil.rmtree(dest, ignore_errors=True)
        raise UnsafeArchiveError(f"invalid or unsupported zip archive: {exc}") from exc
