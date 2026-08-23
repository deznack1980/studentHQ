"""Helpers that keep secrets out of logs, traces, and error text."""

from __future__ import annotations

import re

_BEARER_RE = re.compile(r"(?i)(bearer\s+)(\S+)")
_QUERY_TOKEN_RE = re.compile(r"(?i)(access_token=)([^&\s]+)")


def redact(text: str, token: str | None = None) -> str:
    """Return *text* with credentials stripped. Safe to print or log."""
    if not text:
        return text
    redacted = text
    if token:
        redacted = redacted.replace(token, "[REDACTED]")
    redacted = _BEARER_RE.sub(r"\1[REDACTED]", redacted)
    redacted = _QUERY_TOKEN_RE.sub(r"\1[REDACTED]", redacted)
    return redacted
