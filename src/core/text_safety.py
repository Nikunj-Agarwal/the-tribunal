"""Text sanitization applied before any model- or user-supplied value is persisted."""

from __future__ import annotations

import re
from typing import Any, TypeVar

TValue = TypeVar("TValue")

_SURROGATE_RE = re.compile("[\ud800-\udfff]")
_REPLACEMENT_CHARACTER = "\ufffd"


def _sanitize(value: Any) -> Any:
    if isinstance(value, str):
        return _SURROGATE_RE.sub(_REPLACEMENT_CHARACTER, value.replace("\x00", ""))
    if isinstance(value, dict):
        return {_sanitize(key): _sanitize(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_sanitize(item) for item in value]
    if isinstance(value, tuple):
        return tuple(_sanitize(item) for item in value)
    return value


def sanitize_text_for_db(value: TValue) -> TValue:
    """Strip NULs and replace UTF-16 surrogates recursively in text and JSON structures.

    ``json.loads`` already merges valid surrogate pairs into one code point, so any
    surrogate left in a Python string is unpaired and cannot be encoded as UTF-8
    (SQLite and PostgreSQL both refuse it). PostgreSQL additionally rejects NUL.
    """
    sanitized: TValue = _sanitize(value)
    return sanitized
