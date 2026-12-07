"""Re-migration agent: when file-level repair goes in circles, migrate the involved files again
from the original source in one consistent pass that follows the shared contract."""

from __future__ import annotations

from app.agents.common import render, system_prompt, to_json, truncate, untrusted
from app.llm.base import LLMClient
from app.schemas import RepairResult


def batch_by_size(files: list[dict], max_chars: int) -> list[list[dict]]:
    """Split ``files`` (dicts with ``source`` and ``current`` text) into batches under ``max_chars``."""
    batches: list[list[dict]] = []
    current: list[dict] = []
    size = 0
    for item in files:
        item_size = len(item.get("source", "")) + len(item.get("current", ""))
        if current and size + item_size > max_chars:
            batches.append(current)
            current, size = [], 0
        current.append(item)
        size += item_size
    if current:
        batches.append(current)
    return batches


def remigrate_files(
    llm: LLMClient,
    *,
    migration_type: str,
    source_stack: str,
    target_stack: str,
    contract: dict,
    blueprint: dict,
    files: list[dict],
    groups: list[dict],
    reason: str,
    batch: int = 1,
    batches: int = 1,
    splittable: bool = False,
) -> RepairResult:
    """Re-migrate ``files`` (``{target_path, source_path, source, current}``) consistently.

    Returns full-content patches for the target paths. ``splittable``: the caller sends smaller batches
    if the model does not finish this one (timeout, answer cut off).
    """
    blocks = []
    for item in files:
        blocks.append(f"### {item['target_path']} (from source {item.get('source_path') or '(new file)'})")
        blocks.append(untrusted(f"source:{item.get('source_path') or item['target_path']}", truncate(item.get("source", ""), 40_000)))
        blocks.append(untrusted(f"current_target:{item['target_path']}", truncate(item.get("current", ""), 40_000)))
    errors = [{"error": g["name"], "message": truncate(g.get("message", ""), 1500), "tests": (g.get("tests") or [])[:15]}
              for g in groups]
    prompt = render(
        "remigration",
        migration_type=migration_type,
        source_stack=source_stack,
        target_stack=target_stack,
        reason=reason,
        contract=to_json(contract, limit=12_000) if contract else "(none provided)",
        blueprint=to_json(blueprint, limit=10_000),
        errors=to_json(errors, limit=15_000),
        target_paths=", ".join(item["target_path"] for item in files),
        batch_note=f"This is batch {batch} of {batches}; other files are migrated in other batches with the same contract." if batches > 1 else "",
        files="\n\n".join(blocks),
    )
    return llm.generate_json(agent="remigration", system=system_prompt(), prompt=prompt, schema=RepairResult,
                             meta={"files": [item["target_path"] for item in files], "batch": batch,
                                   "splittable": splittable})
