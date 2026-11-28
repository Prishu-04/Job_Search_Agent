"""Redaction for logs, audit rows and error messages. Pure functions, no I/O.

Redaction is defence in depth: secrets should never reach a logger, but if one does it is masked.
"""

from __future__ import annotations

import re
from typing import Any

REDACTED = "[REDACTED]"

_SENSITIVE_KEY = re.compile(
    r"(pass(word|wd)?|secret|token|api[_-]?key|authorization|cookie|credential|private[_-]?key|"
    r"database[_-]?url|dsn|signature)",
    re.IGNORECASE,
)

_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    # scheme://user:password@host  ->  scheme://[REDACTED]@host
    (re.compile(r"(?P<s>[A-Za-z][A-Za-z0-9+.-]*://)[^/\s:@]+:[^@\s/]+@"), r"\g<s>" + REDACTED + "@"),
    # Authorization: Bearer xxx / Basic xxx
    (re.compile(r"(?i)\b(bearer|basic)\s+[A-Za-z0-9._~+/=-]{8,}"), r"\1 " + REDACTED),
    # JWTs
    (re.compile(r"\beyJ[A-Za-z0-9_-]{4,}\.[A-Za-z0-9_-]{4,}\.[A-Za-z0-9_-]{4,}"), REDACTED),
    # Vendor-style keys: sk-..., pk_live_..., key_..., tok-...
    (re.compile(r"\b(?:sk|pk|key|tok|api)[-_][A-Za-z0-9_-]{16,}\b"), REDACTED),
    # Secrets in query strings
    (
        re.compile(r"(?i)([?&](?:api[_-]?key|key|token|access_token|secret|password|sig|signature)=)[^&\s#]+"),
        r"\1" + REDACTED,
    ),
]
_EMAIL = re.compile(r"\b([A-Za-z0-9._%+'-])[A-Za-z0-9._%+'-]*@([A-Za-z0-9.-]+\.[A-Za-z]{2,})\b")


def redact_text(text: str) -> str:
    for pattern, repl in _PATTERNS:
        text = pattern.sub(repl, text)
    return _EMAIL.sub(r"\1***@\2", text)


def redact(obj: Any, _depth: int = 0) -> Any:
    """Recursively redact dicts, lists, tuples and strings. Sensitive keys are masked wholesale."""
    if _depth > 12:
        return REDACTED
    if isinstance(obj, str):
        return redact_text(obj)
    if isinstance(obj, dict):
        return {
            k: (REDACTED if isinstance(k, str) and _SENSITIVE_KEY.search(k) else redact(v, _depth + 1))
            for k, v in obj.items()
        }
    if isinstance(obj, list | tuple | set | frozenset):
        return [redact(v, _depth + 1) for v in obj]
    return obj
