"""API keys live in Windows Credential Manager only; logs never see them."""

from __future__ import annotations

import re

import keyring

SERVICE = "SubGlass"

_SECRET = re.compile(
    r"""(?ix)
    (\b[\w-]*(?:api[_-]?key|authorization|token)\b["']?\s*[:=]\s*["']?(?:bearer\s+|deepl-auth-key\s+)?
    | \bbearer\s+ | \bdeepl-auth-key\s+)
    (?!\[REDACTED\])[^\s"',}]+
    """
)


def get_secret(name: str) -> str | None:
    return keyring.get_password(SERVICE, name)


def redact_secret(text: str) -> str:
    return _SECRET.sub(r"\1[REDACTED]", text)
