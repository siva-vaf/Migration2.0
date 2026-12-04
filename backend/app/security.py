"""Secret handling: a process-wide registry of live secrets and redaction helpers.

API keys are registered while a job runs so that any text written to disk, logs,
reports or the output ZIP can be scrubbed, even if a secret leaks into an
exception message from a third-party SDK.
"""

from __future__ import annotations

import logging
import threading

REDACTED = "***REDACTED***"
_MIN_SECRET_LEN = 8


class SecretRegistry:
    """Thread-safe set of secrets that must never be persisted."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._secrets: dict[str, int] = {}

    def register(self, secret: str | None) -> None:
        """Track ``secret`` (reference counted, ignores short/empty values)."""
        if not secret or len(secret) < _MIN_SECRET_LEN:
            return
        with self._lock:
            self._secrets[secret] = self._secrets.get(secret, 0) + 1

    def unregister(self, secret: str | None) -> None:
        """Stop tracking ``secret`` once no job references it."""
        if not secret:
            return
        with self._lock:
            count = self._secrets.get(secret, 0) - 1
            if count <= 0:
                self._secrets.pop(secret, None)
            else:
                self._secrets[secret] = count

    def secrets(self) -> list[str]:
        """Snapshot of current secrets (longest first so overlaps redact fully)."""
        with self._lock:
            return sorted(self._secrets, key=len, reverse=True)

    def redact(self, text: str, extra: tuple[str, ...] = ()) -> str:
        """Replace every registered secret (and ``extra``) in ``text``."""
        if not text:
            return text
        for secret in [*extra, *self.secrets()]:
            if secret and len(secret) >= _MIN_SECRET_LEN and secret in text:
                text = text.replace(secret, REDACTED)
        return text

    def redact_bytes(self, data: bytes) -> bytes:
        """Byte-level redaction used by the packager as a last line of defence."""
        for secret in self.secrets():
            raw = secret.encode("utf-8")
            if raw in data:
                data = data.replace(raw, REDACTED.encode())
        return data


registry = SecretRegistry()


def redact(text: str, *extra: str) -> str:
    """Redact all registered secrets (plus ``extra``) from ``text``."""
    return registry.redact(str(text), tuple(e for e in extra if e))


class RedactingFilter(logging.Filter):
    """Logging filter that scrubs secrets from messages and tracebacks."""

    def filter(self, record: logging.LogRecord) -> bool:  # noqa: A003 - logging API
        try:
            record.msg = redact(record.getMessage())
            record.args = ()
            if record.exc_info:
                record.exc_text = redact(logging.Formatter().formatException(record.exc_info))
                record.exc_info = None
        except Exception:  # pragma: no cover - never break logging
            pass
        return True


def configure_logging(level: int = logging.INFO) -> None:
    """Install basic logging with redaction on every root handler."""
    root = logging.getLogger()
    if not root.handlers:
        logging.basicConfig(level=level, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    for handler in root.handlers:
        if not any(isinstance(f, RedactingFilter) for f in handler.filters):
            handler.addFilter(RedactingFilter())
