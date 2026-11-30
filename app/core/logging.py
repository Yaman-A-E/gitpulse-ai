"""Structured, redacted logging.

Log records are emitted as single-line JSON. A redaction filter masks every configured
secret value plus common credential shapes (Authorization headers, tokens, passwords
inside connection strings) before a record reaches any handler.
"""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Iterable
from datetime import UTC, datetime
from typing import Any

REDACTED = "[REDACTED]"

# Generic credential shapes that must never be written even if not configured here.
_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"(?i)(authorization\s*[:=]\s*)(bearer|token|basic)?\s*[^\s,;\"']+"),
    re.compile(r"(?i)\b(gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})\b"),
    re.compile(r"\b(gsk_[A-Za-z0-9]{20,}|sk-[A-Za-z0-9_\-]{20,})\b"),
    re.compile(r"(?i)\b([a-z][a-z0-9+.\-]*://[^:/\s@]+:)([^@\s]+)(@)"),
    re.compile(r"(?i)((?:password|passwd|api[_-]?key|secret|token)\s*[=:]\s*)([^\s,;\"']+)"),
)

# Standard LogRecord attributes that are not user-supplied "extra" fields.
_STANDARD_ATTRS = frozenset(
    vars(logging.LogRecord("", logging.INFO, "", 0, "", None, None)).keys()
) | {"message", "asctime", "taskName"}


def _redact_patterns(text: str) -> str:
    for pattern in _PATTERNS:
        if pattern.groups >= 3:
            text = pattern.sub(lambda m: f"{m.group(1)}{REDACTED}{m.group(3)}", text)
        elif pattern.groups == 2:
            text = pattern.sub(lambda m: f"{m.group(1)}{REDACTED}", text)
        else:
            text = pattern.sub(REDACTED, text)
    return text


class SecretRedactionFilter(logging.Filter):
    """Mask configured secret values and credential-like substrings in a record."""

    def __init__(self, secrets: Iterable[str] = ()) -> None:
        super().__init__()
        # Longest first so overlapping secrets are fully masked.
        self._secrets = sorted({s for s in secrets if s}, key=len, reverse=True)

    def redact(self, text: str) -> str:
        for secret in self._secrets:
            text = text.replace(secret, REDACTED)
        return _redact_patterns(text)

    def _redact_value(self, value: Any) -> Any:
        if isinstance(value, str):
            return self.redact(value)
        if isinstance(value, dict):
            return {k: self._redact_value(v) for k, v in value.items()}
        if isinstance(value, list | tuple):
            return [self._redact_value(v) for v in value]
        return value

    def filter(self, record: logging.LogRecord) -> bool:
        # Freeze the final message, then drop args so nothing unredacted survives.
        record.msg = self.redact(record.getMessage())
        record.args = None
        if record.exc_info:
            # Tracebacks may contain secrets inside frames/values: keep only the type.
            exc_type = record.exc_info[0]
            record.exc_text = (
                f"{exc_type.__name__ if exc_type else 'Exception'} (traceback redacted)"
            )
            record.exc_info = None
        for key, value in list(vars(record).items()):
            if key not in _STANDARD_ATTRS:
                setattr(record, key, self._redact_value(value))
        return True


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "ts": datetime.fromtimestamp(record.created, tz=UTC).isoformat().replace("+00:00", "Z"),
            "level": record.levelname,
            "logger": record.name,
            "event": record.getMessage(),
        }
        for key, value in vars(record).items():
            if key not in _STANDARD_ATTRS and not key.startswith("_"):
                payload[key] = value
        if record.exc_text:
            payload["exception"] = record.exc_text
        return json.dumps(payload, ensure_ascii=False, default=str)


def configure_logging(level: str, secrets: Iterable[str] = ()) -> SecretRedactionFilter:
    """Install a single JSON stream handler with redaction on the root logger."""
    redaction = SecretRedactionFilter(secrets)
    handler = logging.StreamHandler()
    handler.setFormatter(JsonFormatter())
    handler.addFilter(redaction)

    root = logging.getLogger()
    for existing in list(root.handlers):
        if getattr(existing, "_gitpulse_handler", False):
            root.removeHandler(existing)
    handler._gitpulse_handler = True  # type: ignore[attr-defined]
    root.addHandler(handler)
    root.setLevel(level)
    return redaction
