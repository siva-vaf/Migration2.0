"""LangGraph ``StateGraph`` wiring with checkpointing, events and error routing.

Flow::

    ingest -> discovery -> baseline -> architecture -> planning -> migration
           -> test_generation -> build_and_test
    build_and_test --(failures & budget left)--> root_cause --(migration defects)--> repair -> build_and_test
    root_cause --(going in circles, once)--> remigrate -> build_and_test
    build_and_test / root_cause --(otherwise)--> quality_gate -> report_and_package -> END
    any node --(error)--> fail -> END

Pause / resume: when every model is unavailable, a node raises ``ModelsUnavailable``. It is not
turned into an error: it stops ``graph.invoke`` and the run is paused. The checkpointer holds the
state after the last finished node; ``graph.invoke(None, config)`` later runs the unfinished node
again and continues along the same edges (see ``app/jobs/runner.py``).
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph

from app.graph.nodes import Nodes
from app.graph.state import JobContext, MigrationState
from app.llm.base import LLMError, ModelsUnavailable
from app.schemas import REPAIRABLE_CATEGORIES
from app.security import redact

logger = logging.getLogger(__name__)

LINEAR = [
    "ingest",
    "discovery",
    "baseline",
    "architecture",
    "planning",
    "migration",
    "test_generation",
    "build_and_test",
]
ALL_NODES = [
    *LINEAR,
    "root_cause",
    "repair",
    "remigrate",
    "quality_gate",
    "report_and_package",
    "fail",
]


def _wrap(
    ctx: JobContext, name: str, fn: Callable[[MigrationState], dict]
) -> Callable[[MigrationState], dict]:
    """Status/event bookkeeping, error capture and a state checkpoint around each node."""

    def run(state: MigrationState, config: RunnableConfig) -> dict:
        if name != "fail" and state.get("error"):
            return {}
        ctx.store.update_status(ctx.job_id, status="running", phase=name)
        journal = getattr(ctx.llm, "journal", None)
        if journal is not None:
            journal.begin(f"{(config.get('metadata') or {}).get('langgraph_step', '')}:{name}")
        ctx.event(name, "started")
        started = time.monotonic()
        try:
            update = dict(fn(state) or {})
            if journal is not None and journal.replayed:
                ctx.event(name, f"reused {journal.replayed} model answer(s) saved before the pause")
        except ModelsUnavailable:
            raise  # pause the run: no error, no state change; the node runs again on resume
        except (
            Exception
        ) as exc:  # noqa: BLE001 - every failure is routed to the fail node
            # Model errors already read as sentences; other exceptions keep their type for debugging.
            detail = str(exc) if isinstance(exc, LLMError) else f"{type(exc).__name__}: {exc}"
            message = redact(f"{name} failed: {detail}", *ctx.secrets)[:4000]
            logger.error("job %s: %s", ctx.job_id, message)
            ctx.store.update_status(ctx.job_id, add_error=message)
            ctx.event(name, message, "error")
            update = {"error": message}
        update["phase"] = name
        update["token_usage"] = ctx.llm.usage.report().model_dump()
        ctx.store.save_state(ctx.job_id, {**state, **update})
        ctx.event(name, f"finished in {time.monotonic() - started:.1f}s")
        return update

    return run


def _next_or_fail(target: str) -> Callable[[MigrationState], str]:
    return lambda state: "fail" if state.get("error") else target


def build_graph(ctx: JobContext, checkpointer: BaseCheckpointSaver | None = None):
    """Compile the migration graph for one job (with a checkpointer, it can pause and resume)."""
    nodes = Nodes(ctx)
    graph = StateGraph(MigrationState)
    for name in ALL_NODES:
        graph.add_node(name, _wrap(ctx, name, getattr(nodes, name)))

    graph.add_edge(START, "ingest")
    for current, following in zip(LINEAR, LINEAR[1:]):
        graph.add_conditional_edges(
            current, _next_or_fail(following), {following: following, "fail": "fail"}
        )

    def after_build(state: MigrationState) -> str:
        if state.get("error"):
            return "fail"
        return "root_cause" if nodes.can_repair(state) else "quality_gate"

    def after_root_cause(state: MigrationState) -> str:
        if state.get("error"):
            return "fail"
        categories = {c["category"] for c in state.get("root_causes") or []}
        if not categories & REPAIRABLE_CATEGORIES:
            return "quality_gate"
        # Re-migration rewrites product code, so it only helps when the code (not a generated test) is wrong.
        if "migration_defect" in categories and nodes.should_remigrate(state):
            return "remigrate"
        return "repair"

    graph.add_conditional_edges(
        "build_and_test",
        after_build,
        {"root_cause": "root_cause", "quality_gate": "quality_gate", "fail": "fail"},
    )
    graph.add_conditional_edges(
        "root_cause",
        after_root_cause,
        {"repair": "repair", "remigrate": "remigrate", "quality_gate": "quality_gate", "fail": "fail"},
    )
    graph.add_conditional_edges(
        "repair",
        _next_or_fail("build_and_test"),
        {"build_and_test": "build_and_test", "fail": "fail"},
    )
    graph.add_conditional_edges(
        "remigrate",
        _next_or_fail("build_and_test"),
        {"build_and_test": "build_and_test", "fail": "fail"},
    )
    graph.add_conditional_edges(
        "quality_gate",
        _next_or_fail("report_and_package"),
        {"report_and_package": "report_and_package", "fail": "fail"},
    )
    graph.add_conditional_edges(
        "report_and_package",
        lambda s: "fail" if s.get("error") else "end",
        {"fail": "fail", "end": END},
    )
    graph.add_edge("fail", END)
    return graph.compile(checkpointer=checkpointer)
