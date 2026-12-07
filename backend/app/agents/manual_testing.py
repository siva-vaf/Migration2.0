"""Manual testing guide: written when a tool the migrated project needs is not installed on the server,
so the user can build and test the code on their own machine."""

from __future__ import annotations

from pathlib import Path, PurePosixPath

from app.agents.common import render, system_prompt, to_json, truncate, untrusted
from app.llm.base import LLMClient
from app.schemas import ManualTestGuide

MANIFESTS = (
    "package.json", "pom.xml", "build.gradle", "build.gradle.kts", "settings.gradle", "requirements.txt",
    "pyproject.toml", "setup.py", "go.mod", "Cargo.toml", "global.json", "Dockerfile", "docker-compose.yml",
    ".env.example", "application.properties", "application.yml", "appsettings.json", "tsconfig.json",
)
_MAX_MANIFEST_CHARS = 5000
_MAX_MANIFESTS = 8


def _manifests(target: Path, files: list[str]) -> str:
    chosen = [f for f in files if PurePosixPath(f).name in MANIFESTS or f.endswith(".csproj")]
    chosen.sort(key=lambda f: (f.count("/"), f))  # root files first
    blocks = []
    for rel in chosen[:_MAX_MANIFESTS]:
        try:
            text = (target / rel).read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        blocks.append(untrusted(rel, truncate(text, _MAX_MANIFEST_CHARS)))
    return "\n\n".join(blocks) or "(none found)"


def build_manual_guide(llm: LLMClient, state: dict, target: Path, missing_tools: list[str]) -> ManualTestGuide:
    files = list(state.get("target_files") or [])
    discovery = state.get("discovery_result") or {}
    architecture = state.get("architecture_result") or {}
    facts = {
        "target_runbook": (state.get("plan") or {}).get("target_runbook"),
        "source_runbook": state.get("source_runbook"),
        "frameworks": discovery.get("frameworks"),
        "entry_points": discovery.get("entry_points"),
        "target_blueprint": architecture.get("target_blueprint"),
        "generated_tests": state.get("generated_tests"),
        "commands_that_could_not_start": [c.get("cmd") for c in state.get("commands_executed") or []
                                          if c.get("not_found")][:20],
    }
    prompt = render(
        "manual_testing",
        migration_type=state.get("migration_type", ""),
        source_stack=state.get("source_stack", ""),
        target_stack=state.get("target_stack", ""),
        missing_tools=", ".join(missing_tools),
        facts=to_json(facts, 12_000),
        files=truncate("\n".join(files[:400]), 12_000) or "(none)",
        manifests=_manifests(target, files),
        guidance=untrusted("technical_document", truncate(state.get("doc_digest") or "", 6000)) if state.get("doc_digest")
        else "(none)",
    )
    return llm.generate_json(agent="manual_testing", system=system_prompt(), prompt=prompt, schema=ManualTestGuide)
