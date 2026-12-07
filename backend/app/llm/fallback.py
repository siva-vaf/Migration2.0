"""Primary + fallback LLM client.

Every call goes to the primary model. If the primary fails with an :class:`LLMError`
(quota exhausted, rate limit or server errors that outlast the retries, network
failure, unknown model ...), the call is repeated on the fallback model, and the
rest of the job stays on the fallback (no flip-flopping between models).

Invalid JSON and the token budget are handled by :meth:`LLMClient.generate_json`
around this class, so they never trigger a switch.

If the fallback fails too and both failures mean "not available right now" (quota, outage, bad
key ...), the error raised is an :class:`LLMUnavailable`, and :meth:`unavailable_models` reports
both models with the time each provider said it is back, so a workbench run pauses. Token usage is counted once,
on this wrapper, for whichever model answered.
"""

from __future__ import annotations

import logging
import threading
from concurrent.futures import ThreadPoolExecutor
from collections.abc import Callable
from typing import Any

from pydantic import BaseModel

from app.llm.base import (PAUSING_ERRORS, LLMClient, LLMCredentialsError, LLMError, LLMUnavailable, RawResponse,
                           model_status, splittable)

logger = logging.getLogger(__name__)


class FallbackLLMClient(LLMClient):
    """Uses ``primary`` until it fails, then ``fallback`` for the rest of the job."""

    def __init__(self, primary: LLMClient, fallback: LLMClient, *, token_budget: int, json_retries: int = 2) -> None:
        super().__init__(primary.model, token_budget=token_budget, json_retries=json_retries)
        self.primary = primary
        self.fallback = fallback
        self.primary_model = primary.model
        self.fallback_model = fallback.model
        self.switched = False
        self.fallback_available = True
        self.switch_reason = ""
        self.notices: list[str] = []
        self.primary_error: LLMError | None = None
        self.fallback_error: LLMError | None = None
        self._on_notice: Callable[[str], None] | None = None
        self._lock = threading.Lock()

    @property
    def _same_model(self) -> bool:
        return self.primary_model == self.fallback_model  # only the API key differs

    @property
    def _fallback_label(self) -> str:
        return (f"the fallback API key (same model {self.fallback_model})" if self._same_model
                else f"fallback model {self.fallback_model}")

    @property
    def models_used(self) -> list[str]:
        if not self.switched:
            return [self.primary_model]
        if self._same_model:
            return [f"{self.primary_model} (primary key)", f"{self.fallback_model} (fallback key)"]
        return [self.primary_model, self.fallback_model]

    def set_notice_handler(self, handler: Callable[[str], None]) -> None:
        """Receive messages about the fallback (e.g. job events); pending ones are delivered now."""
        self._on_notice = handler
        for message in self.notices:
            handler(message)

    def _notice(self, message: str) -> None:
        logger.warning("%s", message)
        self.notices.append(message)
        if self._on_notice:
            try:
                self._on_notice(message)
            except Exception:  # noqa: BLE001 - a notice must never break a model call
                pass

    def _switch(self, reason: str) -> None:
        with self._lock:
            if self.switched:
                return
            self.switched = True
            self.switch_reason = reason
            self.model = self.fallback_model
        primary = (f"Primary API key (model {self.primary_model})" if self._same_model
                   else f"Primary model {self.primary_model}")
        self._notice(f"{primary} failed ({reason[:300]}); switched to {self._fallback_label} for the rest of the job.")

    def unavailable_models(self, exc: LLMError) -> list[dict]:
        models = []
        if self.primary_error is not None:
            models.append(model_status("primary", self.primary_model, self.primary_error))
        if self.fallback_error is not None:
            models.append(model_status("fallback", self.fallback_model, self.fallback_error))
        return models or super().unavailable_models(exc)

    def _generate(self, *, system: str, prompt: str, schema: type[BaseModel], meta: dict[str, Any]) -> RawResponse:
        if not self.switched:
            try:
                return self.primary._generate(system=system, prompt=prompt, schema=schema, meta=meta)
            except LLMError as exc:
                if splittable(exc, meta):
                    raise  # request too long, not a model problem: the caller splits it, no switch
                self.primary_error = exc
                if not self.fallback_available:
                    raise
                self._switch(str(exc))
        try:
            return self.fallback._generate(system=system, prompt=prompt, schema=schema, meta=meta)
        except LLMError as exc:
            if splittable(exc, meta):
                raise
            self.fallback_error = exc
            both_out = isinstance(exc, PAUSING_ERRORS) and isinstance(self.primary_error, PAUSING_ERRORS)
            kind = LLMUnavailable if both_out else LLMError
            if self._same_model and str(exc) == self.switch_reason:  # e.g. two keys, one Google project quota
                raise kind(f"Primary and fallback model: {exc}") from None
            raise kind(f"{self._fallback_label} also failed: {exc} "
                       f"(primary: {self.switch_reason[:300]})") from None

    def validate_credentials(self) -> None:
        """Check the primary; if it fails, the job may still start on the fallback.

        If the primary is fine but the fallback is not, the job starts without a fallback
        (and says so in its events) instead of being rejected. Both are checked at the same
        time, so the user waits for one check, not two.
        """
        def check(client: LLMClient) -> LLMError | None:
            try:
                client.validate_credentials()
            except LLMError as exc:
                return exc
            return None

        before = [(c.usage.prompt_tokens, c.usage.completion_tokens) for c in (self.primary, self.fallback)]
        with ThreadPoolExecutor(max_workers=2, thread_name_prefix="llm-validate") as pool:
            primary_f, fallback_f = pool.submit(check, self.primary), pool.submit(check, self.fallback)
            primary_exc, fallback_exc = primary_f.result(), fallback_f.result()
        for client, (p0, c0) in zip((self.primary, self.fallback), before):
            self.usage.add(client.usage.prompt_tokens - p0, client.usage.completion_tokens - c0)

        self.primary_error, self.fallback_error = primary_exc, fallback_exc
        if primary_exc is not None:
            if fallback_exc is not None:
                if self._same_model and str(primary_exc) == str(fallback_exc):  # e.g. two keys, one Google project quota
                    raise LLMCredentialsError(f"Primary and fallback model: {primary_exc}") from None
                raise LLMCredentialsError(f"primary model {self.primary_model}: {primary_exc}; "
                                          f"fallback model {self.fallback_model}: {fallback_exc}") from None
            self._switch(str(primary_exc))
            return
        if fallback_exc is not None:
            exc = fallback_exc
            self.fallback_available = False
            label = self._fallback_label[0].upper() + self._fallback_label[1:]
            self._notice(f"{label} is not usable ({str(exc)[:300]}); "
                         f"the job runs on {self.primary_model} without a fallback.")
