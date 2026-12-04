"""Offline :class:`LLMClient` driven by canned responses (for tests and demos).

``responses`` maps an agent name to a handler:
* a ``dict`` / Pydantic model / JSON ``str`` -> returned for every call,
* a ``list`` of those -> consumed in order (the last one repeats),
* a callable ``(prompt: str, meta: dict) -> handler value`` -> computed per call
  (may raise to simulate API errors).
"""

from __future__ import annotations

import json
import threading
from collections.abc import Callable
from typing import Any

from pydantic import BaseModel

from app.llm.base import LLMClient, LLMCredentialsError, LLMError, RawResponse

Handler = dict | BaseModel | str | list | Callable[[str, dict], Any]


class FakeLLMClient(LLMClient):
    """Deterministic fake LLM. Thread-safe."""

    def __init__(
        self,
        responses: dict[str, Handler],
        *,
        model: str = "fake-model",
        token_budget: int = 10_000_000,
        json_retries: int = 2,
        valid_credentials: bool = True,
    ) -> None:
        super().__init__(model, token_budget=token_budget, json_retries=json_retries)
        self.responses = responses
        self.valid_credentials = valid_credentials
        self.calls: list[dict[str, Any]] = []
        self._positions: dict[str, int] = {}
        self._lock = threading.Lock()

    @staticmethod
    def _to_text(value: Any) -> str:
        if isinstance(value, BaseModel):
            return value.model_dump_json()
        if isinstance(value, str):
            return value
        return json.dumps(value)

    def _resolve(self, agent: str, prompt: str, meta: dict) -> Any:
        if agent not in self.responses:
            raise LLMError(f"FakeLLMClient has no canned response for agent {agent!r}")
        handler = self.responses[agent]
        if isinstance(handler, list):
            with self._lock:
                index = self._positions.get(agent, 0)
                self._positions[agent] = index + 1
            handler = handler[min(index, len(handler) - 1)]
        if callable(handler) and not isinstance(handler, BaseModel):
            handler = handler(prompt, meta)
        return handler

    def _generate(self, *, system: str, prompt: str, schema: type[BaseModel], meta: dict[str, Any]) -> RawResponse:
        agent = meta.get("agent", "")
        with self._lock:
            self.calls.append({"agent": agent, "meta": {k: v for k, v in meta.items() if k != "agent"}, "prompt_chars": len(prompt)})
        text = self._to_text(self._resolve(agent, prompt, meta))
        return RawResponse(text=text, prompt_tokens=(len(system) + len(prompt)) // 4, completion_tokens=len(text) // 4)

    def validate_credentials(self) -> None:
        if not self.valid_credentials:
            raise LLMCredentialsError("fake credentials rejected")

    def calls_for(self, agent: str) -> list[dict[str, Any]]:
        """Recorded calls for ``agent``."""
        return [c for c in self.calls if c["agent"] == agent]
