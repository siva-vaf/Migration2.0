"""Shared agent helpers: prompt rendering, untrusted-data blocks, path and runbook validation."""

from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path, PurePosixPath
from string import Template
from typing import Any

from pydantic import BaseModel

from app.schemas import Runbook
from app.tools.executor import ALLOWED_EXECUTABLES, check_allowed

PROMPTS_DIR = Path(__file__).resolve().parent.parent / "prompts"
_BLOCK_END_RE = re.compile(r"</\s*untrusted_data", re.IGNORECASE)
_VENV_CMD_RE = re.compile(r"(^|\s)-m\s+(venv|virtualenv)\b|^\s*virtualenv\b")
_BLOCK_START_RE =re.compile(r"<\s*untrusted_data", re.IGNORECASE)


@lru_cache
def _template(name: str) -> Template:
    return Template((PROMPTS_DIR / f"{name}.md").read_text(encoding="utf-8"))


def render(name: str, **values: Any) -> str:
    """Render ``prompts/<name>.md`` with ``$placeholders`` (non-recursive substitution)."""
    return _template(name).safe_substitute({k: str(v) for k, v in values.items()})


def system_prompt() -> str:
    """Shared system instruction with security rules."""
    return render("system", allowlist=", ".join(sorted(ALLOWED_EXECUTABLES)) + " (python may be versioned, e.g. python3.12)")


def untrusted(label: str, content: str) -> str:
    """Wrap untrusted content in a delimited block, neutralising embedded delimiters."""
    safe_label = re.sub(r"[^A-Za-z0-9_./:\- ]", "_", label)[:200]
    body = _BLOCK_END_RE.sub("<\\\\/untrusted_data", content or "")
    body = _BLOCK_START_RE.sub("<\\\\untrusted_data", body)
    return f'<untrusted_data source="{safe_label}">\n{body}\n</untrusted_data>'


def to_json(obj: Any, limit: int | None = None) -> str:
    """Compact JSON for prompts (Pydantic models supported)."""
    if isinstance(obj, BaseModel):
        obj = obj.model_dump()
    text = json.dumps(obj, indent=1, default=str, ensure_ascii=False)
    return truncate(text, limit) if limit else text


def truncate(text: str, limit: int) -> str:
    """Keep head and tail of long text."""
    if len(text) <= limit:
        return text
    half = max(0, limit // 2 - 40)
    return f"{text[:half]}\n... [{len(text) - 2 * half} chars truncated] ...\n{text[-half:]}"


def safe_relpath(path: str | None) -> str | None:
    """Validate a model-supplied relative path. Returns a normalised POSIX path or ``None``."""
    if not path or not isinstance(path, str):
        return None
    raw = path.strip().replace("\\", "/")
    if raw.startswith("/") or re.match(r"^[A-Za-z]:", raw) or "\x00" in raw:
        return None
    parts = [p for p in raw.split("/") if p not in ("", ".")]
    if not parts or any(p == ".." for p in parts) or parts[0] in (".mig_venv", ".mig_reports", ".git"):
        return None
    return PurePosixPath(*parts).as_posix()


def filter_runbook(runbook: Runbook, phase: str) -> tuple[Runbook, list[dict]]:
    """Drop commands that violate the execution policy; return the clean runbook and rejections."""
    rejected: list[dict] = []
    clean: dict[str, list[str]] = {}
    for section in ("setup", "build", "static_check", "test"):
        kept = []
        for cmd in getattr(runbook, section):
            if _VENV_CMD_RE.search(cmd):
                continue  # the platform creates and activates .mig_venv itself
            ok, reason = check_allowed(cmd)
            if ok:
                kept.append(cmd.strip())
            else:
                rejected.append({"cmd": cmd, "reason": reason, "phase": f"{phase}:{section}"})
        clean[section] = kept
    globs = [g for g in runbook.junit_globs if safe_relpath(g.replace("*", "x"))]
    return Runbook(**clean, junit_globs=globs), rejected
