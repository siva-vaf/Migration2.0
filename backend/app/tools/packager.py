"""Builds the output ZIP: migrated_project/, reports/, reports/logs/, manifest.json.

Every entry passes through byte-level secret redaction as a last line of defence.
"""

from __future__ import annotations

import hashlib
import json
import zipfile
from pathlib import Path

from app.security import registry
from app.tools.inventory import iter_files

PROJECT_PREFIX = "migrated_project"
REPORTS_PREFIX = "reports"


def _write(zf: zipfile.ZipFile, arcname: str, data: bytes, checksums: list[dict]) -> None:
    data = registry.redact_bytes(data)
    zf.writestr(arcname, data)
    checksums.append({"path": arcname, "sha256": hashlib.sha256(data).hexdigest(), "size": len(data)})


def build_result_zip(
    *,
    out_zip: Path,
    target_dir: Path,
    target_files: list[str],
    reports: dict[str, str],
    logs_dir: Path | None,
    manifest_meta: dict,
) -> dict:
    """Write the result archive and return the manifest that was embedded in it.

    Args:
        out_zip: destination file.
        target_dir: migrated project root.
        target_files: relative paths (POSIX) of files to include; anything else in
            ``target_dir`` (venvs, caches, build output) is excluded.
        reports: mapping of report file name -> text content (placed under ``reports/``).
        logs_dir: directory of command logs to copy under ``reports/logs/``.
        manifest_meta: job metadata for ``manifest.json`` (must never contain secrets).
    """
    out_zip.parent.mkdir(parents=True, exist_ok=True)
    tmp = out_zip.with_suffix(".zip.tmp")
    checksums: list[dict] = []
    with zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        target_root = target_dir.resolve()
        for rel in sorted(set(target_files)):
            path = (target_dir / rel).resolve()
            if not path.is_file() or not path.is_relative_to(target_root):
                continue
            _write(zf, f"{PROJECT_PREFIX}/{rel}", path.read_bytes(), checksums)
        if not target_files:
            zf.writestr(f"{PROJECT_PREFIX}/", b"")
        for name, content in sorted(reports.items()):
            _write(zf, f"{REPORTS_PREFIX}/{name}", content.encode("utf-8"), checksums)
        if logs_dir and logs_dir.exists():
            for rel in iter_files(logs_dir):
                _write(zf, f"{REPORTS_PREFIX}/logs/{rel}", (logs_dir / rel).read_bytes(), checksums)
        manifest = {**manifest_meta, "files": checksums}
        _write(zf, "manifest.json", json.dumps(manifest, indent=2).encode("utf-8"), [])
    tmp.replace(out_zip)
    return manifest
