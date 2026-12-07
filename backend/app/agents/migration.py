"""Migration agent: rewrites one file at a time with scoped context (never the whole repo)."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from app.agents.common import render, system_prompt, to_json, truncate, untrusted
from app.llm.base import LLMClient, LLMError, splittable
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


MIN_SPLIT_CHARS = 3_000  # a part this small is not split further when the model does not finish it
MAX_DEPENDENCY_CHARS = 16_000  # outlines of the files this one imports, all together


def _dependency_block(dependency_outlines: dict[str, str]) -> str:
    """Outlines of the dependencies, within :data:`MAX_DEPENDENCY_CHARS` so the request stays small."""
    blocks: list[str] = []
    used = 0
    for path, outline in dependency_outlines.items():
        block = untrusted(f"outline:{path}", truncate(outline, 4000))
        if used + len(block) > MAX_DEPENDENCY_CHARS:
            blocks.append(f"(outlines of {len(dependency_outlines) - len(blocks)} more dependencies left out to keep the request small)")
            break
        blocks.append(block)
        used += len(block)
    return "\n\n".join(blocks) or "(none)"


def halve(text: str) -> list[str]:
    """Two parts of about equal size, split on a line boundary; ``[text]`` if it cannot be split."""
    parts = split_into_chunks(text, max(1, len(text) // 2 + 1))
    if len(parts) <= 2:
        return parts
    return ["".join(parts[: len(parts) // 2]), "".join(parts[len(parts) // 2:])]


def migrate_file(
    llm: LLMClient,
    *,
    task: PlanTask,
    context: MigrationContext,
    source_content: str,
    dependency_outlines: dict[str, str],
    doc_excerpts: list[str],
    max_chars: int,
    on_split: Callable[[str], None] | None = None,
) -> FileMigrationResult:
    """Return the full migrated content for ``task.target_path``.\n\n    Large files are migrated part by part (each part is told its position) and concatenated. If the\n    model does not finish a part (timeout, or the answer is cut off at its output limit), that part is\n    split in two and both halves are sent instead, down to :data:`MIN_SPLIT_CHARS`; so a long file\n    slows the step down instead of pausing the run. ``on_split`` receives a message for the run's log.\n    """
    deps = _dependency_block(dependency_outlines)
    excerpts = "\n\n".join(untrusted(f"technical_document_excerpt_{i + 1}", e) for i, e in enumerate(doc_excerpts)) or "(none)"
    pending = split_into_chunks(source_content, max_chars) if source_content else [""]
    contents: list[str] = []
    rationales: list[str] = []
    notes: list[str] = []
    while pending:
        chunk = pending[0]
        index, total = len(contents), len(contents) + len(pending)
        chunk_note = ""
        if total > 1:
            chunk_note = (
                f"- This file is large and is migrated in {total} parts. This is part {index + 1} of {total}. "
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
        halves = halve(chunk) if len(chunk) > MIN_SPLIT_CHARS else [chunk]
        try:
            result = llm.generate_json(
                agent="migration", system=system_prompt(), prompt=prompt, schema=FileMigrationResult,
                meta={"task_id": task.id, "source_path": task.source_path, "target_path": task.target_path,
                      "chunk": index, "chunks": total, "splittable": len(halves) > 1},
            )
        except LLMError as exc:
            if not splittable(exc, {"splittable": len(halves) > 1}):
                raise
            pending[0:1] = halves
            if on_split:
                on_split(f"{task.target_path}: part {index + 1} ({len(chunk):,} characters) was too long for the "
                         f"model ({str(exc)[:160]}); sending it in {len(halves)} smaller parts")
            continue
        pending.pop(0)
        part = result.content
        if contents and contents[-1] and not contents[-1].endswith("\n"):
            contents[-1] += "\n"
        contents.append(part)
        if result.rationale:
            rationales.append(result.rationale)
        notes.extend(result.notes)
    return FileMigrationResult(content="".join(contents), rationale=" ".join(rationales), notes=notes)
