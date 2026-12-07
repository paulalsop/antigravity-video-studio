"""Full-pipeline secret redaction and private file permission helpers for AVT."""

from __future__ import annotations

import logging
import os
import re
from pathlib import Path
from typing import Any

# Patterns that match aitoken API keys, Bearer tokens, URL query secrets, and key=value credentials.
# Use negative lookbehind on alphanumeric chars (instead of \b) so keys adjacent to '_' are still caught.
_SK_CN_PATTERN = re.compile(r"(?<![A-Za-z0-9])sk-cn-[A-Za-z0-9_\-]{6,}")
_SK_GEN_PATTERN = re.compile(r"(?<![A-Za-z0-9])sk-[A-Za-z0-9_\-]{8,}")
_BEARER_PATTERN = re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/=\-]{8,}")
_URL_SECRET_PATTERN = re.compile(
    r"(?i)([?&](?:api[_-]?key|token|access[_-]?token|secret|auth|key)=)([^&\s'\"]{4,})"
)
_KV_SECRET_PATTERN = re.compile(
    r"(?i)(['\"]?(?:api[_-]?key|x-api-key|x-auth-token|authorization|client[_-]?secret|secret|access[_-]?token|refresh[_-]?token|session[_-]?token)['\"]?\s*[:=]\s*['\"]?)([A-Za-z0-9._~+/=\-]{8,})(['\"]?)"
)

SENSITIVE_DICT_KEYS = frozenset(
    {
        "api_key",
        "apikey",
        "x-api-key",
        "x-auth-token",
        "authorization",
        "secret",
        "client_secret",
        "access_token",
        "refresh_token",
        "bearer_token",
        "session_token",
        "id_token",
        "auth_token",
        "private_key",
        "cookie",
        "set-cookie",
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
    """Scrub API keys, Bearer tokens, URL query secrets, and key-value credentials from arbitrary text."""
    if not text:
        return text
    has_eq = "=" in text
    has_col = ":" in text
    has_sk = "sk-" in text
    has_bearer = ("b" in text or "B" in text) and ("bearer" in text.lower())
    if not (has_eq or has_col or has_sk or has_bearer):
        return text
    out = _BEARER_PATTERN.sub("Bearer ***REDACTED***", text) if has_bearer else text
    if has_sk:
        if "sk-cn-" in out:
            out = _SK_CN_PATTERN.sub("sk-cn-***REDACTED***", out)
        out = _SK_GEN_PATTERN.sub("sk-***REDACTED***", out)
    if has_eq and ("?" in out or "&" in out):
        out = _URL_SECRET_PATTERN.sub(r"\1***REDACTED***", out)
    if has_eq or has_col:
        out = _KV_SECRET_PATTERN.sub(r"\1***REDACTED***\3", out)
    return out


def redact_obj(value: Any) -> Any:
    """Recursively sanitize dicts, lists, and strings so no raw secrets escape."""
    t = type(value)
    if t is str:
        return redact_text(value)
    if t is int or t is float or t is bool or value is None:
        return value
    if t is dict:
        sanitized: dict[str, Any] = {}
        for k, v in value.items():
            kl = k.lower() if type(k) is str else str(k).lower()
            if kl in SENSITIVE_DICT_KEYS:
                if isinstance(v, str) and v:
                    sanitized[k] = mask_api_key(v) if v.startswith("sk-") else "***REDACTED***"
                else:
                    sanitized[k] = "***REDACTED***" if v else v
            else:
                sanitized[k] = redact_obj(v)
        return sanitized
    if t is list:
        return [redact_obj(item) for item in value]
    if t is tuple:
        return tuple(redact_obj(item) for item in value)
    if isinstance(value, str):
        return redact_text(value)
    if isinstance(value, dict):
        return {k: redact_obj(v) for k, v in value.items()}
    if isinstance(value, list):
        return [redact_obj(item) for item in value]
    if isinstance(value, tuple):
        return tuple(redact_obj(item) for item in value)
    return value


class RedactingFormatter(logging.Formatter):
    """Formatter that scrubs formatted message AND exception tracebacks."""

    def format(self, record: logging.LogRecord) -> str:
        rendered = super().format(record)
        return redact_text(rendered)


class RedactingFilter(logging.Filter):
    """Logging filter that guarantees secrets are scrubbed from every log record and traceback."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = redact_text(record.msg)
        if record.args:
            if isinstance(record.args, dict):
                record.args = redact_obj(record.args)
            elif isinstance(record.args, tuple):
                record.args = tuple(redact_obj(a) for a in record.args)
        if record.exc_text:
            record.exc_text = redact_text(record.exc_text)
        elif record.exc_info:
            # Pre-format & scrub exception text so no secret inside tracebacks leaks
            fmt = logging.Formatter()
            record.exc_text = redact_text(fmt.formatException(record.exc_info))
            record.exc_info = None
        return True


def install_log_redaction(logger_name: str = "avt") -> logging.Logger:
    """Attach RedactingFilter + RedactingFormatter to the named logger, root logger, and httpx."""
    flt = RedactingFilter()
    targets = [logging.getLogger(logger_name), logging.getLogger(), logging.getLogger("httpx")]
    for log in targets:
        if not any(isinstance(f, RedactingFilter) for f in log.filters):
            log.addFilter(flt)
        for handler in log.handlers:
            if not any(isinstance(f, RedactingFilter) for f in handler.filters):
                handler.addFilter(flt)
            if handler.formatter and not isinstance(handler.formatter, RedactingFormatter):
                fmt_str = getattr(handler.formatter, "_fmt", "%(asctime)s [%(levelname)s] %(name)s: %(message)s")
                handler.setFormatter(RedactingFormatter(fmt_str))
    return logging.getLogger(logger_name)


def private_opener(path: str | os.PathLike[str], flags: int) -> int:
    """File opener enforcing 0o600 permissions on creation."""
    return os.open(path, flags, 0o600)


def make_private(path: str | Path) -> None:
    """Ensure an existing file is readable/writable only by its owner (0600)."""
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass
