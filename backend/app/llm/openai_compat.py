"""Chat-completions client for OpenAI, Azure OpenAI and any OpenAI-compatible server (vLLM, Ollama, LM Studio, ...).

Talks plain HTTP (httpx), so self-hosted servers need nothing extra. Structured output: the JSON schema
is put in the system prompt, and the server is asked for JSON (``json_schema`` guided decoding on
self-hosted servers, ``json_object`` on OpenAI/Azure). A server that rejects that request format is
asked again with the next weaker one, and the client remembers what worked.
"""

from __future__ import annotations

import json
import logging
import random
import time
from typing import Any
from urllib.parse import urlsplit

import httpx
from pydantic import BaseModel

from app.llm.base import (LLMClient, LLMCredentialsError, LLMError, LLMOutputTruncated, LLMTimeout, LLMUnavailable,
                          RawResponse)
from app.llm.gemini import MAX_USEFUL_RETRY_DELAY_S, RETRYABLE_CODES, _wait_text
from app.llm.spec import AZURE_DEFAULT_API_VERSION, OPENAI_URL, PROVIDERS, ModelSpec
from app.security import redact

logger = logging.getLogger(__name__)
_FORMATS = ("json_schema", "json_object", "none")


def api_base(spec: ModelSpec) -> str:
    """The URL that ``/chat/completions`` is appended to."""
    if spec.provider == "openai":
        return (spec.base_url or OPENAI_URL).rstrip("/")
    url = spec.base_url.strip().rstrip("/")
    for suffix in ("/chat/completions", "/completions"):
        if url.endswith(suffix):
            url = url[: -len(suffix)]
    if spec.provider == "openai_compatible" and urlsplit(url).path in ("", "/"):
        url += "/v1"  # http://host:8000 -> http://host:8000/v1 (vLLM, Ollama, LM Studio)
    return url


def check_base_url(url: str) -> str:
    """Accept only absolute http(s) URLs; return the cleaned URL."""
    url = url.strip()
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.netloc:
        raise ValueError("the server URL must start with http:// or https://")
    if parts.username or parts.password:
        raise ValueError("put the key in the API key field, not in the URL")
    return url.rstrip("/")


class OpenAICompatibleClient(LLMClient):
    def __init__(
        self,
        spec: ModelSpec,
        *,
        token_budget: int,
        json_retries: int = 2,
        max_retries: int = 5,
        temperature: float = 0.2,
        backoff_base_s: float = 1.0,
        request_timeout_s: float = 600.0,
        validate_timeout_s: float = 30.0,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        super().__init__(spec.model, token_budget=token_budget, json_retries=json_retries)
        self.spec = spec
        self.label = PROVIDERS.get(spec.provider, {}).get("label", spec.provider)
        self.max_retries = max_retries
        self.temperature = temperature
        self.backoff_base_s = backoff_base_s
        self.request_timeout_s = request_timeout_s
        self.validate_timeout_s = validate_timeout_s
        self._format = "json_schema" if spec.provider == "openai_compatible" else "json_object"
        self._http = httpx.Client(timeout=request_timeout_s, transport=transport)

    # ------------------------------------------------------------------ request building
    @property
    def _host(self) -> str:
        return urlsplit(api_base(self.spec)).netloc or self.spec.base_url

    def _url(self) -> str:
        base = api_base(self.spec)
        if self.spec.provider == "azure_openai":
            version = self.spec.api_version or AZURE_DEFAULT_API_VERSION
            return f"{base}/openai/deployments/{self.spec.model}/chat/completions?api-version={version}"
        return f"{base}/chat/completions"

    def _headers(self) -> dict[str, str]:
        key = self.spec.api_key.strip()
        if self.spec.provider == "azure_openai":
            return {"api-key": key}
        return {"Authorization": f"Bearer {key}"} if key else {}

    def _body(self, system: str, prompt: str, schema: type[BaseModel] | None, fmt: str) -> dict:
        messages = [{"role": "system", "content": system}] if system else []
        messages.append({"role": "user", "content": prompt})
        body: dict[str, Any] = {"messages": messages}
        if self.spec.provider != "azure_openai":
            body["model"] = self.spec.model
        if self.spec.provider == "openai_compatible":
            body["temperature"] = self.temperature  # OpenAI reasoning models reject non-default values
        if schema is not None and fmt == "json_schema":
            body["response_format"] = {"type": "json_schema",
                                       "json_schema": {"name": schema.__name__[:64], "schema": schema.model_json_schema()}}
        elif schema is not None and fmt == "json_object":
            body["response_format"] = {"type": "json_object"}
        return body

    # ------------------------------------------------------------------ errors
    def _safe(self, text: str) -> str:
        return redact(text, self.spec.api_key) if self.spec.api_key else redact(text)

    @staticmethod
    def _detail(resp: httpx.Response) -> str:
        try:
            data = resp.json()
            err = data.get("error", data) if isinstance(data, dict) else data
            msg = err.get("message") if isinstance(err, dict) else None
            return str(msg or data.get("detail") or err)[:300]
        except (ValueError, AttributeError):
            return resp.text[:300]

    def _available_models(self) -> list[str]:
        if self.spec.provider != "openai_compatible":
            return []
        try:
            resp = self._http.get(f"{api_base(self.spec)}/models", headers=self._headers(), timeout=10)
            return [m.get("id", "") for m in resp.json().get("data", [])][:10] if resp.is_success else []
        except (httpx.HTTPError, ValueError, AttributeError):
            return []

    def _status_error(self, resp: httpx.Response) -> LLMError:
        code, detail = resp.status_code, self._safe(self._detail(resp))
        logger.warning("%s call failed for %s: %s %s", self.label, self.model, code, detail)
        if code in (401, 403):
            return LLMCredentialsError(f"The API key was rejected by {self.label} ({code}). Check it in Settings → AI Models.")
        if code == 404:
            models = self._available_models()
            hint = f" The server offers: {', '.join(models)}." if models else ""
            where = "deployment" if self.spec.provider == "azure_openai" else "model or endpoint"
            return LLMCredentialsError(f'{self.label}: {where} "{self.model}" was not found at {self._host}.{hint}')
        if code == 429:
            return LLMUnavailable(f"{self.label} rate limit or quota reached for {self.model}. Try again later, "
                                  "or use another model.", self._retry_after(resp))
        if code == 504:
            return LLMTimeout(f"{self.label} at {self._host} did not finish in time (error 504) for {self.model}.")
        if code >= 500:
            return LLMUnavailable(f"{self.label} at {self._host} is unavailable (error {code}). Try again later.")
        return LLMError(f"{self.label} rejected the request for {self.model} (error {code}): {detail}")

    @staticmethod
    def _retry_after(resp: httpx.Response) -> float:
        try:
            return float(resp.headers.get("retry-after", ""))
        except ValueError:
            return 0.0

    # ------------------------------------------------------------------ calls
    def _post(self, body: dict, *, timeout: float, max_retries: int, timeout_retries: int = 1) -> dict:
        for attempt in range(max_retries + 1):
            try:
                resp = self._http.post(self._url(), json=body, headers=self._headers(), timeout=timeout)
            except httpx.TimeoutException:
                if attempt < min(max_retries, timeout_retries):  # the same long request mostly times out again
                    time.sleep(self.backoff_base_s * (2**attempt))
                    continue
                raise LLMTimeout(f"{self.label} at {self._host} did not answer within {_wait_text(timeout)}.") from None
            except httpx.HTTPError as exc:
                if attempt < max_retries:
                    time.sleep(self.backoff_base_s * (2**attempt))
                    continue
                logger.warning("%s unreachable: %s", self.label, self._safe(f"{type(exc).__name__}: {exc}"))
                raise LLMUnavailable(f"Could not reach {self.label} at {self._host}. Check that the server is "
                                     "running and the URL is right.") from None
            if resp.is_success:
                try:
                    return resp.json()
                except ValueError:
                    raise LLMError(f"{self.label} at {self._host} did not return JSON.") from None
            wait = self._retry_after(resp)
            limit = min(max_retries, timeout_retries) if resp.status_code == 504 else max_retries
            if resp.status_code in RETRYABLE_CODES and attempt < limit and wait <= MAX_USEFUL_RETRY_DELAY_S:
                time.sleep(max(wait, self.backoff_base_s * (2**attempt) + random.uniform(0, self.backoff_base_s)))
                continue
            raise self._status_error(resp)
        raise LLMError(f"{self.label} call failed")  # pragma: no cover

    def _complete(self, system: str, prompt: str, schema: type[BaseModel] | None, *, timeout: float,
                  max_retries: int, timeout_retries: int = 1) -> dict:
        """One call; steps down the response format if the server does not support it."""
        while True:
            try:
                return self._post(self._body(system, prompt, schema, self._format), timeout=timeout,
                                  max_retries=max_retries, timeout_retries=timeout_retries)
            except LLMError as exc:
                text = str(exc).lower()
                unsupported = "error 400" in text or "error 422" in text
                if schema is not None and unsupported and self._format != "none" and (
                        "response_format" in text or "json" in text or "guided" in text or "schema" in text):
                    self._format = _FORMATS[_FORMATS.index(self._format) + 1]
                    logger.info("%s: falling back to response format %s", self.label, self._format)
                    continue
                raise

    def _generate(self, *, system: str, prompt: str, schema: type[BaseModel], meta: dict[str, Any]) -> RawResponse:
        schema_text = json.dumps(schema.model_json_schema(), separators=(",", ":"))
        full_system = (f"{system}\n\n" if system else "") + (
            "Respond with ONLY one JSON object (no Markdown, no prose) that matches this JSON Schema:\n" + schema_text)
        data = self._complete(full_system, prompt, schema, timeout=self.request_timeout_s, max_retries=self.max_retries,
                              timeout_retries=0 if meta.get("splittable") else 1)
        try:
            choice = data["choices"][0]
            text = choice["message"].get("content") or ""
        except (KeyError, IndexError, TypeError, AttributeError):
            raise LLMError(f"{self.label} returned an unexpected response.") from None
        if choice.get("finish_reason") == "length":
            raise LLMOutputTruncated(f"{self.label} model {self.model} reached its output limit; the answer was cut off.")
        if not text:
            raise LLMError(f"{self.label} returned an empty answer (finish reason: {choice.get('finish_reason')}).")
        usage = data.get("usage") or {}
        return RawResponse(text=text, prompt_tokens=int(usage.get("prompt_tokens") or 0),
                           completion_tokens=int(usage.get("completion_tokens") or 0))

    def validate_credentials(self) -> None:
        # Runs while the user waits: a short timeout and one retry.
        data = self._complete("", "Reply with the single word: ok", None, timeout=self.validate_timeout_s, max_retries=1)
        if not data.get("choices"):
            raise LLMCredentialsError(f"{self.label} at {self._host} answered, but not like a chat-completions API.")
        usage = data.get("usage") or {}
        self.usage.add(int(usage.get("prompt_tokens") or 0), int(usage.get("completion_tokens") or 0))
