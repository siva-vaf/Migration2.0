"""Claude models through the official Anthropic SDK (``pip install anthropic``).

Structured output uses ``messages.parse(output_format=<pydantic model>)``: the SDK sends the schema as
``output_config.format`` and validates the answer. If a schema is rejected by the API, the client falls
back to plain text with the schema in the system prompt (the base class validates that JSON too).
A refusal (``stop_reason == "refusal"``) is raised as an :class:`LLMError`, so the run's fallback model
takes over.
"""

from __future__ import annotations

import json
import logging
from typing import Any

from pydantic import BaseModel

from app.llm.base import (LLMClient, LLMCredentialsError, LLMError, LLMOutputTruncated, LLMTimeout, LLMUnavailable,
                          RawResponse)
from app.llm.spec import ModelSpec
from app.security import redact

logger = logging.getLogger(__name__)
MAX_OUTPUT_TOKENS = 16000  # non-streaming requests: keeps each call well inside the HTTP timeout


class AnthropicClient(LLMClient):
    def __init__(
        self,
        spec: ModelSpec,
        *,
        token_budget: int,
        json_retries: int = 2,
        max_retries: int = 5,
        request_timeout_s: float = 600.0,
        validate_timeout_s: float = 30.0,
        max_output_tokens: int = MAX_OUTPUT_TOKENS,
    ) -> None:
        super().__init__(spec.model, token_budget=token_budget, json_retries=json_retries)
        try:
            import anthropic
        except ImportError:
            raise LLMCredentialsError(
                "Claude models need the 'anthropic' Python package on the server: "
                "run `pip install -r requirements.txt` in backend/ and restart the backend."
            ) from None
        self._sdk = anthropic
        self._api_key = spec.api_key
        self._client = anthropic.Anthropic(api_key=spec.api_key, base_url=spec.base_url or None,
                                           max_retries=max_retries, timeout=request_timeout_s)
        self.validate_timeout_s = validate_timeout_s
        self.max_output_tokens = max_output_tokens
        self._native_format = True

    def _readable(self, exc: Exception) -> LLMError:
        sdk = self._sdk
        logger.warning("anthropic call failed for %s: %s", self.model, redact(f"{type(exc).__name__}: {exc}", self._api_key)[:2000])
        if isinstance(exc, sdk.AuthenticationError):
            return LLMCredentialsError("The Anthropic API key is not valid. Check it in Settings → AI Models.")
        if isinstance(exc, sdk.PermissionDeniedError):
            return LLMCredentialsError(f"The Anthropic API key may not use {self.model} (permission denied).")
        if isinstance(exc, sdk.NotFoundError):
            return LLMCredentialsError(f'Model "{self.model}" was not found for this Anthropic API key.')
        if isinstance(exc, sdk.RateLimitError):
            return LLMUnavailable(f"Anthropic rate limit reached for {self.model}. Try again in a minute, or use "
                                  "another model.", self._retry_after(exc))
        if isinstance(exc, sdk.APITimeoutError):
            return LLMTimeout(f"Anthropic did not answer in time for {self.model}. Try again.")
        if isinstance(exc, sdk.APIConnectionError):
            return LLMUnavailable("Could not reach the Anthropic API. Check the server's internet connection.")
        if isinstance(exc, sdk.APIStatusError):
            if exc.status_code >= 500:
                return LLMUnavailable(f"Anthropic is temporarily unavailable (error {exc.status_code}). Try again later.")
            message = getattr(exc, "message", "") or str(exc)
            return LLMError(f"Anthropic rejected the request for {self.model} (error {exc.status_code}): "
                            f"{redact(message, self._api_key)[:300]}")
        return LLMError(f"Anthropic call failed: {type(exc).__name__}")

    @staticmethod
    def _retry_after(exc: Exception) -> float | None:
        try:
            return float(exc.response.headers.get("retry-after", ""))  # type: ignore[attr-defined]
        except (AttributeError, TypeError, ValueError):
            return None

    def _check_stop(self, response: Any) -> None:
        if response.stop_reason == "max_tokens":
            raise LLMOutputTruncated(f"{self.model} reached its output limit ({self.max_output_tokens} tokens); "
                                     "the answer was cut off.")
        if response.stop_reason == "refusal":
            details = getattr(response, "stop_details", None)
            category = getattr(details, "category", None) if details else None
            raise LLMError(f"{self.model} declined this request" + (f" ({category})" if category else "") + ".")

    @staticmethod
    def _usage(response: Any) -> tuple[int, int]:
        usage = response.usage
        prompt = (usage.input_tokens or 0) + (getattr(usage, "cache_read_input_tokens", 0) or 0) + (
            getattr(usage, "cache_creation_input_tokens", 0) or 0)
        return prompt, usage.output_tokens or 0

    def _generate(self, *, system: str, prompt: str, schema: type[BaseModel], meta: dict[str, Any]) -> RawResponse:
        messages = [{"role": "user", "content": prompt}]
        if self._native_format:
            try:
                response = self._client.messages.parse(model=self.model, max_tokens=self.max_output_tokens,
                                                       system=system or self._sdk.NOT_GIVEN, messages=messages,
                                                       output_format=schema)
            except self._sdk.BadRequestError as exc:
                if "schema" not in str(exc).lower() and "output" not in str(exc).lower():
                    raise self._readable(exc) from None
                logger.info("anthropic: schema not accepted for %s, using prompt instructions", schema.__name__)
                self._native_format = False
            except self._sdk.APIError as exc:
                raise self._readable(exc) from None
            else:
                self._check_stop(response)
                prompt_tokens, completion_tokens = self._usage(response)
                parsed = response.parsed_output
                text = parsed.model_dump_json() if parsed is not None else next(
                    (b.text for b in response.content if b.type == "text"), "")
                return RawResponse(text=text, prompt_tokens=prompt_tokens, completion_tokens=completion_tokens)

        instructions = ("Respond with ONLY one JSON object (no Markdown, no prose) that matches this JSON Schema:\n"
                        + json.dumps(schema.model_json_schema(), separators=(",", ":")))
        try:
            response = self._client.messages.create(model=self.model, max_tokens=self.max_output_tokens,
                                                    system=f"{system}\n\n{instructions}" if system else instructions,
                                                    messages=messages)
        except self._sdk.APIError as exc:
            raise self._readable(exc) from None
        self._check_stop(response)
        prompt_tokens, completion_tokens = self._usage(response)
        text = next((b.text for b in response.content if b.type == "text"), "")
        return RawResponse(text=text, prompt_tokens=prompt_tokens, completion_tokens=completion_tokens)

    def validate_credentials(self) -> None:
        try:
            response = self._client.with_options(timeout=self.validate_timeout_s, max_retries=1).messages.create(
                model=self.model, max_tokens=64, messages=[{"role": "user", "content": "Reply with the single word: ok"}])
        except self._sdk.APIError as exc:
            raise self._readable(exc) from None
        self._check_stop(response)
