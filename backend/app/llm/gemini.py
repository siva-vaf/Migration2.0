"""Gemini implementation of :class:`LLMClient` using the ``google-genai`` SDK.

The API key is held only on this object (in memory). It is never logged; any
exception text is redacted before being re-raised.
"""

from __future__ import annotations

import logging
import random
import re
import time
from typing import Any

from pydantic import BaseModel

from app.llm.base import (LLMClient, LLMCredentialsError, LLMError, LLMOutputTruncated, LLMTimeout, LLMUnavailable,
                          RawResponse)
from app.security import redact

logger = logging.getLogger(__name__)
RETRYABLE_CODES = frozenset({408, 429, 500, 502, 503, 504})
CREDENTIAL_CODES = frozenset({400, 401, 403, 404})
MAX_USEFUL_RETRY_DELAY_S = 120.0
_RETRY_DELAY_RE = re.compile(r"retryDelay['\"]?\s*[:=]\s*['\"]?(\d+(?:\.\d+)?)s")


def server_retry_delay_s(exc: BaseException) -> float:
    """Retry delay the API asks for (google.rpc.RetryInfo), or 0 if none is given."""
    details = getattr(exc, "details", None) or {}
    try:
        for item in (details.get("error", details) or {}).get("details", []) or []:
            if "RetryInfo" in str(item.get("@type", "")):
                return float(str(item.get("retryDelay", "0s")).rstrip("s") or 0)
    except (AttributeError, TypeError, ValueError):
        pass
    match = _RETRY_DELAY_RE.search(str(exc))
    return float(match.group(1)) if match else 0.0


def _wait_text(seconds: float) -> str:
    if seconds >= 3600:
        return f"{int(seconds // 3600)} h {int(seconds % 3600 // 60)} min"
    if seconds >= 60:
        return f"{round(seconds / 60)} min"
    return f"{max(1, round(seconds))} s"


def _error_details(exc: BaseException) -> list[dict]:
    details = getattr(exc, "details", None) or {}
    try:
        items = (details.get("error", details) or {}).get("details", []) or []
        return [i for i in items if isinstance(i, dict)]
    except AttributeError:
        return []


def _quota_limit(exc: BaseException) -> str:
    """ "daily limit of 20 requests (free tier)" from google.rpc.QuotaFailure, or "" if not given."""
    for item in _error_details(exc):
        for violation in item.get("violations", []) or []:
            quota_id = str(violation.get("quotaId", ""))
            if not quota_id:
                continue
            period = next((p for key, p in (("PerDay", "daily"), ("PerMinute", "per-minute"), ("PerHour", "hourly"))
                           if key in quota_id), "")
            kind = "tokens" if "Token" in quota_id else "requests"
            value = str(violation.get("quotaValue", "")).strip()
            text = f"{period + ' ' if period else ''}limit{' of ' + value + ' ' + kind if value else ''}"
            return text + (" (free tier)" if "FreeTier" in quota_id else "")
    return ""


def describe_api_error(exc: BaseException, model: str) -> str:
    """A short, readable explanation of a Gemini API error. The raw response goes to the server log only."""
    code = getattr(exc, "code", None)
    message = str(getattr(exc, "message", "") or "")
    if code == 429:
        wait = server_retry_delay_s(exc)
        if wait > MAX_USEFUL_RETRY_DELAY_S or "quota" in message.lower():
            limit = _quota_limit(exc)
            resets = f" It resets in about {_wait_text(wait)}." if wait else ""
            return (f"Gemini quota reached for {model}{': ' + limit if limit else ''}.{resets} "
                    "Wait for the reset, or use an API key from another Google project, another model, "
                    "or enable billing.")
        return f"Gemini rate limit reached for {model} (too many requests). Try again in a minute."
    if code == 400 and "api key" in message.lower():
        return "The API key is not valid. Check it in Settings → AI Models."
    if code in (401, 403):
        return f"The API key was rejected for {model} (permission denied). Check it in Settings → AI Models."
    if code == 404:
        return f"Model \"{model}\" was not found or is not available for this API key."
    if code == 504:
        return (f"Gemini did not finish in time (error 504) for {model}: the request was too long "
                "or the model is busy.")
    if isinstance(code, int) and code >= 500:
        return f"Gemini is temporarily unavailable (error {code}). Try again later."
    if isinstance(code, int):
        first = message.split("\n", 1)[0].strip()[:200]
        return f"Gemini rejected the request (error {code}){': ' + first if first else ''}."
    name = type(exc).__name__.lower()
    if "timeout" in name or isinstance(exc, TimeoutError):
        return f"Gemini did not answer in time ({model})."
    return f"Could not reach Gemini ({type(exc).__name__}). Check the network connection."


class GeminiClient(LLMClient):
    """Structured-output Gemini client with backoff on 429/5xx."""

    def __init__(
        self,
        model: str,
        api_key: str,
        *,
        token_budget: int,
        json_retries: int = 2,
        max_retries: int = 5,
        temperature: float = 0.2,
        backoff_base_s: float = 1.0,
        request_timeout_s: float = 600.0,
        validate_timeout_s: float = 30.0,
    ) -> None:
        super().__init__(model, token_budget=token_budget, json_retries=json_retries)
        from google import genai
        from google.genai import errors, types

        self._types = types
        self._errors = errors
        self._api_key = api_key
        # Without a timeout a stalled connection would block a job (or the start request) forever.
        self._client = genai.Client(api_key=api_key, http_options=types.HttpOptions(timeout=int(request_timeout_s * 1000)))
        self.validate_timeout_s = validate_timeout_s
        self.max_retries = max_retries
        self.temperature = temperature
        self.backoff_base_s = backoff_base_s

    def _safe(self, exc: BaseException) -> str:
        return redact(f"{type(exc).__name__}: {exc}", self._api_key)

    def _readable(self, exc: BaseException) -> str:
        """Short message for users; the full (redacted) provider response is logged for debugging."""
        logger.warning("gemini call failed for %s: %s", self.model, self._safe(exc)[:4000])
        return redact(describe_api_error(exc, self.model), self._api_key)

    def _call(self, contents: str, config: Any, max_retries: int | None = None, timeout_retries: int = 1) -> Any:
        """Call ``generate_content`` with exponential backoff on transient errors.

        A timeout (504 DEADLINE_EXCEEDED, or no answer within the request timeout) is retried at most
        ``timeout_retries`` times: sending the same long request again mostly times out again, and each
        try can take minutes. It is raised as :class:`LLMTimeout`, so a caller can send smaller parts.
        """
        max_retries = self.max_retries if max_retries is None else max_retries
        attempt = 0
        while True:
            try:
                return self._client.models.generate_content(model=self.model, contents=contents, config=config)
            except self._errors.APIError as exc:
                code = getattr(exc, "code", None)
                if code == 504 or "DEADLINE_EXCEEDED" in str(getattr(exc, "status", "") or ""):
                    if attempt < min(timeout_retries, max_retries):
                        logger.warning("gemini 504 (deadline exceeded), retry %d", attempt + 1)
                        attempt += 1
                        continue
                    raise LLMTimeout(self._readable(exc)) from None
                if code == 429 and server_retry_delay_s(exc) > MAX_USEFUL_RETRY_DELAY_S:
                    # e.g. a daily quota: retrying now only burns time (and possibly more quota)
                    raise LLMUnavailable(self._readable(exc), server_retry_delay_s(exc)) from None
                if code in RETRYABLE_CODES and attempt < max_retries:
                    delay = self.backoff_base_s * (2**attempt) + random.uniform(0, self.backoff_base_s)
                    logger.warning("gemini transient error code=%s, retry %d in %.1fs", code, attempt + 1, delay)
                    time.sleep(delay)
                    attempt += 1
                    continue
                if code in CREDENTIAL_CODES:
                    raise LLMCredentialsError(self._readable(exc)) from None
                if code in RETRYABLE_CODES:  # quota / rate limit / outage that outlasted the retries
                    raise LLMUnavailable(self._readable(exc), server_retry_delay_s(exc) if code == 429 else None) from None
                raise LLMError(self._readable(exc)) from None
            except (ConnectionError, TimeoutError, OSError) as exc:
                if attempt < max_retries:
                    time.sleep(self.backoff_base_s * (2**attempt))
                    attempt += 1
                    continue
                raise LLMUnavailable(self._readable(exc)) from None
            except Exception as exc:  # noqa: BLE001 - SDK/httpx errors; never leak the key
                if "timeout" in type(exc).__name__.lower():  # httpx.ReadTimeout ...: no answer in time
                    if attempt < min(timeout_retries, max_retries):
                        attempt += 1
                        continue
                    raise LLMTimeout(self._readable(exc)) from None
                network = type(exc).__module__.startswith("httpx")
                if network and attempt < max_retries:
                    time.sleep(self.backoff_base_s * (2**attempt))
                    attempt += 1
                    continue
                raise (LLMUnavailable if network else LLMError)(self._readable(exc)) from None

    def _generate(self, *, system: str, prompt: str, schema: type[BaseModel], meta: dict[str, Any]) -> RawResponse:
        config = self._types.GenerateContentConfig(
            system_instruction=system,
            response_mime_type="application/json",
            response_schema=schema,
            temperature=self.temperature,
        )
        # A caller that can split its request wants the timeout at once, not after another long try.
        response = self._call(prompt, config, timeout_retries=0 if meta.get("splittable") else 1)
        usage = getattr(response, "usage_metadata", None)
        prompt_tokens = int(getattr(usage, "prompt_token_count", 0) or 0)
        total = int(getattr(usage, "total_token_count", 0) or 0)
        completion = max(0, total - prompt_tokens) or int(getattr(usage, "candidates_token_count", 0) or 0)
        try:
            text = response.text or ""
        except Exception:  # noqa: BLE001 - blocked/empty candidates
            text = ""
        candidates = getattr(response, "candidates", None) or []
        finish = getattr(candidates[0], "finish_reason", None) if candidates else None
        if "MAX_TOKENS" in str(getattr(finish, "name", finish) or ""):
            raise LLMOutputTruncated(f"{self.model} reached its output limit; the answer was cut off.")
        return RawResponse(text=text, prompt_tokens=prompt_tokens, completion_tokens=completion)

    def validate_credentials(self) -> None:
        """Tiny call to confirm the key and model are valid."""
        # Runs while the user waits on "Start": a short timeout and one retry, not the job's full backoff.
        config = self._types.GenerateContentConfig(
            temperature=0.0,
            max_output_tokens=16,
            http_options=self._types.HttpOptions(timeout=int(self.validate_timeout_s * 1000)),
        )
        try:
            response = self._call("Reply with the single word: ok", config, max_retries=1)
        except (LLMCredentialsError, LLMUnavailable):
            raise  # LLMUnavailable keeps the reset time the API gave (shown on the pause screen)
        except LLMError as exc:
            raise LLMCredentialsError(str(exc)) from None
        usage = getattr(response, "usage_metadata", None)
        self.usage.add(int(getattr(usage, "prompt_token_count", 0) or 0),
                       int(getattr(usage, "candidates_token_count", 0) or 0))
