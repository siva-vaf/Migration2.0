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
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any, TypeVar

from pydantic import BaseModel, ValidationError

from app.schemas import TokenUsageReport

if TYPE_CHECKING:
    from app.llm.journal import AnswerJournal

logger = logging.getLogger(__name__)
T = TypeVar("T", bound=BaseModel)
_FENCE_RE = re.compile(r"^\s*```(?:json)?\s*(.*?)\s*```\s*$", re.DOTALL)


class LLMError(RuntimeError):
    """Base class for LLM failures (messages are already redacted)."""


class LLMCredentialsError(LLMError):
    """Invalid API key or unknown model."""


class LLMUnavailable(LLMError):
    """The model cannot be used right now: quota or rate limit, outage, timeout, network failure.

    ``retry_after_s`` is how long the provider said to wait (e.g. Gemini's ``retryDelay``, an HTTP
    ``Retry-After`` header), counted from ``raised_at``; ``None`` when the provider did not say.
    """

    def __init__(self, message: str, retry_after_s: float | None = None) -> None:
        super().__init__(message)
        self.retry_after_s = retry_after_s if retry_after_s and retry_after_s > 0 else None
        self.raised_at = time.time()


class LLMTimeout(LLMUnavailable):
    """The model did not finish this request in time (Gemini 504 / DEADLINE_EXCEEDED, a client timeout).

    Usually the request is too long (a large file to rewrite in one answer). A caller that can split its
    request marks the call ``meta={"splittable": True}``: then this error reaches the caller (no switch
    to the fallback, no pause) and the caller sends smaller parts instead. Otherwise it is handled like
    any :class:`LLMUnavailable`.
    """


class LLMOutputTruncated(LLMError):
    """The answer hit the model's output limit and was cut off: the request asked for too much at once.

    Like :class:`LLMTimeout` a splittable caller gets it and sends smaller parts; asking again for the
    same answer would be cut off again.
    """


def splittable(exc: BaseException, meta: dict[str, Any] | None) -> bool:
    """True if ``exc`` means "request too long" and the caller said it can retry with smaller parts."""
    return isinstance(exc, (LLMTimeout, LLMOutputTruncated)) and bool((meta or {}).get("splittable"))


# "It resets in about 1 h 6 min." is only true when it was written; the pause screen counts down itself.
_RELATIVE_WAIT_RE = re.compile(r"\s*It resets in about [^.]*\.")


def model_status(role: str, model: str, exc: BaseException) -> dict:
    """What the pause screen shows for one model: why it stopped and when it is back (if known)."""
    retry = getattr(exc, "retry_after_s", None)
    at = getattr(exc, "raised_at", time.time()) + retry if retry else None
    reason = _RELATIVE_WAIT_RE.sub("", str(exc)) if at else str(exc)
    return {"role": role, "model": model, "reason": reason[:500],
            "available_at": datetime.fromtimestamp(at, timezone.utc).isoformat() if at else None}


class ModelsUnavailable(Exception):  # noqa: N818 - deliberately NOT an LLMError
    """Every model of the run is unavailable: the run pauses (instead of failing) and can be resumed.

    Not an :class:`LLMError`, so the nodes' ``except LLMError`` fallbacks (skip a check, mark a file
    failed ...) do not swallow it: it stops the graph at the node that was running.
    """

    def __init__(self, models: list[dict]) -> None:
        self.models = models
        super().__init__("; ".join(f"{m['role']} model {m['model']}: {m['reason']}" for m in models))

    @property
    def available_at(self) -> str | None:
        """When the first model is expected back, or None if no provider said."""
        times = [m["available_at"] for m in self.models if m.get("available_at")]
        return min(times) if times else None


PAUSING_ERRORS = (LLMUnavailable, LLMCredentialsError)  # a key can be fixed in Settings, then resumed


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
        # Workbench runs: raise ModelsUnavailable (pause the run) instead of the model error.
        self.pause_when_unavailable = False
        # Answers of the node that is running, replayed when a paused run resumes.
        self.journal: AnswerJournal | None = None

    def unavailable_models(self, exc: LLMError) -> list[dict]:
        """Per-model status for the pause screen (the fallback client lists both models)."""
        return [model_status("primary", self.model, exc)]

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
            journal, slot = self.journal, None
            raw = None
            if journal is not None:
                slot = journal.slot(agent, system, current_prompt, schema.__name__)
                raw = journal.replay(slot)
            if raw is None:
                try:
                    raw = self._generate(system=system, prompt=current_prompt, schema=schema,
                                         meta={**call_meta, "attempt": attempt})
                except LLMError as exc:
                    if splittable(exc, call_meta):
                        raise  # the caller sends smaller parts; the model itself is fine
                    self.unavailable_reason = str(exc)[:500]
                    if self.pause_when_unavailable and isinstance(exc, PAUSING_ERRORS):
                        raise ModelsUnavailable(self.unavailable_models(exc)) from None
                    raise
                if journal is not None:
                    journal.record(slot, raw)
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


class NoModelClient(LLMClient):
    """Stands in for the model when a paused run is stopped: the remaining steps only package results."""

    def __init__(self, model: str = "", *, token_budget: int = 0) -> None:
        super().__init__(model or "none", token_budget=token_budget)

    def _generate(self, *, system: str, prompt: str, schema: type[BaseModel], meta: dict[str, Any]) -> RawResponse:
        raise LLMError("no model: the run was stopped")

    def validate_credentials(self) -> None:
        return None
