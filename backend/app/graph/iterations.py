"""Repair-loop control: scores, snapshots/rollback, failure grouping and circle detection.

All functions here are deterministic and independent of the LLM.
"""

from __future__ import annotations

import json
import re
import shutil
from pathlib import Path

_ADDR_RE = re.compile(r"0x[0-9a-fA-F]+")
_WS_RE = re.compile(r"\s+")


# --------------------------------------------------------------------------- scoring
def score_of(run: dict) -> list[int]:
    """Comparable score of a run: ``[passed, static_ok, build_ok]`` (higher is better)."""
    static_ok = (run.get("static") or {}).get("ok", True)
    return [int((run.get("totals") or {}).get("passed", 0)), int(bool(static_ok)), int(bool(run.get("build_ok")))]


# --------------------------------------------------------------------------- snapshots
def save_snapshot(target: Path, files: list[str], dest: Path, meta: dict) -> None:
    """Copy the tracked ``files`` of ``target`` into ``dest`` plus a ``_snapshot.json`` with ``meta``."""
    if dest.exists():
        shutil.rmtree(dest, ignore_errors=True)
    dest.mkdir(parents=True)
    kept = []
    for rel in files:
        src = target / rel
        if src.is_file():
            out = dest / "files" / rel
            out.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, out)
            kept.append(rel)
    (dest / "_snapshot.json").write_text(json.dumps({**meta, "files": kept}, indent=1), encoding="utf-8")


def restore_snapshot(target: Path, snapshot: Path, current_files: list[str]) -> list[str]:
    """Make the tracked files of ``target`` identical to ``snapshot``. Returns the restored file list."""
    meta = json.loads((snapshot / "_snapshot.json").read_text(encoding="utf-8"))
    files: list[str] = meta["files"]
    for rel in set(current_files) - set(files):
        path = target / rel
        if path.is_file():
            path.unlink()
    for rel in files:
        out = target / rel
        out.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(snapshot / "files" / rel, out)
    return sorted(files)


# --------------------------------------------------------------------------- grouping
def error_signature(message: str) -> str:
    """Normalise an error message so identical root causes compare equal across tests."""
    first = next((line for line in (message or "").splitlines() if line.strip()), "")
    first = _ADDR_RE.sub("0x?", first)
    return _WS_RE.sub(" ", first).strip()[:300] or "(no error message)"


def group_failures(failures: list[dict]) -> list[dict]:
    """Group failures with the same error message (and same baseline status) into one item.

    Each group keeps the member test names in ``tests``. Items that carry a preset
    ``category`` (e.g. static-check issues) are never merged with test failures.
    """
    groups: dict[tuple, dict] = {}
    for failure in failures:
        baseline_failed = failure.get("baseline_result") in ("failed", "error")
        signature = error_signature(failure.get("message", ""))
        key = (failure.get("category", ""), signature, baseline_failed,
               failure["name"] if failure["name"] in ("build", "test_command") else "")
        group = groups.get(key)
        if group is None:
            group = groups[key] = {
                "name": "", "signature": signature, "outcome": failure.get("outcome", "failed"),
                "message": failure.get("message", ""), "tests": [], "files": [],
                "baseline_result": failure.get("baseline_result", "not_run") if baseline_failed else
                ("passed" if failure.get("baseline_result") == "passed" else "not_run"),
            }
            if failure.get("category"):
                group["category"] = failure["category"]
        group["tests"].append(failure["name"])
        for f in failure.get("files", []):
            if f and f not in group["files"]:
                group["files"].append(f)
    out = []
    for index, group in enumerate(groups.values(), start=1):
        group["name"] = f"G{index}: {group['signature'][:150]} ({len(group['tests'])} test(s))"
        group["count"] = len(group["tests"])
        out.append(group)
    return out


# --------------------------------------------------------------------------- circles
def detect_circle(history: list[dict], window: int = 2) -> str | None:
    """Detect a repair loop that goes in circles.

    ``history`` entries: ``{"iteration", "signatures": [...], "score": [...]}`` in run order.

    * an error signature that was present earlier, disappeared, and is present again, or
    * the best score has not improved during the last ``window`` iterations.
    """
    if len(history) < 2:
        return None
    current = set(history[-1].get("signatures") or [])
    for signature in sorted(current):
        seen = [i for i, h in enumerate(history[:-1]) if signature in (h.get("signatures") or [])]
        if seen and any(signature not in (h.get("signatures") or []) for h in history[seen[0] + 1:-1]):
            return f"an error that was fixed earlier came back: {signature}"
    if len(history) > window:
        best_before = max(h["score"] for h in history[:-window])
        if max(h["score"] for h in history[-window:]) <= best_before:
            return f"the pass count did not improve over the last {window} iterations"
    return None
