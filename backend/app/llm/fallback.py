"""Primary + fallback LLM client.

Every call goes to the primary model. If the primary fails with an :class:`LLMError`
(quota exhausted, rate limit or server errors that outlast the retries, network
failure, unknown model ...), the call is repeated on the fallback model, and the
rest of the job stays on the fallback (no flip-flopping between models).

Invalid JSON and the token budget are handled by :meth:`LLMClient.generate_json`
around this class, so they never trigger a switch. Token usage is counted once,
on this wrapper, for whichever model answered.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from typing import Any

from pydantic import BaseModel

from app.llm.base import LLMClient, LLMCredentialsError, LLMError, RawResponse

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

    def _generate(self, *, system: str, prompt: str, schema: type[BaseModel], meta: dict[str, Any]) -> RawResponse:
        if not self.switched:
            try:
                return self.primary._generate(system=system, prompt=prompt, schema=schema, meta=meta)
            except LLMError as exc:
                if not self.fallback_available:
                    raise
                self._switch(str(exc))
        try:
            return self.fallback._generate(system=system, prompt=prompt, schema=schema, meta=meta)
        except LLMError as exc:
            raise LLMError(f"{self._fallback_label} also failed: {exc} "
                           f"(primary: {self.switch_reason[:300]})") from None

    def _validate(self, client: LLMClient) -> None:
        before = (client.usage.prompt_tokens, client.usage.completion_tokens)
        try:
            client.validate_credentials()
        finally:
            self.usage.add(client.usage.prompt_tokens - before[0], client.usage.completion_tokens - before[1])

    def validate_credentials(self) -> None:
        """Check the primary; if it fails, the job may still start on the fallback.

        If the primary is fine but the fallback is not, the job starts without a fallback
        (and says so in its events) instead of being rejected.
        """
        try:
            self._validate(self.primary)
        except LLMError as primary_exc:
            try:
                self._validate(self.fallback)
            except LLMError as fallback_exc:
                raise LLMCredentialsError(f"primary model {self.primary_model}: {primary_exc}; "
                                          f"fallback model {self.fallback_model}: {fallback_exc}") from None
            self._switch(str(primary_exc))
            return
        try:
            self._validate(self.fallback)
        except LLMError as exc:
            self.fallback_available = False
            label = self._fallback_label[0].upper() + self._fallback_label[1:]
            self._notice(f"{label} is not usable ({str(exc)[:300]}); "
                         f"the job runs on {self.primary_model} without a fallback.")
