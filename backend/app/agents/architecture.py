"""Architecture agent: source/target blueprints plus migration risks."""

from __future__ import annotations

from app.agents.common import render, system_prompt, to_json, truncate, untrusted
from app.llm.base import LLMClient
from app.schemas import ArchitectureResult


def run_architecture(
    llm: LLMClient,
    *,
    migration_type: str,
    source_stack: str,
    target_stack: str,
    discovery: dict,
    file_outlines: dict[str, str],
    doc_digest: str,
) -> ArchitectureResult:
    """Produce source and target blueprints guided by the technical document."""
    outlines = "\n\n".join(untrusted(f"outline:{p}", truncate(o, 3000)) for p, o in file_outlines.items())
    prompt = render(
        "architecture",
        migration_type=migration_type,
        source_stack=source_stack,
        target_stack=target_stack,
        discovery=to_json(discovery, limit=8000),
        doc_digest=untrusted("technical_document", truncate(doc_digest, 20_000)) if doc_digest else "(none)",
        file_outlines=truncate(outlines, 60_000) or "(none)",
    )
    return llm.generate_json(agent="architecture", system=system_prompt(), prompt=prompt, schema=ArchitectureResult)
