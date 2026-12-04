"""Planning agent: ordered task graph and target runbook, plus deterministic plan normalisation."""

from __future__ import annotations

from app.agents.common import render, safe_relpath, system_prompt, to_json, truncate, untrusted
from app.llm.base import LLMClient
from app.schemas import PlanResult, PlanTask


def run_planning(
    llm: LLMClient,
    *,
    migration_type: str,
    source_stack: str,
    target_stack: str,
    architecture: dict,
    files: list[dict],
    doc_digest: str,
) -> PlanResult:
    """Ask the model for one task per target file and a target runbook."""
    table = "\n".join(
        f"{f['path']} | {f['language']} | {f['size']} | {'binary' if f['is_binary'] else 'text'} | {'test' if f['is_test'] else '-'}"
        for f in files[:2000]
    )
    prompt = render(
        "planning",
        migration_type=migration_type,
        source_stack=source_stack,
        target_stack=target_stack,
        architecture=to_json(architecture, limit=20_000),
        file_table=table,
        doc_digest=untrusted("technical_document", truncate(doc_digest, 15_000)) if doc_digest else "(none)",
    )
    return llm.generate_json(agent="planning", system=system_prompt(), prompt=prompt, schema=PlanResult)


def normalize_plan(plan: PlanResult, source_files: list[str], binary_files: set[str]) -> tuple[PlanResult, list[str]]:
    """Make a model-produced plan safe and complete.

    * rejects unsafe paths and unknown source files,
    * forces binary files to ``copy_unchanged`` (unless deleted),
    * adds ``copy_unchanged`` tasks for every source file the plan omitted,
    * de-duplicates ids and target paths, drops unknown/self dependencies.

    Returns the normalised plan and human-readable notes about every correction.
    """
    notes: list[str] = []
    sources = set(source_files)
    tasks: list[PlanTask] = []
    ids: set[str] = set()
    targets: set[str] = set()
    covered: set[str] = set()
    for raw in plan.tasks:
        task = raw.model_copy(deep=True)
        task.id = (task.id or "").strip() or f"t{len(tasks) + 1}"
        base_id, n = task.id, 2
        while task.id in ids:
            task.id, n = f"{base_id}_{n}", n + 1
        src = safe_relpath(task.source_path) if task.source_path else ""
        if task.source_path and src is None:
            notes.append(f"task {task.id}: unsafe source_path {task.source_path!r} dropped")
            continue
        if task.action in ("migrate", "copy_unchanged", "delete") and src not in sources:
            notes.append(f"task {task.id}: source file {task.source_path!r} does not exist; task dropped")
            continue
        if src in covered:
            notes.append(f"task {task.id}: {src} already handled by another task; task dropped")
            continue
        task.source_path = src or ""
        if task.action == "delete":
            task.target_path = ""
        else:
            tgt = safe_relpath(task.target_path or task.source_path)
            if tgt is None:
                notes.append(f"task {task.id}: unsafe target_path {task.target_path!r}; task dropped")
                continue
            if tgt in targets:
                notes.append(f"task {task.id}: duplicate target {tgt}; task dropped")
                continue
            task.target_path = tgt
            targets.add(tgt)
        if src in binary_files and task.action == "migrate":
            task.action = "copy_unchanged"
            notes.append(f"task {task.id}: binary file {src} forced to copy_unchanged")
        if src:
            covered.add(src)
        ids.add(task.id)
        tasks.append(task)
    for src in sorted(sources - covered):
        if src in targets:
            notes.append(f"{src}: omitted by plan but its path is a target of another task; not copied")
            continue
        task_id = f"auto_copy_{len(tasks) + 1}"
        tasks.append(PlanTask(id=task_id, action="copy_unchanged", source_path=src, target_path=src,
                              description="Not covered by the plan; copied unchanged."))
        targets.add(src)
        ids.add(task_id)
        if src not in binary_files:
            notes.append(f"{src}: not covered by the plan; copied unchanged")
    for task in tasks:
        task.depends_on = [d for d in dict.fromkeys(task.depends_on) if d in ids and d != task.id]
    return plan.model_copy(update={"tasks": tasks}), notes


def dependency_levels(tasks: list[PlanTask]) -> list[list[PlanTask]]:
    """Group tasks into levels so each level only depends on earlier levels.

    Cycles are broken by scheduling the remaining tasks together (noted by the caller).
    """
    remaining = {t.id: t for t in tasks}
    done: set[str] = set()
    levels: list[list[PlanTask]] = []
    while remaining:
        ready = [t for t in remaining.values() if all(d in done for d in t.depends_on)]
        if not ready:
            ready = list(remaining.values())  # cycle: run the rest together
        levels.append(ready)
        for task in ready:
            done.add(task.id)
            remaining.pop(task.id)
    return levels
