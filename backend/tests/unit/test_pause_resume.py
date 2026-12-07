"""Pause / resume building blocks: answer journal, file checkpointer, "every model is out" signal."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import TypedDict

import pytest
from langchain_core.runnables import RunnableConfig
from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel

from app.graph.checkpoint import FileCheckpointSaver
from app.llm.base import LLMClient, LLMError, LLMUnavailable, ModelsUnavailable, RawResponse
from app.llm.fallback import FallbackLLMClient
from app.llm.journal import AnswerJournal


class Answer(BaseModel):
    value: str


class Scripted(LLMClient):
    """Answers "<prompt>-<n>"; raises ``fail`` for prompts listed in ``down``."""

    def __init__(self, model: str, down: set[str] | None = None, fail: LLMError | None = None) -> None:
        super().__init__(model, token_budget=1_000_000)
        self.down, self.fail, self.calls = down or set(), fail, 0

    def _generate(self, *, system, prompt, schema, meta) -> RawResponse:  # noqa: ANN001
        if prompt in self.down:
            raise self.fail or LLMUnavailable(f"{self.model} quota reached", 3600)
        self.calls += 1
        return RawResponse(text=json.dumps({"value": f"{prompt}-{self.calls}"}), prompt_tokens=10, completion_tokens=5)

    def validate_credentials(self) -> None:
        return None


def ask(llm: LLMClient, prompt: str) -> str:
    return llm.generate_json(agent="a", system="s", prompt=prompt, schema=Answer).value


def test_journal_replays_answers_of_the_same_node_in_order(tmp_path: Path) -> None:
    path = tmp_path / "journal.jsonl"
    first = Scripted("m")
    first.journal = AnswerJournal(path)
    first.journal.begin("7:migration")
    asked = [ask(first, "x"), ask(first, "x"), ask(first, "y")]
    assert asked == ["x-1", "x-2", "y-3"]

    # Resumed run: new client, new journal object, same node step -> same answers, no model calls.
    again = Scripted("m")
    again.journal = AnswerJournal(path)
    again.journal.begin("7:migration")
    assert [ask(again, "x"), ask(again, "x"), ask(again, "y"), ask(again, "z")] == ["x-1", "x-2", "y-3", "z-1"]
    assert again.calls == 1 and again.journal.replayed == 3
    assert again.usage.prompt_tokens == 40  # replayed answers count their original tokens once

    # Another node: answers of the previous node are dropped from the file.
    again.journal.begin("8:test_generation")
    assert path.read_text(encoding="utf-8") == ""


def test_pause_signal_lists_both_models_with_their_return_time() -> None:
    primary, fallback = Scripted("gemini-2.5-pro", {"p"}), Scripted("claude-opus-5-5", {"p"},
                                                                     LLMUnavailable("rate limit", None))
    llm = FallbackLLMClient(primary, fallback, token_budget=1_000_000)
    llm.pause_when_unavailable = True
    assert ask(llm, "ok") == "ok-1"
    with pytest.raises(ModelsUnavailable) as exc:
        ask(llm, "p")
    models = {m["role"]: m for m in exc.value.models}
    assert models["primary"]["model"] == "gemini-2.5-pro" and models["primary"]["available_at"]
    assert models["fallback"]["available_at"] is None and "rate limit" in models["fallback"]["reason"]
    back = datetime.fromisoformat(exc.value.available_at) - datetime.fromisoformat(
        datetime.now().astimezone().isoformat())
    assert 3500 < back.total_seconds() <= 3601  # clock resolution on Windows


def test_other_model_errors_do_not_pause() -> None:
    llm = Scripted("m", {"p"}, LLMError("bad request 400"))
    llm.pause_when_unavailable = True
    with pytest.raises(LLMError):
        ask(llm, "p")
    quiet = Scripted("m", {"p"})  # legacy API runs: pause_when_unavailable is off
    with pytest.raises(LLMUnavailable):
        ask(quiet, "p")


class S(TypedDict, total=False):
    log: list
    error: str | None


def _graph(saver: FileCheckpointSaver, failing: dict):
    def step(name: str):
        def run(state: S, config: RunnableConfig) -> dict:
            if failing.get(name):
                raise ModelsUnavailable([{"role": "primary", "model": "m", "reason": "out", "available_at": None}])
            return {"log": [*(state.get("log") or []), f"{name}@{config['metadata']['langgraph_step']}"]}
        return run

    g = StateGraph(S)
    for name in ("a", "b", "c"):
        g.add_node(name, step(name))
    g.add_node("fail", lambda s: {"log": [*s["log"], "fail"]})
    g.add_edge(START, "a")
    g.add_conditional_edges("a", lambda s: "fail" if s.get("error") else "b", {"b": "b", "fail": "fail"})
    g.add_conditional_edges("b", lambda s: "fail" if s.get("error") else "c", {"c": "c", "fail": "fail"})
    g.add_edge("c", END)
    g.add_edge("fail", END)
    return g.compile(checkpointer=saver)


def test_checkpoint_file_survives_a_restart_and_keeps_one_checkpoint(tmp_path: Path) -> None:
    path, cfg, failing = tmp_path / "checkpoint.json", {"configurable": {"thread_id": "job"}}, {"b": True}
    with pytest.raises(ModelsUnavailable):
        _graph(FileCheckpointSaver(path), failing).invoke({"log": []}, cfg, durability="sync")

    saver = FileCheckpointSaver(path)  # a new process reads the file
    assert sum(len(c) for ns in saver.storage.values() for c in ns.values()) == 1
    graph = _graph(saver, failing)
    snapshot = graph.get_state(cfg)
    assert snapshot.next == ("b",) and snapshot.values["log"] == ["a@1"]
    failing.clear()
    assert graph.invoke(None, cfg, durability="sync")["log"] == ["a@1", "b@2", "c@3"]  # same step numbers

    # Stopping a paused run instead: the error routes to the fail node.
    failing["b"] = True
    cfg2 = {"configurable": {"thread_id": "job2"}}
    with pytest.raises(ModelsUnavailable):
        graph.invoke({"log": []}, cfg2, durability="sync")
    stopper = _graph(FileCheckpointSaver(path), failing)
    stopper.update_state(cfg2, {"error": "stopped"})
    assert stopper.invoke(None, cfg2, durability="sync")["log"] == ["a@1", "fail"]
