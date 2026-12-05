"""Full-pipeline secret redaction and private file permission helpers for AVT."""

from __future__ import annotations

import logging
import os
import re
from pathlib import Path
from typing import Any

# Patterns that match aitoken API keys, Bearer tokens, and key=value credentials.
_SK_CN_PATTERN = re.compile(r"\bsk-cn-[A-Za-z0-9_\-]{6,}\b")
_SK_GEN_PATTERN = re.compile(r"\bsk-[A-Za-z0-9_\-]{8,}\b")
_BEARER_PATTERN = re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/=\-]{8,}")
_KV_SECRET_PATTERN = re.compile(
    r"(?i)(['\"]?(?:api[_-]?key|x-api-key|authorization|client[_-]?secret|secret|access[_-]?token)['\"]?\s*[:=]\s*['\"]?)([A-Za-z0-9._~+/=\-]{8,})(['\"]?)"
)

SENSITIVE_DICT_KEYS = frozenset(
    {
        "api_key",
        "apikey",
        "x-api-key",
        "authorization",
        "secret",
        "client_secret",
        "access_token",
        "refresh_token",
        "bearer_token",
        "password",
    }
)


def mask_api_key(api_key: str | None) -> str:
    """Return a non-reversible masked preview of an API key (e.g. sk-cn-ab12...9f0e)."""
    if not api_key:
        return ""
    raw = api_key.strip()
    if len(raw) <= 10:
        return "***"
    prefix_len = 10 if raw.startswith("sk-cn-") else 7
    if len(raw) <= prefix_len + 4:
        return raw[:4] + "..." + raw[-2:]
    return f"{raw[:prefix_len]}...{raw[-4:]}"


def redact_text(text: str) -> str:
    """Scrub API keys, Bearer tokens, and secret key-value pairs from arbitrary text."""
    if not text:
        return text
    out = _BEARER_PATTERN.sub("Bearer ***REDACTED***", text)
    out = _SK_CN_PATTERN.sub("sk-cn-***REDACTED***", out)
    out = _SK_GEN_PATTERN.sub("sk-***REDACTED***", out)
    out = _KV_SECRET_PATTERN.sub(r"\1***REDACTED***\3", out)
    return out


def redact_obj(value: Any) -> Any:
    """Recursively sanitize dicts, lists, and strings so no raw secrets escape."""
    if isinstance(value, str):
        return redact_text(value)
    if isinstance(value, dict):
        sanitized: dict[str, Any] = {}
        for k, v in value.items():
            key_lower = str(k).lower()
            if key_lower in SENSITIVE_DICT_KEYS:
                if isinstance(v, str) and v:
                    sanitized[k] = mask_api_key(v) if v.startswith("sk-") else "***REDACTED***"
                else:
                    sanitized[k] = "***REDACTED***" if v else v
            else:
                sanitized[k] = redact_obj(v)
        return sanitized
    if isinstance(value, list):
        return [redact_obj(item) for item in value]
    if isinstance(value, tuple):
        return tuple(redact_obj(item) for item in value)
    return value


class RedactingFilter(logging.Filter):
    """Logging filter that guarantees secrets are scrubbed from every log record."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = redact_text(record.msg)
        if record.args:
            if isinstance(record.args, dict):
                record.args = redact_obj(record.args)
            elif isinstance(record.args, tuple):
                record.args = tuple(redact_obj(a) for a in record.args)
        return True


def install_log_redaction(logger_name: str = "avt") -> logging.Logger:
    """Attach RedactingFilter to the named logger and its handlers."""
    log = logging.getLogger(logger_name)
    flt = RedactingFilter()
    if not any(isinstance(f, RedactingFilter) for f in log.filters):
        log.addFilter(flt)
    for handler in log.handlers:
        if not any(isinstance(f, RedactingFilter) for f in handler.filters):
            handler.addFilter(flt)
    return log


def private_opener(path: str | os.PathLike[str], flags: int) -> int:
    """File opener enforcing 0o600 permissions on creation."""
    return os.open(path, flags, 0o600)


def make_private(path: str | Path) -> None:
    """Ensure an existing file is readable/writable only by its owner (0600)."""
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass
