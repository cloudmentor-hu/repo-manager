"""Secret redaction helpers. Never log credentials or GitHub clone tokens."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

SENSITIVE_KEYS = frozenset(
    {
        "authorization",
        "token",
        "access_token",
        "temp_clone_token",
        "client_secret",
        "password",
        "secret",
    }
)
REDACTED = "***"


def redact_text(text: str, secrets: Iterable[str]) -> str:
    """Replace known secret values in a string."""
    redacted = text
    for secret in secrets:
        if secret:
            redacted = redacted.replace(secret, REDACTED)
    return redacted


def redact_mapping(payload: Mapping[str, Any], secrets: Iterable[str] = ()) -> dict[str, Any]:
    """Return a copy of a mapping with sensitive keys and values redacted."""
    secret_values = tuple(secret for secret in secrets if secret)
    return {key: _redact_value(key, value, secret_values) for key, value in payload.items()}


def _redact_value(key: str, value: Any, secrets: tuple[str, ...]) -> Any:
    if key.lower() in SENSITIVE_KEYS:
        return REDACTED
    if isinstance(value, str):
        return redact_text(value, secrets)
    if isinstance(value, Mapping):
        return redact_mapping(value, secrets)
    if isinstance(value, list):
        return [_redact_value(key, item, secrets) for item in value]
    return value
