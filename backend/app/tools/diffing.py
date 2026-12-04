"""Unified diffs and deterministic manifest dependency comparison."""

from __future__ import annotations

import difflib
import json
import re
from pathlib import Path

from app.tools.inventory import is_binary_file, iter_files

_REQ_RE = re.compile(r"^\s*([A-Za-z0-9][A-Za-z0-9._\-]*(?:\[[^\]]*\])?)\s*(.*?)\s*(?:#.*)?$")
DIFF_EXCLUDE_DIRS = frozenset({".mig_venv", ".mig_reports", "__pycache__", ".pytest_cache", "node_modules"})


def _read_lines(path: Path) -> list[str]:
    return path.read_text(encoding="utf-8", errors="replace").splitlines(keepends=True)


def unified_diff_trees(source_dir: Path, target_dir: Path, target_files: list[str] | None = None) -> str:
    """Unified diff of every file in ``source_dir`` against ``target_dir``.

    If ``target_files`` is given, only those target files are considered present.
    Binary files are summarised rather than diffed.
    """
    src_files = set(iter_files(source_dir, DIFF_EXCLUDE_DIRS)) if source_dir.exists() else set()
    if target_files is not None:
        tgt_files = {f for f in target_files if (target_dir / f).is_file()}
    else:
        tgt_files = set(iter_files(target_dir, DIFF_EXCLUDE_DIRS)) if target_dir.exists() else set()
    chunks: list[str] = []
    for rel in sorted(src_files | tgt_files):
        src = source_dir / rel if rel in src_files else None
        tgt = target_dir / rel if rel in tgt_files else None
        if (src and is_binary_file(src)) or (tgt and is_binary_file(tgt)):
            if src and tgt and src.read_bytes() == tgt.read_bytes():
                continue
            state = "added" if not src else "deleted" if not tgt else "changed"
            chunks.append(f"Binary file {rel} {state}\n")
            continue
        a = _read_lines(src) if src else []
        b = _read_lines(tgt) if tgt else []
        if a == b:
            continue
        diff = difflib.unified_diff(
            a, b, fromfile=f"a/{rel}" if src else "/dev/null", tofile=f"b/{rel}" if tgt else "/dev/null"
        )
        text = "".join(line if line.endswith("\n") else line + "\n" for line in diff)
        chunks.append(text)
    return "".join(chunks)


def parse_requirements(text: str) -> dict[str, str]:
    """Map package name (lower-case) to its version specifier from a requirements file."""
    deps: dict[str, str] = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith(("#", "-")):
            continue
        match = _REQ_RE.match(line)
        if match:
            name = re.sub(r"\[.*\]", "", match.group(1)).lower()
            deps[name] = match.group(2).strip()
    return deps


def parse_package_json(text: str) -> dict[str, str]:
    """Map npm dependency names to versions (dependencies + devDependencies)."""
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return {}
    deps: dict[str, str] = {}
    for key in ("dependencies", "devDependencies"):
        section = data.get(key) or {}
        if isinstance(section, dict):
            deps.update({str(k): str(v) for k, v in section.items()})
    return deps


def _compare(manifest: str, before: dict[str, str], after: dict[str, str]) -> list[dict]:
    changes = []
    for name in sorted(set(before) | set(after)):
        if name not in after:
            changes.append({"manifest": manifest, "name": name, "change": "removed", "from_version": before[name], "to_version": ""})
        elif name not in before:
            changes.append({"manifest": manifest, "name": name, "change": "added", "from_version": "", "to_version": after[name]})
        elif before[name] != after[name]:
            changes.append({"manifest": manifest, "name": name, "change": "upgraded", "from_version": before[name], "to_version": after[name]})
    return changes


def manifest_dependency_diff(source_dir: Path, target_dir: Path) -> list[dict]:
    """Deterministic dependency changes for requirements*.txt and package.json files."""
    changes: list[dict] = []
    candidates = set()
    for base in (source_dir, target_dir):
        if base.exists():
            for rel in iter_files(base, DIFF_EXCLUDE_DIRS):
                name = Path(rel).name
                if (name.startswith("requirements") and name.endswith(".txt")) or name == "package.json":
                    candidates.add(rel)
    for rel in sorted(candidates):
        src, tgt = source_dir / rel, target_dir / rel
        parser = parse_package_json if rel.endswith("package.json") else parse_requirements
        before = parser(src.read_text(encoding="utf-8", errors="replace")) if src.is_file() else {}
        after = parser(tgt.read_text(encoding="utf-8", errors="replace")) if tgt.is_file() else {}
        changes.extend(_compare(rel, before, after))
    return changes
