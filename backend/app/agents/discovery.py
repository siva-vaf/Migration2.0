"""Discovery agent: confirms the source stack and proposes a source runbook.

Deterministic inventory comes first (tools/inventory.py); the LLM only interprets it.
"""

from __future__ import annotations

from app.agents.common import render, system_prompt, to_json, truncate, untrusted
from app.llm.base import LLMClient
from app.schemas import DiscoveryResult, Runbook


def run_discovery(
    llm: LLMClient,
    *,
    migration_type: str,
    user_source_stack: str,
    inventory: dict,
    manifests: dict[str, str],
    readme: str,
) -> DiscoveryResult:
    """Ask the model to confirm the source stack and propose setup/build/test commands."""
    inventory_view = {
        "languages": inventory.get("languages"),
        "manifests": inventory.get("manifests"),
        "entry_points": inventory.get("entry_points"),
        "test_files": inventory.get("test_files", [])[:200],
        "is_python": inventory.get("is_python"),
        "file_count": len(inventory.get("files", [])),
        "files": [f["path"] for f in inventory.get("files", [])][:400],
    }
    blocks = [untrusted(f"manifest:{path}", truncate(text, 6000)) for path, text in manifests.items()]
    if readme:
        blocks.append(untrusted("README", truncate(readme, 4000)))
    prompt = render(
        "discovery",
        migration_type=migration_type,
        user_source_stack=user_source_stack,
        inventory=to_json(inventory_view, limit=30_000),
        manifests="\n\n".join(blocks) or "(none)",
    )
    return llm.generate_json(agent="discovery", system=system_prompt(), prompt=prompt, schema=DiscoveryResult)


def fallback_runbook(inventory: dict) -> Runbook:
    """Deterministic runbook used when the model proposes no usable test command."""
    manifests = set(inventory.get("manifests", []))
    runbook = Runbook()
    if inventory.get("is_python"):
        if "requirements.txt" in manifests:
            runbook.setup.append("pip install -r requirements.txt")
        elif "pyproject.toml" in manifests or "setup.py" in manifests:
            runbook.setup.append("pip install -e .")
        if inventory.get("test_files"):
            runbook.test.append("python -m pytest -q")
    elif "package.json" in manifests:
        runbook.setup.append("npm install")
        runbook.test.append("npm test")
    elif "pom.xml" in manifests:
        runbook.test.append("mvn -q -B test")
    elif "go.mod" in manifests:
        runbook.test.append("go test ./...")
    elif "Cargo.toml" in manifests:
        runbook.test.append("cargo test")
    return runbook
