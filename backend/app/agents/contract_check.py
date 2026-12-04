"""LLM contract check for NON-Python targets (Python uses the deterministic AST checker).

The model only reports mismatches; the result is validated (files must exist) and every
reported mismatch is sent to repair before tests run.
"""

from __future__ import annotations

from app.agents.common import render, system_prompt, to_json, truncate, untrusted
from app.llm.base import LLMClient
from app.schemas import ContractCheckResult, ContractMismatch


def llm_contract_check(
    llm: LLMClient,
    *,
    migration_type: str,
    target_stack: str,
    contract: dict,
    files: dict[str, str],
    target_files: list[str],
) -> list[ContractMismatch]:
    """Ask the model to compare definitions and call sites in ``files`` with ``contract``."""
    blocks = "\n\n".join(untrusted(f"target:{path}", truncate(text, 20_000)) for path, text in files.items())
    prompt = render(
        "contract_check",
        migration_type=migration_type,
        target_stack=target_stack,
        contract=to_json(contract, limit=12_000),
        files=blocks or "(none)",
    )
    result = llm.generate_json(agent="contract_check", system=system_prompt(), prompt=prompt,
                               schema=ContractCheckResult, meta={"files": sorted(files)})
    known = set(target_files)
    return [m for m in result.mismatches if m.file in known][:50]
