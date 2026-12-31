"""Secret redaction utilities so logs, errors, and events never leak credentials."""

from __future__ import annotations

import re
from typing import Any

REDACTED = "[REDACTED]"

SECRET_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"AKIA[0-9A-Z]{16}"),
    re.compile(r"gh[pousr]_[A-Za-z0-9]{20,}"),
    re.compile(r"sk-[A-Za-z0-9\-_]{20,}"),
    re.compile(r"gsk_[A-Za-z0-9]{20,}"),
    re.compile(r"AIza[0-9A-Za-z\-_]{35}"),
    re.compile(r"\b[sr]k_live_[A-Za-z0-9]{16,}"),
    re.compile(r"\beyJ[\w-]{10,2000}\.eyJ[\w-]{10,2000}\.[\w-]{10,}"),
    re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}"),
    re.compile(r"(?<=://)[^\s:/@'\"]{0,64}:[^\s@'\"/]{3,128}(?=@)"),
    re.compile(r"Bearer\s+[A-Za-z0-9\-_\.=]{16,}", re.I),
    re.compile(r"argus_[A-Za-z0-9\-_]{20,}"),
    re.compile(
        r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]{0,8000}?-----END [A-Z ]*PRIVATE KEY-----"
    ),
    re.compile(
        r"(?i)(api[_-]?key|secret|password|token)\s*[:=]\s*['\"]?([A-Za-z0-9\-_+/=]{12,})['\"]?"
    ),
)


def redact_secrets(text: str) -> str:
    """Replace recognized secret patterns with `[REDACTED]`."""
    out = text
    for pattern in SECRET_PATTERNS:
        if pattern.groups >= 2:
            out = pattern.sub(lambda m: f"{m.group(1)}={REDACTED}", out)
        else:
            out = pattern.sub(REDACTED, out)
    return out


def redact_obj(obj: Any) -> Any:
    """Recursively redact secrets inside nested dicts, lists, and strings."""
    if isinstance(obj, str):
        return redact_secrets(obj)
    if isinstance(obj, dict):
        return {k: redact_obj(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [redact_obj(item) for item in obj]
    return obj


def contains_secret(text: str) -> bool:
    """Return True if any known secret pattern matches `text`."""
    return any(pattern.search(text) for pattern in SECRET_PATTERNS)
