"""Structured runtime logging with dynamic secret redaction."""

from __future__ import annotations

import logging
import os
import re
from collections.abc import Mapping, Sequence
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any, Literal

REDACTED_MARKER = "[REDACTED]"

_AUTH_BEARER_RE = re.compile(
    r"(?i)(authorization['\"]?\s*[:=]\s*['\"]?\s*bearer\s+)([^\s'\",;\[\]\{\}\)]+)"
)
_BEARER_SK_OR_RE = re.compile(r"(?i)\b(bearer\s+)(sk-or-[A-Za-z0-9._-]+)")
_SK_OR_TOKEN_RE = re.compile(r"\bsk-or-[A-Za-z0-9._-]+")
_NVAPI_TOKEN_RE = re.compile(r"\bnvapi-[A-Za-z0-9._-]+")
_SECRET_ENV_VARS = ("OPENROUTER_API_KEY", "NVIDIA_API_KEY")
_EXCEPTION_FORMATTER = logging.Formatter()


def _get_default_repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


def redact_secrets(text: str, extra_secrets: Sequence[str] = ()) -> str:
    """Redact API keys, Bearer headers, and provider tokens from text.

    Reads the provider keys in ``_SECRET_ENV_VARS`` from ``os.environ`` dynamically on every call so
    key changes or monkeypatching in tests take effect immediately.
    """
    if not text:
        return text

    result = text
    literal_secrets: list[str] = []

    for env_name in _SECRET_ENV_VARS:
        env_api_key = os.environ.get(env_name, "")
        if len(env_api_key) >= 4 and not env_api_key.isspace():
            literal_secrets.append(env_api_key)

    for secret in extra_secrets:
        if secret and not secret.isspace() and len(secret) >= 4:
            literal_secrets.append(secret)

    # Replace longest literal secrets first so shared prefixes cannot leak suffixes.
    for secret in sorted(set(literal_secrets), key=len, reverse=True):
        if secret in result:
            result = result.replace(secret, REDACTED_MARKER)

    result = _AUTH_BEARER_RE.sub(rf"\1{REDACTED_MARKER}", result)
    result = _BEARER_SK_OR_RE.sub(rf"\1{REDACTED_MARKER}", result)
    result = _SK_OR_TOKEN_RE.sub(REDACTED_MARKER, result)
    result = _NVAPI_TOKEN_RE.sub(REDACTED_MARKER, result)
    return result


def _redact_arg(value: Any, extra_secrets: Sequence[str]) -> Any:
    if isinstance(value, str):
        return redact_secrets(value, extra_secrets)
    if isinstance(value, BaseException):
        return redact_secrets(str(value), extra_secrets)
    if isinstance(value, dict):
        return {k: _redact_arg(v, extra_secrets) for k, v in value.items()}
    if isinstance(value, list):
        return [_redact_arg(item, extra_secrets) for item in value]
    if isinstance(value, tuple):
        return tuple(_redact_arg(item, extra_secrets) for item in value)
    return value


class SecretRedactionFilter(logging.Filter):
    """Logging filter that scrubs secrets across message, args, and tracebacks."""

    def __init__(self, name: str = "", extra_secrets: Sequence[str] = ()) -> None:
        super().__init__(name)
        self._extra_secrets: tuple[str, ...] = tuple(extra_secrets)

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            formatted_msg = record.getMessage()
        except Exception:
            if isinstance(record.msg, str):
                record.msg = redact_secrets(record.msg, self._extra_secrets)
            elif isinstance(record.msg, BaseException):
                record.msg = redact_secrets(str(record.msg), self._extra_secrets)
            if record.args is not None:
                record.args = _redact_arg(record.args, self._extra_secrets)
        else:
            record.msg = redact_secrets(formatted_msg, self._extra_secrets)
            record.args = None

        if (
            isinstance(record.exc_info, tuple)
            and record.exc_info != (None, None, None)
        ):
            if record.exc_text is None:
                formatted_exc = _EXCEPTION_FORMATTER.formatException(record.exc_info)
                record.exc_text = redact_secrets(formatted_exc, self._extra_secrets)
            else:
                record.exc_text = redact_secrets(record.exc_text, self._extra_secrets)
        elif record.exc_text is not None:
            record.exc_text = redact_secrets(record.exc_text, self._extra_secrets)

        if isinstance(record.stack_info, str):
            record.stack_info = redact_secrets(record.stack_info, self._extra_secrets)

        return True


class RedactingFormatter(logging.Formatter):
    """Log formatter that applies secret redaction to the final formatted output."""

    def __init__(
        self,
        fmt: str | None = None,
        datefmt: str | None = None,
        style: Literal["%", "{", "$"] = "%",
        validate: bool = True,
        *,
        defaults: Mapping[str, Any] | None = None,
        extra_secrets: Sequence[str] = (),
    ) -> None:
        super().__init__(
            fmt=fmt,
            datefmt=datefmt,
            style=style,
            validate=validate,
            defaults=defaults,
        )
        self._extra_secrets: tuple[str, ...] = tuple(extra_secrets)

    def format(self, record: logging.LogRecord) -> str:
        formatted = super().format(record)
        return redact_secrets(formatted, self._extra_secrets)


def configure_logging(
    log_file: Path | None = None,
    *,
    console_level: int = logging.INFO,
    file_level: int = logging.DEBUG,
    max_bytes: int = 5 * 1024 * 1024,
    backup_count: int = 3,
) -> logging.Logger:
    """Configure root logging with managed rotating file and console handlers.

    Re-calling replaces only Tribunal-managed handlers (``_tribunal_managed=True``)
    so external handlers such as pytest's ``caplog`` are preserved intact.
    """
    target_log_file = (
        Path(log_file)
        if log_file is not None
        else _get_default_repo_root() / "logs" / "tribunal.log"
    )
    target_log_file.parent.mkdir(parents=True, exist_ok=True)

    root_logger = logging.getLogger()
    root_logger.setLevel(min(console_level, file_level))

    for existing_handler in list(root_logger.handlers):
        if getattr(existing_handler, "_tribunal_managed", False) is True:
            root_logger.removeHandler(existing_handler)
            existing_handler.close()

    redaction_filter = SecretRedactionFilter()

    file_handler = RotatingFileHandler(
        target_log_file,
        maxBytes=max_bytes,
        backupCount=backup_count,
        encoding="utf-8",
    )
    file_handler.setLevel(file_level)
    file_handler.setFormatter(
        RedactingFormatter(
            fmt="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
            datefmt="%Y-%m-%dT%H:%M:%S%z",
        )
    )
    file_handler.addFilter(redaction_filter)
    file_handler._tribunal_managed = True  # type: ignore[attr-defined]

    stream_handler = logging.StreamHandler()
    stream_handler.setLevel(console_level)
    stream_handler.setFormatter(
        RedactingFormatter(fmt="%(levelname)s | %(name)s | %(message)s")
    )
    stream_handler.addFilter(redaction_filter)
    stream_handler._tribunal_managed = True  # type: ignore[attr-defined]

    root_logger.addHandler(file_handler)
    root_logger.addHandler(stream_handler)
    return root_logger


def get_logger(name: str) -> logging.Logger:
    """Return a named logger protected by SecretRedactionFilter."""
    logger = logging.getLogger(name)
    if not any(isinstance(flt, SecretRedactionFilter) for flt in logger.filters):
        logger.addFilter(SecretRedactionFilter())
    return logger
