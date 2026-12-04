"""LLM client interface with structured-JSON validation, retries and a token budget.

Subclasses implement :meth:`LLMClient._generate` (one raw call) and
:meth:`LLMClient.validate_credentials`. :meth:`LLMClient.generate_json` adds:
* validation against a Pydantic schema (model output is untrusted until validated),
* up to ``json_retries`` re-asks on invalid JSON,
* a per-job token budget,
* logging of sizes only (never prompt/response content or keys).
"""

from __future__ import annotations

import logging
import re
import threading
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, TypeVar

from pydantic import BaseModel, ValidationError

from app.schemas import TokenUsageReport

logger = logging.getLogger(__name__)
T = TypeVar("T", bound=BaseModel)
_FENCE_RE = re.compile(r"^\s*```(?:json)?\s*(.*?)\s*```\s*$", re.DOTALL)


class LLMError(RuntimeError):
    """Base class for LLM failures (messages are already redacted)."""


class LLMCredentialsError(LLMError):
    """Invalid API key or unknown model."""


class TokenBudgetExceeded(LLMError):
    """The per-job token budget is exhausted."""


class LLMResponseInvalid(LLMError):
    """The model did not return schema-valid JSON after all retries."""


@dataclass
class RawResponse:
    text: str
    prompt_tokens: int = 0
    completion_tokens: int = 0


@dataclass
class TokenUsage:
    """Thread-safe token accounting."""

    budget: int
    prompt_tokens: int = 0
    completion_tokens: int = 0
    calls: int = 0
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    @property
    def total(self) -> int:
        return self.prompt_tokens + self.completion_tokens

    @property
    def remaining(self) -> int:
        return max(0, self.budget - self.total)

    def add(self, prompt: int, completion: int) -> None:
        with self._lock:
            self.prompt_tokens += max(0, prompt)
            self.completion_tokens += max(0, completion)
            self.calls += 1

    def report(self) -> TokenUsageReport:
        return TokenUsageReport(
            prompt_tokens=self.prompt_tokens, completion_tokens=self.completion_tokens,
            total_tokens=self.total, calls=self.calls, budget=self.budget,
        )


def strip_code_fences(text: str) -> str:
    """Remove a surrounding Markdown code fence if the model added one."""
    match = _FENCE_RE.match(text or "")
    return match.group(1) if match else (text or "")


class LLMClient(ABC):
    """Abstract structured-output LLM client."""

    def __init__(self, model: str, *, token_budget: int, json_retries: int = 2) -> None:
        self.model = model
        self.usage = TokenUsage(budget=token_budget)
        self.json_retries = json_retries
        # Set when a call fails for a reason other than bad JSON (quota exhausted, outage, bad key ...);
        # cleared by the next successful call. The pipeline stops repairing while it is set.
        self.unavailable_reason = ""

    @abstractmethod
    def _generate(self, *, system: str, prompt: str, schema: type[BaseModel], meta: dict[str, Any]) -> RawResponse:
        """Perform one model call that should return JSON text for ``schema``."""

    @abstractmethod
    def validate_credentials(self) -> None:
        """Make a tiny call to verify key and model. Raises :class:`LLMCredentialsError`."""

    def budget_exhausted(self) -> bool:
        return self.usage.remaining <= 0

    def generate_json(
        self, *, agent: str, system: str, prompt: str, schema: type[T], meta: dict[str, Any] | None = None
    ) -> T:
        """Call the model and return a validated ``schema`` instance.

        Raises:
            TokenBudgetExceeded: if the budget is exhausted before a call.
            LLMResponseInvalid: if no valid JSON is produced after ``json_retries`` retries.
        """
        call_meta = {"agent": agent, **(meta or {})}
        current_prompt = prompt
        last_error = ""
        for attempt in range(self.json_retries + 1):
            if self.budget_exhausted():
                raise TokenBudgetExceeded(f"token budget of {self.usage.budget} exhausted")
            try:
                raw = self._generate(system=system, prompt=current_prompt, schema=schema,
                                     meta={**call_meta, "attempt": attempt})
            except LLMError as exc:
                self.unavailable_reason = str(exc)[:500]
                raise
            self.unavailable_reason = ""
            self.usage.add(raw.prompt_tokens, raw.completion_tokens)
            logger.info(
                "llm call agent=%s model=%s attempt=%d prompt_chars=%d response_chars=%d tokens=%d/%d",
                agent, self.model, attempt, len(system) + len(current_prompt), len(raw.text or ""),
                raw.prompt_tokens + raw.completion_tokens, self.usage.total,
            )
            try:
                return schema.model_validate_json(strip_code_fences(raw.text))
            except ValidationError as exc:
                last_error = "; ".join(
                    f"{'.'.join(str(p) for p in e['loc'])}: {e['msg']}" for e in exc.errors()[:5]
                )
                logger.warning("invalid JSON from model agent=%s attempt=%d: %s", agent, attempt, last_error)
                current_prompt = (
                    f"{prompt}\n\nYOUR PREVIOUS RESPONSE WAS INVALID ({last_error}). "
                    "Respond again with ONLY a JSON object that matches the response schema exactly."
                )
        raise LLMResponseInvalid(f"{agent}: model returned invalid JSON after {self.json_retries + 1} attempts: {last_error}")
