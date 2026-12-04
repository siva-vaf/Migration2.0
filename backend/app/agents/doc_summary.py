"""Technical-document digest: short docs pass through; long docs are summarised by the LLM."""

from __future__ import annotations

from app.agents.common import render, system_prompt, untrusted
from app.llm.base import LLMClient
from app.schemas import DocSummary


def build_doc_digest(
    llm: LLMClient,
    *,
    migration_type: str,
    chunks: list[str],
    threshold_chars: int,
    max_chunks: int,
) -> tuple[str, bool]:
    """Return ``(digest_text, was_summarised)``.

    If the document is shorter than ``threshold_chars`` the full text is the digest.
    Otherwise the first ``max_chunks`` chunks are summarised with the model.
    """
    full = "\n\n".join(chunks)
    if len(full) <= threshold_chars:
        return full, False
    selected = chunks[:max_chunks]
    document = "\n\n".join(untrusted(f"technical_document_chunk_{i + 1}", c) for i, c in enumerate(selected))
    if len(chunks) > max_chunks:
        document += f"\n\n(Only the first {max_chunks} of {len(chunks)} chunks are shown.)"
    prompt = render("doc_summary", migration_type=migration_type, document=document)
    summary = llm.generate_json(agent="doc_summary", system=system_prompt(), prompt=prompt, schema=DocSummary)
    points = "\n".join(f"- {p}" for p in summary.key_points)
    return f"{summary.summary}\n\nKey points:\n{points}".strip(), True
