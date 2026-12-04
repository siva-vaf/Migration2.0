"""Migration agent: rewrites one file at a time with scoped context (never the whole repo)."""

from __future__ import annotations

from dataclasses import dataclass

from app.agents.common import render, system_prompt, to_json, truncate, untrusted
from app.llm.base import LLMClient
from app.schemas import FileMigrationResult, PlanTask


@dataclass(frozen=True)
class MigrationContext:
    """Job-level context shared by all file migrations."""

    migration_type: str
    source_stack: str
    target_stack: str
    target_blueprint: dict
    contract: dict | None = None


def split_into_chunks(text: str, max_chars: int) -> list[str]:
    """Split text on line boundaries into chunks of at most ``max_chars`` (lines are never cut)."""
    if len(text) <= max_chars:
        return [text]
    chunks: list[str] = []
    current: list[str] = []
    size = 0
    for line in text.splitlines(keepends=True):
        if current and size + len(line) > max_chars:
            chunks.append("".join(current))
            current, size = [], 0
        current.append(line)
        size += len(line)
    if current:
        chunks.append("".join(current))
    return chunks


def migrate_file(
    llm: LLMClient,
    *,
    task: PlanTask,
    context: MigrationContext,
    source_content: str,
    dependency_outlines: dict[str, str],
    doc_excerpts: list[str],
    max_chars: int,
) -> FileMigrationResult:
    """Return the full migrated content for ``task.target_path``.

    Large files are migrated chunk by chunk (each chunk is told its position) and
    concatenated.
    """
    deps = "\n\n".join(untrusted(f"outline:{p}", truncate(o, 4000)) for p, o in dependency_outlines.items()) or "(none)"
    excerpts = "\n\n".join(untrusted(f"technical_document_excerpt_{i + 1}", e) for i, e in enumerate(doc_excerpts)) or "(none)"
    chunks = split_into_chunks(source_content, max_chars) if source_content else [""]
    contents: list[str] = []
    rationales: list[str] = []
    notes: list[str] = []
    for index, chunk in enumerate(chunks):
        chunk_note = ""
        if len(chunks) > 1:
            chunk_note = (
                f"- This file is large and is migrated in {len(chunks)} parts. This is part {index + 1} of {len(chunks)}. "
                "Return ONLY the migrated content for this part; parts are concatenated in order. "
                "Put imports needed by later parts in part 1.\n"
            )
        source_block = untrusted(f"source:{task.source_path}", chunk) if task.source_path else "(new file; no source)"
        prompt = render(
            "migration",
            migration_type=context.migration_type,
            source_stack=context.source_stack,
            target_stack=context.target_stack,
            task=to_json(task),
            blueprint=to_json(context.target_blueprint, limit=12_000),
            contract=to_json(context.contract, limit=12_000) if context.contract else "(none provided)",
            target_path=task.target_path,
            chunk_note=chunk_note,
            dependencies=deps,
            doc_excerpts=excerpts,
            source=source_block,
        )
        result = llm.generate_json(
            agent="migration", system=system_prompt(), prompt=prompt, schema=FileMigrationResult,
            meta={"task_id": task.id, "source_path": task.source_path, "target_path": task.target_path,
                  "chunk": index, "chunks": len(chunks)},
        )
        part = result.content
        if contents and contents[-1] and not contents[-1].endswith("\n"):
            contents[-1] += "\n"
        contents.append(part)
        if result.rationale:
            rationales.append(result.rationale)
        notes.extend(result.notes)
    return FileMigrationResult(content="".join(contents), rationale=" ".join(rationales), notes=notes)
